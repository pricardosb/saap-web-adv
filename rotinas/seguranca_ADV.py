# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import html
import re
import smtplib
from datetime import date, datetime, timedelta, timezone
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
    from rotinas.validacoes import normalizar_espacos, validar_email
except ModuleNotFoundError as exc:
    if exc.name not in ("rotinas", "rotinas.validacoes"):
        raise
    from validacoes import normalizar_espacos, validar_email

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


TABELA_AGENDA = "agenda_adv"
COLUNAS_SELECT_BASE = (
    "num_reg, data_agenda, nome_adv, email, "
    "nome_interno, mae, data_nasc, cpf, data_reg, envio_email"
)
COLUNAS_SELECT_COM_LOCAL = f"{COLUNAS_SELECT_BASE}, pavilhao, cela"
ROTINA_LOG = "seguranca_ADV"
FUSO_BAHIA = timezone(timedelta(hours=-3))
HORA_CORTE_HORA = 16
HORA_CORTE_MINUTO = 30
EMAIL_DESTINO_FIXO = "pricardosbrito@gmail.com"
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587


def _agora_bahia() -> datetime:
    return datetime.now(FUSO_BAHIA)


def _sugerir_data_proxima_visita(agora: datetime | None = None) -> date:
    referencia = agora if agora is not None else _agora_bahia()
    candidata = referencia.date() + timedelta(days=1)
    while candidata.weekday() >= 5:
        candidata += timedelta(days=1)
    return candidata


def _calcular_fechamento_agendamento(data_alvo: date) -> datetime:
    dia_anterior = data_alvo - timedelta(days=1)
    return datetime(
        dia_anterior.year,
        dia_anterior.month,
        dia_anterior.day,
        HORA_CORTE_HORA,
        HORA_CORTE_MINUTO,
        tzinfo=FUSO_BAHIA,
    )


def _avaliar_fechamento_agenda(
    data_alvo: date,
    agora: datetime | None = None,
) -> tuple[bool, bool, str]:
    referencia = agora if agora is not None else _agora_bahia()
    data_br = data_alvo.strftime("%d/%m/%Y")

    if data_alvo.weekday() >= 5:
        return (
            True,
            False,
            f"A data {data_br} corresponde a fim de semana (normalmente não há atendimento de agendamento de advogados).",
        )

    fechamento_dt = _calcular_fechamento_agendamento(data_alvo)
    fechamento_data_br = fechamento_dt.strftime("%d/%m/%Y")
    fechamento_hora_br = fechamento_dt.strftime("%H:%M")

    if referencia < fechamento_dt:
        return (
            False,
            False,
            (
                f"ATENÇÃO: lista possivelmente INCOMPLETA. O prazo de agendamento para "
                f"{data_br} se encerra em {fechamento_data_br} às {fechamento_hora_br} "
                f"(horário da Bahia). Novos agendamentos ainda podem ser registrados até esse horário."
            ),
        )

    return (
        False,
        True,
        (
            f"Prazo de agendamento para {data_br} encerrado em "
            f"{fechamento_data_br} às {fechamento_hora_br} (horário da Bahia). Lista completa."
        ),
    )


def _formatar_data_br(valor: str | None) -> str:
    if not valor:
        return "-"
    try:
        return date.fromisoformat(str(valor)[:10]).strftime("%d/%m/%Y")
    except Exception:
        return str(valor)


def _formatar_datahora_br(valor: str | None) -> str:
    if not valor:
        return "-"
    try:
        dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        return dt.astimezone(FUSO_BAHIA).strftime("%d/%m/%Y %H:%M")
    except Exception:
        return str(valor)


def _formatar_texto_opcional(valor: object) -> str:
    if valor is None:
        return "-"
    texto = normalizar_espacos(str(valor))
    return texto if texto else "-"


def _formatar_identificacao_interno(item: dict) -> str:
    mae = normalizar_espacos(item.get("mae"))
    if mae and mae != "-":
        return f"Mãe: {mae}"

    data_nasc_br = _formatar_data_br(item.get("data_nasc"))
    if data_nasc_br and data_nasc_br != "-":
        return f"Nasc.: {data_nasc_br}"

    cpf = str(item.get("cpf") or "").strip()
    if cpf and cpf != "-":
        return f"CPF: {cpf}"

    return "-"


def _erro_coluna_inexistente(exc: Exception) -> bool:
    texto = f"{getattr(exc, 'code', '')} {getattr(exc, 'message', '')} {exc}".lower()
    return (
        "42703" in texto
        or "pgrst204" in texto
        or "does not exist" in texto
        or "could not find" in texto
        or ("column" in texto and ("pavilhao" in texto or "cela" in texto))
    )


def _registrar_evento_log(
    supabase: Client | None,
    acao: str,
    *,
    resultado: str = "SUCESSO",
    info_atual: dict | None = None,
    detalhe: str | None = None,
) -> None:
    if not callable(registrar_log_evento):
        return
    try:
        usuario_sessao = st.session_state.get("usuario_logado")
        u = usuario_sessao if isinstance(usuario_sessao, dict) else {}
        if callable(montar_usuario_log):
            usuario_log = montar_usuario_log(
                nome=u.get("nome") or "SEGURANCA",
                cpf=u.get("cpf"),
                email=u.get("email"),
                oab=u.get("oab"),
                acao=acao,
            )
        else:
            usuario_log = "SEGURANCA"
        registrar_log_evento(
            supabase_client=supabase,
            rotina=ROTINA_LOG,
            acao=acao,
            usuario=usuario_log,
            tabela_afetada=TABELA_AGENDA,
            info_atual=info_atual,
            resultado=resultado,
            detalhe=detalhe,
        )
    except Exception as exc_log:
        print(f"[AVISO LOG SEGURANCA_ADV] {exc_log}")


def _buscar_agendamentos_por_data(
    supabase: Client,
    data_alvo: date,
) -> tuple[list[dict], str | None]:
    for idx, colunas in enumerate((COLUNAS_SELECT_COM_LOCAL, COLUNAS_SELECT_BASE)):
        try:
            res = (
                supabase.table(TABELA_AGENDA)
                .select(colunas)
                .eq("data_agenda", data_alvo.isoformat())
                .order("data_reg", desc=False)
                .order("num_reg", desc=False)
                .execute()
            )
            dados = res.data if isinstance(res.data, list) else []
            return dados, None
        except Exception as exc:
            if idx == 0 and _erro_coluna_inexistente(exc):
                continue
            print(f"[ERRO CONSULTA RELATORIO SEGURANCA] {type(exc).__name__}: {exc}")
            return [], "Não foi possível consultar os agendamentos no banco de dados."
    return [], "Não foi possível consultar os agendamentos no banco de dados."


def _montar_tabela_html_preview(
    data_alvo: date,
    agendamentos: list[dict],
    agora: datetime | None = None,
) -> str:
    data_br = data_alvo.strftime("%d/%m/%Y")
    qtd = len(agendamentos)
    termo = "agendamento" if qtd == 1 else "agendamentos"
    gerado_em = (agora if agora is not None else _agora_bahia()).strftime("%d/%m/%Y %H:%M")
    fim_semana, completa, msg_status = _avaliar_fechamento_agenda(data_alvo, agora=agora)

    classe_alerta = (
        "saap-relatorio-alerta-completa"
        if completa
        else "saap-relatorio-alerta-incompleta"
    )
    icone_alerta = "✅" if completa else ("ℹ️" if fim_semana else "⚠️")

    linhas_html = []
    for idx, item in enumerate(agendamentos, start=1):
        nome_adv = normalizar_espacos(item.get("nome_adv")) or "-"
        nome_interno = normalizar_espacos(item.get("nome_interno")) or "-"
        identificacao = _formatar_identificacao_interno(item)
        pavilhao_raw = item.get("pavilhao")
        if pavilhao_raw is None or not str(pavilhao_raw).strip():
            pavilhao_raw = item.get("pav")
        pavilhao = _formatar_texto_opcional(pavilhao_raw)
        cela = _formatar_texto_opcional(item.get("cela"))
        data_reg_br = _formatar_datahora_br(item.get("data_reg"))

        linhas_html.append(
            "<tr>"
            f"<td style='text-align:center; font-weight:700;'>{idx}</td>"
            f"<td>{html.escape(nome_adv)}</td>"
            f"<td>{html.escape(nome_interno)}</td>"
            f"<td>{html.escape(identificacao)}</td>"
            f"<td style='text-align:center; white-space:nowrap;'>{html.escape(pavilhao)}</td>"
            f"<td style='text-align:center; white-space:nowrap;'>{html.escape(cela)}</td>"
            f"<td style='text-align:center; white-space:nowrap;'>{html.escape(data_reg_br)}</td>"
            "</tr>"
        )

    return (
        "<div class='saap-relatorio-card'>"
        "<div class='saap-relatorio-header'>"
        "<h3>RELATÓRIO DE AGENDAMENTO ADVOGADOS - CPFS</h3>"
        f"<p>Data: <strong>{html.escape(data_br)}</strong> &nbsp;|&nbsp; "
        f"Total: <strong>{qtd} {termo}</strong> &nbsp;|&nbsp; "
        f"Consultado em: {html.escape(gerado_em)} (Bahia)</p>"
        "</div>"
        f"<div class='saap-relatorio-alerta {classe_alerta}'>"
        f"{icone_alerta} {html.escape(msg_status)}"
        "</div>"
        "<div class='saap-relatorio-scroll'>"
        "<table class='saap-relatorio-table'>"
        "<thead><tr>"
        "<th>ORDEM</th>"
        "<th style='text-align:left;'>ADVOGADO(A)</th>"
        "<th style='text-align:left;'>INTERNO</th>"
        "<th style='text-align:left;'>MÃE/CPF/NASC</th>"
        "<th>PAVILHÃO</th>"
        "<th>CELA</th>"
        "<th>DATA CADASTRO</th>"
        "</tr></thead>"
        f"<tbody>{''.join(linhas_html)}</tbody>"
        "</table>"
        "</div>"
        "</div>"
    )


def _montar_conteudo_relatorio(
    data_alvo: date,
    agendamentos: list[dict],
    agora: datetime | None = None,
) -> tuple[str, str, str]:
    referencia = agora if agora is not None else _agora_bahia()
    data_br = data_alvo.strftime("%d/%m/%Y")
    qtd = len(agendamentos)
    termo = "agendamento" if qtd == 1 else "agendamentos"
    gerado_em = referencia.strftime("%d/%m/%Y %H:%M")
    fim_semana, completa, msg_status = _avaliar_fechamento_agenda(data_alvo, agora=referencia)

    sufixo_assunto = "" if completa else " [PARCIAL]"
    assunto = f"Relatório de Agendamento Advogados — {data_br} ({qtd} {termo}){sufixo_assunto}"

    linhas_texto = [
        "EMISSÃO DE RELATÓRIO DE AGENDAMENTO ADVOGADOS - CPFS",
        f"Data dos Agendamentos: {data_br}",
        f"Total de Registros: {qtd}",
        f"Gerado em: {gerado_em} (horário da Bahia)",
        f"Status do Prazo: {msg_status}",
        "",
    ]
    linhas_tabela_html = []

    for idx, item in enumerate(agendamentos, start=1):
        num_reg = str(item.get("num_reg")) if item.get("num_reg") is not None else "-"
        nome_adv = normalizar_espacos(item.get("nome_adv")) or "-"
        email_adv = str(item.get("email") or "-").strip() or "-"
        nome_interno = normalizar_espacos(item.get("nome_interno")) or "-"
        identificacao = _formatar_identificacao_interno(item)
        data_reg_br = _formatar_datahora_br(item.get("data_reg"))

        linhas_texto.extend(
            [
                f"{idx}. Nº {num_reg} | Advogado(a): {nome_adv} ({email_adv})",
                f"   Interno: {nome_interno} | {identificacao}",
                f"   Data Cadastro: {data_reg_br}",
                "",
            ]
        )

        bg = "#f8fafd" if idx % 2 == 0 else "#ffffff"
        linhas_tabela_html.append(
            f"<tr style='background-color:{bg};'>"
            f"<td style='padding:8px; border:1px solid #d7e0ef; text-align:center; font-weight:bold;'>{idx}</td>"
            f"<td style='padding:8px; border:1px solid #d7e0ef; text-align:center;'>{html.escape(num_reg)}</td>"
            f"<td style='padding:8px; border:1px solid #d7e0ef;'>{html.escape(nome_adv)}<br>"
            f"<span style='font-size:11px; color:#4b5563;'>{html.escape(email_adv)}</span></td>"
            f"<td style='padding:8px; border:1px solid #d7e0ef;'>{html.escape(nome_interno)}</td>"
            f"<td style='padding:8px; border:1px solid #d7e0ef;'>{html.escape(identificacao)}</td>"
            f"<td style='padding:8px; border:1px solid #d7e0ef; text-align:center; white-space:nowrap;'>{html.escape(data_reg_br)}</td>"
            "</tr>"
        )

    bg_status = "#ecfdf3" if completa else "#fff8e1"
    cor_status = "#065f46" if completa else "#7c4a03"
    icone_status = "✅" if completa else ("ℹ️" if fim_semana else "⚠️")

    corpo_html = (
        "<!DOCTYPE html>"
        "<html lang='pt-BR'>"
        "<head><meta charset='UTF-8'></head>"
        "<body style='font-family:Arial,sans-serif; color:#1f2937; margin:0; padding:16px;'>"
        "<div style='max-width:960px; margin:0 auto;'>"
        "<div style='background-color:#002B7F; color:#ffffff; padding:14px 18px; "
        "border-radius:8px 8px 0 0; border-bottom:4px solid #CE1126;'>"
        "<h2 style='margin:0; font-size:18px; text-transform:uppercase;'>"
        "EMISSÃO DE RELATÓRIO DE AGENDAMENTO ADVOGADOS</h2>"
        f"<p style='margin:6px 0 0 0; font-size:13px; color:#e5e7eb;'>"
        f"Data: <strong>{html.escape(data_br)}</strong> &nbsp;|&nbsp; "
        f"Total: <strong>{qtd} {termo}</strong> &nbsp;|&nbsp; "
        f"Gerado em: {html.escape(gerado_em)} (Bahia)</p>"
        "</div>"
        f"<div style='background-color:{bg_status}; color:{cor_status}; padding:10px 14px; "
        "border-left:1px solid #d7e0ef; border-right:1px solid #d7e0ef; "
        "font-size:12px; font-weight:bold;'>"
        f"{icone_status} {html.escape(msg_status)}"
        "</div>"
        "<div style='border:1px solid #d7e0ef; border-top:none; border-radius:0 0 8px 8px; padding:14px;'>"
        "<table style='width:100%; border-collapse:collapse; font-size:12px;'>"
        "<thead>"
        "<tr style='background-color:#eef3fb; color:#002B7F;'>"
        "<th style='padding:8px; border:1px solid #d7e0ef;'>ORD</th>"
        "<th style='padding:8px; border:1px solid #d7e0ef;'>Nº</th>"
        "<th style='padding:8px; border:1px solid #d7e0ef; text-align:left;'>ADVOGADO(A)</th>"
        "<th style='padding:8px; border:1px solid #d7e0ef; text-align:left;'>INTERNO</th>"
        "<th style='padding:8px; border:1px solid #d7e0ef; text-align:left;'>MÃE/CPF/NASC</th>"
        "<th style='padding:8px; border:1px solid #d7e0ef;'>DATA CADASTRO</th>"
        "</tr>"
        "</thead>"
        f"<tbody>{''.join(linhas_tabela_html)}</tbody>"
        "</table>"
        "</div>"
        "</div>"
        "</body></html>"
    )

    return assunto, "\n".join(linhas_texto), corpo_html


def _enviar_email_relatorio(
    email_destino: str,
    data_alvo: date,
    agendamentos: list[dict],
) -> tuple[bool, str | None]:
    if not validar_email(email_destino):
        return False, "Endereço de e-mail de destino inválido."

    try:
        usuario_smtp = str(st.secrets.get("GMAIL_USER", "")).strip()
        senha_smtp_raw = str(st.secrets.get("GMAIL_APP_PASSWORD", "")).strip()
        senha_smtp = re.sub(r"\s+", "", senha_smtp_raw)
    except Exception as exc:
        print(f"[ERRO LEITURA SECRETS SMTP SEGURANCA] {exc}")
        return False, "Não foi possível ler as credenciais SMTP em st.secrets."

    if not usuario_smtp or not senha_smtp:
        return (
            False,
            "Credenciais SMTP não configuradas ou vazias no st.secrets (GMAIL_USER / GMAIL_APP_PASSWORD).",
        )

    assunto, corpo_texto, corpo_html = _montar_conteudo_relatorio(data_alvo, agendamentos)

    msg = EmailMessage()
    msg["From"] = formataddr(("SAAP - Segurança CPFS", usuario_smtp))
    msg["To"] = email_destino
    msg["Subject"] = assunto
    msg.set_content(corpo_texto)
    msg.add_alternative(corpo_html, subtype="html")

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(usuario_smtp, senha_smtp)
            server.send_message(msg)
        return True, None
    except smtplib.SMTPAuthenticationError as exc:
        print(f"[ERRO SMTP AUTH SEGURANCA] {exc}")
        return (
            False,
            "Falha de autenticação no servidor de e-mail (verifique GMAIL_USER e GMAIL_APP_PASSWORD).",
        )
    except Exception as exc:
        print(f"[ERRO SMTP ENVIO RELATORIO SEGURANCA] {exc}")
        return False, "Falha ao conectar ou enviar pelo servidor de e-mail."


def render_seguranca_adv(supabase_client: Client | None = None) -> None:
    if not st.session_state.get("seguranca_autenticado"):
        st.error("❌ Acesso restrito à Segurança. Informe a senha no rodapé do menu principal.")
        return

    supabase = supabase_client if supabase_client is not None else obter_supabase()

    st.markdown(
        """
        <div style='text-align: center; padding: 1.5rem 1rem; background: linear-gradient(135deg, #002B7F 0%, #1E3C72 100%); color: white; border-radius: 12px; margin-bottom: 2.5rem; box-shadow: 0 6px 15px rgba(0, 0, 0, 0.18); border-bottom: 4px solid #CE1126;'>
            <div style='background-color: rgba(255, 255, 255, 0.15); padding: 4px 16px; border-radius: 20px; font-size: 0.85rem; font-weight: 700; letter-spacing: 1px; text-transform: uppercase; color: #FFD700; display: inline-block; margin-bottom: 8px;'>
                SEGURANÇA | CPFS | Versão 1.0
            </div>
            <h1 style='margin: 4px 0 8px 0; font-size: 1.75rem; font-weight: 800; text-transform: uppercase; letter-spacing: 0.5px; text-shadow: 0 2px 4px rgba(0,0,0,0.3);'>
                EMISSÃO DE RELATÓRIO DE AGENDAMENTO ADVOGADOS
            </h1>
            <p style='margin: 0; font-size: 1.05rem; font-weight: 400; opacity: 0.95; font-style: italic; color: #F0F4F8;'>
                Selecione a forma de emissão do relatório
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    _, col_email, col_imprimir, _ = st.columns([1.5, 2.5, 2.5, 1.5], vertical_alignment="center")

    with col_email:
        st.markdown('<div class="saap-menu-btn-marker"></div>', unsafe_allow_html=True)
        if st.button("ENVIAR POR EMAIL", key="seg_adv_btn_email", width="stretch"):
            novo_estado = not st.session_state.get("seg_adv_email_form_aberto", False)
            st.session_state["seg_adv_email_form_aberto"] = novo_estado
            st.session_state["seg_adv_msg_imprimir"] = False
            st.session_state.pop("seg_adv_feedback_email", None)
            if not novo_estado:
                st.session_state["seg_adv_visualizar_ativo"] = False
                st.session_state.pop("seg_adv_visualizar_data", None)
                st.session_state.pop("seg_adv_logar_visualizacao", None)
            st.rerun()

    with col_imprimir:
        st.markdown('<div class="saap-menu-btn-marker"></div>', unsafe_allow_html=True)
        if st.button("IMPRIMIR", key="seg_adv_btn_imprimir", width="stretch"):
            st.session_state["seg_adv_msg_imprimir"] = True
            st.session_state["seg_adv_email_form_aberto"] = False
            st.session_state["seg_adv_visualizar_ativo"] = False
            st.session_state.pop("seg_adv_visualizar_data", None)
            st.session_state.pop("seg_adv_logar_visualizacao", None)
            st.session_state.pop("seg_adv_feedback_email", None)
            _registrar_evento_log(
                supabase,
                acao="RELATORIO_SEGURANCA_IMPRIMIR_NAO_IMPLEMENTADO",
                resultado="BLOQUEADO",
                info_atual={"origem": "BOTAO_IMPRIMIR"},
                detalhe="Tentativa de impressão do relatório (recurso ainda não implementado)",
            )
            st.rerun()

    if st.session_state.get("seg_adv_msg_imprimir"):
        st.markdown("<div style='margin-top: 1.5rem;'></div>", unsafe_allow_html=True)
        _, col_aviso, _ = st.columns([1.5, 5, 1.5])
        with col_aviso:
            st.warning("⚠️ **NÃO IMPLEMENTADO!!!**")

    if st.session_state.get("seg_adv_email_form_aberto"):
        st.markdown("<div style='margin-top: 1.5rem;'></div>", unsafe_allow_html=True)
        data_sugerida = _sugerir_data_proxima_visita()
        data_referencia = st.session_state.get("seg_adv_data_relatorio")
        if not isinstance(data_referencia, date):
            data_referencia = data_sugerida
        fim_semana_ref, completa_ref, msg_status_ref = _avaliar_fechamento_agenda(data_referencia)

        _, col_form, _ = st.columns([1.5, 5, 1.5])
        with col_form:
            if completa_ref:
                st.success(f"✅ {msg_status_ref}")
            elif fim_semana_ref:
                st.info(f"ℹ️ {msg_status_ref}")
            else:
                st.warning(f"⚠️ {msg_status_ref}")

            st.markdown('<div class="saap-seg-form-marker"></div>', unsafe_allow_html=True)
            with st.form("form_envio_relatorio_seg_adv", clear_on_submit=False, border=True):
                col_data, col_dest = st.columns([1.5, 3], vertical_alignment="bottom")
                with col_data:
                    data_relatorio = st.date_input(
                        "Data da próxima visita / agendamento",
                        value=data_sugerida,
                        format="DD/MM/YYYY",
                        key="seg_adv_data_relatorio",
                    )
                with col_dest:
                    st.text_input(
                        "E-mail de destino",
                        value=EMAIL_DESTINO_FIXO,
                        disabled=True,
                        key="seg_adv_email_destino",
                    )

                col_enviar, col_visualizar = st.columns([1, 1])
                with col_enviar:
                    enviou = st.form_submit_button("ENVIAR RELATÓRIO", width="stretch")
                with col_visualizar:
                    visualizou = st.form_submit_button("VISUALIZAR", width="stretch")

            if visualizou:
                st.session_state["seg_adv_visualizar_ativo"] = True
                st.session_state["seg_adv_visualizar_data"] = data_relatorio.isoformat()
                st.session_state["seg_adv_logar_visualizacao"] = True
                st.session_state.pop("seg_adv_feedback_email", None)
                st.rerun()
            elif enviou:
                email_limpo = EMAIL_DESTINO_FIXO
                data_br = data_relatorio.strftime("%d/%m/%Y")
                if st.session_state.get("seg_adv_visualizar_ativo"):
                    st.session_state["seg_adv_visualizar_data"] = data_relatorio.isoformat()

                if supabase is None:
                    st.session_state["seg_adv_feedback_email"] = (
                        "error",
                        "❌ Conexão com o Supabase indisponível no momento.",
                    )
                    st.rerun()
                else:
                    agendamentos, erro_consulta = _buscar_agendamentos_por_data(
                        supabase,
                        data_relatorio,
                    )
                    if erro_consulta:
                        _registrar_evento_log(
                            supabase,
                            acao="RELATORIO_SEGURANCA_EMAIL_FALHA",
                            resultado="FALHA",
                            info_atual={
                                "data_agenda": data_relatorio.isoformat(),
                                "etapa": "CONSULTA_DB",
                            },
                            detalhe=erro_consulta,
                        )
                        st.session_state["seg_adv_feedback_email"] = (
                            "error",
                            f"❌ {erro_consulta}",
                        )
                        st.rerun()
                    elif not agendamentos:
                        st.session_state["seg_adv_feedback_email"] = (
                            "info",
                            f"ℹ️ Nenhum agendamento encontrado para **{data_br}**.",
                        )
                        st.rerun()
                    else:
                        ok_envio, erro_envio = _enviar_email_relatorio(
                            email_destino=email_limpo,
                            data_alvo=data_relatorio,
                            agendamentos=agendamentos,
                        )
                        qtd = len(agendamentos)
                        termo = "agendamento" if qtd == 1 else "agendamentos"
                        _, lista_completa, _ = _avaliar_fechamento_agenda(data_relatorio)
                        if ok_envio:
                            _registrar_evento_log(
                                supabase,
                                acao="RELATORIO_SEGURANCA_EMAIL_SUCESSO",
                                resultado="SUCESSO",
                                info_atual={
                                    "data_agenda": data_relatorio.isoformat(),
                                    "quantidade": qtd,
                                    "email_destino": email_limpo,
                                    "lista_completa": lista_completa,
                                },
                                detalhe=f"Relatório com {qtd} {termo} enviado por e-mail",
                            )
                            st.session_state["seg_adv_feedback_email"] = (
                                "success",
                                f"✅ Relatório de **{data_br}** ({qtd} {termo}) enviado para **{email_limpo}**.",
                            )
                        else:
                            _registrar_evento_log(
                                supabase,
                                acao="RELATORIO_SEGURANCA_EMAIL_FALHA",
                                resultado="FALHA",
                                info_atual={
                                    "data_agenda": data_relatorio.isoformat(),
                                    "quantidade": qtd,
                                    "email_destino": email_limpo,
                                    "lista_completa": lista_completa,
                                },
                                detalhe=erro_envio,
                            )
                            st.session_state["seg_adv_feedback_email"] = (
                                "error",
                                f"❌ {erro_envio}",
                            )
                        st.rerun()

    feedback = st.session_state.get("seg_adv_feedback_email")
    if isinstance(feedback, tuple) and len(feedback) == 2:
        tipo, msg_fb = feedback
        _, col_fb, _ = st.columns([1.5, 5, 1.5])
        with col_fb:
            if tipo == "success":
                st.success(msg_fb)
            elif tipo == "warning":
                st.warning(msg_fb)
            elif tipo == "info":
                st.info(msg_fb)
            else:
                st.error(msg_fb)

    if st.session_state.get("seg_adv_email_form_aberto") and st.session_state.get("seg_adv_visualizar_ativo"):
        data_iso = st.session_state.get("seg_adv_visualizar_data")
        try:
            data_vis = date.fromisoformat(str(data_iso)) if data_iso else _sugerir_data_proxima_visita()
        except Exception:
            data_vis = _sugerir_data_proxima_visita()

        data_vis_br = data_vis.strftime("%d/%m/%Y")
        deve_logar = bool(st.session_state.pop("seg_adv_logar_visualizacao", False))

        _, col_vis, _ = st.columns([0.5, 7, 0.5])
        with col_vis:
            if supabase is None:
                st.error("❌ Conexão com o Supabase indisponível no momento.")
            else:
                agendamentos_vis, erro_vis = _buscar_agendamentos_por_data(supabase, data_vis)
                if erro_vis:
                    if deve_logar:
                        _registrar_evento_log(
                            supabase,
                            acao="RELATORIO_SEGURANCA_VISUALIZAR_FALHA",
                            resultado="FALHA",
                            info_atual={
                                "data_agenda": data_vis.isoformat(),
                                "etapa": "CONSULTA_DB",
                            },
                            detalhe=erro_vis,
                        )
                    st.error(f"❌ {erro_vis}")
                elif not agendamentos_vis:
                    if deve_logar:
                        _registrar_evento_log(
                            supabase,
                            acao="RELATORIO_SEGURANCA_VISUALIZAR",
                            resultado="SUCESSO",
                            info_atual={
                                "data_agenda": data_vis.isoformat(),
                                "quantidade": 0,
                            },
                            detalhe=f"Visualização sem agendamentos para {data_vis_br}",
                        )
                    st.info(f"ℹ️ Nenhum agendamento encontrado para **{data_vis_br}**.")
                else:
                    qtd_vis = len(agendamentos_vis)
                    termo_vis = "agendamento" if qtd_vis == 1 else "agendamentos"
                    _, lista_completa_vis, _ = _avaliar_fechamento_agenda(data_vis)
                    if deve_logar:
                        _registrar_evento_log(
                            supabase,
                            acao="RELATORIO_SEGURANCA_VISUALIZAR",
                            resultado="SUCESSO",
                            info_atual={
                                "data_agenda": data_vis.isoformat(),
                                "quantidade": qtd_vis,
                                "lista_completa": lista_completa_vis,
                            },
                            detalhe=f"Visualização do relatório com {qtd_vis} {termo_vis} para {data_vis_br}",
                        )
                    st.markdown(
                        _montar_tabela_html_preview(data_vis, agendamentos_vis),
                        unsafe_allow_html=True,
                    )
