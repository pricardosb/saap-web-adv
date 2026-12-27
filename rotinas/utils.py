# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
"""
Utilitários compartilhados do portal SAAP - WEB (Advogados).

Centraliza constantes de domínio, manipulação de data/hora (fuso da Bahia),
hashing e validação de senha, geração de tokens, envio de e-mail SMTP,
injeção de navegação por tecla Enter em formulários Streamlit e helper
unificado de gravação de logs de auditoria.
"""
from __future__ import annotations

import re
import secrets
import smtplib
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr

import bcrypt
import streamlit as st
from supabase import Client

try:
    from rotinas.validacoes import validar_email
except ModuleNotFoundError as exc:
    if exc.name not in ("rotinas", "rotinas.validacoes"):
        raise
    from validacoes import validar_email

try:
    from rotinas.acesso_LOG import (
        mascarar_identificador,
        montar_usuario_log,
        registrar_log_evento,
    )
except ModuleNotFoundError:
    try:
        from acesso_LOG import (
            mascarar_identificador,
            montar_usuario_log,
            registrar_log_evento,
        )
    except Exception:
        mascarar_identificador = None
        montar_usuario_log = None
        registrar_log_evento = None
except Exception:
    mascarar_identificador = None
    montar_usuario_log = None
    registrar_log_evento = None


# --- CONSTANTES COMPARTILHADAS ---
FUSO_BAHIA = timezone(timedelta(hours=-3))
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
APP_URL_PADRAO = "https://saap-web-advogado.streamlit.app"

TABELA_ADVOGADOS = "advogados"
TABELA_AGENDA = "agenda_adv"
STATUS_ATIVO = "ATIVO"
STATUS_PENDENTE = "PENDENTE_CONFIRMACAO"
STATUS_INATIVO = "INATIVO"


# --- DATA E HORA (FUSO DA BAHIA) ---
def agora_bahia() -> datetime:
    """Retorna o datetime atual no fuso horário da Bahia (UTC-3)."""
    return datetime.now(FUSO_BAHIA)


def hoje_bahia() -> date:
    """Retorna a data atual no fuso horário da Bahia (UTC-3)."""
    return agora_bahia().date()


def formatar_data_br(valor: str | date | None) -> str:
    """Converte uma data ISO (YYYY-MM-DD) ou objeto date para DD/MM/YYYY."""
    if not valor:
        return "-"
    try:
        if isinstance(valor, date) and not isinstance(valor, datetime):
            return valor.strftime("%d/%m/%Y")
        return date.fromisoformat(str(valor)[:10]).strftime("%d/%m/%Y")
    except Exception:
        return str(valor)


def formatar_datahora_br(valor: str | datetime | None) -> str:
    """Converte timestamp ISO/UTC ou datetime para DD/MM/YYYY HH:MM (fuso da Bahia)."""
    if not valor:
        return "-"
    try:
        if isinstance(valor, datetime):
            dt = valor if valor.tzinfo else valor.replace(tzinfo=timezone.utc)
        else:
            dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        return dt.astimezone(FUSO_BAHIA).strftime("%d/%m/%Y %H:%M")
    except Exception:
        return str(valor)


# --- SEGURANÇA: SENHAS E TOKENS ---
def validar_forca_senha(senha: str) -> bool:
    """
    Valida se a senha atende à política mínima de segurança:
    mínimo de 8 caracteres, 1 maiúscula, 1 minúscula, 1 dígito e 1 caractere especial.
    """
    if len(senha) < 8:
        return False
    if not re.search(r"[A-Z]", senha):
        return False
    if not re.search(r"[a-z]", senha):
        return False
    if not re.search(r"\d", senha):
        return False
    if not re.search(r"[^A-Za-z0-9\s]", senha):
        return False
    return True


def hash_senha(senha: str) -> str:
    """Gera hash bcrypt seguro em UTF-8 para a senha informada."""
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(senha.encode("utf-8"), salt).decode("utf-8")


def verificar_senha(senha_digitada: str, senha_hash: str) -> bool:
    """Compara uma senha em texto puro com um hash bcrypt armazenado."""
    if not senha_digitada or not senha_hash:
        return False
    try:
        return bcrypt.checkpw(
            senha_digitada.encode("utf-8"),
            senha_hash.encode("utf-8"),
        )
    except Exception:
        return False


def gerar_token(nbytes: int = 4) -> str:
    """Gera token hexadecimal criptograficamente seguro (8 chars quando nbytes=4)."""
    return secrets.token_hex(nbytes)


# --- E-MAIL / SMTP ---
def ler_credenciais_smtp() -> tuple[str, str, str, str | None]:
    """
    Lê GMAIL_USER, GMAIL_APP_PASSWORD e APP_URL (opcional) de st.secrets.

    Retorna:
        (remetente, senha_app, app_url, erro_cfg_ou_none)
    """
    try:
        remetente = str(st.secrets.get("GMAIL_USER", "")).strip()
        senha_raw = str(st.secrets.get("GMAIL_APP_PASSWORD", "")).strip()
        senha_app = re.sub(r"\s+", "", senha_raw)
        app_url = str(st.secrets.get("APP_URL", "")).strip().rstrip("/") or APP_URL_PADRAO
    except Exception as exc:
        print(f"[ERRO LEITURA SECRETS SMTP] {exc}")
        return "", "", APP_URL_PADRAO, "Não foi possível ler as credenciais SMTP em st.secrets."

    if not remetente or not senha_app:
        return (
            "",
            "",
            app_url,
            "Credenciais GMAIL_USER e/ou GMAIL_APP_PASSWORD não configuradas em st.secrets.",
        )
    return remetente, senha_app, app_url, None


def enviar_email_smtp(
    *,
    destinatario: str,
    assunto: str,
    corpo_texto: str,
    corpo_html: str,
    nome_remetente: str = "SAAP - Agendamento Advocacia",
    anexos: list[tuple[bytes, str, str, str]] | None = None,
    timeout: int = 20,
) -> tuple[bool, str | None]:
    """
    Envia e-mail multipart (texto + HTML) via SMTP Gmail STARTTLS (porta 587).

    Parâmetros:
        anexos: lista opcional de tuplas (bytes, nome_arquivo, maintype, subtype).
    """
    if not validar_email(destinatario):
        return False, "Endereço de e-mail de destino inválido."

    remetente, senha_app, _, erro_cfg = ler_credenciais_smtp()
    if erro_cfg:
        return False, erro_cfg

    msg = EmailMessage()
    msg["From"] = formataddr((nome_remetente, remetente))
    msg["To"] = destinatario
    msg["Subject"] = assunto
    msg.set_content(corpo_texto)
    msg.add_alternative(corpo_html, subtype="html")

    for conteudo, nome_arquivo, maintype, subtype in anexos or []:
        msg.add_attachment(
            conteudo,
            maintype=maintype,
            subtype=subtype,
            filename=nome_arquivo,
        )

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=timeout) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(remetente, senha_app)
            server.send_message(msg)
        return True, None
    except smtplib.SMTPAuthenticationError as exc:
        print(f"[ERRO SMTP AUTH] {exc}")
        return (
            False,
            "Falha de autenticação no servidor de e-mail (verifique GMAIL_USER e GMAIL_APP_PASSWORD).",
        )
    except Exception as exc:
        print(f"[ERRO SMTP ENVIO] {exc}")
        return False, "Falha ao conectar ou enviar pelo servidor de e-mail."


# --- LOG DE AUDITORIA ---
def registrar_evento_log(
    supabase: Client | None,
    rotina: str,
    acao: str,
    *,
    tabela_afetada: str = TABELA_ADVOGADOS,
    nome: str | None = None,
    cpf: str | None = None,
    email: str | None = None,
    oab: str | None = None,
    identificador: str | None = None,
    num_reg_alvo=None,
    campos_alterados: list[str] | None = None,
    info_ant: dict | None = None,
    info_atual: dict | None = None,
    resultado: str = "SUCESSO",
    detalhe: str | None = None,
) -> bool:
    """
    Helper unificado para gravar eventos em public.log_adv sem propagar exceções
    para o fluxo principal da interface.
    """
    if not callable(registrar_log_evento):
        return False
    try:
        if nome or cpf or email or oab:
            usuario_log = (
                montar_usuario_log(
                    nome=nome,
                    cpf=cpf,
                    email=email,
                    oab=oab,
                    acao=acao,
                )
                if callable(montar_usuario_log)
                else "ANONIMO"
            )
        elif identificador:
            usuario_log = (
                mascarar_identificador(identificador)
                if callable(mascarar_identificador)
                else "ANONIMO"
            )
        else:
            usuario_log = "ANONIMO"

        return bool(
            registrar_log_evento(
                supabase_client=supabase,
                rotina=rotina,
                acao=acao,
                usuario=usuario_log,
                tabela_afetada=tabela_afetada,
                num_reg_alvo=num_reg_alvo,
                campos_alterados=campos_alterados,
                info_ant=info_ant,
                info_atual=info_atual,
                resultado=resultado,
                detalhe=detalhe,
            )
        )
    except Exception as exc_log:
        print(f"[AVISO LOG {rotina}] {exc_log}")
        return False


# --- UI: NAVEGAÇÃO POR TECLA ENTER ---
def ativar_enter_proximo_campo(
    marcador_css: str,
    flag_js: str,
    submeter_no_ultimo: bool = False,
    texto_botao_submit: str = "",
) -> None:
    """
    Injeta script JavaScript que faz a tecla Enter avançar para o próximo campo
    visível dentro do formulário identificado por `marcador_css`.
    """
    submit_flag = "true" if submeter_no_ultimo else "false"
    texto_btn_js = texto_botao_submit.lower().replace('"', "")
    st.iframe(
        f"""
        <script>
        (function() {{
            try {{
                if (window.frameElement) {{
                    window.frameElement.style.display = "none";
                    const cont = window.frameElement.closest('[data-testid="stElementContainer"]');
                    if (cont && !cont.querySelector("input, button")) {{
                        cont.style.display = "none";
                    }}
                }}
            }} catch (e) {{}}

            const doc = window.parent.document;
            if (doc["{flag_js}"]) return;
            doc["{flag_js}"] = true;

            function ehFormAlvo(form) {{
                if (!form) return false;
                if (form.querySelector(".{marcador_css}")) return true;
                const alvo = "{texto_btn_js}";
                if (!alvo) return false;
                const btn = form.querySelector('[data-testid="stFormSubmitButton"] button');
                const texto = (btn ? btn.textContent : "").toLowerCase();
                return texto.includes(alvo);
            }}

            doc.addEventListener("keydown", function(e) {{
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
                if (!ehFormAlvo(form)) return;

                e.preventDefault();
                e.stopImmediatePropagation();

                const focusables = Array.from(
                    form.querySelectorAll(
                        'input:not([disabled]):not([readonly]):not([type="hidden"]):not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"]), select:not([disabled])'
                    )
                ).filter(item => item.offsetParent !== null);

                const idx = focusables.indexOf(el);
                if (idx === -1) return;

                if (idx + 1 < focusables.length) {{
                    focusables[idx + 1].focus();
                    if (typeof focusables[idx + 1].select === "function") {{
                        focusables[idx + 1].select();
                    }}
                    return;
                }}

                if (!{submit_flag} || e.repeat) return;
                const btnSubmit =
                    form.querySelector('[data-testid="stFormSubmitButton"] button') ||
                    form.querySelector('button[type="submit"]');
                if (!btnSubmit || btnSubmit.disabled) return;
                el.blur();
                setTimeout(function() {{
                    if (doc.body.contains(btnSubmit) && !btnSubmit.disabled) {{
                        btnSubmit.click();
                    }}
                }}, 60);
            }}, true);
        }})();
        </script>
        """,
        height=1,
        width=1,
    )