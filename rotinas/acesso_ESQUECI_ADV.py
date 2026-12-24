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
        identificar_credencial,
        normalizar_espacos,
        validar_email,
    )
except ModuleNotFoundError as exc:
    if exc.name not in ("rotinas", "rotinas.validacoes"):
        raise
    from validacoes import (
        apenas_digitos,
        identificar_credencial,
        normalizar_espacos,
        validar_email,
    )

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


TABELA_ADVOGADOS = "advogados"
ROTINA_LOG = "acesso_ESQUECI_ADV"
STATUS_PENDENTE = "PENDENTE_CONFIRMACAO"
STATUS_ATIVO = "ATIVO"
APP_URL_PADRAO = "https://saap-web-advogado.streamlit.app"
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
FUSO_BAHIA = timezone(timedelta(hours=-3))


def _registrar_evento_log(
    supabase: Client | None,
    acao: str,
    *,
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
) -> None:
    if not callable(registrar_log_evento):
        return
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
        else:
            usuario_log = (
                mascarar_identificador(identificador)
                if callable(mascarar_identificador)
                else "ANONIMO"
            )

        registrar_log_evento(
            supabase_client=supabase,
            rotina=ROTINA_LOG,
            acao=acao,
            usuario=usuario_log,
            tabela_afetada=TABELA_ADVOGADOS,
            num_reg_alvo=num_reg_alvo,
            campos_alterados=campos_alterados,
            info_ant=info_ant,
            info_atual=info_atual,
            resultado=resultado,
            detalhe=detalhe,
        )
    except Exception as exc_log:
        print(f"[AVISO LOG ESQUECI ADV] {exc_log}")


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
    nome_limpo = normalizar_espacos(nome)
    oab_limpa = normalizar_espacos(oab)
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
    if not validar_email(destinatario):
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


def _buscar_registros_por_login(supabase: Client, identificador_bruto: str) -> tuple[str | None, list[dict]]:
    campo_busca, valor_busca = identificar_credencial(identificador_bruto)
    if not campo_busca:
        return None, []
    resposta = (
        supabase.table(TABELA_ADVOGADOS)
        .select("num_reg, nome, oab, cpf, email, token, status")
        .eq(campo_busca, valor_busca)
        .order("num_reg", desc=True)
        .limit(20)
        .execute()
    )
    return campo_busca, (resposta.data if resposta.data else [])


def _buscar_login_pendente_por_token(supabase: Client, token_url: str) -> str:
    candidatos_token = [token_url]
    for variante in (token_url.lower(), token_url.upper()):
        if variante != token_url and variante not in candidatos_token:
            candidatos_token.append(variante)

    for tok in candidatos_token:
        try:
            res = (
                supabase.table(TABELA_ADVOGADOS)
                .select("email, oab, cpf")
                .eq("token", tok)
                .eq("status", STATUS_PENDENTE)
                .order("num_reg", desc=True)
                .limit(1)
                .execute()
            )
            if res.data:
                reg = res.data[0]
                email_encontrado = str(reg.get("email") or "").strip().lower()
                if email_encontrado:
                    return email_encontrado
                oab_encontrada = str(reg.get("oab") or "").strip().upper()
                if oab_encontrada:
                    return oab_encontrada
                cpf_encontrado = apenas_digitos(reg.get("cpf"))
                if cpf_encontrado:
                    return cpf_encontrado
        except Exception as exc:
            print(f"[ERRO BUSCA LOGIN ESQUECI POR TOKEN] {exc}")
            break
    return ""


def _gerar_e_salvar_token_recuperacao(
    supabase: Client,
    identificador_bruto: str,
) -> tuple[bool, str, str]:
    campo_busca, registros = _buscar_registros_por_login(supabase, identificador_bruto)
    if not campo_busca:
        return False, "❌ Informe um e-mail, OAB (ex.: BA12345) ou CPF válido.", ""

    if not registros:
        _registrar_evento_log(
            supabase,
            acao="ESQUECI_LOGIN_NAO_ENCONTRADO",
            identificador=identificador_bruto,
            resultado="FALHA",
            detalhe=f"Login não encontrado na solicitação de token (campo: {campo_busca})",
        )
        msgs = {
            "email": "E-mail não encontrado",
            "oab": "OAB não encontrada",
            "cpf": "CPF não encontrado",
        }
        return False, f"❌ {msgs[campo_busca]} na base de advogados cadastrados.", ""

    usuario_alvo = _priorizar_registro(registros)
    status_atual = str(usuario_alvo.get("status") or "").strip().upper()
    if status_atual not in (STATUS_ATIVO, STATUS_PENDENTE):
        _registrar_evento_log(
            supabase,
            acao="ESQUECI_CONTA_BLOQUEADA",
            nome=usuario_alvo.get("nome"),
            cpf=usuario_alvo.get("cpf"),
            email=usuario_alvo.get("email"),
            oab=usuario_alvo.get("oab"),
            num_reg_alvo=usuario_alvo.get("num_reg"),
            resultado="BLOQUEADO",
            detalhe=f"Tentativa de recuperação de senha em cadastro com status {status_atual}",
        )
        return False, "⚠️ Seu cadastro está inativo/bloqueado. Contate o administrador.", ""

    email_destino = str(usuario_alvo.get("email") or "").strip().lower()
    if not validar_email(email_destino):
        _registrar_evento_log(
            supabase,
            acao="ESQUECI_EMAIL_CADASTRO_INVALIDO",
            nome=usuario_alvo.get("nome"),
            cpf=usuario_alvo.get("cpf"),
            oab=usuario_alvo.get("oab"),
            num_reg_alvo=usuario_alvo.get("num_reg"),
            resultado="FALHA",
            detalhe="Cadastro sem e-mail válido para envio do token de recuperação",
        )
        return False, "❌ Nenhum e-mail válido encontrado para este cadastro.", ""

    nome_adv = normalizar_espacos(usuario_alvo.get("nome"))
    oab_adv = normalizar_espacos(usuario_alvo.get("oab"))
    num_reg_alvo = usuario_alvo.get("num_reg")
    novo_token = _gerar_token()

    enviado_ok, erro_email = _enviar_email_recuperacao(
        destinatario=email_destino,
        nome=nome_adv,
        oab=oab_adv,
        token=novo_token,
    )
    if not enviado_ok:
        _registrar_evento_log(
            supabase,
            acao="ESQUECI_TOKEN_EMAIL_FALHA",
            nome=nome_adv,
            cpf=usuario_alvo.get("cpf"),
            email=email_destino,
            oab=oab_adv,
            num_reg_alvo=num_reg_alvo,
            resultado="FALHA",
            detalhe="Falha ao enviar e-mail com token de recuperação",
        )
        return False, f"❌ Não foi possível enviar o e-mail com o token: {erro_email}", ""

    res_update = (
        supabase.table(TABELA_ADVOGADOS)
        .update({"token": novo_token, "status": STATUS_PENDENTE})
        .eq("num_reg", num_reg_alvo)
        .execute()
    )
    if not res_update.data:
        _registrar_evento_log(
            supabase,
            acao="ESQUECI_TOKEN_DB_FALHA",
            nome=nome_adv,
            cpf=usuario_alvo.get("cpf"),
            email=email_destino,
            oab=oab_adv,
            num_reg_alvo=num_reg_alvo,
            resultado="FALHA",
            detalhe="E-mail enviado, mas não foi possível salvar o token de recuperação no banco",
        )
        return False, "❌ Não foi possível salvar o token de recuperação no banco de dados.", ""

    _registrar_evento_log(
        supabase,
        acao="ESQUECI_TOKEN_ENVIADO",
        nome=nome_adv,
        cpf=usuario_alvo.get("cpf"),
        email=email_destino,
        oab=oab_adv,
        num_reg_alvo=num_reg_alvo,
        campos_alterados=["token", "status"],
        info_ant={"status": status_atual, "token": None},
        info_atual={"status": STATUS_PENDENTE, "token": novo_token},
        resultado="SUCESSO",
        detalhe="Token de recuperação gerado, enviado por e-mail e salvo no banco",
    )

    st.session_state.pop("usuario_logado", None)
    st.session_state.pop("ultimo_agendamento", None)
    st.session_state.pop("agenda_data_exibida", None)
    return True, email_destino, novo_token


def _voltar_ao_menu() -> None:
    st.session_state["esqueci_senha_concluida"] = False
    st.session_state.pop("esqueci_etapa", None)
    st.session_state.pop("esqueci_login_alvo", None)
    st.session_state.pop("esqueci_token_gerado", None)
    st.session_state.pop("ultimo_token_redefinido", None)
    st.session_state["pagina"] = "menu"
    st.query_params.clear()
    st.rerun()


def _limpar_parametros_redefinicao() -> None:
    st.session_state["esqueci_senha_concluida"] = False
    st.session_state["esqueci_etapa"] = "solicitar"
    st.session_state.pop("esqueci_login_alvo", None)
    st.session_state.pop("esqueci_token_gerado", None)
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
    login_url = str(
        st.query_params.get("email")
        or st.query_params.get("mail")
        or st.query_params.get("login")
        or ""
    ).strip()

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

    login_resolvido_por_token = ""
    if token_url:
        st.session_state["esqueci_etapa"] = "redefinir"
        if not login_url:
            login_resolvido_por_token = _buscar_login_pendente_por_token(supabase, token_url)
            if login_resolvido_por_token:
                login_url = login_resolvido_por_token
                st.session_state["esqueci_login_alvo"] = login_url
    elif "esqueci_etapa" not in st.session_state:
        st.session_state["esqueci_etapa"] = "solicitar"

    _, col_centro, _ = st.columns([1, 2, 1])

    # --- ETAPA 1: SOLICITAR TOKEN USANDO LOGIN (E-MAIL, OAB OU CPF) ---
    if st.session_state["esqueci_etapa"] == "solicitar":
        with col_centro:
            st.markdown(
                "<p style='text-align: center;'>Informe seu <b>Login (e-mail, OAB ou CPF)</b> cadastrado para receber o token de liberação e cadastrar uma nova senha.</p>",
                unsafe_allow_html=True,
            )

            with st.form("form_esqueci_solicitar", clear_on_submit=False):
                st.markdown('<div class="saap-form-esqueci-marker" style="display:none;"></div>', unsafe_allow_html=True)
                identificador_input = st.text_input(
                    "Login (E-mail, OAB ou CPF) *",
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
                st.warning("⚠️ Informe o Login (e-mail, OAB ou CPF) cadastrado.")
                return

            try:
                ok, info_ou_erro, novo_token = _gerar_e_salvar_token_recuperacao(
                    supabase, identificador_bruto
                )
                if not ok:
                    if info_ou_erro.startswith("⚠️"):
                        st.warning(info_ou_erro)
                    else:
                        st.error(info_ou_erro)
                    return

                st.session_state["esqueci_login_alvo"] = identificador_bruto
                st.session_state["esqueci_token_gerado"] = novo_token
                st.session_state["esqueci_etapa"] = "redefinir"
                st.toast(f"Token enviado para {info_ou_erro}!", icon="📧")
                st.rerun()

            except Exception as exc:
                print(f"[ERRO ESQUECI SOLICITAR SUPABASE] {exc}")
                _registrar_evento_log(
                    supabase,
                    acao="ESQUECI_TOKEN_ENVIADO",
                    identificador=identificador_bruto,
                    resultado="FALHA",
                    detalhe=f"Erro ao processar solicitação de token ({type(exc).__name__})",
                )
                st.error(
                    "❌ Erro ao processar a solicitação. Tente novamente ou contate o administrador."
                )
        return

    # --- ETAPA 2: ENVIAR/SALVAR TOKEN, VALIDAR E CADASTRAR NOVA SENHA ---
    login_padrao = (
        login_url
        or str(st.session_state.get("esqueci_login_alvo") or "").strip()
    )
    token_padrao = (
        token_url
        or str(st.session_state.get("esqueci_token_gerado") or "").strip()
    )
    bloquear_token = bool(token_url)
    bloquear_login = bool(token_url and login_padrao)

    with col_centro:
        st.markdown(
            "<p style='text-align: center;'>Informe o <b>Login (e-mail, OAB ou CPF)</b>, envie/confirme o <b>token</b> e cadastre sua <b>nova senha</b>.</p>",
            unsafe_allow_html=True,
        )
        if st.session_state.get("esqueci_token_gerado") and not token_url:
            st.info(
                "📧 Token gerado, **salvo no banco** e enviado por e-mail. "
                "Verifique sua caixa de entrada (e Spam/Lixo eletrônico)."
            )

        with st.form("form_esqueci_redefinir", clear_on_submit=False):
            st.markdown('<div class="saap-form-esqueci-marker" style="display:none;"></div>', unsafe_allow_html=True)
            login_digitado = st.text_input(
                "Login (E-mail, OAB ou CPF) *",
                value=login_padrao,
                placeholder="Ex.: advogado@escritorio.com.br, BA12345 ou 000.000.000-00",
                autocomplete="username",
                disabled=bloquear_login,
                key=f"esqueci_login_{'locked' if bloquear_login else 'free'}",
            )
            token_digitado = st.text_input(
                "Token recebido por e-mail *",
                value=token_padrao,
                autocomplete="off",
                disabled=bloquear_token,
                key=f"esqueci_token_{'locked' if bloquear_token else 'free'}",
            )
            btn_enviar_token_etapa2 = st.form_submit_button(
                "Enviar Token por E-mail para Mudar Senha",
                width="stretch",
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

        if bloquear_login or bloquear_token:
            if st.button(
                "🔄 Digitar outro login / token",
                key="btn_voltar_solicitar_token",
                width="stretch",
            ):
                _limpar_parametros_redefinicao()

        login_alvo = (login_padrao if bloquear_login else login_digitado).strip()
        token_alvo = (token_url if bloquear_token else token_digitado).strip()

        if btn_enviar_token_etapa2:
            if not login_alvo:
                st.warning("⚠️ Informe o **Login (e-mail, OAB ou CPF)** para enviar o token.")
                return
            try:
                ok, info_ou_erro, novo_token = _gerar_e_salvar_token_recuperacao(
                    supabase, login_alvo
                )
                if not ok:
                    if info_ou_erro.startswith("⚠️"):
                        st.warning(info_ou_erro)
                    else:
                        st.error(info_ou_erro)
                    return

                st.session_state["esqueci_login_alvo"] = login_alvo
                st.session_state["esqueci_token_gerado"] = novo_token
                st.success(
                    f"✅ Token gerado, salvo no banco e enviado para **{info_ou_erro}**."
                )
                st.rerun()
            except Exception as exc:
                print(f"[ERRO ENVIAR TOKEN ETAPA 2] {exc}")
                _registrar_evento_log(
                    supabase,
                    acao="ESQUECI_TOKEN_ENVIADO",
                    identificador=login_alvo,
                    resultado="FALHA",
                    detalhe=f"Erro ao gerar/enviar token na etapa 2 ({type(exc).__name__})",
                )
                st.error("❌ Erro ao gerar e enviar o token. Tente novamente.")
            return

        if not btn_salvar:
            return

        erros = []
        campo_busca, _ = identificar_credencial(login_alvo)
        if not login_alvo:
            erros.append("O campo **Login (E-mail, OAB ou CPF)** é obrigatório.")
        elif not campo_busca:
            erros.append("Informe um **Login** válido (e-mail, OAB ou CPF).")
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
            _, registros = _buscar_registros_por_login(supabase, login_alvo)
            if not registros:
                _registrar_evento_log(
                    supabase,
                    acao="ESQUECI_REDEFINIR_LOGIN_NAO_ENCONTRADO",
                    identificador=login_alvo,
                    resultado="FALHA",
                    detalhe="Login não encontrado na etapa de redefinição de senha",
                )
                st.error("❌ Login não encontrado na base de advogados cadastrados.")
                return

            token_norm = token_alvo.lower()
            candidatos = [
                reg
                for reg in registros
                if str(reg.get("status") or "").strip().upper() in (STATUS_PENDENTE, STATUS_ATIVO)
            ]
            registro_valido = None
            for reg in candidatos:
                tok_banco = str(reg.get("token") or "").strip().lower()
                if tok_banco and secrets.compare_digest(tok_banco, token_norm):
                    registro_valido = reg
                    break

            if not registro_valido:
                _registrar_evento_log(
                    supabase,
                    acao="ESQUECI_TOKEN_INVALIDO",
                    identificador=login_alvo,
                    resultado="FALHA",
                    detalhe="Token inválido, não salvo ou já utilizado na redefinição de senha",
                )
                st.error(
                    "❌ Token inválido, não salvo ou já utilizado. "
                    "Clique em **Enviar Token por E-mail para Mudar Senha** para gerar um novo."
                )
                return

            num_reg_alvo = registro_valido.get("num_reg")
            status_anterior = str(registro_valido.get("status") or "").strip().upper()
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
                .execute()
            )
            if not res_update.data:
                _registrar_evento_log(
                    supabase,
                    acao="ESQUECI_SENHA_REDEFINIDA",
                    nome=registro_valido.get("nome"),
                    cpf=registro_valido.get("cpf"),
                    email=registro_valido.get("email"),
                    oab=registro_valido.get("oab"),
                    num_reg_alvo=num_reg_alvo,
                    resultado="FALHA",
                    detalhe="UPDATE de redefinição de senha não retornou registros",
                )
                st.error(
                    "❌ Não foi possível atualizar a senha no banco de dados. "
                    "Tente novamente ou contate o administrador."
                )
                return

            _registrar_evento_log(
                supabase,
                acao="ESQUECI_SENHA_REDEFINIDA",
                nome=registro_valido.get("nome"),
                cpf=registro_valido.get("cpf"),
                email=registro_valido.get("email"),
                oab=registro_valido.get("oab"),
                num_reg_alvo=num_reg_alvo,
                campos_alterados=["senha", "status", "token"],
                info_ant={"senha": "[HASH_PROTEGIDO]", "status": status_anterior, "token": "[PRESENTE]"},
                info_atual={"senha": "[REDEFINIDA]", "status": STATUS_ATIVO, "token": None},
                resultado="SUCESSO",
                detalhe="Senha redefinida com sucesso via token de recuperação",
            )

            st.session_state.pop("esqueci_login_alvo", None)
            st.session_state.pop("esqueci_token_gerado", None)
            st.session_state.pop("esqueci_etapa", None)
            st.session_state["esqueci_senha_concluida"] = True
            st.session_state["ultimo_token_redefinido"] = token_alvo
            st.query_params.clear()
            st.toast("Senha alterada com sucesso! Acesso liberado.", icon="✅")
            st.rerun()

        except Exception as exc:
            print(f"[ERRO ESQUECI REDEFINIR SUPABASE] {exc}")
            _registrar_evento_log(
                supabase,
                acao="ESQUECI_SENHA_REDEFINIDA",
                identificador=login_alvo,
                resultado="FALHA",
                detalhe=f"Erro ao atualizar senha no banco ({type(exc).__name__})",
            )
            st.error(
                "❌ Erro ao atualizar a senha no Supabase. "
                "Tente novamente ou contate o administrador."
            )
