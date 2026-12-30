# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import html
import importlib
import re
import secrets
import smtplib
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr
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
ROTINA_LOG = "acesso_ALTERACAO_ADV"
STATUS_PENDENTE = "PENDENTE_CONFIRMACAO"
STATUS_ATIVO = "ATIVO"
APP_URL_PADRAO = "https://agendamentos-cpfs.streamlit.app"
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
FUSO_BAHIA = timezone(timedelta(hours=-3))
TOKEN_EMAIL_VALIDADE_SEGUNDOS = 300  # 5 minutos
TOKEN_EMAIL_MAX_TENTATIVAS = 3
CHAVE_PENDENTE_EMAIL = "alteracao_email_pendente"
CHAVE_MSG_SUCESSO_EMAIL = "alteracao_email_sucesso_msg"


def _registrar_evento_log(
    supabase: Client | None,
    acao: str,
    nome: str | None = None,
    cpf: str | None = None,
    email: str | None = None,
    oab: str | None = None,
    *,
    num_reg_alvo=None,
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
            resultado=resultado,
            detalhe=detalhe,
        )
    except Exception as exc_log:
        print(f"[AVISO LOG ALTERACAO ADV] {exc_log}")


def _formatar_telefone_exibicao(valor: str | None) -> str:
    digitos = apenas_digitos(valor)
    if len(digitos) == 11:
        return f"({digitos[:2]}) {digitos[2:7]}-{digitos[7:]}"
    if len(digitos) == 10:
        return f"({digitos[:2]}) {digitos[2:6]}-{digitos[6:]}"
    return str(valor or "").strip()


def _formatar_mm_ss(segundos: float) -> str:
    s = max(0, int(segundos))
    return f"{s // 60:02d}:{s % 60:02d}"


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
    expira_em_dt: datetime | None = None,
) -> EmailMessage:
    nome_limpo = normalizar_espacos(nome)
    oab_limpa = normalizar_espacos(oab)
    nome_esc = html.escape(nome_limpo)
    oab_esc = html.escape(oab_limpa)
    token_str = str(token)
    token_esc = html.escape(token_str)

    agora_ba = datetime.now(FUSO_BAHIA)
    if expira_em_dt is None:
        expira_em_dt = agora_ba + timedelta(seconds=TOKEN_EMAIL_VALIDADE_SEGUNDOS)
    limite_str = expira_em_dt.astimezone(FUSO_BAHIA).strftime("%H:%M")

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
        "Recebemos uma solicitação de alteração de e-mail no seu cadastro.\n"
        "ATENÇÃO: nenhuma alteração foi salva ainda.\n\n"
        "Siga os passos abaixo para confirmar o novo e-mail:\n\n"
        "1. Copie o token (código de confirmação) abaixo:\n"
        f"{token_str}\n\n"
        "2. Volte à tela de Atualização Cadastral do SAAP WEB (ainda aberta) "
        "e digite o token no campo de confirmação.\n\n"
        f"Validade: este token expira em 5 minutos (até às {limite_str}, horário da Bahia).\n"
        f"Limite de tentativas: {TOKEN_EMAIL_MAX_TENTATIVAS} tentativas incorretas "
        "ou expiração do prazo encerram a sessão sem salvar alterações.\n\n"
        "Se você não solicitou esta alteração, desconsidere este e-mail."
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
            Recebemos uma solicitação de <strong>alteração de e-mail</strong> no seu cadastro.
            <strong>Nenhuma alteração foi salva ainda.</strong>
        </p>

        {bloco_oab_html}

        <p style="font-size: 15px; color: #555555;">
            Para concluir a atualização, <strong>copie o token abaixo</strong> e digite-o no
            campo de confirmação aberto na tela de <strong>Atualização Cadastral</strong>:
        </p>

        <div style="text-align: center; margin: 22px 0;">
            <span style="display: inline-block; background: #f0f4f8; border: 2px dashed #002B7F; color: #002B7F; font-family: 'Courier New', Courier, monospace; font-size: 24px; font-weight: bold; padding: 12px 25px; border-radius: 6px; letter-spacing: 2px; -webkit-user-select: all; -moz-user-select: all; user-select: all; cursor: text;">{token_esc}</span>
            <p style="font-size: 12px; color: #666666; margin: 8px 0 0 0;">
                Clique ou toque no código acima para selecioná-lo inteiro e copiar (Ctrl+C).
            </p>
        </div>

        <div style="background-color: #fff8e1; border-left: 4px solid #f59e0b; padding: 12px 15px; margin: 20px 0; font-size: 14px; color: #78350f;">
            <strong>Validade:</strong> este token é válido por <strong>5 minutos</strong>
            (até às <strong>{limite_str}</strong>, horário da Bahia). Após o prazo ou após
            <strong>{TOKEN_EMAIL_MAX_TENTATIVAS} tentativas incorretas</strong>, a sessão será encerrada
            sem salvar nenhuma alteração.
        </div>

        <p style="font-size: 12px; color: #777777; text-align: center; margin-bottom: 0;">
            Enviado em {agora_ba.strftime('%d/%m/%Y às %H:%M')} (horário da Bahia).
            Se você não solicitou esta alteração, desconsidere esta mensagem.
        </p>
    </div>
</body>
</html>"""

    msg = EmailMessage()
    msg["Subject"] = "SAAP WEB (Advogados) - Token para Confirmação de Novo E-mail (válido por 5 min)"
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
    expira_em_dt: datetime | None = None,
) -> tuple[bool, str]:
    if not validar_email(destinatario):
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
        expira_em_dt=expira_em_dt,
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


def _encerrar_sessao_e_voltar_menu(mensagem_toast: str, icone: str = "⚠️") -> None:
    st.session_state.pop(CHAVE_PENDENTE_EMAIL, None)
    st.session_state.pop(CHAVE_MSG_SUCESSO_EMAIL, None)
    st.session_state.pop("usuario_logado", None)
    st.session_state.pop("ultimo_agendamento", None)
    st.session_state.pop("agenda_data_exibida", None)
    st.session_state.pop("login_tentativas_falhas", None)
    st.session_state.pop("login_bloqueio_expira", None)
    st.session_state.pop("etapa_cpf_exclusao", None)
    st.session_state["pagina"] = "menu"
    st.query_params.clear()
    st.toast(mensagem_toast, icon=icone)
    st.rerun()


def _verificar_email_duplicado(
    supabase: Client,
    novo_email: str,
    campo_id: str,
    valor_id: object,
) -> bool:
    try:
        res = (
            supabase.table(TABELA_ADVOGADOS)
            .select("num_reg, email")
            .eq("email", novo_email)
            .limit(5)
            .execute()
        )
        for row in (res.data or []):
            if campo_id == "num_reg":
                if str(row.get("num_reg")) != str(valor_id):
                    return True
            else:
                return True
        return False
    except Exception as exc:
        print(f"[AVISO VERIFICACAO EMAIL DUPLICADO] {exc}")
        return False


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


def _ativar_contador_token_email(restante_segundos: float) -> None:
    restante_ms = max(0, int(restante_segundos * 1000))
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
            if (doc._saapEmailTimerId) {{
                clearInterval(doc._saapEmailTimerId);
                doc._saapEmailTimerId = null;
            }}

            const inicio = Date.now();
            const deadline = inicio + {restante_ms} + 250;
            let vistoElemento = false;
            let disparouExpiracao = false;

            function formatarTempo(seg) {{
                const s = Math.max(0, Math.floor(seg));
                const min = String(Math.floor(s / 60)).padStart(2, "0");
                const sec = String(s % 60).padStart(2, "0");
                return min + ":" + sec;
            }}

            function limparTimer() {{
                if (doc._saapEmailTimerId) {{
                    clearInterval(doc._saapEmailTimerId);
                    doc._saapEmailTimerId = null;
                }}
            }}

            function acionarExpiracao() {{
                if (disparouExpiracao) return;
                disparouExpiracao = true;
                limparTimer();
                const marcador = doc.querySelector('.saap-form-token-email-marker');
                if (!marcador) return;
                const form = marcador.closest('[data-testid="stForm"]');
                const btn = form ? form.querySelector('[data-testid="stFormSubmitButton"] button') : null;
                if (btn) {{
                    btn.disabled = false;
                    btn.click();
                }}
            }}

            function atualizar() {{
                const el = doc.getElementById("saap-countdown-email");
                if (el) {{
                    vistoElemento = true;
                }} else if (vistoElemento || Date.now() - inicio > 5000) {{
                    limparTimer();
                    return;
                }}

                const restanteSeg = Math.ceil((deadline - Date.now()) / 1000);
                if (el) {{
                    el.textContent = restanteSeg <= 0
                        ? "00:00 (expirado — encerrando sessão...)"
                        : formatarTempo(restanteSeg);
                }}
                if (restanteSeg <= 0) {{
                    acionarExpiracao();
                }}
            }}

            atualizar();
            doc._saapEmailTimerId = setInterval(atualizar, 500);
        }})();
        </script>
        """,
        height=1,
        width=1,
    )


def _render_confirmacao_token_email(
    supabase: Client,
    usuario_logado: dict,
    dados_usuario: dict,
    pendente: dict,
) -> None:
    agora = time.time()
    expira_em = float(pendente.get("expira_em", 0))
    email_novo = str(pendente.get("email_novo") or "").strip().lower()
    email_antigo = str(pendente.get("email_antigo") or "").strip().lower()
    nome_novo = str(pendente.get("nome_novo") or "").strip()
    oab_nova = str(pendente.get("oab_nova") or "").strip()
    cpf_atual = str(pendente.get("cpf_atual") or "").strip()
    num_reg_alvo = pendente.get("num_reg")

    if agora >= expira_em:
        _registrar_evento_log(
            supabase,
            acao="ALTERACAO_EMAIL_TOKEN_EXPIRADO",
            nome=nome_novo,
            cpf=cpf_atual,
            email=email_novo,
            oab=oab_nova,
            num_reg_alvo=num_reg_alvo,
            resultado="FALHA",
            detalhe="Tempo de 5 minutos expirado; nenhuma alteração salva e sessão encerrada",
        )
        _encerrar_sessao_e_voltar_menu(
            "Tempo de 5 minutos expirado para confirmar o token. Sessão encerrada e nenhuma alteração foi salva.",
            icone="⏰",
        )
        return

    restante = max(0.0, expira_em - agora)
    tentativas_erradas = int(pendente.get("tentativas_erradas", 0))
    tentativas_restantes = max(0, TOKEN_EMAIL_MAX_TENTATIVAS - tentativas_erradas)

    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>🔐 Confirmação de Alteração de E-mail</h2>",
        unsafe_allow_html=True,
    )
    _exibir_advogado_autenticado(dados_usuario)

    _, col_centro, _ = st.columns([1, 2, 1])
    with col_centro:
        st.info(
            f"📧 **Nenhuma alteração foi salva ainda.**\n\n"
            f"Enviamos um token de confirmação para o novo e-mail **{email_novo}** "
            f"(substituindo `{email_antigo}`). Digite-o abaixo para concluir a alteração."
        )

        st.markdown(
            f"""
            <div style="text-align: center; background-color: #fff8e1; border: 1px solid #f59e0b;
                        border-radius: 8px; padding: 10px 14px; margin-bottom: 12px; color: #78350f;">
                ⏳ Tempo restante: <strong id="saap-countdown-email">{_formatar_mm_ss(restante)}</strong>
                 |  Tentativas restantes: <strong>{tentativas_restantes} de {TOKEN_EMAIL_MAX_TENTATIVAS}</strong>
            </div>
            """,
            unsafe_allow_html=True,
        )

        ultimo_erro = pendente.get("ultimo_erro")
        if ultimo_erro:
            st.error(ultimo_erro)

        with st.form("form_confirmar_token_email", clear_on_submit=False):
            st.markdown(
                '<div class="saap-form-token-email-marker" style="display:none;"></div>',
                unsafe_allow_html=True,
            )
            token_digitado = st.text_input(
                "Token enviado para o novo e-mail *",
                placeholder="Digite ou cole o código recebido (8 caracteres)",
                max_chars=32,
                autocomplete="off",
                key=f"input_token_email_{pendente.get('id_fluxo', 'padrao')}",
            )
            btn_confirmar = st.form_submit_button(
                "Confirmar Token e Salvar Alterações",
                width="stretch",
            )

        btn_cancelar = st.button(
            "Cancelar Alteração",
            key="btn_cancelar_alteracao_email",
            width="stretch",
        )

        st.caption(
            "Verifique também a caixa de Spam ou Lixo eletrônico. "
            "Se o token for digitado errado 3 vezes ou o tempo de 5 minutos expirar, "
            "a sessão será encerrada e nenhuma alteração será salva."
        )

    _ativar_contador_token_email(restante)

    if btn_cancelar:
        _registrar_evento_log(
            supabase,
            acao="ALTERACAO_EMAIL_CANCELADA",
            nome=nome_novo,
            cpf=cpf_atual,
            email=email_novo,
            oab=oab_nova,
            num_reg_alvo=num_reg_alvo,
            resultado="CANCELADO",
            detalhe="Alteração de e-mail cancelada pelo usuário antes da confirmação do token",
        )
        st.session_state.pop(CHAVE_PENDENTE_EMAIL, None)
        st.toast("Alteração de e-mail cancelada. Nenhum dado foi modificado.", icon="ℹ️")
        st.rerun()
        return

    if not btn_confirmar:
        return

    if time.time() >= expira_em:
        _registrar_evento_log(
            supabase,
            acao="ALTERACAO_EMAIL_TOKEN_EXPIRADO",
            nome=nome_novo,
            cpf=cpf_atual,
            email=email_novo,
            oab=oab_nova,
            num_reg_alvo=num_reg_alvo,
            resultado="FALHA",
            detalhe="Tempo de 5 minutos expirado no envio do token; nenhuma alteração salva e sessão encerrada",
        )
        _encerrar_sessao_e_voltar_menu(
            "Tempo de 5 minutos expirado para confirmar o token. Sessão encerrada e nenhuma alteração foi salva.",
            icone="⏰",
        )
        return

    token_limpo = (token_digitado or "").strip().lower()
    if not token_limpo:
        st.warning("⚠️ Informe o token enviado para o novo e-mail.")
        return

    token_esperado = str(pendente.get("token") or "").strip().lower()
    if not token_esperado or not secrets.compare_digest(token_limpo, token_esperado):
        novas_tentativas = tentativas_erradas + 1
        pendente["tentativas_erradas"] = novas_tentativas
        if novas_tentativas >= TOKEN_EMAIL_MAX_TENTATIVAS:
            _registrar_evento_log(
                supabase,
                acao="ALTERACAO_EMAIL_TOKEN_BLOQUEADO",
                nome=nome_novo,
                cpf=cpf_atual,
                email=email_novo,
                oab=oab_nova,
                num_reg_alvo=num_reg_alvo,
                resultado="BLOQUEADO",
                detalhe=f"Token incorreto {novas_tentativas} vezes; nenhuma alteração salva e sessão encerrada",
            )
            _encerrar_sessao_e_voltar_menu(
                "Token incorreto 3 vezes. Sessão encerrada e nenhuma alteração foi salva.",
                icone="🔒",
            )
            return

        restam = TOKEN_EMAIL_MAX_TENTATIVAS - novas_tentativas
        pendente["ultimo_erro"] = (
            f"❌ Token inválido (tentativa {novas_tentativas} de {TOKEN_EMAIL_MAX_TENTATIVAS}). "
            f"Resta(m) **{restam}** tentativa(s) antes do encerramento da sessão."
        )
        st.session_state[CHAVE_PENDENTE_EMAIL] = pendente
        _registrar_evento_log(
            supabase,
            acao="ALTERACAO_EMAIL_TOKEN_INVALIDO",
            nome=nome_novo,
            cpf=cpf_atual,
            email=email_novo,
            oab=oab_nova,
            num_reg_alvo=num_reg_alvo,
            resultado="FALHA",
            detalhe=f"Token incorreto na tentativa {novas_tentativas}/{TOKEN_EMAIL_MAX_TENTATIVAS}",
        )
        st.rerun()
        return

    dados_para_salvar = dict(pendente["dados_atualizados"])
    if pendente.get("tem_token"):
        dados_para_salvar["token"] = None
    if pendente.get("tem_status"):
        dados_para_salvar["status"] = str(
            pendente["dados_antigos"].get("status") or STATUS_ATIVO
        ).strip().upper()

    atualizado_ok = False
    try:
        supabase.table(TABELA_ADVOGADOS).update(dados_para_salvar).eq(
            pendente["campo_id"], pendente["valor_id"]
        ).execute()

        if callable(registrar_log_comparativo):
            try:
                dados_log = {k: v for k, v in dados_para_salvar.items() if k != "token"}
                registrar_log_comparativo(
                    supabase_client=supabase,
                    cpf=cpf_atual,
                    nome=nome_novo,
                    unidade=UNIDADE_PADRAO,
                    acao="ATUALIZACAO_CADASTRAL_ADV",
                    dados_antigos=pendente["dados_antigos"],
                    dados_novos=dados_log,
                    senha_alterada=False,
                    rotina=ROTINA_LOG,
                    tabela_afetada=TABELA_ADVOGADOS,
                    num_reg_alvo=num_reg_alvo,
                    resultado="SUCESSO",
                    detalhe="Novo e-mail validado por token (5 min) e dados cadastrais atualizados",
                )
            except Exception as exc_log:
                print(f"[AVISO LOG ALTERACAO ADV] {exc_log}")

        usuario_sessao = {
            k: v
            for k, v in usuario_logado.items()
            if k != "senha"
        }
        if num_reg_alvo is not None:
            usuario_sessao["num_reg"] = num_reg_alvo
        usuario_sessao["nome"] = nome_novo
        usuario_sessao["email"] = email_novo
        if pendente.get("tem_oab"):
            usuario_sessao["oab"] = oab_nova
        usuario_sessao["status"] = str(
            pendente["dados_antigos"].get("status") or STATUS_ATIVO
        ).strip().upper()

        st.session_state["usuario_logado"] = usuario_sessao
        st.session_state.pop(CHAVE_PENDENTE_EMAIL, None)
        st.session_state[CHAVE_MSG_SUCESSO_EMAIL] = (
            f"✅ E-mail **{email_novo}** confirmado e dados atualizados com sucesso!"
        )
        atualizado_ok = True
    except Exception as exc:
        msg_erro = str(exc)
        if "23505" in msg_erro or "duplicate key" in msg_erro.lower():
            st.session_state.pop(CHAVE_PENDENTE_EMAIL, None)
            _registrar_evento_log(
                supabase,
                acao="ATUALIZACAO_CADASTRAL_ADV",
                nome=nome_novo,
                cpf=cpf_atual,
                email=email_novo,
                oab=oab_nova,
                num_reg_alvo=num_reg_alvo,
                resultado="BLOQUEADO",
                detalhe="Conflito de unicidade (23505) ao salvar após confirmação de token",
            )
            st.warning(
                "⚠️ Já existe um cadastro registrado com um dos dados únicos informados "
                "(verifique CPF, OAB ou e-mail)."
            )
            return
        print(f"[ERRO SUPABASE ALTERACAO UPDATE EMAIL] {exc}")
        _registrar_evento_log(
            supabase,
            acao="ATUALIZACAO_CADASTRAL_ADV",
            nome=nome_novo,
            cpf=cpf_atual,
            email=email_novo,
            oab=oab_nova,
            num_reg_alvo=num_reg_alvo,
            resultado="FALHA",
            detalhe=f"Erro ao atualizar dados no banco após token ({type(exc).__name__})",
        )
        st.error("❌ Erro ao atualizar os dados no banco. Tente novamente ou contate o administrador.")

    if atualizado_ok:
        st.toast("E-mail confirmado e alterações salvas com sucesso!", icon="✅")
        st.rerun()


def render_atualizar_cadastro(supabase_client: Client | None = None) -> None:
    usuario_logado = _obter_usuario_logado_ativo()

    if not usuario_logado:
        st.session_state.pop(CHAVE_PENDENTE_EMAIL, None)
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
        st.session_state.pop(CHAVE_PENDENTE_EMAIL, None)
        st.error("❌ Cadastro não encontrado na base de dados.")
        return

    pendente = st.session_state.get(CHAVE_PENDENTE_EMAIL)
    if isinstance(pendente, dict):
        if (
            pendente.get("campo_id") != campo_id
            or str(pendente.get("valor_id")) != str(valor_id)
        ):
            st.session_state.pop(CHAVE_PENDENTE_EMAIL, None)
        else:
            _render_confirmacao_token_email(
                supabase=supabase,
                usuario_logado=usuario_logado,
                dados_usuario=dados_usuario,
                pendente=pendente,
            )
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
    nome_atual = normalizar_espacos(dados_usuario.get("nome"))
    oab_atual = normalizar_espacos(dados_usuario.get("oab"))
    rg_atual = str(dados_usuario.get("rg") or "").strip()
    tel_atual = _formatar_telefone_exibicao(dados_usuario.get("telefone"))

    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>✏️ Atualização Cadastral (LGPD)</h2>",
        unsafe_allow_html=True,
    )
    _exibir_advogado_autenticado(dados_usuario)
    msg_sucesso_email = st.session_state.pop(CHAVE_MSG_SUCESSO_EMAIL, None)
    if msg_sucesso_email:
        st.success(msg_sucesso_email)
    st.markdown(
        "<p style='text-align: center;'>Atualize seus dados profissionais e de contato conforme necessário.</p>",
        unsafe_allow_html=True,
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
                value=formatar_cpf(cpf_atual),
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

        submit_atualizacao = st.form_submit_button(
            "Salvar Alterações Cadastrais",
            width="stretch",
        )

    _ativar_enter_proximo_campo()

    if not submit_atualizacao:
        return

    novo_nome_limpo = normalizar_espacos(novo_nome)
    novo_email_limpo = (novo_email or "").strip().lower()
    confirma_email_limpo = (confirma_email or "").strip().lower()
    oab_valida, oab_padrao = (
        normalizar_e_validar_oab(nova_oab) if tem_oab else (True, oab_atual)
    )
    telefone_limpo = apenas_digitos(novo_telefone) if tem_telefone else ""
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
    elif not validar_email(novo_email_limpo):
        erros.append("Informe um **E-mail profissional** válido.")

    if email_alterado:
        if not confirma_email_limpo:
            erros.append("Como o e-mail foi alterado, preencha o campo **Confirmar novo e-mail**.")
        elif novo_email_limpo != confirma_email_limpo:
            erros.append("A **confirmação de e-mail** não confere com o novo e-mail informado.")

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

    if email_alterado:
        if _verificar_email_duplicado(supabase, novo_email_limpo, campo_id, valor_id):
            _registrar_evento_log(
                supabase,
                acao="ALTERACAO_EMAIL_DUPLICADO",
                nome=novo_nome_limpo,
                cpf=cpf_atual,
                email=novo_email_limpo,
                oab=oab_padrao if tem_oab else oab_atual,
                num_reg_alvo=dados_usuario.get("num_reg"),
                resultado="BLOQUEADO",
                detalhe="Novo e-mail já pertence a outro cadastro; token não enviado",
            )
            st.warning(
                "⚠️ Já existe um cadastro registrado com o novo e-mail informado. "
                "Nenhuma alteração foi salva."
            )
            return

        novo_token = _gerar_token()
        agora_ts = time.time()
        expira_em_ts = agora_ts + TOKEN_EMAIL_VALIDADE_SEGUNDOS
        expira_em_dt = datetime.fromtimestamp(expira_em_ts, tz=FUSO_BAHIA)

        enviado_ok, erro_email = _enviar_email_atualizacao(
            destinatario=novo_email_limpo,
            nome=novo_nome_limpo,
            oab=oab_padrao if tem_oab else oab_atual,
            token=novo_token,
            expira_em_dt=expira_em_dt,
        )
        if not enviado_ok:
            _registrar_evento_log(
                supabase,
                acao="ALTERACAO_EMAIL_FALHA_ENVIO",
                nome=novo_nome_limpo,
                cpf=cpf_atual,
                email=novo_email_limpo,
                oab=oab_padrao if tem_oab else oab_atual,
                num_reg_alvo=dados_usuario.get("num_reg"),
                resultado="FALHA",
                detalhe="Falha ao enviar token para novo e-mail; nenhuma alteração foi salva",
            )
            st.error(
                f"❌ Não foi possível enviar o token para o novo e-mail: {erro_email} "
                "Nenhuma alteração foi salva."
            )
            return

        st.session_state[CHAVE_PENDENTE_EMAIL] = {
            "id_fluxo": secrets.token_hex(4),
            "campo_id": campo_id,
            "valor_id": valor_id,
            "num_reg": dados_usuario.get("num_reg"),
            "cpf_atual": cpf_atual,
            "nome_novo": novo_nome_limpo,
            "oab_nova": oab_padrao if tem_oab else oab_atual,
            "email_antigo": email_atual,
            "email_novo": novo_email_limpo,
            "dados_antigos": {k: v for k, v in dados_usuario.items() if k != "senha"},
            "dados_atualizados": dados_atualizados,
            "tem_oab": tem_oab,
            "tem_token": tem_token,
            "tem_status": tem_status,
            "token": novo_token,
            "expira_em": expira_em_ts,
            "tentativas_erradas": 0,
            "ultimo_erro": None,
        }
        _registrar_evento_log(
            supabase,
            acao="ALTERACAO_EMAIL_TOKEN_ENVIADO",
            nome=novo_nome_limpo,
            cpf=cpf_atual,
            email=novo_email_limpo,
            oab=oab_padrao if tem_oab else oab_atual,
            num_reg_alvo=dados_usuario.get("num_reg"),
            resultado="SUCESSO",
            detalhe="Token (validade 5 min) enviado ao novo e-mail; alteração aguardando confirmação",
        )
        st.toast(
            f"Token enviado para {novo_email_limpo}. Você tem 5 minutos para confirmar.",
            icon="📧",
        )
        st.rerun()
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
                    senha_alterada=False,
                    rotina=ROTINA_LOG,
                    tabela_afetada=TABELA_ADVOGADOS,
                    num_reg_alvo=dados_usuario.get("num_reg"),
                    resultado="SUCESSO",
                    detalhe="Dados cadastrais atualizados",
                )
            except Exception as exc_log:
                print(f"[AVISO LOG ALTERACAO ADV] {exc_log}")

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
            _registrar_evento_log(
                supabase,
                acao="ATUALIZACAO_CADASTRAL_ADV",
                nome=novo_nome_limpo,
                cpf=cpf_atual,
                email=novo_email_limpo,
                oab=oab_padrao if tem_oab else oab_atual,
                num_reg_alvo=dados_usuario.get("num_reg"),
                resultado="BLOQUEADO",
                detalhe="Conflito de unicidade (23505) ao atualizar cadastro",
            )
            st.warning(
                "⚠️ Já existe um cadastro registrado com um dos dados únicos informados "
                "(verifique CPF, OAB ou e-mail)."
            )
            return
        print(f"[ERRO SUPABASE ALTERACAO UPDATE] {exc}")
        _registrar_evento_log(
            supabase,
            acao="ATUALIZACAO_CADASTRAL_ADV",
            nome=novo_nome_limpo,
            cpf=cpf_atual,
            email=novo_email_limpo,
            oab=oab_padrao if tem_oab else oab_atual,
            num_reg_alvo=dados_usuario.get("num_reg"),
            resultado="FALHA",
            detalhe=f"Erro ao atualizar dados no banco ({type(exc).__name__})",
        )
        st.error("❌ Erro ao atualizar os dados no banco. Tente novamente ou contate o administrador.")