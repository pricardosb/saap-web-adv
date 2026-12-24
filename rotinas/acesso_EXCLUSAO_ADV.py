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
import streamlit as st
from supabase import create_client, Client

try:
    from cryptography.fernet import Fernet
except ImportError:
    Fernet = None

try:
    from rotinas.acesso_LOG import registrar_log_comparativo
except Exception:
    registrar_log_comparativo = None


TABELA_ADVOGADOS = "advogados"
UNIDADE_PADRAO = "CPFS"
STATUS_ATIVO = "ATIVO"
STATUS_INATIVO = "INATIVO"
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
FUSO_BAHIA = timezone(timedelta(hours=-3))

_REGEX_EMAIL = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")


def _normalizar_espacos(valor: str | None) -> str:
    return " ".join(str(valor or "").split())


def _so_digitos(valor: str | None) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def _formatar_cpf(digitos: str) -> str:
    if len(digitos) == 11:
        return f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"
    return digitos


def _validar_email(email: str) -> bool:
    return _REGEX_EMAIL.fullmatch((email or "").strip()) is not None


def obter_supabase() -> Client | None:
    try:
        url = str(st.secrets["SUPABASE_URL"]).strip()
        key = str(st.secrets["SUPABASE_KEY"]).strip()
        if not url or not key:
            st.error("❌ Credenciais do Supabase não configuradas no st.secrets.")
            return None
        return create_client(url, key)
    except KeyError:
        st.error("❌ Credenciais do Supabase não configuradas no st.secrets.")
        return None
    except Exception as exc:
        print(f"[ERRO SUPABASE INIT] {exc}")
        st.error("❌ Falha ao conectar ao Supabase.")
        return None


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
            return res.data[0], "num_reg", res.data[0].get("num_reg")

    cpf_bruto = str(usuario.get("cpf") or "").strip()
    if cpf_bruto:
        digitos = _so_digitos(cpf_bruto)
        candidatos = []
        for item in (cpf_bruto, _formatar_cpf(digitos), digitos):
            if item and item not in candidatos:
                candidatos.append(item)
        for cand in candidatos:
            res = (
                supabase.table(TABELA_ADVOGADOS)
                .select("*")
                .eq("cpf", cand)
                .limit(1)
                .execute()
            )
            if res.data:
                row = res.data[0]
                campo_id = "num_reg" if "num_reg" in row and row.get("num_reg") is not None else "cpf"
                return row, campo_id, row.get(campo_id)

    oab = _normalizar_espacos(usuario.get("oab"))
    if oab:
        res = (
            supabase.table(TABELA_ADVOGADOS)
            .select("*")
            .eq("oab", oab)
            .limit(1)
            .execute()
        )
        if res.data:
            row = res.data[0]
            campo_id = "num_reg" if "num_reg" in row and row.get("num_reg") is not None else "oab"
            return row, campo_id, row.get(campo_id)

    email = str(usuario.get("email") or "").strip().lower()
    if email:
        res = (
            supabase.table(TABELA_ADVOGADOS)
            .select("*")
            .eq("email", email)
            .limit(1)
            .execute()
        )
        if res.data:
            row = res.data[0]
            campo_id = "num_reg" if "num_reg" in row and row.get("num_reg") is not None else "email"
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


def enviar_email_confirmacao_exclusao(
    destinatario_email: str,
    nome_usuario: str,
) -> tuple[bool, str | None]:
    if not _validar_email(destinatario_email):
        return False, "Endereço de e-mail inválido."

    try:
        remetente = str(st.secrets.get("GMAIL_USER", "")).strip()
        senha_raw = str(st.secrets.get("GMAIL_APP_PASSWORD", "")).strip()
        senha_app = re.sub(r"\s+", "", senha_raw)
    except Exception as exc:
        print(f"[ERRO LEITURA SECRETS SMTP EXCLUSAO] {exc}")
        return False, "Não foi possível ler as credenciais SMTP em st.secrets."

    if not remetente or not senha_app:
        return (
            False,
            "Credenciais SMTP não configuradas em st.secrets (GMAIL_USER / GMAIL_APP_PASSWORD).",
        )

    nome_esc = html.escape(_normalizar_espacos(nome_usuario))
    assunto = "SAAP-WEB (Advogados) - Confirmação de Exclusão de Cadastro (LGPD)"

    corpo_texto = (
        f"Olá, Dr(a). {_normalizar_espacos(nome_usuario)},\n\n"
        "Confirmamos que a sua solicitação de exclusão de cadastro foi processada com sucesso.\n"
        "- Seu acesso ao portal foi bloqueado permanentemente.\n"
        "- Seus dados de contato foram protegidos em conformidade com a LGPD.\n\n"
        "Este é um e-mail automático gerado pelo SAAP-WEB."
    )

    corpo_html = (
        "<!DOCTYPE html>"
        "<html lang='pt-BR'>"
        "<head><meta charset='UTF-8'></head>"
        "<body style='font-family: Arial, sans-serif; color: #333333; padding: 20px;'>"
        "<div style='max-width: 600px; margin: auto; border: 1px solid #dee2e6; border-radius: 10px; padding: 24px;'>"
        "<h2 style='color: #002B7F; margin-top: 0;'>SAAP - WEB | Portal de Advogados (CPFS)</h2>"
        "<hr style='border: 0; border-top: 1px solid #ccc; margin: 15px 0;'>"
        f"<p>Olá, <strong>Dr(a). {nome_esc}</strong>,</p>"
        "<p>Confirmamos que a sua solicitação de <strong>exclusão de cadastro</strong> foi processada com sucesso.</p>"
        "<p><strong>O que isso significa?</strong></p>"
        "<ul>"
        "<li>Seu acesso ao portal foi <strong>bloqueado permanentemente</strong>.</li>"
        "<li>Os dados de contato foram protegidos/anonimizados em conformidade com a LGPD.</li>"
        "</ul>"
        "<p style='font-size: 0.9rem; color: #666; margin-top: 24px;'>"
        f"Este é um e-mail automático gerado pelo SAAP-WEB em {datetime.now(FUSO_BAHIA).strftime('%d/%m/%Y às %H:%M')} (horário da Bahia)."
        "</p>"
        "</div></body></html>"
    )

    msg = EmailMessage()
    msg["From"] = formataddr(("SAAP - Agendamento Advocacia", remetente))
    msg["To"] = destinatario_email
    msg["Subject"] = assunto
    msg.set_content(corpo_texto)
    msg.add_alternative(corpo_html, subtype="html")

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as servidor:
            servidor.ehlo()
            servidor.starttls()
            servidor.ehlo()
            servidor.login(remetente, senha_app)
            servidor.send_message(msg)
        return True, None
    except smtplib.SMTPAuthenticationError as exc:
        print(f"[ERRO SMTP AUTH EXCLUSAO] {exc}")
        return False, "Falha de autenticação no servidor de e-mail (verifique GMAIL_USER e GMAIL_APP_PASSWORD)."
    except Exception as exc:
        print(f"[ERRO SMTP EXCLUSAO] {exc}")
        return False, "Falha ao enviar e-mail de confirmação."


def render_exclusao_cadastro(supabase_client: Client | None = None) -> None:
    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>SOLICITAÇÃO DE EXCLUSÃO DE CADASTRO</h2>",
        unsafe_allow_html=True,
    )

    usuario_atual = st.session_state.get("usuario_logado")
    if usuario_atual:
        status_sessao = str(usuario_atual.get("status") or "").strip().upper()
        if status_sessao and status_sessao != STATUS_ATIVO:
            usuario_atual = None
            st.session_state.pop("usuario_logado", None)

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

    nome_usuario_logado = _normalizar_espacos(usuario_atual.get("nome")) or "Advogado(a)"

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
            type="primary",
            width="stretch",
        )

    if btn_enviar:
        if not confirmacao_responsabilidade:
            st.error("⚠️ Você deve marcar a caixa de ciência e responsabilidade para prosseguir.")
            st.session_state["etapa_cpf_exclusao"] = False
        else:
            st.session_state["etapa_cpf_exclusao"] = True

    if not st.session_state.get("etapa_cpf_exclusao", False):
        return

    with st.form("form_cpf_exclusao_adv"):
        cpf_digitado = st.text_input(
            "Digite o seu CPF para finalizar a exclusão:",
            placeholder="000.000.000-00",
            max_chars=14,
        )
        col_fin, col_canc = st.columns(2, gap="small")
        with col_fin:
            btn_finalizar = st.form_submit_button(
                "Finalizar e Excluir Definitivamente",
                type="primary",
                width="stretch",
            )
        with col_canc:
            btn_cancelar = st.form_submit_button("Cancelar", width="stretch")

    if btn_cancelar:
        st.session_state["etapa_cpf_exclusao"] = False
        st.rerun()

    if not btn_finalizar:
        return

    digitos_digitados = _so_digitos(cpf_digitado)
    if len(digitos_digitados) != 11:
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
    if digitos_digitados != _so_digitos(cpf_cadastro):
        st.error("❌ O CPF digitado não confere com o CPF da sessão atual.")
        return

    try:
        ip_origem = capturar_ip_usuario()
        nome_completo = _normalizar_espacos(dados_usuario.get("nome"))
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

        campo_senha = (
            "senha_hash"
            if "senha_hash" in dados_usuario and "senha" not in dados_usuario
            else "senha"
        )
        if campo_senha in dados_usuario:
            dados_inativacao[campo_senha] = bcrypt.hashpw(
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
                )
            except Exception as exc_log:
                print(f"[AVISO LOG EXCLUSAO ADV] {exc_log}")

        email_enviado = True
        if email_original and _validar_email(email_original) and not email_original.startswith("gAAAAA"):
            email_enviado, erro_email = enviar_email_confirmacao_exclusao(email_original, nome_reduzido)
            if not email_enviado:
                print(f"[AVISO ENVIO EMAIL EXCLUSAO] {erro_email}")

        st.session_state.pop("usuario_logado", None)
        st.session_state.pop("ultimo_agendamento", None)
        st.session_state.pop("agenda_data_exibida", None)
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
        st.error("❌ Erro ao processar a exclusão. Tente novamente ou contate o administrador.")