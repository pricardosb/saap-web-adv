# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import html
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


TABELA_ADVOGADOS = "advogados"
STATUS_PENDENTE = "PENDENTE_CONFIRMACAO"
STATUS_ATIVO = "ATIVO"
APP_URL_PADRAO = "https://saap-web-advogado.streamlit.app"
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
FUSO_BAHIA = timezone(timedelta(hours=-3))

_REGEX_EMAIL = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")
UFS_VALIDAS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA",
    "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN",
    "RS", "RO", "RR", "SC", "SP", "SE", "TO",
}


def _normalizar_espacos(valor: str | None) -> str:
    return " ".join(str(valor or "").split())


def _apenas_digitos(valor: str | None) -> str:
    return re.sub(r"\D", "", str(valor or ""))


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
    return _REGEX_EMAIL.match((email or "").strip()) is not None


def _normalizar_e_validar_oab(oab: str) -> tuple[bool, str]:
    limpa = re.sub(r"[^A-Za-z0-9]", "", str(oab)).upper()

    m1 = re.match(r"^([A-Z]{2})(\d{1,6})([A-Z]?)$", limpa)
    if m1:
        uf, num, sufixo = m1.groups()
        if uf in UFS_VALIDAS:
            return True, f"{uf}{num}{sufixo}"

    m2 = re.match(r"^(\d{1,6})([A-Z]?)([A-Z]{2})$", limpa)
    if m2:
        num, sufixo, uf = m2.groups()
        if uf in UFS_VALIDAS:
            return True, f"{uf}{num}{sufixo}"

    return False, ""


def _identificar_credencial(valor: str) -> tuple[str | None, str]:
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


def _gerar_token(nbytes: int = 4) -> str:
    return secrets.token_hex(nbytes)


def _obter_config_email() -> tuple[str | None, str | None, str, str]:
    try:
        remetente = str(st.secrets.get("GMAIL_USER", "")).strip()
        senha_app_raw = str(st.secrets.get("GMAIL_APP_PASSWORD", "")).strip()
        senha_app = re.sub(r"\s+", "", senha_app_raw)
        app_url = str(st.secrets.get("APP_URL", "")).strip().rstrip("/") or APP_URL_PADRAO
    except Exception as exc:
        print(f"[ERRO LEITURA SECRETS EMAIL ESQUECI] {exc}")
        return None, None, "", "Não foi possível ler as configurações de e-mail em `st.secrets`."

    if not remetente or not senha_app:
        return None, None, app_url, (
            "Credenciais `GMAIL_USER` e/ou `GMAIL_APP_PASSWORD` não configuradas em `st.secrets`."
        )

    return remetente, senha_app, app_url, ""


def _montar_email_recuperacao(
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
    email_url = quote(destinatario.strip().lower(), safe="")
    link_redefinicao = f"{app_url}/?nav=esqueci_senha&token={token_url}&email={email_url}"
    link_esc = html.escape(link_redefinicao, quote=True)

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
        "Recebemos uma solicitação de redefinição de senha para o seu cadastro.\n"
        "Por segurança, seu acesso está temporariamente PENDENTE_CONFIRMACAO.\n\n"
        "Siga os passos abaixo:\n\n"
        "1. Copie o token (código de liberação) abaixo:\n"
        f"{token_str}\n\n"
        "2. Clique no link abaixo para ir diretamente à tela de cadastro da nova senha:\n"
        f"{link_redefinicao}\n\n"
        "3. Cadastre e confirme a sua nova senha. Após a confirmação, seu acesso será liberado novamente.\n\n"
        "Se você não solicitou esta redefinição, contate o administrador."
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
            Recebemos uma solicitação de <strong>redefinição de senha</strong> para o seu cadastro.
            Por segurança, seu acesso ficará temporariamente <strong>pendente de confirmação</strong>
            até que você cadastre a nova senha.
        </p>

        {bloco_oab_html}

        <p style="font-size: 15px; color: #555555;">
            Para liberar o cadastro da nova senha, <strong>copie o token abaixo</strong> e
            <strong>clique no botão/link para acessar a tela de redefinição</strong>:
        </p>

        <div style="text-align: center; margin: 22px 0;">
            <span style="display: inline-block; background: #f0f4f8; border: 2px dashed #002B7F; color: #002B7F; font-family: 'Courier New', Courier, monospace; font-size: 24px; font-weight: bold; padding: 12px 25px; border-radius: 6px; letter-spacing: 2px; -webkit-user-select: all; -moz-user-select: all; user-select: all; cursor: text;">{token_esc}</span>
            <p style="font-size: 12px; color: #666666; margin: 8px 0 0 0;">
                Clique ou toque no código acima para selecioná-lo inteiro e copiar (Ctrl+C).
            </p>
        </div>

        <div style="text-align: center; margin-bottom: 16px;">
            <a href="{link_esc}" target="_blank" rel="noopener noreferrer" style="display: inline-block; background-color: #002B7F; color: #ffffff; text-decoration: none; padding: 12px 24px; font-size: 15px; font-weight: bold; border-radius: 6px;">
                Cadastrar Nova Senha Agora
            </a>
        </div>
        <p style="font-size: 13px; color: #555555; text-align: center; word-break: break-all; margin: 0 0 20px 0;">
            Ou clique/copie o link direto:<br>
            <a href="{link_esc}" target="_blank" rel="noopener noreferrer" style="color: #002B7F; text-decoration: underline;">{link_esc}</a>
        </p>

        <div style="background-color: #eef7ee; border-left: 4px solid #2e7d32; padding: 12px 15px; margin: 20px 0; font-size: 14px; color: #1b5e20;">
            <strong>Importante:</strong> após confirmar a nova senha, seu cadastro voltará a ficar <strong>ATIVO</strong> e o acesso será liberado imediatamente.
        </div>

        <p style="font-size: 12px; color: #777777; text-align: center; margin-bottom: 0;">
            Enviado em {datetime.now(FUSO_BAHIA).strftime('%d/%m/%Y às %H:%M')} (horário da Bahia).
            Se você não solicitou esta alteração, contate o administrador.
        </p>
    </div>
</body>
</html>"""

    msg = EmailMessage()
    msg["Subject"] = "SAAP WEB (Advogados) - Token para Redefinição de Senha"
    msg["From"] = formataddr(("SAAP - Agendamento Advocacia", remetente))
    msg["To"] = destinatario
    msg.set_content(corpo_texto)
    msg.add_alternative(corpo_html, subtype="html")
    return msg


def _enviar_email_recuperacao(
    destinatario: str,
    nome: str,
    oab: str,
    token: str,
) -> tuple[bool, str]:
    if not _validar_email(destinatario):
        return False, "Endereço de e-mail de destino inválido."

    remetente, senha_app, app_url, erro_cfg = _obter_config_email()
    if erro_cfg:
        print(f"[ERRO CONFIG EMAIL ESQUECI] {erro_cfg}")
        return False, erro_cfg

    msg = _montar_email_recuperacao(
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
        print(f"[ERRO SMTP AUTH ESQUECI] {exc}")
        return False, (
            "Falha de autenticação no servidor de e-mail. Verifique se `GMAIL_APP_PASSWORD` "
            "é uma Senha de App válida (16 caracteres) com verificação em 2 etapas ativa."
        )
    except Exception as exc:
        print(f"[ERRO SMTP ESQUECI] {exc}")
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


def _buscar_email_pendente_por_token(supabase: Client, token_url: str) -> str:
    candidatos_token = [token_url]
    for variante in (token_url.lower(), token_url.upper()):
        if variante != token_url and variante not in candidatos_token:
            candidatos_token.append(variante)

    for tok in candidatos_token:
        try:
            res_email = (
                supabase.table(TABELA_ADVOGADOS)
                .select("email")
                .eq("token", tok)
                .eq("status", STATUS_PENDENTE)
                .order("num_reg", desc=True)
                .limit(1)
                .execute()
            )
            if res_email.data:
                email_encontrado = str(res_email.data[0].get("email") or "").strip().lower()
                if email_encontrado:
                    return email_encontrado
        except Exception as exc:
            print(f"[ERRO BUSCA EMAIL ESQUECI POR TOKEN] {exc}")
            break
    return ""


def _priorizar_registro(registros: list[dict]) -> dict:
    prioridade = {STATUS_ATIVO: 0, STATUS_PENDENTE: 1}
    ordenados = sorted(
        registros,
        key=lambda item: (
            prioridade.get(str(item.get("status") or "").strip().upper(), 2),
            -(int(item["num_reg"]) if str(item.get("num_reg", "")).isdigit() else 0),
        ),
    )
    return ordenados[0]


def _voltar_ao_menu() -> None:
    st.session_state["esqueci_senha_concluida"] = False
    st.session_state.pop("esqueci_etapa", None)
    st.session_state.pop("esqueci_email_alvo", None)
    st.session_state.pop("ultimo_token_redefinido", None)
    st.session_state["pagina"] = "menu"
    st.query_params.clear()
    st.rerun()


def _limpar_parametros_redefinicao() -> None:
    st.session_state["esqueci_senha_concluida"] = False
    st.session_state["esqueci_etapa"] = "solicitar"
    st.session_state.pop("esqueci_email_alvo", None)
    st.session_state.pop("ultimo_token_redefinido", None)
    st.session_state["pagina"] = "esqueci_senha"
    st.query_params.clear()
    st.rerun()


def _ativar_enter_esqueci() -> None:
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
            if (doc._enterEsqueciFormBound) return;
            doc._enterEsqueciFormBound = true;

            function ehFormEsqueci(form) {
                if (!form) return false;
                return !!form.querySelector('.saap-form-esqueci-marker');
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
                if (!ehFormEsqueci(form)) return;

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
                if (form._lastEnterEsqueciSubmit && agora - form._lastEnterEsqueciSubmit < 600) return;
                form._lastEnterEsqueciSubmit = agora;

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


def render_esqueci_senha(supabase_client: Client | None = None) -> None:
    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>🔑 Esqueci a Senha — Advogados</h2>",
        unsafe_allow_html=True,
    )

    if "esqueci_senha_concluida" not in st.session_state:
        st.session_state["esqueci_senha_concluida"] = False

    token_url = str(st.query_params.get("token", "")).strip()
    email_url = str(
        st.query_params.get("email") or st.query_params.get("mail") or ""
    ).strip().lower()

    ultimo_token_redefinido = str(st.session_state.get("ultimo_token_redefinido") or "").strip().lower()
    if (
        token_url
        and st.session_state.get("esqueci_senha_concluida")
        and token_url.lower() != ultimo_token_redefinido
    ):
        st.session_state["esqueci_senha_concluida"] = False
        st.session_state.pop("ultimo_token_redefinido", None)

    if st.session_state["esqueci_senha_concluida"]:
        st.success(
            "🎉 **Senha alterada com sucesso! Acesso liberado.**\n\n"
            "Seu cadastro está **ATIVO** novamente e você já pode entrar no sistema com a nova senha."
        )
        if st.button("Voltar ao Menu", key="btn_pos_esqueci_menu", width="stretch"):
            _voltar_ao_menu()
        return

    supabase = supabase_client if supabase_client is not None else obter_supabase()
    if not supabase:
        return

    email_resolvido_por_token = ""
    if token_url:
        st.session_state["esqueci_etapa"] = "redefinir"
        if not email_url:
            email_resolvido_por_token = _buscar_email_pendente_por_token(supabase, token_url)
            if email_resolvido_por_token:
                email_url = email_resolvido_por_token
                st.session_state["esqueci_email_alvo"] = email_url
    elif "esqueci_etapa" not in st.session_state:
        st.session_state["esqueci_etapa"] = "solicitar"

    _, col_centro, _ = st.columns([1, 2, 1])

    # --- ETAPA 1: SOLICITAR TOKEN USANDO LOGIN (E-MAIL, OAB OU CPF) ---
    if st.session_state["esqueci_etapa"] == "solicitar":
        with col_centro:
            st.markdown(
                "<p style='text-align: center;'>Informe seu <b>e-mail, OAB ou CPF</b> cadastrado para receber o token de liberação e cadastrar uma nova senha.</p>",
                unsafe_allow_html=True,
            )

            with st.form("form_esqueci_solicitar", clear_on_submit=False):
                st.markdown('<div class="saap-form-esqueci-marker" style="display:none;"></div>', unsafe_allow_html=True)
                identificador_input = st.text_input(
                    "E-mail, OAB ou CPF *",
                    placeholder="Ex.: advogado@escritorio.com.br, BA12345 ou 000.000.000-00",
                    autocomplete="username",
                    key="esqueci_identificador",
                )
                btn_solicitar = st.form_submit_button(
                    "Enviar Token por E-mail",
                    width="stretch",
                )

            _ativar_enter_esqueci()

            if st.button(
                "Já tenho o token — Cadastrar nova senha",
                key="btn_ir_etapa_redefinir",
                width="stretch",
            ):
                st.session_state["esqueci_etapa"] = "redefinir"
                st.rerun()

            if not btn_solicitar:
                return

            identificador_bruto = (identificador_input or "").strip()
            if not identificador_bruto:
                st.warning("⚠️ Informe o e-mail, OAB ou CPF cadastrado.")
                return

            campo_busca, valor_busca = _identificar_credencial(identificador_bruto)
            if not campo_busca:
                st.error("❌ Informe um e-mail, OAB (ex.: BA12345) ou CPF válido.")
                return

            try:
                resposta = (
                    supabase.table(TABELA_ADVOGADOS)
                    .select("num_reg, nome, oab, email, status")
                    .eq(campo_busca, valor_busca)
                    .order("num_reg", desc=True)
                    .limit(20)
                    .execute()
                )
                registros = resposta.data if resposta.data else []

                if not registros:
                    msgs = {
                        "email": "E-mail não encontrado",
                        "oab": "OAB não encontrada",
                        "cpf": "CPF não encontrado",
                    }
                    st.error(f"❌ {msgs[campo_busca]} na base de advogados cadastrados.")
                    return

                usuario_alvo = _priorizar_registro(registros)
                status_atual = str(usuario_alvo.get("status") or "").strip().upper()
                if status_atual not in (STATUS_ATIVO, STATUS_PENDENTE):
                    st.warning(
                        "⚠️ Seu cadastro está inativo/bloqueado. Contate o administrador."
                    )
                    return

                email_destino = str(usuario_alvo.get("email") or "").strip().lower()
                if not _validar_email(email_destino):
                    st.error("❌ Nenhum e-mail válido encontrado para este cadastro.")
                    return

                nome_adv = _normalizar_espacos(usuario_alvo.get("nome"))
                oab_adv = _normalizar_espacos(usuario_alvo.get("oab"))
                num_reg_alvo = usuario_alvo.get("num_reg")
                novo_token = _gerar_token()

                enviado_ok, erro_email = _enviar_email_recuperacao(
                    destinatario=email_destino,
                    nome=nome_adv,
                    oab=oab_adv,
                    token=novo_token,
                )
                if not enviado_ok:
                    st.error(
                        f"❌ Não foi possível enviar o e-mail com o token: {erro_email}"
                    )
                    return

                supabase.table(TABELA_ADVOGADOS).update(
                    {"token": novo_token, "status": STATUS_PENDENTE}
                ).eq("num_reg", num_reg_alvo).execute()

                st.session_state.pop("usuario_logado", None)
                st.session_state.pop("ultimo_agendamento", None)
                st.session_state.pop("agenda_data_exibida", None)
                st.session_state["esqueci_email_alvo"] = email_destino
                st.session_state["esqueci_etapa"] = "redefinir"
                st.toast("Token enviado para o seu e-mail!", icon="📧")
                st.rerun()

            except Exception as exc:
                print(f"[ERRO ESQUECI SOLICITAR SUPABASE] {exc}")
                st.error(
                    "❌ Erro ao processar a solicitação. Tente novamente ou contate o administrador."
                )
        return

    # --- ETAPA 2: VALIDAR TOKEN E CADASTRAR/CONFIRMAR NOVA SENHA ---
    email_padrao = email_url or str(st.session_state.get("esqueci_email_alvo") or "").strip().lower()
    bloquear_token = bool(token_url)
    bloquear_email = bool(token_url and email_padrao)

    with col_centro:
        st.markdown(
            "<p style='text-align: center;'>Informe o <b>e-mail</b>, o <b>token recebido</b> e cadastre sua <b>nova senha</b> para liberar o acesso novamente.</p>",
            unsafe_allow_html=True,
        )
        if st.session_state.get("esqueci_email_alvo") and not token_url:
            st.info(
                f"📧 Token enviado para **{email_padrao}**. "
                "Verifique sua caixa de entrada (e Spam/Lixo eletrônico)."
            )

        with st.form("form_esqueci_redefinir", clear_on_submit=False):
            st.markdown('<div class="saap-form-esqueci-marker" style="display:none;"></div>', unsafe_allow_html=True)
            email_digitado = st.text_input(
                "E-mail Cadastrado *",
                value=email_padrao,
                autocomplete="email",
                disabled=bloquear_email,
                key=f"esqueci_email_{'locked' if bloquear_email else 'free'}",
            )
            token_digitado = st.text_input(
                "Token recebido por e-mail *",
                value=token_url,
                autocomplete="off",
                disabled=bloquear_token,
                key=f"esqueci_token_{'locked' if bloquear_token else 'free'}",
            )
            nova_senha = st.text_input(
                "Nova Senha * (Modelo: Adv@2026)",
                type="password",
                placeholder="Modelo: Adv@2026",
                help="Mínimo de 8 caracteres, contendo letra maiúscula, minúscula, número e caractere especial.",
                autocomplete="new-password",
                key="esqueci_nova_senha",
            )
            confirma_nova_senha = st.text_input(
                "Confirmar Nova Senha *",
                type="password",
                autocomplete="new-password",
                key="esqueci_confirma_senha",
            )
            btn_salvar = st.form_submit_button(
                "Confirmar e Alterar Senha",
                width="stretch",
            )

        _ativar_enter_esqueci()

        st.caption(
            "Modelo de senha: **Adv@2026** "
            "(mín. 8 caracteres, letra maiúscula, minúscula, número e caractere especial)."
        )

        if bloquear_email or bloquear_token:
            if st.button(
                "🔄 Digitar outro e-mail / token",
                key="btn_voltar_solicitar_token",
                width="stretch",
            ):
                _limpar_parametros_redefinicao()

        if not btn_salvar:
            return

        email_alvo = (email_padrao if bloquear_email else email_digitado).strip().lower()
        token_alvo = (token_url if bloquear_token else token_digitado).strip()

        erros = []
        if not email_alvo:
            erros.append("O campo **E-mail Cadastrado** é obrigatório.")
        elif not _validar_email(email_alvo):
            erros.append("Informe um **e-mail** válido.")
        if not token_alvo:
            erros.append("O campo **Token recebido por e-mail** é obrigatório.")
        if not nova_senha:
            erros.append("O campo **Nova Senha** é obrigatório.")
        elif not _validar_forca_senha(nova_senha):
            erros.append(
                "A **Nova Senha** não atende ao modelo exigido (ex.: Adv@2026): "
                "mínimo de 8 caracteres, com letra maiúscula, minúscula, número e caractere especial."
            )
        if not confirma_nova_senha:
            erros.append("O campo **Confirmar Nova Senha** é obrigatório.")
        elif nova_senha and nova_senha != confirma_nova_senha:
            erros.append("A **confirmação de senha** não confere com a nova senha informada.")

        if erros:
            st.warning(
                "⚠️ **Foram encontradas as seguintes pendências:**\n\n"
                + "\n".join(f"- {erro}" for erro in erros)
            )
            return

        try:
            resposta = (
                supabase.table(TABELA_ADVOGADOS)
                .select("num_reg, email, token, status")
                .eq("email", email_alvo)
                .order("num_reg", desc=True)
                .limit(20)
                .execute()
            )
            registros = resposta.data if resposta.data else []

            if not registros:
                st.error("❌ E-mail não encontrado na base de advogados cadastrados.")
                return

            token_norm = token_alvo.lower()
            pendentes = [
                reg
                for reg in registros
                if str(reg.get("status") or "").strip().upper() == STATUS_PENDENTE
            ]
            registro_valido = None
            for reg in pendentes:
                tok_banco = str(reg.get("token") or "").strip().lower()
                if tok_banco and secrets.compare_digest(tok_banco, token_norm):
                    registro_valido = reg
                    break

            if not registro_valido:
                st.error(
                    "❌ Token inválido ou já utilizado. "
                    "Solicite um novo token para redefinir sua senha."
                )
                return

            num_reg_alvo = registro_valido.get("num_reg")
            res_update = (
                supabase.table(TABELA_ADVOGADOS)
                .update(
                    {
                        "senha": _hash_senha(nova_senha),
                        "status": STATUS_ATIVO,
                        "token": None,
                    }
                )
                .eq("num_reg", num_reg_alvo)
                .eq("status", STATUS_PENDENTE)
                .execute()
            )
            if not res_update.data:
                st.error(
                    "❌ Não foi possível atualizar a senha no banco de dados. "
                    "Tente novamente ou contate o administrador."
                )
                return

            st.session_state.pop("esqueci_email_alvo", None)
            st.session_state.pop("esqueci_etapa", None)
            st.session_state["esqueci_senha_concluida"] = True
            st.session_state["ultimo_token_redefinido"] = token_alvo
            st.query_params.clear()
            st.toast("Senha alterada com sucesso! Acesso liberado.", icon="✅")
            st.rerun()

        except Exception as exc:
            print(f"[ERRO ESQUECI REDEFINIR SUPABASE] {exc}")
            st.error(
                "❌ Erro ao atualizar a senha no Supabase. "
                "Tente novamente ou contate o administrador."
            )