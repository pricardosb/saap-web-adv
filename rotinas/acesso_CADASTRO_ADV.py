# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import re
import html
import bcrypt
import secrets
import smtplib
import importlib
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr
from urllib.parse import quote
import streamlit as st
from supabase import Client

try:
    from rotinas.validacoes import (
        apenas_digitos,
        normalizar_e_validar_oab,
        validar_cpf,
        validar_email,
    )
except ModuleNotFoundError as exc:
    if exc.name not in ("rotinas", "rotinas.validacoes"):
        raise
    from validacoes import (
        apenas_digitos,
        normalizar_e_validar_oab,
        validar_cpf,
        validar_email,
    )

try:
    from rotinas.acesso_LOG import montar_usuario_log, registrar_log_evento
except ModuleNotFoundError:
    try:
        from acesso_LOG import montar_usuario_log, registrar_log_evento
    except Exception:
        montar_usuario_log = None
        registrar_log_evento = None
except Exception:
    montar_usuario_log = None
    registrar_log_evento = None


TABELA_ADVOGADOS = "advogados"
ROTINA_LOG = "acesso_CADASTRO_ADV"
STATUS_PENDENTE = "PENDENTE_CONFIRMACAO"
APP_URL_PADRAO = "https://saap-web-advogado.streamlit.app"


def _registrar_evento_log(
    supabase: Client | None,
    acao: str,
    nome: str | None = None,
    cpf: str | None = None,
    email: str | None = None,
    oab: str | None = None,
    *,
    num_reg_alvo=None,
    campos_alterados: list[str] | None = None,
    info_atual: dict | None = None,
    resultado: str = "SUCESSO",
    detalhe: str | None = None,
) -> None:
    if not callable(registrar_log_evento):
        return
    try:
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
        registrar_log_evento(
            supabase_client=supabase,
            rotina=ROTINA_LOG,
            acao=acao,
            usuario=usuario_log,
            tabela_afetada=TABELA_ADVOGADOS,
            num_reg_alvo=num_reg_alvo,
            campos_alterados=campos_alterados,
            info_ant=None,
            info_atual=info_atual,
            resultado=resultado,
            detalhe=detalhe,
        )
    except Exception as exc_log:
        print(f"[AVISO LOG CADASTRO ADV] {exc_log}")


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
    """
    Gera token hexadecimal criptograficamente seguro.
    nbytes=4 -> 8 caracteres (mesmo padrão visual de 8 chars do SAAP WEB).
    Altere para nbytes=8 (16 chars) ou nbytes=16 (32 chars) se quiser maior entropia.
    """
    return secrets.token_hex(nbytes)


def _obter_config_email():
    """
    Lê GMAIL_USER, GMAIL_APP_PASSWORD e APP_URL (opcional) de st.secrets.
    Retorna (remetente, senha_app, app_url, erro_cfg).
    """
    try:
        remetente = str(st.secrets.get("GMAIL_USER", "")).strip()
        senha_app_raw = str(st.secrets.get("GMAIL_APP_PASSWORD", "")).strip()
        senha_app = re.sub(r"\s+", "", senha_app_raw)
        app_url = str(st.secrets.get("APP_URL", "")).strip().rstrip("/") or APP_URL_PADRAO
    except Exception as exc:
        print(f"[ERRO LEITURA SECRETS EMAIL] {exc}")
        return None, None, "", "Não foi possível ler as configurações de e-mail em `st.secrets`."

    if not remetente or not senha_app:
        return None, None, app_url, (
            "Credenciais `GMAIL_USER` e/ou `GMAIL_APP_PASSWORD` não configuradas em `st.secrets`."
        )

    return remetente, senha_app, app_url, ""


def _montar_email_confirmacao(
    remetente: str,
    destinatario: str,
    nome: str,
    oab: str,
    token: str,
    app_url: str = APP_URL_PADRAO,
) -> EmailMessage:
    """
    Monta mensagem EmailMessage (texto simples + HTML escapado em UTF-8) com:
    - confirmação de que as informações foram salvas;
    - esclarecimentos sobre a necessidade de copiar o token e acessar o link de ativação;
    - aviso de que, após confirmado o cadastro ativo, o sistema estará liberado para uso;
    - caixa do token em fonte monoespaçada com seleção automática (user-select: all);
    - botão e link direto para a página de ativação quando APP_URL está definido.
    """
    nome_esc = html.escape(nome)
    oab_esc = html.escape(oab)
    token_str = str(token)
    token_esc = html.escape(token_str)

    bloco_botao_html = ""
    texto_instrucao_html = (
        "Para ativar seu cadastro, é necessário <strong>copiar o token (código de ativação)</strong> "
        "abaixo e acessá-lo na tela <strong>Confirmar Cadastro - ATIVAR</strong> do SAAP WEB (Advocacia), "
        "informando o código copiado."
    )
    texto_aviso_html = (
        "<strong>Importante:</strong> é necessário copiar o token acima e confirmar seu cadastro na "
        "página de ativação. <strong>Depois de confirmado o cadastro ativo, o sistema estará liberado para uso.</strong>"
    )
    bloco_passos_texto = (
        "1. Copie o token (código de ativação) abaixo:\n"
        f"{token_str}\n\n"
        "2. Acesse a tela 'Confirmar Cadastro - ATIVAR' no SAAP WEB (Advocacia) "
        "e informe o token copiado para ativar seu cadastro.\n\n"
        "3. Depois de confirmado o cadastro ativo, o sistema estará liberado para uso."
    )

    if app_url:
        token_url = quote(token_str, safe="")
        link_confirmacao = f"{app_url}/?nav=confirmar_acesso&token={token_url}"
        link_esc = html.escape(link_confirmacao, quote=True)
        texto_instrucao_html = (
            "Para ativar seu cadastro, é necessário <strong>copiar o token (código de ativação)</strong> "
            "abaixo e <strong>clicar no link/botão que direciona diretamente para a página de ativação "
            "de cadastro</strong>, informando o código copiado para concluir a confirmação."
        )
        texto_aviso_html = (
            "<strong>Importante:</strong> é necessário copiar o token acima e clicar no link que dá "
            "acesso direto à página de ativação de cadastro. "
            "<strong>Depois de confirmado o cadastro ativo, o sistema estará liberado para uso.</strong>"
        )
        bloco_botao_html = f"""
            <div style="text-align: center; margin-bottom: 16px;">
                <a href="{link_esc}" target="_blank" rel="noopener noreferrer" style="display: inline-block; background-color: #002B7F; color: #ffffff; text-decoration: none; padding: 12px 24px; font-size: 15px; font-weight: bold; border-radius: 6px;">
                    Ativar Cadastro Agora
                </a>
            </div>
            <p style="font-size: 13px; color: #555555; text-align: center; word-break: break-all; margin: 0 0 20px 0;">
                Ou clique/copie o link direto para a página de ativação de cadastro:<br>
                <a href="{link_esc}" target="_blank" rel="noopener noreferrer" style="color: #002B7F; text-decoration: underline;">{link_esc}</a>
            </p>
        """
        bloco_passos_texto = (
            "1. Copie o token (código de ativação) abaixo:\n"
            f"{token_str}\n\n"
            "2. Clique no link abaixo para ir diretamente à página de ativação de cadastro "
            "e informe o token copiado:\n"
            f"{link_confirmacao}\n\n"
            "3. Depois de confirmado o cadastro ativo, o sistema estará liberado para uso."
        )

    corpo_texto = (
        "SAAP WEB - Sistema de Controle de Acesso (Advocacia)\n\n"
        f"Olá, {nome}!\n\n"
        f"Suas informações de cadastro (OAB: {oab}) foram salvas com sucesso no sistema.\n"
        "Para liberar seu acesso, é necessário confirmar seu e-mail e ativar o cadastro.\n\n"
        "Siga os passos abaixo:\n\n"
        f"{bloco_passos_texto}\n\n"
        "Importante: enquanto o cadastro não for confirmado e ativado, o sistema permanecerá bloqueado para uso.\n\n"
        "Se você não solicitou este cadastro, desconsidere este e-mail."
    )

    corpo_html = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head><meta charset="UTF-8"></head>
<body style="font-family: Arial, sans-serif; background-color: #f4f7f6; margin: 0; padding: 20px;">
    <div style="max-width: 600px; background: #ffffff; padding: 30px; border-radius: 10px; box-shadow: 0 4px 10px rgba(0,0,0,0.1); margin: auto;">
        <h2 style="color: #002B7F; text-align: center; margin-top: 0;">SAAP WEB</h2>
        <p style="text-align: center; color: #555555; font-size: 14px; margin-top: -5px;">
            Sistema de Controle de Acesso — Advocacia
        </p>

        <p style="font-size: 16px; color: #333333;">Olá, <strong>{nome_esc}</strong>!</p>
        <p style="font-size: 15px; color: #555555;">
            Suas informações de cadastro foram <strong>salvas com sucesso</strong> no sistema.
        </p>

        <div style="background-color: #f0f4f8; padding: 10px 15px; border-left: 4px solid #002B7F; margin: 15px 0; font-size: 15px; color: #002B7F; font-weight: bold;">
            OAB: {oab_esc}
        </div>

        <p style="font-size: 15px; color: #555555;">
            {texto_instrucao_html}
        </p>

        <div style="text-align: center; margin: 22px 0;">
            <span style="display: inline-block; background: #f0f4f8; border: 2px dashed #002B7F; color: #002B7F; font-family: 'Courier New', Courier, monospace; font-size: 24px; font-weight: bold; padding: 12px 25px; border-radius: 6px; letter-spacing: 2px; -webkit-user-select: all; -moz-user-select: all; user-select: all; cursor: text;">{token_esc}</span>
            <p style="font-size: 12px; color: #666666; margin: 8px 0 0 0;">
                Clique ou toque no código acima para selecioná-lo inteiro e copiar (Ctrl+C).
            </p>
        </div>

        {bloco_botao_html}

        <div style="background-color: #eef7ee; border-left: 4px solid #2e7d32; padding: 12px 15px; margin: 20px 0; font-size: 14px; color: #1b5e20;">
            {texto_aviso_html}
        </div>

        <p style="font-size: 12px; color: #777777; text-align: center; margin-bottom: 0;">
            Se você não solicitou este cadastro, desconsidere esta mensagem.
        </p>
    </div>
</body>
</html>"""

    msg = EmailMessage()
    msg["Subject"] = "SAAP WEB - Confirmação de Cadastro (Advocacia)"
    msg["From"] = formataddr(("SAAP WEB", remetente))
    msg["To"] = destinatario
    msg.set_content(corpo_texto)
    msg.add_alternative(corpo_html, subtype="html")
    return msg


def _enviar_email_confirmacao(destinatario: str, nome: str, oab: str, token: str):
    """
    Envia o e-mail de confirmação via SMTP do Gmail (porta 587 / STARTTLS).
    Retorna (sucesso: bool, detalhe_erro: str).
    """
    remetente, senha_app, app_url, erro_cfg = _obter_config_email()
    if erro_cfg:
        print(f"[ERRO CONFIG EMAIL] {erro_cfg}")
        return False, erro_cfg

    msg = _montar_email_confirmacao(
        remetente=remetente,
        destinatario=destinatario,
        nome=nome,
        oab=oab,
        token=token,
        app_url=app_url,
    )

    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(remetente, senha_app)
            server.send_message(msg)
        return True, ""
    except smtplib.SMTPAuthenticationError as exc:
        print(f"[ERRO SMTP AUTH] {exc}")
        return False, (
            "Falha de autenticação no servidor de e-mail. Verifique se `GMAIL_APP_PASSWORD` "
            "é uma Senha de App válida (16 caracteres) com verificação em 2 etapas ativa."
        )
    except Exception as exc:
        print(f"[ERRO SMTP] {exc}")
        return False, "Falha na comunicação com o servidor de e-mail."


def _reverter_cadastro_pendente(
    supabase_client: Client,
    num_reg,
    token_gravado: str,
) -> bool:
    if num_reg is None:
        return False
    try:
        res_del = (
            supabase_client.table(TABELA_ADVOGADOS)
            .delete()
            .eq("num_reg", num_reg)
            .eq("status", STATUS_PENDENTE)
            .eq("token", token_gravado)
            .execute()
        )
        return bool(res_del.data)
    except Exception as exc:
        print(f"[ERRO SUPABASE ROLLBACK INSERT] {exc}")
        return False


def _carregar_modulo_lgpd():
    for candidato in ("rotinas.LGPD", "LGPD"):
        try:
            return importlib.import_module(candidato), None
        except ModuleNotFoundError:
            continue
        except Exception as exc:
            return None, str(exc)
    return None, "Arquivo LGPD.py não encontrado em rotinas/ nem na raiz."


def _render_conteudo_lgpd(supabase_client: Client | None = None) -> None:
    modulo_lgpd, erro = _carregar_modulo_lgpd()

    if modulo_lgpd is not None:
        for nome_fn in (
            "render_politica_privacidade",
            "render_lgpd",
            "render",
            "exibir_lgpd",
            "mostrar_lgpd",
        ):
            fn = getattr(modulo_lgpd, nome_fn, None)
            if callable(fn):
                try:
                    fn(supabase_client)
                except TypeError:
                    fn()
                return

        for nome_var in ("TEXTO_LGPD", "LGPD_TEXTO", "TEXTO"):
            texto = getattr(modulo_lgpd, nome_var, None)
            if isinstance(texto, str) and texto.strip():
                st.markdown(texto)
                return

    if erro:
        print(f"[AVISO LGPD IMPORT] {erro}")

    st.markdown(
        "Termo de Ciência e Consentimento — Lei Geral de Proteção de Dados "
        "(Lei nº 13.709/2018): os dados coletados serão utilizados exclusivamente "
        "para validação de cadastro, controle de acesso e agendamento institucional."
    )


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
            if (doc._enterCadastroFormBound) return;
            doc._enterCadastroFormBound = true;

            function ehFormCadastro(form) {
                if (!form) return false;
                if (form.querySelector('.saap-form-cadastro-marker')) return true;
                const btn = form.querySelector('[data-testid="stFormSubmitButton"] button');
                const textoBtn = (btn ? btn.textContent : "").toLowerCase();
                return textoBtn.includes("solicitar cadastro");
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
                if (!ehFormCadastro(form)) return;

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


def render_cadastrar_acesso(supabase_client: Client | None = None) -> None:
    st.markdown(
        """
        <style>
            [data-testid="stForm"]:has(.saap-form-cadastro-marker) [data-testid="stVerticalBlock"] {
                gap: 0.35rem !important;
            }
            [data-testid="stForm"]:has(.saap-form-cadastro-marker) .stTextInput,
            [data-testid="stForm"]:has(.saap-form-cadastro-marker) .stSelectbox {
                margin-bottom: 0.15rem !important;
            }
            [data-testid="stForm"]:has(.saap-form-cadastro-marker) label {
                margin-bottom: 0.1rem !important;
                font-size: 0.88rem !important;
            }
            [data-testid="stForm"]:has(.saap-form-cadastro-marker) input {
                padding-top: 0.32rem !important;
                padding-bottom: 0.32rem !important;
                min-height: 2.1rem !important;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.subheader("Cadastro de Acesso — Advocacia")
    st.caption("Preencha os dados profissionais para solicitar acesso ao SAAP - WEB.")

    with st.form("form_cadastro_adv", clear_on_submit=False):
        st.markdown('<div class="saap-form-cadastro-marker" style="display:none;"></div>', unsafe_allow_html=True)

        col1, col2 = st.columns(2, gap="small")
        with col1:
            nome_completo = st.text_input("Nome completo *")
            oab_input = st.text_input(
                "OAB *",
                placeholder="Ex.: BA12345",
                help="Informe a UF e o número da OAB (ex.: BA12345 ou 12345/BA).",
            )
            cpf = st.text_input("CPF *", placeholder="Apenas números ou 000.000.000-00")
            telefone = st.text_input("Telefone / WhatsApp *", placeholder="(75) 99999-9999")

        with col2:
            email = st.text_input("E-mail profissional *", placeholder="advogado@escritorio.com.br")
            confirmar_email = st.text_input("Confirmar e-mail *", placeholder="Repita o e-mail informado")
            senha = st.text_input(
                "Senha de acesso * (Modelo: Adv@2026)",
                type="password",
                placeholder="Modelo: Adv@2026",
                help="Modelo: Adv@2026 — Mínimo de 8 caracteres, com letra maiúscula, minúscula, número e caractere especial.",
            )
            confirmar_senha = st.text_input("Confirmar senha *", type="password")

        st.caption(
            "Modelo de senha: **Adv@2026** "
            "(mín. 8 caracteres, letra maiúscula, minúscula, número e caractere especial)."
        )

        with st.expander("LGPD — Lei nº 13.709/2018 (clique para ler)", expanded=False):
            _render_conteudo_lgpd(supabase_client)

        lgpd_ok = st.checkbox(
            "Li, compreendi e aceito os termos da Lei nº 13.709/2018 (LGPD)."
        )

        enviado = st.form_submit_button("Solicitar cadastro", width="stretch")

    _ativar_enter_proximo_campo()

    if not enviado:
        return

    nome_limpo = " ".join(nome_completo.strip().split())
    oab_valida, oab_padrao = normalizar_e_validar_oab(oab_input)
    cpf_limpo = apenas_digitos(cpf)
    telefone_limpo = apenas_digitos(telefone)
    email_limpo = email.strip().lower()
    confirmar_email_limpo = confirmar_email.strip().lower()

    erros = []

    if not nome_limpo:
        erros.append("O campo **Nome completo** é obrigatório.")

    if not oab_input.strip():
        erros.append("O campo **OAB** é obrigatório.")
    elif not oab_valida:
        erros.append("A **OAB** é inválida. Utilize o modelo com UF e número (ex.: BA12345 ou 12345/BA).")

    if not cpf_limpo:
        erros.append("O campo **CPF** é obrigatório.")
    elif len(cpf_limpo) != 11 or not validar_cpf(cpf_limpo):
        erros.append("O **CPF** informado é inválido. Confira os 11 dígitos.")

    if not telefone_limpo:
        erros.append("O campo **Telefone / WhatsApp** é obrigatório.")
    elif len(telefone_limpo) not in (10, 11):
        erros.append("Informe um **Telefone / WhatsApp** válido com DDD (10 ou 11 dígitos).")

    if not email_limpo:
        erros.append("O campo **E-mail profissional** é obrigatório.")
    elif not validar_email(email_limpo):
        erros.append("Informe um **E-mail profissional** válido.")

    if not confirmar_email_limpo:
        erros.append("O campo **Confirmar e-mail** é obrigatório.")
    elif email_limpo and email_limpo != confirmar_email_limpo:
        erros.append("A **confirmação de e-mail** não confere com o e-mail informado.")

    if not senha:
        erros.append("O campo **Senha de acesso** é obrigatório.")
    elif not _validar_forca_senha(senha):
        erros.append(
            "A **Senha de acesso** não atende ao modelo exigido (ex.: Adv@2026): "
            "mínimo de 8 caracteres, com pelo menos 1 letra maiúscula, 1 letra minúscula, "
            "1 número e 1 caractere especial."
        )

    if not confirmar_senha:
        erros.append("O campo **Confirmar senha** é obrigatório.")
    elif senha and senha != confirmar_senha:
        erros.append("A **confirmação de senha** não confere com a senha informada.")

    if not lgpd_ok:
        erros.append("É obrigatório aceitar os termos da **LGPD (Lei nº 13.709/2018)**.")

    if erros:
        st.warning(
            "⚠️ **Foram encontradas as seguintes pendências no formulário:**\n\n"
            + "\n".join(f"- {erro}" for erro in erros)
        )
        return

    if supabase_client is None:
        st.error("❌ Cliente do Supabase indisponível. Verifique `st.secrets`.")
        return

    token_ativacao = _gerar_token()
    token_gravado = token_ativacao

    payload = {
        "nome": nome_limpo,
        "oab": oab_padrao,
        "cpf": cpf_limpo,
        "email": email_limpo,
        "telefone": telefone_limpo,
        "senha": _hash_senha(senha),
        "data_reg": datetime.now(timezone.utc).isoformat(),
        "lgpd": bool(lgpd_ok),
        "token": token_ativacao,
        "status": STATUS_PENDENTE,
    }

    try:
        res = supabase_client.table(TABELA_ADVOGADOS).insert(payload).execute()
        num_gerado = None
        if res.data and isinstance(res.data, list) and len(res.data) > 0:
            num_gerado = res.data[0].get("num_reg")
            token_retornado = res.data[0].get("token")
            if token_retornado:
                token_gravado = str(token_retornado).strip()
    except Exception as exc:
        msg_erro = str(exc)
        if "23505" in msg_erro or "duplicate key" in msg_erro.lower():
            _registrar_evento_log(
                supabase_client,
                acao="CADASTRO_ADV_DUPLICADO",
                nome=nome_limpo,
                cpf=cpf_limpo,
                email=email_limpo,
                oab=oab_padrao,
                info_atual={"oab": oab_padrao, "email": email_limpo, "cpf": cpf_limpo},
                resultado="BLOQUEADO",
                detalhe="Tentativa de cadastro com dado único já existente (23505)",
            )
            st.warning(
                "⚠️ Já existe um cadastro registrado com um dos dados únicos informados "
                "(verifique CPF, OAB ou e-mail)."
            )
            return
        print(f"[ERRO SUPABASE INSERT] {exc}")
        _registrar_evento_log(
            supabase_client,
            acao="CADASTRO_ADV",
            nome=nome_limpo,
            cpf=cpf_limpo,
            email=email_limpo,
            oab=oab_padrao,
            resultado="FALHA",
            detalhe=f"Erro ao inserir cadastro ({type(exc).__name__})",
        )
        st.error("❌ Falha ao salvar no Supabase. Tente novamente ou contate o administrador.")
        return

    email_enviado, erro_email = _enviar_email_confirmacao(
        destinatario=email_limpo,
        nome=nome_limpo,
        oab=oab_padrao,
        token=token_gravado,
    )

    ref_num = f" (nº **{num_gerado}**)" if num_gerado is not None else ""

    if email_enviado:
        _registrar_evento_log(
            supabase_client,
            acao="CADASTRO_ADV",
            nome=nome_limpo,
            cpf=cpf_limpo,
            email=email_limpo,
            oab=oab_padrao,
            num_reg_alvo=num_gerado,
            campos_alterados=list(payload.keys()),
            info_atual=payload,
            resultado="SUCESSO",
            detalhe="Cadastro salvo e e-mail de ativação enviado",
        )
        st.success(
            f"✅ **As informações foram salvas com sucesso{ref_num}!**\n\n"
            f"📧 Foi enviado um e-mail para **{email_limpo}** com o **código (token) para ativação de acesso** "
            "e o link direto para a página de ativação de cadastro.\n\n"
            "📌 **Próximo passo:** abra seu e-mail (verifique também a caixa de Spam ou Lixo eletrônico), "
            "**copie o token** e **clique no link** para confirmar seu cadastro. "
            "**Depois de confirmado o cadastro ativo, o sistema estará liberado para uso.**"
        )
    else:
        revertido = _reverter_cadastro_pendente(
            supabase_client=supabase_client,
            num_reg=num_gerado,
            token_gravado=token_gravado,
        )
        if revertido:
            _registrar_evento_log(
                supabase_client,
                acao="CADASTRO_ADV_ROLLBACK",
                nome=nome_limpo,
                cpf=cpf_limpo,
                email=email_limpo,
                oab=oab_padrao,
                num_reg_alvo=num_gerado,
                resultado="FALHA",
                detalhe="Falha no envio do e-mail de ativação; registro temporário removido automaticamente",
            )
            st.error(
                f"❌ **Não foi possível enviar o e-mail** com o código de ativação para `{email_limpo}`.\n\n"
                f"Detalhe: {erro_email}\n\n"
                "O registro temporário foi **removido automaticamente** para que você possa tentar novamente."
            )
        else:
            _registrar_evento_log(
                supabase_client,
                acao="CADASTRO_ADV_EMAIL_FALHA",
                nome=nome_limpo,
                cpf=cpf_limpo,
                email=email_limpo,
                oab=oab_padrao,
                num_reg_alvo=num_gerado,
                resultado="FALHA",
                detalhe="Falha no envio do e-mail de ativação; registro permaneceu PENDENTE_CONFIRMACAO",
            )
            st.warning(
                f"⚠️ **As informações foram salvas com sucesso no banco{ref_num}**, "
                f"mas **não foi possível enviar o e-mail** com o código de ativação para `{email_limpo}`.\n\n"
                f"Detalhe: {erro_email}\n\n"
                "O registro permaneceu como pendente e não foi possível removê-lo automaticamente. "
                "Contate o administrador antes de tentar novo cadastro."
            )
