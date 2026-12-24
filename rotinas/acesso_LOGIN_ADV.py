# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import html
import importlib
import math
import re
import time
import bcrypt
import streamlit as st
from supabase import Client

try:
    from rotinas.db import obter_supabase, obter_supabase_para_log
except ModuleNotFoundError as exc:
    if exc.name not in ("rotinas", "rotinas.db"):
        raise
    from db import obter_supabase, obter_supabase_para_log

try:
    from rotinas.validacoes import apenas_digitos, identificar_credencial
except ModuleNotFoundError as exc:
    if exc.name not in ("rotinas", "rotinas.validacoes"):
        raise
    from validacoes import apenas_digitos, identificar_credencial


TABELA_ADVOGADOS = "advogados"
ROTINA_LOG = "acesso_LOGIN_ADV"
STATUS_PENDENTE = "PENDENTE_CONFIRMACAO"
STATUS_ATIVO = "ATIVO"

MAX_TENTATIVAS_SENHA = 5
TEMPO_ESPERA_ESQUECI_SEGUNDOS = 15
TEMPO_SAUDACAO_SEGUNDOS = 5

def _carregar_acesso_log():
    for candidato in ("rotinas.acesso_LOG", "acesso_LOG"):
        try:
            return importlib.import_module(candidato)
        except ModuleNotFoundError as exc:
            if exc.name in ("rotinas", candidato, "acesso_LOG"):
                continue
            print(f"[ERRO DEPENDENCIA acesso_LOG] {candidato}: {exc}")
            return None
        except Exception as exc:
            print(f"[ERRO IMPORT acesso_LOG] {candidato}: {exc}")
            return None
    print("[AVISO] Módulo acesso_LOG não encontrado; eventos de login não serão gravados em log_adv.")
    return None


acesso_LOG = _carregar_acesso_log()


def _mascarar_identificador_seguro(valor: str) -> str:
    if acesso_LOG is not None and callable(getattr(acesso_LOG, "mascarar_identificador", None)):
        try:
            return str(acesso_LOG.mascarar_identificador(valor))
        except Exception:
            pass
    texto = " ".join(str(valor or "").split())
    if not texto:
        return "ANONIMO"
    if "@" in texto:
        local, dominio = texto.split("@", 1)
        return f"{local[:2]}***@{dominio.lower()}"
    digitos = apenas_digitos(texto)
    if len(digitos) == 11 and re.fullmatch(r"[\d.\-\s]+", texto):
        return f"CPF: ***.{digitos[3:6]}.{digitos[6:9]}-**"
    return "***"


def _montar_usuario_login(registro: dict | None, *, acao: str) -> str:
    dados = registro if isinstance(registro, dict) else {}
    if acesso_LOG is not None and callable(getattr(acesso_LOG, "montar_usuario_log", None)):
        try:
            return str(
                acesso_LOG.montar_usuario_log(
                    nome=dados.get("nome"),
                    cpf=dados.get("cpf"),
                    email=dados.get("email"),
                    oab=dados.get("oab"),
                    acao=acao,
                )
            )
        except Exception:
            pass
    return str(dados.get("nome") or "ANONIMO")


def _registrar_log_login(
    *,
    acao: str,
    usuario: str,
    resultado: str = "SUCESSO",
    num_reg_alvo: int | str | None = None,
    info_atual: dict | None = None,
    detalhe: str | None = None,
    supabase_client: Client | None = None,
) -> None:
    if acesso_LOG is None or not callable(getattr(acesso_LOG, "registrar_log_evento", None)):
        return
    try:
        client = supabase_client if supabase_client is not None else obter_supabase_para_log()
        if client is None:
            return
        acesso_LOG.registrar_log_evento(
            supabase_client=client,
            rotina=ROTINA_LOG,
            acao=acao,
            usuario=usuario,
            tabela_afetada=TABELA_ADVOGADOS,
            num_reg_alvo=num_reg_alvo,
            info_atual=info_atual,
            resultado=resultado,
            detalhe=detalhe,
        )
    except Exception as exc:
        print(f"[ERRO LOG LOGIN] {type(exc).__name__}: {exc}")


def _limpar_estado_tentativas() -> None:
    st.session_state.pop("login_tentativas_falhas", None)
    st.session_state.pop("login_bloqueio_expira", None)
    st.session_state.pop("login_bloqueio_contexto", None)


def _ir_para_esqueci_senha(
    origem: str = "login",
    supabase_client: Client | None = None,
) -> None:
    ctx = st.session_state.get("login_bloqueio_contexto") or {}
    if origem == "bloqueio":
        _registrar_log_login(
            acao="ACESSO_ESQUECI_SENHA",
            usuario=str(ctx.get("usuario") or "ANONIMO"),
            resultado="SUCESSO",
            num_reg_alvo=ctx.get("num_reg_alvo"),
            info_atual={
                "origem": "BLOQUEIO_5_TENTATIVAS",
                "tipo_credencial": ctx.get("tipo_credencial"),
                "identificador": ctx.get("usuario"),
            },
            detalhe="Usuário bloqueado acionou o botão Esqueci a Senha",
            supabase_client=supabase_client,
        )
    _limpar_estado_tentativas()
    st.session_state["pagina"] = "esqueci_senha"
    st.query_params.clear()
    st.rerun()


def _sair_do_login_apos_bloqueio() -> None:
    ctx = st.session_state.get("login_bloqueio_contexto") or {}
    _limpar_estado_tentativas()
    st.session_state.pop("usuario_logado", None)
    st.session_state.pop("ultimo_agendamento", None)
    st.session_state.pop("ultimo_acesso", None)
    _registrar_log_login(
        acao="LOGIN_FALHA",
        usuario=str(ctx.get("usuario") or "ANONIMO"),
        resultado="BLOQUEADO",
        num_reg_alvo=ctx.get("num_reg_alvo"),
        info_atual={
            "evento": "EXPIRACAO_BLOQUEIO",
            "tipo_credencial": ctx.get("tipo_credencial"),
            "identificador": ctx.get("usuario"),
            "tempo_espera_segundos": TEMPO_ESPERA_ESQUECI_SEGUNDOS,
            "max_tentativas": MAX_TENTATIVAS_SENHA,
        },
        detalhe=(
            f"Tempo esgotado ({TEMPO_ESPERA_ESQUECI_SEGUNDOS}s) após "
            f"{MAX_TENTATIVAS_SENHA} tentativas de senha incorreta; "
            "saída automática do login"
        ),
    )
    st.session_state["pagina"] = "menu"
    st.query_params.clear()
    st.toast(
        "⏳ Tempo esgotado após 5 tentativas de senha incorreta. Você saiu do login.",
        icon="🔒",
    )


@st.fragment(run_every=1)
def _monitorar_contagem_bloqueio() -> None:
    expira_em = st.session_state.get("login_bloqueio_expira")
    if expira_em is None:
        st.rerun(scope="app")

    restante = max(0, int(math.ceil(float(expira_em) - time.time())))
    if restante <= 0:
        _sair_do_login_apos_bloqueio()
        st.rerun(scope="app")

    st.warning(
        "⚠️ **Você tentou a senha incorreta 5 vezes.**\n\n"
        "Para alterar sua senha, pressione o botão **🔑 Esqueci a Senha** abaixo.\n\n"
        f"Se não pressionar em **{restante}s**, você sairá automaticamente do login."
    )


def _ativar_enter_login() -> None:
    st.iframe(
        """
        <script>
        (function() {
            try {
                if (window.frameElement) {
                    window.frameElement.style.display = "none";
                    const cont = window.frameElement.closest('[data-testid="stElementContainer"]');
                    if (cont && !cont.querySelector("input, button")) {
                        cont.style.display = "none";
                    }
                }
            } catch (e) {}

            const doc = window.parent.document;
            if (doc._enterLoginFormBound) return;
            doc._enterLoginFormBound = true;

            function ehFormLogin(form) {
                if (!form) return false;
                const btn = form.querySelector('[data-testid="stFormSubmitButton"] button');
                const textoBtn = (btn ? btn.textContent : "").toLowerCase();
                const temCredenciais =
                    !!form.querySelector('input[autocomplete="username"]') &&
                    !!form.querySelector('input[autocomplete="current-password"]');
                return temCredenciais || textoBtn.includes("entrar no sistema");
            }

            doc.addEventListener("keydown", function(e) {
                if (e.key !== "Enter" || e.isComposing) return;
                const el = e.target;
                if (!el || el.tagName !== "INPUT") return;
                if (
                    el.type === "checkbox" ||
                    el.type === "radio" ||
                    el.type === "submit" ||
                    el.type === "button" ||
                    el.type === "hidden"
                ) return;

                const form = el.closest('[data-testid="stForm"]');
                if (!ehFormLogin(form)) return;

                e.preventDefault();
                e.stopImmediatePropagation();

                const focusables = Array.from(
                    form.querySelectorAll(
                        'input:not([disabled]):not([readonly]):not([type="hidden"]):not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"])'
                    )
                ).filter(item => item.offsetParent !== null);

                const idx = focusables.indexOf(el);
                if (idx === -1) return;

                if (idx + 1 < focusables.length) {
                    focusables[idx + 1].focus();
                    if (typeof focusables[idx + 1].select === "function") {
                        focusables[idx + 1].select();
                    }
                    return;
                }

                if (e.repeat) return;
                const agora = Date.now();
                if (form._lastEnterSubmit && agora - form._lastEnterSubmit < 600) return;
                form._lastEnterSubmit = agora;

                const btnSubmit =
                    form.querySelector('[data-testid="stFormSubmitButton"] button') ||
                    form.querySelector('button[type="submit"]');
                if (!btnSubmit || btnSubmit.disabled) return;

                el.blur();
                setTimeout(function() {
                    if (doc.body.contains(btnSubmit) && !btnSubmit.disabled) {
                        btnSubmit.click();
                    }
                }, 60);
            }, true);
        })();
        </script>
        """,
        height=1,
        width=1,
    )


def render_tela_login(
    modulo_destino: str = "Agendamento de Entrevista",
    supabase_client: Client | None = None,
) -> None:
    titulo_modulo = html.escape(modulo_destino.replace("_", " ").title())
    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>🔐 Acesso Restrito — Advogados</h2>",
        unsafe_allow_html=True,
    )
    st.markdown(
        f"<p style='text-align: center; color: #555;'>Para acessar <b>{titulo_modulo}</b>, informe seu e-mail, OAB ou CPF e sua senha cadastrada:</p>",
        unsafe_allow_html=True,
    )

    _, col2, _ = st.columns([1, 2, 1])

    expira_bloqueio = st.session_state.get("login_bloqueio_expira")
    if expira_bloqueio is not None:
        restante_atual = max(0, int(math.ceil(float(expira_bloqueio) - time.time())))
        if restante_atual <= 0:
            _sair_do_login_apos_bloqueio()
            st.rerun()

        with col2:
            _monitorar_contagem_bloqueio()
            if st.button(
                "🔑 Esqueci a Senha",
                width="stretch",
                key="btn_esqueci_senha_bloqueio",
            ):
                _ir_para_esqueci_senha(origem="bloqueio", supabase_client=supabase_client)
        return

    with col2:
        with st.form(key="form_login_usuario"):
            identificador_input = st.text_input(
                "E-mail, OAB ou CPF",
                placeholder="Ex.: advogado@escritorio.com.br, BA12345 ou 000.000.000-00",
                autocomplete="username",
            )
            senha_input = st.text_input(
                "Senha",
                type="password",
                placeholder="Digite sua senha cadastrada",
                autocomplete="current-password",
            )
            submit_login = st.form_submit_button("Entrar no Sistema", width="stretch")

        _ativar_enter_login()

        if submit_login:
            identificador_bruto = identificador_input.strip()

            if not identificador_bruto or not senha_input:
                st.error("❌ Preencha o e-mail, OAB ou CPF e a senha.")
            else:
                campo_busca, valor_busca = identificar_credencial(identificador_bruto)
                if not campo_busca:
                    st.error("❌ Informe um e-mail, OAB (ex.: BA12345) ou CPF válido.")
                else:
                    ident_mask = _mascarar_identificador_seguro(valor_busca)
                    supabase = supabase_client if supabase_client is not None else obter_supabase()
                    if supabase:
                        try:
                            resposta = (
                                supabase.table(TABELA_ADVOGADOS)
                                .select("num_reg, nome, oab, email, senha, status")
                                .eq(campo_busca, valor_busca)
                                .order("num_reg", desc=True)
                                .limit(20)
                                .execute()
                            )
                            registros = resposta.data if resposta.data else []

                            if not registros:
                                msgs_nao_encontrado = {
                                    "email": "E-mail não encontrado",
                                    "oab": "OAB não encontrada",
                                    "cpf": "CPF não encontrado",
                                }
                                _registrar_log_login(
                                    acao="LOGIN_FALHA",
                                    usuario=ident_mask,
                                    resultado="FALHA",
                                    info_atual={
                                        "modulo_destino": modulo_destino,
                                        "tipo_credencial": campo_busca,
                                        "identificador": ident_mask,
                                    },
                                    detalhe=(
                                        f"Tentativa de login com {campo_busca.upper()} "
                                        f"não encontrado(a) ({ident_mask})"
                                    ),
                                    supabase_client=supabase,
                                )
                                st.error(
                                    f"❌ {msgs_nao_encontrado[campo_busca]} na base de advogados cadastrados."
                                )
                            else:
                                correspondencias_validas = []
                                senha_bytes = senha_input.encode("utf-8")
                                for registro in registros:
                                    senha_hash = str(registro.get("senha") or "").strip()
                                    if not senha_hash:
                                        continue
                                    try:
                                        if bcrypt.checkpw(
                                            senha_bytes,
                                            senha_hash.encode("utf-8"),
                                        ):
                                            correspondencias_validas.append(registro)
                                    except Exception:
                                        continue

                                if not correspondencias_validas:
                                    tentativas = (
                                        int(st.session_state.get("login_tentativas_falhas", 0)) + 1
                                    )
                                    st.session_state["login_tentativas_falhas"] = tentativas
                                    num_reg_alvo = (
                                        registros[0].get("num_reg") if len(registros) == 1 else None
                                    )

                                    if tentativas >= MAX_TENTATIVAS_SENHA:
                                        st.session_state["login_bloqueio_expira"] = (
                                            time.time() + TEMPO_ESPERA_ESQUECI_SEGUNDOS
                                        )
                                        st.session_state["login_bloqueio_contexto"] = {
                                            "usuario": ident_mask,
                                            "tipo_credencial": campo_busca,
                                            "num_reg_alvo": num_reg_alvo,
                                        }
                                        _registrar_log_login(
                                            acao="LOGIN_FALHA",
                                            usuario=ident_mask,
                                            resultado="BLOQUEADO",
                                            num_reg_alvo=num_reg_alvo,
                                            info_atual={
                                                "modulo_destino": modulo_destino,
                                                "tipo_credencial": campo_busca,
                                                "identificador": ident_mask,
                                                "tentativas": tentativas,
                                                "max_tentativas": MAX_TENTATIVAS_SENHA,
                                                "bloqueio_segundos": TEMPO_ESPERA_ESQUECI_SEGUNDOS,
                                                "registros_avaliados": len(registros),
                                            },
                                            detalhe=(
                                                f"Bloqueio temporário de {TEMPO_ESPERA_ESQUECI_SEGUNDOS}s "
                                                f"após {tentativas}/{MAX_TENTATIVAS_SENHA} tentativas "
                                                f"de senha incorreta ({campo_busca.upper()}: {ident_mask})"
                                            ),
                                            supabase_client=supabase,
                                        )
                                        st.rerun()
                                    else:
                                        _registrar_log_login(
                                            acao="LOGIN_FALHA",
                                            usuario=ident_mask,
                                            resultado="FALHA",
                                            num_reg_alvo=num_reg_alvo,
                                            info_atual={
                                                "modulo_destino": modulo_destino,
                                                "tipo_credencial": campo_busca,
                                                "identificador": ident_mask,
                                                "tentativas": tentativas,
                                                "max_tentativas": MAX_TENTATIVAS_SENHA,
                                                "registros_avaliados": len(registros),
                                            },
                                            detalhe=(
                                                f"Senha incorreta — tentativa {tentativas} de "
                                                f"{MAX_TENTATIVAS_SENHA} ({campo_busca.upper()}: {ident_mask})"
                                            ),
                                            supabase_client=supabase,
                                        )
                                        restantes = MAX_TENTATIVAS_SENHA - tentativas
                                        st.error(
                                            f"❌ Senha incorreta. Tentativa **{tentativas}** "
                                            f"de **{MAX_TENTATIVAS_SENHA}** "
                                            f"(restam **{restantes}**)."
                                        )
                                else:
                                    prioridade_status = {
                                        STATUS_ATIVO: 0,
                                        STATUS_PENDENTE: 1,
                                    }
                                    correspondencias_validas.sort(
                                        key=lambda item: (
                                            prioridade_status.get(
                                                str(item.get("status") or "").strip().upper(),
                                                2,
                                            ),
                                            -(
                                                int(item["num_reg"])
                                                if str(item.get("num_reg", "")).isdigit()
                                                else 0
                                            ),
                                        )
                                    )
                                    usuario_encontrado = correspondencias_validas[0]
                                    status_conta = str(
                                        usuario_encontrado.get("status") or ""
                                    ).strip().upper()

                                    _limpar_estado_tentativas()

                                    if status_conta == STATUS_PENDENTE:
                                        _registrar_log_login(
                                            acao="LOGIN_FALHA",
                                            usuario=_montar_usuario_login(
                                                usuario_encontrado, acao="LOGIN_FALHA"
                                            ),
                                            resultado="BLOQUEADO",
                                            num_reg_alvo=usuario_encontrado.get("num_reg"),
                                            info_atual={
                                                "modulo_destino": modulo_destino,
                                                "tipo_credencial": campo_busca,
                                                "status": status_conta,
                                            },
                                            detalhe=(
                                                "Tentativa de login em conta pendente de ativação "
                                                f"(credencial: {campo_busca.upper()})"
                                            ),
                                            supabase_client=supabase,
                                        )
                                        st.warning(
                                            "⚠️ **Cadastro pendente de ativação.** "
                                            "Abra seu e-mail, copie o token recebido e clique no link de confirmação para ativar seu acesso."
                                        )
                                    elif status_conta != STATUS_ATIVO:
                                        status_exibir = status_conta or "VAZIO"
                                        _registrar_log_login(
                                            acao="LOGIN_FALHA",
                                            usuario=_montar_usuario_login(
                                                usuario_encontrado, acao="LOGIN_FALHA"
                                            ),
                                            resultado="BLOQUEADO",
                                            num_reg_alvo=usuario_encontrado.get("num_reg"),
                                            info_atual={
                                                "modulo_destino": modulo_destino,
                                                "tipo_credencial": campo_busca,
                                                "status": status_exibir,
                                            },
                                            detalhe=(
                                                "Tentativa de login em conta não ativa "
                                                f"(status: {status_exibir}; credencial: {campo_busca.upper()})"
                                            ),
                                            supabase_client=supabase,
                                        )
                                        st.warning(
                                            "⚠️ **Atenção:** Seu cadastro não está ativo. Contate o administrador."
                                        )
                                    else:
                                        dados_sessao = {
                                            k: v
                                            for k, v in usuario_encontrado.items()
                                            if k != "senha"
                                        }
                                        st.session_state["usuario_logado"] = dados_sessao
                                        st.session_state["ultimo_acesso"] = time.time()

                                        _registrar_log_login(
                                            acao="LOGIN_ADV",
                                            usuario=_montar_usuario_login(
                                                usuario_encontrado, acao="LOGIN_ADV"
                                            ),
                                            resultado="SUCESSO",
                                            num_reg_alvo=usuario_encontrado.get("num_reg"),
                                            info_atual={
                                                "modulo_destino": modulo_destino,
                                                "tipo_credencial": campo_busca,
                                                "status": status_conta,
                                            },
                                            detalhe=(
                                                f"Login realizado com sucesso via {campo_busca.upper()} "
                                                f"(destino: {modulo_destino})"
                                            ),
                                            supabase_client=supabase,
                                        )

                                        nome_saudacao = str(
                                            dados_sessao.get("nome") or ""
                                        ).strip()
                                        aviso_saudacao = st.empty()
                                        for segundos in range(TEMPO_SAUDACAO_SEGUNDOS, 0, -1):
                                            aviso_saudacao.success(
                                                f"✅ Bem-vindo(a), **{nome_saudacao}**! "
                                                f"Acessando o sistema em **{segundos}s**..."
                                            )
                                            time.sleep(1)
                                        aviso_saudacao.empty()
                                        st.query_params.clear()
                                        st.rerun()

                        except Exception as exc:
                            print(f"[ERRO LOGIN SUPABASE] {exc}")
                            _registrar_log_login(
                                acao="LOGIN_FALHA",
                                usuario=ident_mask,
                                resultado="FALHA",
                                info_atual={
                                    "modulo_destino": modulo_destino,
                                    "tipo_credencial": campo_busca,
                                    "identificador": ident_mask,
                                    "erro_tipo": type(exc).__name__,
                                },
                                detalhe=(
                                    f"Erro ao consultar Supabase no login "
                                    f"({type(exc).__name__})"
                                ),
                                supabase_client=supabase,
                            )
                            st.error(
                                "❌ Erro ao consultar o Supabase. Tente novamente ou contate o administrador."
                            )

    st.markdown("---")
    _, col_btn, _ = st.columns([1, 2, 1])
    with col_btn:
        if st.button(
            "🔑 Esqueci a Senha",
            width="stretch",
            key="btn_ir_esqueci_senha_login",
        ):
            _ir_para_esqueci_senha(origem="login", supabase_client=supabase_client)
