# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import html
import importlib
import re
import secrets
import smtplib
import time
import uuid
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr
import bcrypt
try:
    from cryptography.fernet import Fernet
except ImportError:
    Fernet = None
import streamlit as st
from supabase import Client

try:
    from rotinas.db import obter_supabase
except ModuleNotFoundError as exc:
    if exc.name not in ("rotinas", "rotinas.db"):
        raise
    from db import obter_supabase

try:
    from rotinas.validacoes import (
        apenas_digitos,
        formatar_cpf,
        normalizar_e_validar_oab,
        normalizar_espacos,
        validar_cpf_digitos,
        validar_email,
    )
except ModuleNotFoundError as exc:
    if exc.name not in ("rotinas", "rotinas.validacoes"):
        raise
    from validacoes import (
        apenas_digitos,
        formatar_cpf,
        normalizar_e_validar_oab,
        normalizar_espacos,
        validar_cpf_digitos,
        validar_email,
    )

try:
    from rotinas.acesso_LOG import (
        montar_usuario_log,
        registrar_log_comparativo,
        registrar_log_evento,
    )
except ModuleNotFoundError:
    try:
        from acesso_LOG import (
            montar_usuario_log,
            registrar_log_comparativo,
            registrar_log_evento,
        )
    except Exception:
        montar_usuario_log = None
        registrar_log_comparativo = None
        registrar_log_evento = None
except Exception:
    montar_usuario_log = None
    registrar_log_comparativo = None
    registrar_log_evento = None


TABELA_ADVOGADOS = "advogados"
UNIDADE_PADRAO = "CPFS"
ROTINA_LOG = "acesso_EXCLUSAO_ADV"
STATUS_PENDENTE = "PENDENTE_CONFIRMACAO"
STATUS_ATIVO = "ATIVO"
STATUS_INATIVO = "INATIVO"
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
FUSO_BAHIA = timezone(timedelta(hours=-3))


def _registrar_evento_log(
    supabase: Client | None,
    acao: str,
    usuario_nome: str | None = None,
    cpf: str | None = None,
    email: str | None = None,
    oab: str | None = None,
    *,
    num_reg_alvo=None,
    resultado: str = "SUCESSO",
    detalhe: str | None = None,
    info_atual: dict | None = None,
) -> None:
    if not callable(registrar_log_evento):
        return
    try:
        usuario_log = (
            montar_usuario_log(
                nome=usuario_nome,
                cpf=cpf,
                email=email,
                oab=oab,
                acao=acao,
            )
            if callable(montar_usuario_log)
            else "ANONIMO"
        )
        registrar_log_evento(
            supabase_client=supabase,
            rotina=ROTINA_LOG,
            acao=acao,
            usuario=usuario_log,
            tabela_afetada=TABELA_ADVOGADOS,
            num_reg_alvo=num_reg_alvo,
            info_atual=info_atual,
            resultado=resultado,
            detalhe=detalhe,
        )
    except Exception as exc_log:
        print(f"[AVISO LOG EXCLUSAO ADV] {exc_log}")


def _obter_config_email() -> tuple[str | None, str | None, str]:
    """Lê GMAIL_USER e GMAIL_APP_PASSWORD de st.secrets."""
    try:
        remetente = str(st.secrets.get("GMAIL_USER", "")).strip()
        senha_app_raw = str(st.secrets.get("GMAIL_APP_PASSWORD", "")).strip()
        senha_app = re.sub(r"\s+", "", senha_app_raw)
    except Exception as exc:
        print(f"[ERRO LEITURA SECRETS EMAIL EXCLUSAO] {exc}")
        return None, None, "Não foi possível ler as configurações de e-mail em `st.secrets`."

    if not remetente or not senha_app:
        return None, None, (
            "Credenciais `GMAIL_USER` e/ou `GMAIL_APP_PASSWORD` não configuradas em `st.secrets`."
        )

    return remetente, senha_app, ""


def _montar_email_exclusao(
    remetente: str,
    destinatario_email: str,
    nome_usuario: str,
) -> EmailMessage:
    nome_limpo = normalizar_espacos(nome_usuario)
    nome_esc = html.escape(nome_limpo)
    data_envio = datetime.now(FUSO_BAHIA).strftime("%d/%m/%Y às %H:%M")

    corpo_texto = (
        f"Olá, Dr(a). {nome_limpo},\n\n"
        "Confirmamos que a sua solicitação de exclusão de cadastro foi processada com sucesso.\n"
        "- Seu acesso ao portal foi bloqueado permanentemente.\n"
        "- Seus dados de contato foram protegidos em conformidade com a LGPD.\n\n"
        f"Este é um e-mail automático gerado pelo SAAP-WEB em {data_envio} (horário da Bahia)."
    )

    corpo_html = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head><meta charset="UTF-8"></head>
<body style="font-family: Arial, sans-serif; color: #333333; padding: 20px;">
    <div style="max-width: 600px; margin: auto; border: 1px solid #dee2e6; border-radius: 10px; padding: 24px;">
        <h2 style="color: #002B7F; margin-top: 0;">SAAP - WEB | Portal de Advogados (CPFS)</h2>
        <hr style="border: 0; border-top: 1px solid #ccc; margin: 15px 0;">
        <p>Olá, <strong>Dr(a). {nome_esc}</strong>,</p>
        <p>Confirmamos que a sua solicitação de <strong>exclusão de cadastro</strong> foi processada com sucesso.</p>
        <p><strong>O que isso significa?</strong></p>
        <ul>
            <li>Seu acesso ao portal foi <strong>bloqueado permanentemente</strong>.</li>
            <li>Os dados de contato foram protegidos/anonimizados em conformidade com a LGPD.</li>
        </ul>
        <p style="font-size: 0.9rem; color: #666; margin-top: 24px;">
            Este é um e-mail automático gerado pelo SAAP-WEB em {data_envio} (horário da Bahia).
        </p>
    </div>
</body>
</html>"""

    msg = EmailMessage()
    msg["From"] = formataddr(("SAAP - Agendamento Advocacia", remetente))
    msg["To"] = destinatario_email
    msg["Subject"] = "SAAP-WEB (Advogados) - Confirmação de Exclusão de Cadastro (LGPD)"
    msg.set_content(corpo_texto)
    msg.add_alternative(corpo_html, subtype="html")
    return msg


def _enviar_email_confirmacao_exclusao(
    destinatario_email: str,
    nome_usuario: str,
) -> tuple[bool, str]:
    if not validar_email(destinatario_email):
        return False, "Endereço de e-mail inválido."

    remetente, senha_app, erro_cfg = _obter_config_email()
    if erro_cfg:
        print(f"[ERRO CONFIG EMAIL EXCLUSAO] {erro_cfg}")
        return False, erro_cfg

    msg = _montar_email_exclusao(
        remetente=remetente,
        destinatario_email=destinatario_email,
        nome_usuario=nome_usuario,
    )

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as servidor:
            servidor.ehlo()
            servidor.starttls()
            servidor.ehlo()
            servidor.login(remetente, senha_app)
            servidor.send_message(msg)
        return True, ""
    except smtplib.SMTPAuthenticationError as exc:
        print(f"[ERRO SMTP AUTH EXCLUSAO] {exc}")
        return False, (
            "Falha de autenticação no servidor de e-mail. Verifique se `GMAIL_APP_PASSWORD` "
            "é uma Senha de App válida (16 caracteres) com verificação em 2 etapas ativa."
        )
    except Exception as exc:
        print(f"[ERRO SMTP EXCLUSAO] {exc}")
        return False, "Falha na comunicação com o servidor de e-mail."


def _carregar_modulo_login():
    for candidato in (
        "rotinas.acesso_LOGIN_ADV",
        "acesso_LOGIN_ADV",
        "rotinas.login_ADV",
        "login_ADV",
    ):
        try:
            return importlib.import_module(candidato), None
        except ModuleNotFoundError:
            continue
        except Exception as exc:
            print(f"[ERRO IMPORT LOGIN] {candidato}: {exc}")
            return None, "Erro ao carregar o módulo de login."
    return None, "Arquivo acesso_LOGIN_ADV.py não encontrado em rotinas/ nem na raiz."


def _obter_usuario_logado_ativo() -> dict | None:
    usuario = st.session_state.get("usuario_logado")
    if not usuario:
        return None
    if not isinstance(usuario, dict):
        st.session_state.pop("usuario_logado", None)
        return None

    status_sessao = str(usuario.get("status") or "").strip().upper()
    if status_sessao != STATUS_ATIVO:
        st.session_state.pop("usuario_logado", None)
        return None

    return usuario


def _exibir_advogado_autenticado(usuario: dict) -> None:
    nome_adv = normalizar_espacos(usuario.get("nome")) or "Advogado(a)"
    oab = normalizar_espacos(usuario.get("oab"))
    email = str(usuario.get("email") or "").strip().lower()
    detalhes = []
    if oab:
        detalhes.append(f"OAB: {html.escape(oab)}")
    if email:
        detalhes.append(f"E-mail: {html.escape(email)}")
    sufixo = f" ({' | '.join(detalhes)})" if detalhes else ""
    st.markdown(
        "<p style='text-align: center; font-size: 1.1rem; line-height: 1.5; "
        "margin: 0 0 1.1rem 0; padding: 0 0.5rem; color: inherit;'>"
        f"Advogado(a) autenticado(a): <strong>Dr(a). {html.escape(nome_adv)}</strong>{sufixo}"
        "</p>",
        unsafe_allow_html=True,
    )


def _priorizar_registro_ativo(registros: list[dict]) -> dict:
    prioridade = {STATUS_ATIVO: 0, STATUS_PENDENTE: 1}
    ordenados = sorted(
        registros,
        key=lambda item: (
            prioridade.get(str(item.get("status") or "").strip().upper(), 2),
            -(int(item["num_reg"]) if str(item.get("num_reg", "")).isdigit() else 0),
        ),
    )
    return ordenados[0]


def _buscar_advogado(
    supabase: Client,
    usuario: dict,
) -> tuple[dict | None, str | None, object | None]:
    num_reg = usuario.get("num_reg")
    if num_reg is not None and str(num_reg).strip() != "":
        res = (
            supabase.table(TABELA_ADVOGADOS)
            .select("*")
            .eq("num_reg", num_reg)
            .limit(1)
            .execute()
        )
        if res.data:
            row = res.data[0]
            return row, "num_reg", row.get("num_reg")

    cpf_bruto = str(usuario.get("cpf") or "").strip()
    if cpf_bruto:
        digitos = apenas_digitos(cpf_bruto)
        candidatos = []
        for item in (digitos, cpf_bruto, formatar_cpf(digitos)):
            if item and item not in candidatos:
                candidatos.append(item)
        for cand in candidatos:
            res = (
                supabase.table(TABELA_ADVOGADOS)
                .select("*")
                .eq("cpf", cand)
                .order("num_reg", desc=True)
                .limit(20)
                .execute()
            )
            if res.data:
                row = _priorizar_registro_ativo(res.data)
                campo_id = "num_reg" if row.get("num_reg") is not None else "cpf"
                return row, campo_id, row.get(campo_id)

    oab_bruta = normalizar_espacos(usuario.get("oab"))
    if oab_bruta:
        oab_valida, oab_padrao = normalizar_e_validar_oab(oab_bruta)
        candidatos_oab = []
        for item in (oab_padrao if oab_valida else "", oab_bruta):
            if item and item not in candidatos_oab:
                candidatos_oab.append(item)
        for cand in candidatos_oab:
            res = (
                supabase.table(TABELA_ADVOGADOS)
                .select("*")
                .eq("oab", cand)
                .order("num_reg", desc=True)
                .limit(20)
                .execute()
            )
            if res.data:
                row = _priorizar_registro_ativo(res.data)
                campo_id = "num_reg" if row.get("num_reg") is not None else "oab"
                return row, campo_id, row.get(campo_id)

    email = str(usuario.get("email") or "").strip().lower()
    if email:
        res = (
            supabase.table(TABELA_ADVOGADOS)
            .select("*")
            .eq("email", email)
            .order("num_reg", desc=True)
            .limit(20)
            .execute()
        )
        if res.data:
            row = _priorizar_registro_ativo(res.data)
            campo_id = "num_reg" if row.get("num_reg") is not None else "email"
            return row, campo_id, row.get(campo_id)

    return None, None, None


def obter_fernet_cliente():
    """Recupera a chave Fernet configurada nos secrets do Streamlit para criptografia reversível."""
    if Fernet is None:
        return None
    try:
        chave = st.secrets.get("fernet", {}).get("chave_secreta")
    except Exception:
        chave = None
    if not chave:
        chave = st.secrets.get("FERNET_KEY")
    if not chave:
        return None
    try:
        return Fernet(str(chave).strip().encode("utf-8"))
    except Exception as exc:
        print(f"[AVISO FERNET INIT] {exc}")
        return None


def _cifrar_valor(fernet_client, valor: str) -> str:
    if not valor:
        return ""
    if fernet_client is not None:
        return fernet_client.encrypt(valor.encode("utf-8")).decode("utf-8")
    return f"[EXCLUIDO-{uuid.uuid4().hex[:8]}]"


def capturar_ip_usuario() -> str:
    """Captura o IP real do cliente considerando os headers do Streamlit/Proxy."""
    try:
        headers = st.context.headers
        if headers:
            xff = headers.get("X-Forwarded-For") or headers.get("x-forwarded-for")
            if xff:
                return str(xff).split(",")[0].strip()
            xri = headers.get("X-Real-Ip") or headers.get("x-real-ip")
            if xri:
                return str(xri).strip()
    except Exception:
        pass
    return "IP não mapeado"


def _ativar_enter_exclusao() -> None:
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
            if (doc._enterExclusaoFormBound) return;
            doc._enterExclusaoFormBound = true;

            function ehFormExclusaoCpf(form) {
                if (!form) return false;
                return !!form.querySelector('.saap-form-exclusao-cpf-marker');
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
                    el.type === "hidden" ||
                    el.readOnly
                ) return;

                const form = el.closest('[data-testid="stForm"]');
                if (!ehFormExclusaoCpf(form)) return;

                e.preventDefault();
                e.stopImmediatePropagation();

                if (e.repeat) return;
                const agora = Date.now();
                if (form._lastEnterExclusaoSubmit && agora - form._lastEnterExclusaoSubmit < 600) return;
                form._lastEnterExclusaoSubmit = agora;

                const botoes = Array.from(form.querySelectorAll('[data-testid="stFormSubmitButton"] button'));
                const btnFinalizar = botoes.find(b => (b.textContent || "").toLowerCase().includes("finalizar e excluir"));
                if (!btnFinalizar || btnFinalizar.disabled) return;

                el.blur();
                setTimeout(function() {
                    if (doc.body.contains(btnFinalizar) && !btnFinalizar.disabled) {
                        btnFinalizar.click();
                    }
                }, 60);
            }, true);
        })();
        </script>
        """,
        height=1,
        width=1,
    )


def render_exclusao_cadastro(supabase_client: Client | None = None) -> None:
    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>SOLICITAÇÃO DE EXCLUSÃO DE CADASTRO</h2>",
        unsafe_allow_html=True,
    )

    usuario_atual = _obter_usuario_logado_ativo()

    if not usuario_atual:
        st.session_state["etapa_cpf_exclusao"] = False
        modulo_login, erro_login = _carregar_modulo_login()
        fn_login = getattr(modulo_login, "render_tela_login", None) if modulo_login else None
        if callable(fn_login):
            try:
                fn_login("Exclusão de Cadastro", supabase_client)
            except TypeError:
                fn_login("Exclusão de Cadastro")
        else:
            st.error(f"🚨 ACESSO NEGADO! Você precisa estar logado para solicitar a exclusão. ({erro_login})")
        return

    supabase = supabase_client if supabase_client is not None else obter_supabase()
    if not supabase:
        return

    _exibir_advogado_autenticado(usuario_atual)
    nome_usuario_logado = normalizar_espacos(usuario_atual.get("nome")) or "Advogado(a)"

    st.warning(
        f"⚠️ **AVISO INSTITUCIONAL E DE SEGURANÇA (Titular: Dr(a). {nome_usuario_logado}):**\n\n"
        "* Seu acesso ao portal será **imediatamente bloqueado**.\n"
        "* **Caso decida retornar ao sistema no futuro, um novo cadastro precisará ser feito e passará por uma avaliação institucional e de segurança mais criteriosa.**"
    )

    with st.form("form_exclusao_lgpd_adv"):
        confirmacao_responsabilidade = st.checkbox(
            "Estou ciente de que esta ação bloqueia meu acesso e assumo inteira responsabilidade."
        )
        btn_enviar = st.form_submit_button(
            "Confirmar Exclusão da Conta",
            width="stretch",
        )

    if btn_enviar:
        if not confirmacao_responsabilidade:
            st.warning("⚠️ Você deve marcar a caixa de ciência e responsabilidade para prosseguir.")
            st.session_state["etapa_cpf_exclusao"] = False
        else:
            st.session_state["etapa_cpf_exclusao"] = True

    if not st.session_state.get("etapa_cpf_exclusao", False):
        return

    with st.form("form_cpf_exclusao_adv"):
        st.markdown('<div class="saap-form-exclusao-cpf-marker" style="display:none;"></div>', unsafe_allow_html=True)
        cpf_digitado = st.text_input(
            "Digite o seu CPF para finalizar a exclusão:",
            placeholder="000.000.000-00",
            max_chars=14,
            autocomplete="off",
        )
        col_fin, col_canc = st.columns(2, gap="small")
        with col_fin:
            btn_finalizar = st.form_submit_button(
                "Finalizar e Excluir Definitivamente",
                width="stretch",
            )
        with col_canc:
            btn_cancelar = st.form_submit_button("Cancelar", width="stretch")

    _ativar_enter_exclusao()

    if btn_cancelar:
        st.session_state["etapa_cpf_exclusao"] = False
        st.rerun()

    if not btn_finalizar:
        return

    digitos_digitados = apenas_digitos(cpf_digitado)
    if len(digitos_digitados) != 11 or not validar_cpf_digitos(digitos_digitados):
        st.warning("⚠️ Por favor, digite um CPF válido com 11 dígitos.")
        return

    try:
        dados_usuario, campo_id, valor_id = _buscar_advogado(supabase, usuario_atual)
    except Exception as exc:
        print(f"[ERRO SUPABASE EXCLUSAO SELECT] {exc}")
        st.error("❌ Erro ao localizar o cadastro na base de dados.")
        return

    if not dados_usuario or not campo_id or valor_id is None:
        st.error("❌ Nenhum cadastro encontrado para a sessão atual.")
        return

    cpf_cadastro = str(dados_usuario.get("cpf") or "").strip()
    if not cpf_cadastro or digitos_digitados != apenas_digitos(cpf_cadastro):
        _registrar_evento_log(
            supabase,
            acao="EXCLUSAO_FALHA_CPF",
            usuario_nome=dados_usuario.get("nome") or nome_usuario_logado,
            cpf=cpf_cadastro,
            email=dados_usuario.get("email"),
            oab=dados_usuario.get("oab"),
            num_reg_alvo=dados_usuario.get("num_reg"),
            resultado="BLOQUEADO",
            detalhe="CPF informado na confirmação de exclusão não confere com a sessão atual",
        )
        st.error("❌ O CPF digitado não confere com o CPF da sessão atual.")
        return

    try:
        ip_origem = capturar_ip_usuario()
        nome_completo = normalizar_espacos(dados_usuario.get("nome"))
        email_original = str(dados_usuario.get("email") or "").strip().lower()
        rg_original = str(dados_usuario.get("rg") or "").strip()
        telefone_original = str(dados_usuario.get("telefone") or "").strip()

        palavras = nome_completo.split()
        nome_reduzido = " ".join(palavras[:2]) if len(palavras) >= 2 else nome_completo

        fernet_client = obter_fernet_cliente()
        dados_inativacao: dict = {
            "nome": f"{nome_reduzido} (Excluído LGPD)",
        }

        if "status" in dados_usuario:
            dados_inativacao["status"] = STATUS_INATIVO
        if "token" in dados_usuario:
            dados_inativacao["token"] = None
        if "email" in dados_usuario:
            dados_inativacao["email"] = _cifrar_valor(fernet_client, email_original)
        if "rg" in dados_usuario:
            dados_inativacao["rg"] = _cifrar_valor(fernet_client, rg_original) if rg_original else ""
        if "telefone" in dados_usuario:
            dados_inativacao["telefone"] = _cifrar_valor(fernet_client, telefone_original) if telefone_original else ""
        if "senha" in dados_usuario:
            dados_inativacao["senha"] = bcrypt.hashpw(
                secrets.token_bytes(32), bcrypt.gensalt()
            ).decode("utf-8")
        if "data_exclusao" in dados_usuario:
            dados_inativacao["data_exclusao"] = datetime.now(timezone.utc).isoformat()
        if "ip_exclusao" in dados_usuario:
            dados_inativacao["ip_exclusao"] = ip_origem

        supabase.table(TABELA_ADVOGADOS).update(dados_inativacao).eq(campo_id, valor_id).execute()

        if callable(registrar_log_comparativo):
            try:
                registrar_log_comparativo(
                    supabase_client=supabase,
                    cpf=cpf_cadastro,
                    nome=nome_completo,
                    unidade=UNIDADE_PADRAO,
                    acao="EXCLUSAO_CADASTRO_ADV",
                    dados_antigos=dados_usuario,
                    dados_novos=dados_inativacao,
                    senha_alterada=False,
                    rotina=ROTINA_LOG,
                    tabela_afetada=TABELA_ADVOGADOS,
                    num_reg_alvo=dados_usuario.get("num_reg"),
                    resultado="SUCESSO",
                    detalhe="Exclusão lógica e anonimização LGPD concluídas pelo titular",
                )
            except Exception as exc_log:
                print(f"[AVISO LOG EXCLUSAO ADV] {exc_log}")

        email_enviado = True
        if email_original and validar_email(email_original) and not email_original.startswith("gAAAAA"):
            email_enviado, erro_email = _enviar_email_confirmacao_exclusao(email_original, nome_reduzido)
            if not email_enviado:
                print(f"[AVISO ENVIO EMAIL EXCLUSAO] {erro_email}")
                _registrar_evento_log(
                    supabase,
                    acao="EXCLUSAO_EMAIL_FALHA",
                    usuario_nome=nome_reduzido,
                    cpf=cpf_cadastro,
                    oab=dados_usuario.get("oab"),
                    num_reg_alvo=dados_usuario.get("num_reg"),
                    resultado="FALHA",
                    detalhe="Exclusão concluída no banco, mas falhou o envio do e-mail de confirmação",
                )

        st.session_state.pop("usuario_logado", None)
        st.session_state.pop("ultimo_agendamento", None)
        st.session_state.pop("agenda_data_exibida", None)
        st.session_state.pop("login_tentativas_falhas", None)
        st.session_state.pop("login_bloqueio_expira", None)
        st.session_state.pop("chk_alterar_senha_adv", None)
        st.session_state["etapa_cpf_exclusao"] = False
        st.session_state["pagina"] = "menu"
        st.query_params.clear()

        if email_enviado:
            st.toast("Exclusão processada com sucesso. Sessão encerrada.", icon="✅")
        else:
            st.toast("Exclusão processada, mas não foi possível enviar o e-mail de confirmação.", icon="⚠️")

        st.success("✅ Exclusão processada com sucesso. Dados protegidos e acesso bloqueado.")
        time.sleep(2)
        st.rerun()

    except Exception as exc:
        print(f"[ERRO SUPABASE EXCLUSAO UPDATE] {exc}")
        _registrar_evento_log(
            supabase,
            acao="EXCLUSAO_CADASTRO_ADV",
            usuario_nome=dados_usuario.get("nome") or nome_usuario_logado,
            cpf=cpf_cadastro,
            oab=dados_usuario.get("oab"),
            num_reg_alvo=dados_usuario.get("num_reg"),
            resultado="FALHA",
            detalhe=f"Erro ao gravar exclusão no banco ({type(exc).__name__})",
        )
        st.error("❌ Erro ao processar a exclusão. Tente novamente ou contate o administrador.")
