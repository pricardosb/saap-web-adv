# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import html
import math
import re
import time
import bcrypt
import streamlit as st
from supabase import create_client, Client


TABELA_ADVOGADOS = "advogados"
STATUS_PENDENTE = "PENDENTE_CONFIRMACAO"
STATUS_ATIVO = "ATIVO"

MAX_TENTATIVAS_SENHA = 5
TEMPO_ESPERA_ESQUECI_SEGUNDOS = 15
TEMPO_SAUDACAO_SEGUNDOS = 5

UFS_VALIDAS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA",
    "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN",
    "RS", "RO", "RR", "SC", "SP", "SE", "TO",
}


def _apenas_digitos(valor: str) -> str:
    return re.sub(r"\D", "", valor or "")


def _validar_cpf_digitos(digitos: str) -> bool:
    if len(digitos) != 11 or len(set(digitos)) == 1:
        return False

    soma1 = sum(int(digitos[i]) * (10 - i) for i in range(9))
    resto1 = (soma1 * 10) % 11
    dv1 = 0 if resto1 == 10 else resto1
    if dv1 != int(digitos[9]):
        return False

    soma2 = sum(int(digitos[i]) * (11 - i) for i in range(10))
    resto2 = (soma2 * 10) % 11
    dv2 = 0 if resto2 == 10 else resto2
    return dv2 == int(digitos[10])


def _validar_email(email: str) -> bool:
    padrao = r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$"
    return re.match(padrao, email) is not None


def _normalizar_e_validar_oab(oab: str) -> tuple[bool, str]:
    """
    Aceita formatos como: BA12345, BA-12345, 12.345/BA, BA12345S
    Retorna (valido: bool, oab_padronizada: str)
    """
    limpa = re.sub(r"[^A-Za-z0-9]", "", str(oab)).upper()

    # Caso 1: UF no início -> ex: BA12345 ou BA12345S
    m1 = re.match(r"^([A-Z]{2})(\d{1,6})([A-Z]?)$", limpa)
    if m1:
        uf, num, sufixo = m1.groups()
        if uf in UFS_VALIDAS:
            return True, f"{uf}{num}{sufixo}"

    # Caso 2: UF no final -> ex: 12345BA ou 12345SBA
    m2 = re.match(r"^(\d{1,6})([A-Z]?)([A-Z]{2})$", limpa)
    if m2:
        num, sufixo, uf = m2.groups()
        if uf in UFS_VALIDAS:
            return True, f"{uf}{num}{sufixo}"

    return False, ""


def _identificar_credencial(valor: str) -> tuple[str | None, str]:
    """
    Identifica se o texto informado é E-mail, OAB ou CPF.
    Retorna (campo_banco, valor_normalizado) ou (None, "").
    """
    texto = (valor or "").strip()
    if not texto:
        return None, ""

    if "@" in texto:
        email_limpo = texto.lower()
        if _validar_email(email_limpo):
            return "email", email_limpo
        return None, ""

    oab_valida, oab_padrao = _normalizar_e_validar_oab(texto)
    if oab_valida:
        return "oab", oab_padrao

    if re.fullmatch(r"[\d.\-\s]+", texto):
        cpf_limpo = _apenas_digitos(texto)
        if _validar_cpf_digitos(cpf_limpo):
            return "cpf", cpf_limpo

    return None, ""


def _limpar_estado_tentativas() -> None:
    st.session_state.pop("login_tentativas_falhas", None)
    st.session_state.pop("login_bloqueio_expira", None)


def _ir_para_esqueci_senha() -> None:
    _limpar_estado_tentativas()
    st.session_state["pagina"] = "esqueci_senha"
    st.query_params.clear()
    st.rerun()


def _sair_do_login_apos_bloqueio() -> None:
    _limpar_estado_tentativas()
    st.session_state.pop("usuario_logado", None)
    st.session_state.pop("ultimo_agendamento", None)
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


def obter_supabase() -> Client | None:
    try:
        url = st.secrets["SUPABASE_URL"]
        key = st.secrets["SUPABASE_KEY"]
        return create_client(url, key)
    except KeyError:
        st.error("❌ Credenciais do Supabase não configuradas no st.secrets.")
        return None
    except Exception as exc:
        print(f"[ERRO SUPABASE INIT] {exc}")
        st.error("❌ Falha ao conectar ao Supabase.")
        return None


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
                _ir_para_esqueci_senha()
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
                campo_busca, valor_busca = _identificar_credencial(identificador_bruto)
                if not campo_busca:
                    st.error("❌ Informe um e-mail, OAB (ex.: BA12345) ou CPF válido.")
                else:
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

                                    if tentativas >= MAX_TENTATIVAS_SENHA:
                                        st.session_state["login_bloqueio_expira"] = (
                                            time.time() + TEMPO_ESPERA_ESQUECI_SEGUNDOS
                                        )
                                        st.rerun()
                                    else:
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
                                        st.warning(
                                            "⚠️ **Cadastro pendente de ativação.** "
                                            "Abra seu e-mail, copie o token recebido e clique no link de confirmação para ativar seu acesso."
                                        )
                                    elif status_conta != STATUS_ATIVO:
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
                                        st.rerun()

                        except Exception as exc:
                            print(f"[ERRO LOGIN SUPABASE] {exc}")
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
            _ir_para_esqueci_senha()