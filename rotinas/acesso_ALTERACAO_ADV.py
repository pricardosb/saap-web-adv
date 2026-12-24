# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import html
import importlib
import re
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr
from urllib.parse import quote
import bcrypt
import streamlit as st
from supabase import create_client, Client

try:
    from rotinas.acesso_LOG import registrar_log_comparativo
except Exception:
    registrar_log_comparativo = None


TABELA_ADVOGADOS = "advogados"
UNIDADE_PADRAO = "CPFS"
UFS_VALIDAS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA",
    "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN",
    "RS", "RO", "RR", "SC", "SP", "SE", "TO",
}

STATUS_PENDENTE = "PENDENTE_CONFIRMACAO"
STATUS_ATIVO = "ATIVO"
APP_URL_PADRAO = "https://saap-web-advogado.streamlit.app"
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
FUSO_BAHIA = timezone(timedelta(hours=-3))
_REGEX_EMAIL = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")


def _normalizar_espacos(valor: str | None) -> str:
    return " ".join(str(valor or "").split())


def _apenas_digitos(valor: str | None) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def _formatar_cpf(valor: str | None) -> str:
    digitos = _apenas_digitos(valor)
    if len(digitos) == 11:
        return f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"
    return str(valor or "").strip()


def _formatar_telefone_exibicao(valor: str | None) -> str:
    digitos = _apenas_digitos(valor)
    if len(digitos) == 11:
        return f"({digitos[:2]}) {digitos[2:7]}-{digitos[7:]}"
    if len(digitos) == 10:
        return f"({digitos[:2]}) {digitos[2:6]}-{digitos[6:]}"
    return str(valor or "").strip()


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


def _validar_email(email: str) -> bool:
    return _REGEX_EMAIL.fullmatch((email or "").strip()) is not None


def _validar_forca_senha(senha: str) -> bool:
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


def _hash_senha(senha: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(senha.encode("utf-8"), salt).decode("utf-8")


def _verificar_senha(senha_digitada: str, senha_hash: str) -> bool:
    if not senha_digitada or not senha_hash:
        return False
    try:
        return bcrypt.checkpw(
            senha_digitada.encode("utf-8"),
            senha_hash.encode("utf-8"),
        )
    except Exception:
        return False


def _gerar_token(nbytes: int = 4) -> str:
    """Gera token hexadecimal criptograficamente seguro (8 caracteres com nbytes=4)."""
    return secrets.token_hex(nbytes)


def _obter_config_email() -> tuple[str | None, str | None, str, str]:
    """Lê GMAIL_USER, GMAIL_APP_PASSWORD e APP_URL (opcional) de st.secrets."""
    try:
        remetente = str(st.secrets.get("GMAIL_USER", "")).strip()
        senha_app_raw = str(st.secrets.get("GMAIL_APP_PASSWORD", "")).strip()
        senha_app = re.sub(r"\s+", "", senha_app_raw)
        app_url = str(st.secrets.get("APP_URL", "")).strip().rstrip("/") or APP_URL_PADRAO
    except Exception as exc:
        print(f"[ERRO LEITURA SECRETS EMAIL ALTERACAO] {exc}")
        return None, None, "", "Não foi possível ler as configurações de e-mail em `st.secrets`."

    if not remetente or not senha_app:
        return None, None, app_url, (
            "Credenciais `GMAIL_USER` e/ou `GMAIL_APP_PASSWORD` não configuradas em `st.secrets`."
        )

    return remetente, senha_app, app_url, ""


def _montar_email_atualizacao(
    remetente: str,
    destinatario: str,
    nome: str,
    oab: str,
    token: str,
    app_url: str = APP_URL_PADRAO,
) -> EmailMessage:
    nome_limpo = _normalizar_espacos(nome)
    oab_limpa = _normalizar_espacos(oab)
    nome_esc = html.escape(nome_limpo)
    oab_esc = html.escape(oab_limpa)
    token_str = str(token)
    token_esc = html.escape(token_str)

    token_url = quote(token_str, safe="")
    link_confirmacao = f"{app_url}/?nav=confirmar_acesso&token={token_url}"
    link_esc = html.escape(link_confirmacao, quote=True)

    bloco_oab_html = ""
    linha_oab_texto = ""
    if oab_limpa:
        bloco_oab_html = (
            '<div style="background-color: #f0f4f8; padding: 10px 15px; '
            'border-left: 4px solid #002B7F; margin: 15px 0; font-size: 15px; '
            f'color: #002B7F; font-weight: bold;">OAB: {oab_esc}</div>'
        )
        linha_oab_texto = f" (OAB: {oab_limpa})"

    corpo_texto = (
        "SAAP WEB - Sistema de Controle de Acesso (Advocacia)\n\n"
        f"Olá, Dr(a). {nome_limpo}{linha_oab_texto}!\n\n"
        "Seu cadastro foi atualizado e, como houve alteração de e-mail, "
        "seu status está temporariamente PENDENTE_CONFIRMACAO.\n\n"
        "Siga os passos abaixo:\n\n"
        "1. Copie o token (código de ativação) abaixo:\n"
        f"{token_str}\n\n"
        "2. Clique no link abaixo para ir diretamente à página de ativação de cadastro "
        "e informe o token copiado:\n"
        f"{link_confirmacao}\n\n"
        "3. Depois de confirmado o cadastro ativo, o sistema estará liberado para uso.\n\n"
        "Se você não solicitou esta alteração, contate imediatamente o administrador."
    )

    corpo_html = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head><meta charset="UTF-8"></head>
<body style="font-family: Arial, sans-serif; background-color: #f4f7f6; margin: 0; padding: 20px;">
    <div style="max-width: 600px; background: #ffffff; padding: 30px; border-radius: 10px; box-shadow: 0 4px 10px rgba(0,0,0,0.1); margin: auto;">
        <h2 style="color: #002B7F; text-align: center; margin-top: 0;">SAAP WEB</h2>
        <p style="text-align: center; color: #555555; font-size: 14px; margin-top: -5px;">
            Portal de Agendamento de Entrevistas — CPFS
        </p>

        <p style="font-size: 16px; color: #333333;">Olá, <strong>Dr(a). {nome_esc}</strong>!</p>
        <p style="font-size: 15px; color: #555555;">
            Seu cadastro foi atualizado. Como houve alteração no seu e-mail, seu acesso está
            temporariamente <strong>pendente de confirmação</strong>.
        </p>

        {bloco_oab_html}

        <p style="font-size: 15px; color: #555555;">
            Para confirmar seu novo e-mail e reativar seu acesso, é necessário
            <strong>copiar o token (código de ativação)</strong> abaixo e
            <strong>clicar no link/botão que direciona diretamente para a página de ativação de cadastro</strong>.
        </p>

        <div style="text-align: center; margin: 22px 0;">
            <span style="display: inline-block; background: #f0f4f8; border: 2px dashed #002B7F; color: #002B7F; font-family: 'Courier New', Courier, monospace; font-size: 24px; font-weight: bold; padding: 12px 25px; border-radius: 6px; letter-spacing: 2px; -webkit-user-select: all; -moz-user-select: all; user-select: all; cursor: text;">{token_esc}</span>
            <p style="font-size: 12px; color: #666666; margin: 8px 0 0 0;">
                Clique ou toque no código acima para selecioná-lo inteiro e copiar (Ctrl+C).
            </p>
        </div>

        <div style="text-align: center; margin-bottom: 16px;">
            <a href="{link_esc}" target="_blank" rel="noopener noreferrer" style="display: inline-block; background-color: #002B7F; color: #ffffff; text-decoration: none; padding: 12px 24px; font-size: 15px; font-weight: bold; border-radius: 6px;">
                Ativar Cadastro Agora
            </a>
        </div>
        <p style="font-size: 13px; color: #555555; text-align: center; word-break: break-all; margin: 0 0 20px 0;">
            Ou clique/copie o link direto para a página de ativação de cadastro:<br>
            <a href="{link_esc}" target="_blank" rel="noopener noreferrer" style="color: #002B7F; text-decoration: underline;">{link_esc}</a>
        </p>

        <div style="background-color: #eef7ee; border-left: 4px solid #2e7d32; padding: 12px 15px; margin: 20px 0; font-size: 14px; color: #1b5e20;">
            <strong>Importante:</strong> depois de confirmado o cadastro ativo, o sistema estará liberado para uso.
        </div>

        <p style="font-size: 12px; color: #777777; text-align: center; margin-bottom: 0;">
            Enviado em {datetime.now(FUSO_BAHIA).strftime('%d/%m/%Y às %H:%M')} (horário da Bahia).
            Se você não solicitou esta alteração, contate o administrador.
        </p>
    </div>
</body>
</html>"""

    msg = EmailMessage()
    msg["Subject"] = "SAAP WEB (Advogados) - Confirmação de Alteração de E-mail"
    msg["From"] = formataddr(("SAAP - Agendamento Advocacia", remetente))
    msg["To"] = destinatario
    msg.set_content(corpo_texto)
    msg.add_alternative(corpo_html, subtype="html")
    return msg


def _enviar_email_atualizacao(
    destinatario: str,
    nome: str,
    oab: str,
    token: str,
) -> tuple[bool, str]:
    if not _validar_email(destinatario):
        return False, "Endereço de e-mail de destino inválido."

    remetente, senha_app, app_url, erro_cfg = _obter_config_email()
    if erro_cfg:
        print(f"[ERRO CONFIG EMAIL ALTERACAO] {erro_cfg}")
        return False, erro_cfg

    msg = _montar_email_atualizacao(
        remetente=remetente,
        destinatario=destinatario,
        nome=nome,
        oab=oab,
        token=token,
        app_url=app_url,
    )

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(remetente, senha_app)
            server.send_message(msg)
        return True, ""
    except smtplib.SMTPAuthenticationError as exc:
        print(f"[ERRO SMTP AUTH ALTERACAO] {exc}")
        return False, (
            "Falha de autenticação no servidor de e-mail. Verifique se `GMAIL_APP_PASSWORD` "
            "é uma Senha de App válida (16 caracteres) com verificação em 2 etapas ativa."
        )
    except Exception as exc:
        print(f"[ERRO SMTP ALTERACAO] {exc}")
        return False, "Falha na comunicação com o servidor de e-mail."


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
    nome_adv = _normalizar_espacos(usuario.get("nome")) or "Advogado(a)"
    oab = _normalizar_espacos(usuario.get("oab"))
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
        digitos = _apenas_digitos(cpf_bruto)
        candidatos = []
        for item in (digitos, cpf_bruto, _formatar_cpf(digitos)):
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

    oab_bruta = _normalizar_espacos(usuario.get("oab"))
    if oab_bruta:
        oab_valida, oab_padrao = _normalizar_e_validar_oab(oab_bruta)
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


def _ativar_enter_proximo_campo() -> None:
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
            if (doc._enterAlteracaoFormBound) return;
            doc._enterAlteracaoFormBound = true;

            function ehFormAlteracao(form) {
                if (!form) return false;
                if (form.querySelector('.saap-form-alteracao-marker')) return true;
                const btn = form.querySelector('[data-testid="stFormSubmitButton"] button');
                const textoBtn = (btn ? btn.textContent : "").toLowerCase();
                return textoBtn.includes("salvar alterações cadastrais");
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
                if (!ehFormAlteracao(form)) return;

                e.preventDefault();
                e.stopImmediatePropagation();

                const focusables = Array.from(
                    form.querySelectorAll(
                        'input:not([disabled]):not([readonly]):not([type="hidden"]):not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"]), select:not([disabled])'
                    )
                ).filter(item => item.offsetParent !== null);

                const idx = focusables.indexOf(el);
                if (idx > -1 && idx + 1 < focusables.length) {
                    focusables[idx + 1].focus();
                    if (typeof focusables[idx + 1].select === "function") {
                        focusables[idx + 1].select();
                    }
                }
            }, true);
        })();
        </script>
        """,
        height=1,
        width=1,
    )


def render_atualizar_cadastro(supabase_client: Client | None = None) -> None:
    usuario_logado = _obter_usuario_logado_ativo()

    if not usuario_logado:
        modulo_login, erro_login = _carregar_modulo_login()
        fn_login = getattr(modulo_login, "render_tela_login", None) if modulo_login else None
        if callable(fn_login):
            try:
                fn_login("Alteração de Cadastro", supabase_client)
            except TypeError:
                fn_login("Alteração de Cadastro")
        else:
            st.error(f"🚨 Acesso restrito! Faça login para atualizar seus dados. ({erro_login})")
        return

    supabase = supabase_client if supabase_client is not None else obter_supabase()
    if not supabase:
        return

    try:
        dados_usuario, campo_id, valor_id = _buscar_advogado(supabase, usuario_logado)
    except Exception as exc:
        print(f"[ERRO SUPABASE ALTERACAO SELECT] {exc}")
        st.error("❌ Erro ao buscar os dados cadastrais no banco.")
        return

    if not dados_usuario or not campo_id or valor_id is None:
        st.error("❌ Cadastro não encontrado na base de dados.")
        return

    st.markdown(
        """
        <style>
            [data-testid="stForm"]:has(.saap-form-alteracao-marker) [data-testid="stVerticalBlock"] {
                gap: 0.35rem !important;
            }
            [data-testid="stForm"]:has(.saap-form-alteracao-marker) .stTextInput {
                margin-bottom: 0.15rem !important;
            }
            [data-testid="stForm"]:has(.saap-form-alteracao-marker) label {
                margin-bottom: 0.1rem !important;
                font-size: 0.88rem !important;
            }
            [data-testid="stForm"]:has(.saap-form-alteracao-marker) input {
                padding-top: 0.32rem !important;
                padding-bottom: 0.32rem !important;
                min-height: 2.1rem !important;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )

    tem_rg = "rg" in dados_usuario
    tem_telefone = "telefone" in dados_usuario
    tem_oab = "oab" in dados_usuario
    tem_token = "token" in dados_usuario
    tem_status = "status" in dados_usuario

    cpf_atual = str(dados_usuario.get("cpf") or "")
    email_atual = str(dados_usuario.get("email") or "").strip().lower()
    nome_atual = _normalizar_espacos(dados_usuario.get("nome"))
    oab_atual = _normalizar_espacos(dados_usuario.get("oab"))
    rg_atual = str(dados_usuario.get("rg") or "").strip()
    tel_atual = _formatar_telefone_exibicao(dados_usuario.get("telefone"))

    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>✏️ Atualização Cadastral (LGPD)</h2>",
        unsafe_allow_html=True,
    )
    _exibir_advogado_autenticado(dados_usuario)
    st.markdown(
        "<p style='text-align: center;'>Atualize seus dados profissionais e de contato conforme necessário.</p>",
        unsafe_allow_html=True,
    )

    # Fora do st.form para exibir os campos de senha imediatamente ao marcar
    alterar_senha_ck = st.checkbox(
        "🔒 Desejo alterar minha senha atual",
        key="chk_alterar_senha_adv",
    )

    with st.form("form_atualizacao_adv", clear_on_submit=False):
        st.markdown('<div class="saap-form-alteracao-marker" style="display:none;"></div>', unsafe_allow_html=True)
        st.subheader("📋 Informações do Advogado(a)")

        row1_col1, row1_col2 = st.columns(2, gap="small")
        with row1_col1:
            novo_nome = st.text_input(
                "Nome completo *",
                value=nome_atual,
                autocomplete="name",
            )
        with row1_col2:
            novo_email = st.text_input(
                "E-mail profissional *",
                value=email_atual,
                placeholder="advogado@escritorio.com.br",
                autocomplete="email",
            )

        row2_col1, row2_col2 = st.columns(2, gap="small")
        with row2_col1:
            nova_oab = (
                st.text_input(
                    "OAB *",
                    value=oab_atual,
                    placeholder="Ex.: BA12345",
                    help="Informe a UF e o número da OAB (ex.: BA12345 ou 12345/BA).",
                    autocomplete="off",
                )
                if tem_oab
                else oab_atual
            )
        with row2_col2:
            confirma_email = st.text_input(
                "Confirmar novo e-mail",
                value="",
                placeholder="Preencha apenas se alterar o e-mail",
                autocomplete="email",
            )

        row3_col1, row3_col2 = st.columns(2, gap="small")
        with row3_col1:
            st.text_input(
                "CPF (não editável)",
                value=_formatar_cpf(cpf_atual),
                disabled=True,
            )
        with row3_col2:
            novo_telefone = (
                st.text_input(
                    "Telefone / WhatsApp *",
                    value=tel_atual,
                    placeholder="(75) 99999-9999",
                    autocomplete="tel",
                )
                if tem_telefone
                else tel_atual
            )

        novo_rg = rg_atual
        if tem_rg:
            row4_col1, _ = st.columns(2, gap="small")
            with row4_col1:
                novo_rg = st.text_input("RG", value=rg_atual, autocomplete="off")

        senha_antiga = ""
        nova_senha = ""
        confirma_nova_senha = ""

        if alterar_senha_ck:
            st.markdown("---")
            st.subheader("🔒 Alteração de Senha")
            st.caption(
                "Modelo de senha: **Adv@2026** "
                "(mín. 8 caracteres, letra maiúscula, minúscula, número e caractere especial)."
            )
            senha_antiga = st.text_input(
                "Senha atual *",
                type="password",
                autocomplete="current-password",
            )
            col_s1, col_s2 = st.columns(2, gap="small")
            with col_s1:
                nova_senha = st.text_input(
                    "Nova senha * (Modelo: Adv@2026)",
                    type="password",
                    placeholder="Modelo: Adv@2026",
                    help="Modelo: Adv@2026 — Mínimo de 8 caracteres, com letra maiúscula, minúscula, número e caractere especial.",
                    autocomplete="new-password",
                )
            with col_s2:
                confirma_nova_senha = st.text_input(
                    "Confirmar nova senha *",
                    type="password",
                    autocomplete="new-password",
                )

        submit_atualizacao = st.form_submit_button(
            "Salvar Alterações Cadastrais",
            width="stretch",
        )

    _ativar_enter_proximo_campo()

    if not submit_atualizacao:
        return

    novo_nome_limpo = _normalizar_espacos(novo_nome)
    novo_email_limpo = (novo_email or "").strip().lower()
    confirma_email_limpo = (confirma_email or "").strip().lower()
    oab_valida, oab_padrao = (
        _normalizar_e_validar_oab(nova_oab) if tem_oab else (True, oab_atual)
    )
    telefone_limpo = _apenas_digitos(novo_telefone) if tem_telefone else ""
    novo_rg_limpo = (novo_rg or "").strip()
    email_alterado = novo_email_limpo != email_atual

    erros = []
    if not novo_nome_limpo:
        erros.append("O campo **Nome completo** é obrigatório.")

    if tem_oab:
        if not str(nova_oab or "").strip():
            erros.append("O campo **OAB** é obrigatório.")
        elif not oab_valida:
            erros.append("A **OAB** é inválida. Utilize o modelo com UF e número (ex.: BA12345 ou 12345/BA).")

    if tem_telefone:
        if not telefone_limpo:
            erros.append("O campo **Telefone / WhatsApp** é obrigatório.")
        elif len(telefone_limpo) not in (10, 11):
            erros.append("Informe um **Telefone / WhatsApp** válido com DDD (10 ou 11 dígitos).")

    if not novo_email_limpo:
        erros.append("O campo **E-mail profissional** é obrigatório.")
    elif not _validar_email(novo_email_limpo):
        erros.append("Informe um **E-mail profissional** válido.")

    if email_alterado:
        if not confirma_email_limpo:
            erros.append("Como o e-mail foi alterado, preencha o campo **Confirmar novo e-mail**.")
        elif novo_email_limpo != confirma_email_limpo:
            erros.append("A **confirmação de e-mail** não confere com o novo e-mail informado.")

    hash_senha_atual = str(dados_usuario.get("senha") or "").strip()
    if alterar_senha_ck:
        if not senha_antiga:
            erros.append("O campo **Senha atual** é obrigatório para realizar a alteração.")
        elif not _verificar_senha(senha_antiga, hash_senha_atual):
            erros.append("A **senha atual** informada não confere.")

        if not nova_senha:
            erros.append("O campo **Nova senha** é obrigatório.")
        elif not _validar_forca_senha(nova_senha):
            erros.append(
                "A **Nova senha** não atende ao modelo exigido (ex.: Adv@2026): "
                "mínimo de 8 caracteres, com pelo menos 1 letra maiúscula, 1 letra minúscula, "
                "1 número e 1 caractere especial."
            )
        elif nova_senha == senha_antiga:
            erros.append("A nova senha deve ser diferente da senha atual.")

        if not confirma_nova_senha:
            erros.append("O campo **Confirmar nova senha** é obrigatório.")
        elif nova_senha and nova_senha != confirma_nova_senha:
            erros.append("A **confirmação de senha** não confere com a nova senha informada.")

    if erros:
        st.warning(
            "⚠️ **Foram encontradas as seguintes pendências no formulário:**\n\n"
            + "\n".join(f"- {erro}" for erro in erros)
        )
        return

    dados_atualizados: dict = {
        "nome": novo_nome_limpo,
        "email": novo_email_limpo,
    }
    if tem_oab:
        dados_atualizados["oab"] = oab_padrao
    if tem_rg:
        dados_atualizados["rg"] = novo_rg_limpo or None
    if tem_telefone:
        dados_atualizados["telefone"] = telefone_limpo
    if alterar_senha_ck and nova_senha:
        dados_atualizados["senha"] = _hash_senha(nova_senha)

    if email_alterado:
        novo_token = _gerar_token()
        if tem_token:
            dados_atualizados["token"] = novo_token
        if tem_status:
            dados_atualizados["status"] = STATUS_PENDENTE

        enviado_ok, erro_email = _enviar_email_atualizacao(
            destinatario=novo_email_limpo,
            nome=novo_nome_limpo,
            oab=oab_padrao if tem_oab else oab_atual,
            token=novo_token,
        )
        if not enviado_ok:
            st.error(
                f"❌ Não foi possível enviar o token para o novo e-mail: {erro_email} "
                "Nenhuma alteração foi salva."
            )
            return

    try:
        supabase.table(TABELA_ADVOGADOS).update(dados_atualizados).eq(campo_id, valor_id).execute()

        if callable(registrar_log_comparativo):
            try:
                registrar_log_comparativo(
                    supabase_client=supabase,
                    cpf=cpf_atual,
                    nome=novo_nome_limpo,
                    unidade=UNIDADE_PADRAO,
                    acao="ATUALIZACAO_CADASTRAL_ADV",
                    dados_antigos=dados_usuario,
                    dados_novos=dados_atualizados,
                    senha_alterada=alterar_senha_ck,
                )
            except Exception as exc_log:
                print(f"[AVISO LOG ALTERACAO ADV] {exc_log}")

        if email_alterado:
            st.session_state.pop("usuario_logado", None)
            st.session_state.pop("ultimo_agendamento", None)
            st.session_state.pop("agenda_data_exibida", None)
            st.session_state.pop("login_tentativas_falhas", None)
            st.session_state.pop("login_bloqueio_expira", None)
            st.session_state.pop("etapa_cpf_exclusao", None)
            st.session_state.pop("chk_alterar_senha_adv", None)
            st.session_state["pagina"] = "menu"
            st.query_params.clear()
            st.toast(
                "E-mail alterado! Confirme o token enviado para o novo endereço antes de entrar novamente.",
                icon="📧",
            )
            st.rerun()
        else:
            usuario_sessao = {
                k: v
                for k, v in usuario_logado.items()
                if k != "senha"
            }
            if dados_usuario.get("num_reg") is not None:
                usuario_sessao["num_reg"] = dados_usuario.get("num_reg")
            usuario_sessao["nome"] = novo_nome_limpo
            usuario_sessao["email"] = novo_email_limpo
            if tem_oab:
                usuario_sessao["oab"] = oab_padrao
            usuario_sessao["status"] = str(dados_usuario.get("status") or STATUS_ATIVO).strip().upper()
            st.session_state["usuario_logado"] = usuario_sessao
            st.success("✅ Dados atualizados com sucesso!")
    except Exception as exc:
        msg_erro = str(exc)
        if "23505" in msg_erro or "duplicate key" in msg_erro.lower():
            st.warning(
                "⚠️ Já existe um cadastro registrado com um dos dados únicos informados "
                "(verifique CPF, OAB ou e-mail)."
            )
            return
        print(f"[ERRO SUPABASE ALTERACAO UPDATE] {exc}")
        st.error("❌ Erro ao atualizar os dados no banco. Tente novamente ou contate o administrador.")