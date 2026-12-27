# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import html
import io
import re
import smtplib
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.shared import Cm, Pt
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


def _rolar_para_ancora(anchor_id: str) -> None:
    """Executa scroll suave até a âncora informada no documento principal."""
    components.html(
        f"""
        <script>
            setTimeout(function() {{
                const doc = window.parent.document;
                const el = doc.getElementById("{anchor_id}");
                if (el) {{
                    el.scrollIntoView({{ behavior: "smooth", block: "start" }});
                }}
            }}, 180);
        </script>
        """,
        height=0,
        width=0,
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


def _extrair_campos_visualizacao(item: dict) -> dict[str, str]:
    pavilhao_raw = item.get("pavilhao")
    if pavilhao_raw is None or not str(pavilhao_raw).strip():
        pavilhao_raw = item.get("pav")
    return {
        "nome_adv": normalizar_espacos(item.get("nome_adv")) or "-",
        "nome_interno": normalizar_espacos(item.get("nome_interno")) or "-",
        "identificacao": _formatar_identificacao_interno(item),
        "pavilhao": _formatar_texto_opcional(pavilhao_raw),
        "cela": _formatar_texto_opcional(item.get("cela")),
        "data_reg_br": _formatar_datahora_br(item.get("data_reg")),
    }


def _montar_dataframe_relatorio(agendamentos: list[dict]) -> pd.DataFrame:
    linhas = []
    for idx, item in enumerate(agendamentos, start=1):
        c = _extrair_campos_visualizacao(item)
        linhas.append(
            {
                "ORDEM": idx,
                "ADVOGADO(A)": c["nome_adv"],
                "INTERNO": c["nome_interno"],
                "MÃE/CPF/NASC": c["identificacao"],
                "PAVILHÃO": c["pavilhao"],
                "CELA": c["cela"],
                "DATA CADASTRO": c["data_reg_br"],
            }
        )
    return pd.DataFrame(linhas)


def _gerar_anexo_excel(data_alvo: date, agendamentos: list[dict]) -> tuple[bytes, str, str, str]:
    df = _montar_dataframe_relatorio(agendamentos)
    nome_arquivo = f"relatorio_adv_seguranca_{data_alvo.strftime('%d-%m-%Y')}.xlsx"
    buffer = io.BytesIO()

    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="AGENDAMENTOS")
        ws = writer.sheets["AGENDAMENTOS"]
        for col_idx, col_name in enumerate(df.columns, start=1):
            max_len = max(
                [len(str(col_name))]
                + [len(str(val)) for val in df[col_name].astype(str).tolist()]
            )
            col_letter = ws.cell(row=1, column=col_idx).column_letter
            ws.column_dimensions[col_letter].width = min(max_len + 3, 45)

    buffer.seek(0)
    return (
        buffer.getvalue(),
        nome_arquivo,
        "application",
        "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _gerar_anexo_docx(
    data_alvo: date,
    agendamentos: list[dict],
    agora: datetime | None = None,
) -> tuple[bytes, str, str, str]:
    df = _montar_dataframe_relatorio(agendamentos)
    referencia = agora if agora is not None else _agora_bahia()
    data_br = data_alvo.strftime("%d/%m/%Y")
    qtd = len(agendamentos)
    termo = "agendamento" if qtd == 1 else "agendamentos"
    _, _, msg_status = _avaliar_fechamento_agenda(data_alvo, agora=referencia)

    nome_arquivo = f"relatorio_adv_seguranca_{data_alvo.strftime('%d-%m-%Y')}.docx"
    buffer = io.BytesIO()

    doc = Document()
    section = doc.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = section.page_height, section.page_width
    section.left_margin = Cm(1.0)
    section.right_margin = Cm(1.0)
    section.top_margin = Cm(1.2)
    section.bottom_margin = Cm(1.2)

    titulo = doc.add_heading("RELATÓRIO DE AGENDAMENTO ADVOGADOS - CPFS", level=1)
    for run in titulo.runs:
        run.font.size = Pt(13)

    subtitulo = doc.add_paragraph(
        f"Data: {data_br} | Total: {qtd} {termo} | "
        f"Consultado em: {referencia.strftime('%d/%m/%Y %H:%M')} (Bahia)"
    )
    for run in subtitulo.runs:
        run.font.size = Pt(9.5)

    p_status = doc.add_paragraph(msg_status)
    for run in p_status.runs:
        run.font.size = Pt(9)
        run.bold = True

    tabela = doc.add_table(rows=1, cols=len(df.columns))
    tabela.style = "Table Grid"
    tabela.alignment = WD_TABLE_ALIGNMENT.CENTER

    hdr_cells = tabela.rows[0].cells
    for idx, col_name in enumerate(df.columns):
        hdr_cells[idx].text = str(col_name)
        for p in hdr_cells[idx].paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(8.5)

    for _, row in df.iterrows():
        row_cells = tabela.add_row().cells
        for idx, col_name in enumerate(df.columns):
            row_cells[idx].text = str(row[col_name])
            for p in row_cells[idx].paragraphs:
                for r in p.runs:
                    r.font.size = Pt(8)

    doc.save(buffer)
    buffer.seek(0)
    return (
        buffer.getvalue(),
        nome_arquivo,
        "application",
        "vnd.openxmlformats-officedocument.wordprocessingml.document",
    )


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
        c = _extrair_campos_visualizacao(item)
        linhas_html.append(
            "<tr>"
            f"<td style='text-align:center; font-weight:700;'>{idx}</td>"
            f"<td>{html.escape(c['nome_adv'])}</td>"
            f"<td>{html.escape(c['nome_interno'])}</td>"
            f"<td>{html.escape(c['identificacao'])}</td>"
            f"<td style='text-align:center; white-space:nowrap;'>{html.escape(c['pavilhao'])}</td>"
            f"<td style='text-align:center; white-space:nowrap;'>{html.escape(c['cela'])}</td>"
            f"<td style='text-align:center; white-space:nowrap;'>{html.escape(c['data_reg_br'])}</td>"
            "</tr>"
        )

    return (
        "<div class='saap-relatorio-card'>"
        "<div class='saap-relatorio-header'>"
        "<h3>RELATÓRIO DE AGENDAMENTO ADVOGADOS - CPFS</h3>"
        f"<p>Data: <strong>{html.escape(data_br)}</strong>  |  "
        f"Total: <strong>{qtd} {termo}</strong>  |  "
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
        "RELATÓRIO DE AGENDAMENTO ADVOGADOS - CPFS",
        f"Data: {data_br} | Total: {qtd} {termo} | Consultado em: {gerado_em} (Bahia)",
        f"Status do Prazo: {msg_status}",
        "",
    ]
    linhas_tabela_html = []

    for idx, item in enumerate(agendamentos, start=1):
        c = _extrair_campos_visualizacao(item)

        linhas_texto.extend(
            [
                f"ORDEM {idx} | Advogado(a): {c['nome_adv']} | Interno: {c['nome_interno']}",
                f"   {c['identificacao']} | Pavilhão: {c['pavilhao']} | Cela: {c['cela']} | Data Cadastro: {c['data_reg_br']}",
                "",
            ]
        )

        bg = "#f8fafd" if idx % 2 == 0 else "#ffffff"
        linhas_tabela_html.append(
            f"<tr style='background-color:{bg};'>"
            f"<td style='padding:8px; border:1px solid #d7e0ef; text-align:center; font-weight:700;'>{idx}</td>"
            f"<td style='padding:8px; border:1px solid #d7e0ef;'>{html.escape(c['nome_adv'])}</td>"
            f"<td style='padding:8px; border:1px solid #d7e0ef;'>{html.escape(c['nome_interno'])}</td>"
            f"<td style='padding:8px; border:1px solid #d7e0ef;'>{html.escape(c['identificacao'])}</td>"
            f"<td style='padding:8px; border:1px solid #d7e0ef; text-align:center; white-space:nowrap;'>{html.escape(c['pavilhao'])}</td>"
            f"<td style='padding:8px; border:1px solid #d7e0ef; text-align:center; white-space:nowrap;'>{html.escape(c['cela'])}</td>"
            f"<td style='padding:8px; border:1px solid #d7e0ef; text-align:center; white-space:nowrap;'>{html.escape(c['data_reg_br'])}</td>"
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
        "<div style='max-width:1050px; margin:0 auto;'>"
        "<div style='background-color:#002B7F; color:#ffffff; padding:14px 18px; "
        "border-radius:8px 8px 0 0; border-bottom:4px solid #CE1126;'>"
        "<h3 style='margin:0; font-size:17px; text-transform:uppercase;'>"
        "RELATÓRIO DE AGENDAMENTO ADVOGADOS - CPFS</h3>"
        f"<p style='margin:6px 0 0 0; font-size:13px; color:#e5e7eb;'>"
        f"Data: <strong>{html.escape(data_br)}</strong>  |  "
        f"Total: <strong>{qtd} {termo}</strong>  |  "
        f"Consultado em: {html.escape(gerado_em)} (Bahia)</p>"
        "</div>"
        f"<div style='background-color:{bg_status}; color:{cor_status}; padding:10px 14px; "
        "border-left:1px solid #d7e0ef; border-right:1px solid #d7e0ef; "
        "font-size:12px; font-weight:bold;'>"
        f"{icone_status} {html.escape(msg_status)}"
        "</div>"
        "<div style='border:1px solid #d7e0ef; border-top:none; border-radius:0 0 8px 8px; padding:14px; overflow-x:auto;'>"
        "<table style='width:100%; border-collapse:collapse; font-size:12px;'>"
        "<thead>"
        "<tr style='background-color:#eef3fb; color:#002B7F;'>"
        "<th style='padding:8px; border:1px solid #d7e0ef;'>ORDEM</th>"
        "<th style='padding:8px; border:1px solid #d7e0ef; text-align:left;'>ADVOGADO(A)</th>"
        "<th style='padding:8px; border:1px solid #d7e0ef; text-align:left;'>INTERNO</th>"
        "<th style='padding:8px; border:1px solid #d7e0ef; text-align:left;'>MÃE/CPF/NASC</th>"
        "<th style='padding:8px; border:1px solid #d7e0ef;'>PAVILHÃO</th>"
        "<th style='padding:8px; border:1px solid #d7e0ef;'>CELA</th>"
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
    formato_anexo: str,
) -> tuple[bool, str | None, str | None]:
    if not validar_email(email_destino):
        return False, "Endereço de e-mail de destino inválido.", None

    try:
        usuario_smtp = str(st.secrets.get("GMAIL_USER", "")).strip()
        senha_smtp_raw = str(st.secrets.get("GMAIL_APP_PASSWORD", "")).strip()
        senha_smtp = re.sub(r"\s+", "", senha_smtp_raw)
    except Exception as exc:
        print(f"[ERRO LEITURA SECRETS SMTP SEGURANCA] {exc}")
        return False, "Não foi possível ler as credenciais SMTP em st.secrets.", None

    if not usuario_smtp or not senha_smtp:
        return (
            False,
            "Credenciais SMTP não configuradas ou vazias no st.secrets (GMAIL_USER / GMAIL_APP_PASSWORD).",
            None,
        )

    assunto, corpo_texto, corpo_html = _montar_conteudo_relatorio(data_alvo, agendamentos)

    if formato_anexo == "Excel (.xlsx)":
        anexo_bytes, nome_anexo, maintype, subtype = _gerar_anexo_excel(data_alvo, agendamentos)
    else:
        anexo_bytes, nome_anexo, maintype, subtype = _gerar_anexo_docx(data_alvo, agendamentos)

    msg = EmailMessage()
    msg["From"] = formataddr(("SAAP - Segurança CPFS", usuario_smtp))
    msg["To"] = email_destino
    msg["Subject"] = assunto
    msg.set_content(corpo_texto)
    msg.add_alternative(corpo_html, subtype="html")
    msg.add_attachment(
        anexo_bytes,
        maintype=maintype,
        subtype=subtype,
        filename=nome_anexo,
    )

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(usuario_smtp, senha_smtp)
            server.send_message(msg)
        return True, None, nome_anexo
    except smtplib.SMTPAuthenticationError as exc:
        print(f"[ERRO SMTP AUTH SEGURANCA] {exc}")
        return (
            False,
            "Falha de autenticação no servidor de e-mail (verifique GMAIL_USER e GMAIL_APP_PASSWORD).",
            None,
        )
    except Exception as exc:
        print(f"[ERRO SMTP ENVIO RELATORIO SEGURANCA] {exc}")
        return False, "Falha ao conectar ou enviar pelo servidor de e-mail.", None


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
            st.session_state["seg_adv_aguardando_formato"] = False
            st.session_state.pop("seg_adv_feedback_email", None)
            if novo_estado:
                st.session_state["seg_adv_scroll_target"] = "ancora_form_email_seg"
            else:
                st.session_state["seg_adv_visualizar_ativo"] = False
                st.session_state.pop("seg_adv_visualizar_data", None)
                st.session_state.pop("seg_adv_logar_visualizacao", None)
            st.rerun()

    with col_imprimir:
        st.markdown('<div class="saap-menu-btn-marker"></div>', unsafe_allow_html=True)
        if st.button("IMPRIMIR", key="seg_adv_btn_imprimir", width="stretch"):
            st.session_state["seg_adv_msg_imprimir"] = True
            st.session_state["seg_adv_email_form_aberto"] = False
            st.session_state["seg_adv_aguardando_formato"] = False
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
        st.markdown("<div id='ancora_form_email_seg' style='margin-top: 1.5rem;'></div>", unsafe_allow_html=True)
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
                st.session_state["seg_adv_aguardando_formato"] = False
                st.session_state["seg_adv_scroll_target"] = "ancora_visualizacao_seg"
                st.session_state.pop("seg_adv_feedback_email", None)
                st.rerun()
            elif enviou:
                st.session_state["seg_adv_aguardando_formato"] = True
                st.session_state["seg_adv_data_envio_iso"] = data_relatorio.isoformat()
                st.session_state["seg_adv_scroll_target"] = "ancora_formato_seg"
                st.session_state.pop("seg_adv_feedback_email", None)
                st.rerun()

            if st.session_state.get("seg_adv_aguardando_formato"):
                data_envio_iso = st.session_state.get("seg_adv_data_envio_iso")
                try:
                    data_envio = date.fromisoformat(str(data_envio_iso)) if data_envio_iso else data_relatorio
                except Exception:
                    data_envio = data_relatorio
                data_envio_br = data_envio.strftime("%d/%m/%Y")

                st.markdown("<div id='ancora_formato_seg' style='margin-top: 1rem;'></div>", unsafe_allow_html=True)
                with st.container(border=True):
                    st.markdown(f"**Selecione o tipo de arquivo para anexar ao e-mail ({data_envio_br}):**")
                    formato_escolhido = st.radio(
                        "Formato do anexo",
                        options=["Excel (.xlsx)", "Word (.docx)"],
                        horizontal=True,
                        key="seg_adv_formato_anexo",
                        label_visibility="collapsed",
                    )
                    col_conf, col_canc = st.columns([1, 1])
                    with col_conf:
                        confirmar_envio = st.button(
                            "CONFIRMAR E ENVIAR",
                            key="seg_adv_btn_confirmar_envio",
                            type="primary",
                            width="stretch",
                        )
                    with col_canc:
                        cancelar_envio = st.button(
                            "CANCELAR",
                            key="seg_adv_btn_cancelar_envio",
                            width="stretch",
                        )

                if cancelar_envio:
                    st.session_state["seg_adv_aguardando_formato"] = False
                    st.rerun()

                if confirmar_envio:
                    email_limpo = EMAIL_DESTINO_FIXO
                    if st.session_state.get("seg_adv_visualizar_ativo"):
                        st.session_state["seg_adv_visualizar_data"] = data_envio.isoformat()

                    if supabase is None:
                        st.session_state["seg_adv_feedback_email"] = (
                            "error",
                            "❌ Conexão com o Supabase indisponível no momento.",
                        )
                        st.session_state["seg_adv_aguardando_formato"] = False
                        st.rerun()
                    else:
                        agendamentos, erro_consulta = _buscar_agendamentos_por_data(
                            supabase,
                            data_envio,
                        )
                        if erro_consulta:
                            _registrar_evento_log(
                                supabase,
                                acao="RELATORIO_SEGURANCA_EMAIL_FALHA",
                                resultado="FALHA",
                                info_atual={
                                    "data_agenda": data_envio.isoformat(),
                                    "etapa": "CONSULTA_DB",
                                    "formato": formato_escolhido,
                                },
                                detalhe=erro_consulta,
                            )
                            st.session_state["seg_adv_feedback_email"] = (
                                "error",
                                f"❌ {erro_consulta}",
                            )
                        elif not agendamentos:
                            st.session_state["seg_adv_feedback_email"] = (
                                "info",
                                f"ℹ️ Nenhum agendamento encontrado para **{data_envio_br}**.",
                            )
                        else:
                            ok_envio, erro_envio, nome_anexo = _enviar_email_relatorio(
                                email_destino=email_limpo,
                                data_alvo=data_envio,
                                agendamentos=agendamentos,
                                formato_anexo=formato_escolhido,
                            )
                            qtd = len(agendamentos)
                            termo = "agendamento" if qtd == 1 else "agendamentos"
                            _, lista_completa, _ = _avaliar_fechamento_agenda(data_envio)
                            if ok_envio:
                                _registrar_evento_log(
                                    supabase,
                                    acao="RELATORIO_SEGURANCA_EMAIL_SUCESSO",
                                    resultado="SUCESSO",
                                    info_atual={
                                        "data_agenda": data_envio.isoformat(),
                                        "quantidade": qtd,
                                        "email_destino": email_limpo,
                                        "lista_completa": lista_completa,
                                        "formato": formato_escolhido,
                                        "anexo": nome_anexo,
                                    },
                                    detalhe=f"Relatório com {qtd} {termo} enviado por e-mail com anexo {nome_anexo}",
                                )
                                st.session_state["seg_adv_feedback_email"] = (
                                    "success",
                                    f"✅ Relatório de **{data_envio_br}** ({qtd} {termo}) enviado para **{email_limpo}** com o anexo **{nome_anexo}**.",
                                )
                            else:
                                _registrar_evento_log(
                                    supabase,
                                    acao="RELATORIO_SEGURANCA_EMAIL_FALHA",
                                    resultado="FALHA",
                                    info_atual={
                                        "data_agenda": data_envio.isoformat(),
                                        "quantidade": qtd,
                                        "email_destino": email_limpo,
                                        "lista_completa": lista_completa,
                                        "formato": formato_escolhido,
                                    },
                                    detalhe=erro_envio,
                                )
                                st.session_state["seg_adv_feedback_email"] = (
                                    "error",
                                    f"❌ {erro_envio}",
                                )
                        st.session_state["seg_adv_aguardando_formato"] = False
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
        st.markdown("<div id='ancora_visualizacao_seg'></div>", unsafe_allow_html=True)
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

    scroll_target = st.session_state.pop("seg_adv_scroll_target", None)
    if scroll_target:
        _rolar_para_ancora(scroll_target)