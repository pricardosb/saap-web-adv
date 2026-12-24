# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import html
import importlib
import math
import re
import smtplib
from datetime import date, datetime, time, timedelta, timezone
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
        normalizar_espacos,
        validar_e_formatar_cpf,
        validar_email,
    )
except ModuleNotFoundError as exc:
    if exc.name not in ("rotinas", "rotinas.validacoes"):
        raise
    from validacoes import (
        normalizar_espacos,
        validar_e_formatar_cpf,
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


TABELA_AGENDA = "agenda_adv"
ROTINA_LOG = "acesso_AGENDA_ADV"
COLUNA_ENVIO_EMAIL = "envio_email"
STATUS_ATIVO = "ATIVO"
FUSO_BAHIA = timezone(timedelta(hours=-3))
HORA_LIMITE_AGENDAMENTO = time(16, 30)
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587


def _registrar_evento_log(
    supabase: Client | None,
    acao: str,
    usuario_dict: dict | None,
    *,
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
        u = usuario_dict if isinstance(usuario_dict, dict) else {}
        usuario_log = (
            montar_usuario_log(
                nome=u.get("nome"),
                cpf=u.get("cpf"),
                email=u.get("email"),
                oab=u.get("oab"),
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
            tabela_afetada=TABELA_AGENDA,
            num_reg_alvo=num_reg_alvo,
            campos_alterados=campos_alterados,
            info_ant=info_ant,
            info_atual=info_atual,
            resultado=resultado,
            detalhe=detalhe,
        )
    except Exception as exc_log:
        print(f"[AVISO LOG AGENDA ADV] {exc_log}")


ORIENTACOES_MD = (
    "O acesso aos internos ocorrerá **a partir das 9h**, por **ordem de agendamento**.",
    "Ao encerrar a sessão, você receberá um **e-mail dos agendamentos realizados**.",
    "Ao final do dia, caso haja alguma intercorrência, a segurança enviará um **e-mail de AVISO de suspensão de atendimento**; caso contrário, o atendimento segue pelo **cronograma agendado**.",
    "Doutores, lembramos que o agendamento envolve **recursos humanos** para a sua efetivação; tudo isso está sendo feito para **otimizar o atendimento** dos senhores dentro do ambiente prisional.",
)


def _hoje_bahia() -> date:
    return datetime.now(FUSO_BAHIA).date()


def _obter_filtro_advogado(email_adv: str, nome_adv: str) -> tuple[str, str]:
    if email_adv:
        return "email", email_adv
    return "nome_adv", nome_adv


def _limpar_estado_exclusao_agenda() -> None:
    st.session_state.pop("agenda_excluir_aberto", None)
    st.session_state.pop("agenda_excluir_data_ref", None)
    st.session_state.pop("select_excluir_agendamento", None)


def _limpar_avisos_pos_exclusao() -> None:
    st.session_state.pop("agenda_aviso_pos_exclusao", None)


def _calcular_data_agendamento(agora: datetime | None = None) -> date:
    if agora is None:
        agora = datetime.now(FUSO_BAHIA)
    elif agora.tzinfo is not None:
        agora = agora.astimezone(FUSO_BAHIA)

    # Por padrão, todo agendamento vale para o dia seguinte
    data_alvo = agora.date() + timedelta(days=1)

    # A partir das 16:30 (inclusive), encerra o dia seguinte e avança +1 dia
    if agora.time() >= HORA_LIMITE_AGENDAMENTO:
        data_alvo += timedelta(days=1)

    # Pula dias sem atendimento: sábado (5) e domingo (6) (atendimento de segunda a sexta).
    while data_alvo.weekday() in (5, 6):
        data_alvo += timedelta(days=1)

    return data_alvo


def _calcular_fim_janela_agendamento(agora: datetime | None = None) -> tuple[date, datetime]:
    if agora is None:
        agora = datetime.now(FUSO_BAHIA)
    elif agora.tzinfo is not None:
        agora = agora.astimezone(FUSO_BAHIA)

    data_alvo = _calcular_data_agendamento(agora)
    candidato = datetime.combine(agora.date(), HORA_LIMITE_AGENDAMENTO, tzinfo=FUSO_BAHIA)
    if candidato <= agora:
        candidato += timedelta(days=1)

    for _ in range(7):
        if _calcular_data_agendamento(candidato) > data_alvo:
            return data_alvo, candidato
        candidato += timedelta(days=1)

    return data_alvo, candidato


def _formatar_contagem(total_segundos: int) -> str:
    dias, resto = divmod(max(0, total_segundos), 86400)
    horas, resto = divmod(resto, 3600)
    minutos, segundos = divmod(resto, 60)
    if dias > 0:
        return f"{dias}d {horas:02d}:{minutos:02d}:{segundos:02d}"
    return f"{horas:02d}:{minutos:02d}:{segundos:02d}"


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


def _montar_orientacoes_md() -> str:
    return "📌 **Orientações importantes:**\n\n" + "\n".join(
        f"- {item}" for item in ORIENTACOES_MD
    )


def _formatar_orientacao_html(texto_md: str) -> str:
    texto_escapado = html.escape(texto_md)
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", texto_escapado)


def _formatar_opcao_exclusao(item: dict) -> str:
    num_reg = item.get("num_reg")
    interno = str(item.get("nome_interno") or "-")
    data_br = _formatar_data_br(item.get("data_agenda"))
    cpf = str(item.get("cpf") or "").strip()
    detalhe_cpf = f" | CPF: {cpf}" if cpf and cpf != "-" else ""
    return f"Nº {num_reg} — {interno} ({data_br}){detalhe_cpf}"


def _ler_credenciais_smtp() -> tuple[str, str, str | None]:
    try:
        usuario_smtp = str(st.secrets.get("GMAIL_USER", "")).strip()
        senha_smtp_raw = str(st.secrets.get("GMAIL_APP_PASSWORD", "")).strip()
        senha_smtp = re.sub(r"\s+", "", senha_smtp_raw)
    except Exception as exc:
        print(f"[ERRO LEITURA SECRETS SMTP] {exc}")
        return "", "", "Não foi possível ler as credenciais SMTP em st.secrets."

    if not usuario_smtp or not senha_smtp:
        return (
            "",
            "",
            "Credenciais SMTP não configuradas ou vazias no st.secrets (GMAIL_USER / GMAIL_APP_PASSWORD).",
        )
    return usuario_smtp, senha_smtp, None


def _enviar_email_resumo_agendamentos(
    email_destino: str,
    nome_adv: str,
    oab: str,
    agendamentos: list[dict],
) -> tuple[bool, str | None]:
    if not validar_email(email_destino):
        return False, "Endereço de e-mail de destino inválido."

    usuario_smtp, senha_smtp, erro_cred = _ler_credenciais_smtp()
    if erro_cred:
        return False, erro_cred

    qtd = len(agendamentos)
    nome_adv_limpo = normalizar_espacos(nome_adv)
    oab_limpa = normalizar_espacos(oab)
    sufixo_oab_txt = f" (OAB: {oab_limpa})" if oab_limpa else ""
    sufixo_oab_html = f" (OAB: {html.escape(oab_limpa)})" if oab_limpa else ""
    termo_registro = "registro" if qtd == 1 else "registros"
    assunto = f"Resumo de Agendamento(s) de Entrevista ({qtd} {termo_registro})"

    linhas_texto = [
        f"Prezado(a) Dr(a). {nome_adv_limpo}{sufixo_oab_txt},",
        "",
        f"Segue o resumo do(s) {qtd} agendamento(s) registrado(s) em sua sessão:",
        "",
    ]
    cards_html = []

    for idx, item in enumerate(agendamentos, start=1):
        num_reg = str(item.get("num_reg")) if item.get("num_reg") is not None else "-"
        data_agenda_br = _formatar_data_br(item.get("data_agenda"))
        interno = str(item.get("nome_interno") or "-")
        mae_bruta = str(item.get("mae") or "").strip()
        mae = mae_bruta if mae_bruta and mae_bruta != "-" else ""
        data_nasc_raw = str(item.get("data_nasc") or "").strip()
        data_nasc_br = _formatar_data_br(data_nasc_raw) if data_nasc_raw else ""
        if data_nasc_br == "-":
            data_nasc_br = ""
        cpf_bruto = str(item.get("cpf") or "").strip()
        cpf = cpf_bruto if cpf_bruto and cpf_bruto != "-" else ""
        data_reg_br = _formatar_datahora_br(item.get("data_reg"))

        campos_opcionais = []
        if mae:
            campos_opcionais.append(("Mãe", mae))
        if data_nasc_br:
            campos_opcionais.append(("Nascimento", data_nasc_br))
        if cpf:
            campos_opcionais.append(("CPF", cpf))

        linhas_texto.extend(
            [
                f"Agendamento {idx} (Nº {num_reg})",
                f"  - Data do Agendamento: {data_agenda_br}",
                f"  - Interno: {interno}",
            ]
        )
        for rotulo, valor in campos_opcionais:
            linhas_texto.append(f"  - {rotulo}: {valor}")
        linhas_texto.extend(
            [
                f"  - Registrado em: {data_reg_br}",
                "",
            ]
        )

        linhas_html_card = [
            f"<strong>Data do Agendamento:</strong> {html.escape(data_agenda_br)}",
            f"<strong>Interno:</strong> {html.escape(interno)}",
        ]
        for rotulo, valor in campos_opcionais:
            linhas_html_card.append(
                f"<strong>{html.escape(rotulo)}:</strong> {html.escape(valor)}"
            )
        linhas_html_card.append(
            f"<strong>Registrado em:</strong> {html.escape(data_reg_br)}"
        )
        detalhes_html = "<br>".join(linhas_html_card)

        cards_html.append(
            "<div style='border:1px solid #d7e0ef; border-radius:8px; padding:12px 14px; "
            "margin-bottom:12px; background-color:#f8fafd;'>"
            f"<div style='font-weight:bold; color:#002B7F; margin-bottom:6px;'>"
            f"Agendamento {idx} — Nº {html.escape(num_reg)}"
            "</div>"
            "<div style='font-size:14px; line-height:1.6; color:#1f2937;'>"
            f"{detalhes_html}"
            "</div>"
            "</div>"
        )

    linhas_texto.append("Orientações importantes:")
    for item_md in ORIENTACOES_MD:
        linhas_texto.append(f"- {item_md.replace('**', '')}")

    orientacoes_html = "".join(
        f"<li style='margin-bottom:6px;'>{_formatar_orientacao_html(item_md)}</li>"
        for item_md in ORIENTACOES_MD
    )

    corpo_html = (
        "<!DOCTYPE html>"
        "<html lang='pt-BR'>"
        "<head><meta charset='UTF-8'></head>"
        "<body style='font-family:Arial,sans-serif; color:#1f2937; margin:0; padding:16px;'>"
        "<div style='max-width:640px; margin:0 auto;'>"
        "<div style='background-color:#002B7F; color:#ffffff; padding:14px 18px; border-radius:8px 8px 0 0;'>"
        "<h2 style='margin:0; font-size:18px;'>📅 Resumo de Agendamento(s) — Internos</h2>"
        "</div>"
        "<div style='border:1px solid #d7e0ef; border-top:none; border-radius:0 0 8px 8px; padding:18px;'>"
        f"<p style='margin-top:0;'>Prezado(a) <strong>Dr(a). {html.escape(nome_adv_limpo)}</strong>{sufixo_oab_html},</p>"
        f"<p>Segue o resumo do(s) <strong>{qtd}</strong> agendamento(s) registrado(s) em sua sessão:</p>"
        f"{''.join(cards_html)}"
        "<div style='background-color:#eef3fb; border-left:4px solid #002B7F; padding:12px 16px; "
        "border-radius:4px; margin-top:16px;'>"
        "<p style='margin:0 0 8px 0; font-weight:bold; color:#002B7F;'>📌 Orientações importantes:</p>"
        f"<ul style='margin:0; padding-left:20px; font-size:14px; line-height:1.5;'>{orientacoes_html}</ul>"
        "</div>"
        "</div>"
        "</div>"
        "</body></html>"
    )

    msg = EmailMessage()
    msg["From"] = formataddr(("SAAP - Agendamento Advocacia", usuario_smtp))
    msg["To"] = email_destino
    msg["Subject"] = assunto
    msg.set_content("\n".join(linhas_texto))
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
        print(f"[ERRO SMTP AUTH] {exc}")
        return False, "Falha de autenticação no servidor de e-mail (verifique GMAIL_USER e GMAIL_APP_PASSWORD)."
    except Exception as exc:
        print(f"[ERRO SMTP ENVIO RESUMO] {exc}")
        return False, "Falha ao conectar ou enviar pelo servidor de e-mail."


def _enviar_email_cancelamento_agendamento(
    email_destino: str,
    nome_adv: str,
    oab: str,
    agendamento: dict,
    data_cancelamento_br: str,
    fim_janela_br: str,
) -> tuple[bool, str | None]:
    if not validar_email(email_destino):
        return False, "Endereço de e-mail de destino inválido."

    usuario_smtp, senha_smtp, erro_cred = _ler_credenciais_smtp()
    if erro_cred:
        return False, erro_cred

    nome_adv_limpo = normalizar_espacos(nome_adv)
    oab_limpa = normalizar_espacos(oab)
    sufixo_oab_txt = f" (OAB: {oab_limpa})" if oab_limpa else ""
    sufixo_oab_html = f" (OAB: {html.escape(oab_limpa)})" if oab_limpa else ""

    num_reg = str(agendamento.get("num_reg")) if agendamento.get("num_reg") is not None else "-"
    data_agenda_br = _formatar_data_br(agendamento.get("data_agenda"))
    interno = str(agendamento.get("nome_interno") or "-")
    mae_bruta = str(agendamento.get("mae") or "").strip()
    mae = mae_bruta if mae_bruta and mae_bruta != "-" else ""
    data_nasc_raw = str(agendamento.get("data_nasc") or "").strip()
    data_nasc_br = _formatar_data_br(data_nasc_raw) if data_nasc_raw else ""
    if data_nasc_br == "-":
        data_nasc_br = ""
    cpf_bruto = str(agendamento.get("cpf") or "").strip()
    cpf = cpf_bruto if cpf_bruto and cpf_bruto != "-" else ""
    data_reg_br = _formatar_datahora_br(agendamento.get("data_reg"))

    assunto = f"Cancelamento de Agendamento de Entrevista (Nº {num_reg} — {data_agenda_br})"

    campos_opcionais = []
    if mae:
        campos_opcionais.append(("Mãe", mae))
    if data_nasc_br:
        campos_opcionais.append(("Nascimento", data_nasc_br))
    if cpf:
        campos_opcionais.append(("CPF", cpf))

    linhas_texto = [
        f"Prezado(a) Dr(a). {nome_adv_limpo}{sufixo_oab_txt},",
        "",
        f"Confirmamos o cancelamento do agendamento Nº {num_reg}, realizado dentro do prazo previsto:",
        "",
        f"  - Data do Agendamento: {data_agenda_br}",
        f"  - Interno: {interno}",
    ]
    for rotulo, valor in campos_opcionais:
        linhas_texto.append(f"  - {rotulo}: {valor}")
    linhas_texto.extend(
        [
            f"  - Registrado originalmente em: {data_reg_br}",
            f"  - Cancelado em: {data_cancelamento_br} (horário da Bahia)",
            "",
            f"Caso o cancelamento tenha ocorrido por engano, um novo agendamento para {data_agenda_br} "
            f"pode ser feito até {fim_janela_br} (horário da Bahia).",
        ]
    )

    linhas_html_card = [
        f"<strong>Data do Agendamento:</strong> {html.escape(data_agenda_br)}",
        f"<strong>Interno:</strong> {html.escape(interno)}",
    ]
    for rotulo, valor in campos_opcionais:
        linhas_html_card.append(
            f"<strong>{html.escape(rotulo)}:</strong> {html.escape(valor)}"
        )
    linhas_html_card.append(
        f"<strong>Registrado originalmente em:</strong> {html.escape(data_reg_br)}"
    )
    linhas_html_card.append(
        f"<strong>Cancelado em:</strong> {html.escape(data_cancelamento_br)} (horário da Bahia)"
    )
    detalhes_html = "<br>".join(linhas_html_card)

    corpo_html = (
        "<!DOCTYPE html>"
        "<html lang='pt-BR'>"
        "<head><meta charset='UTF-8'></head>"
        "<body style='font-family:Arial,sans-serif; color:#1f2937; margin:0; padding:16px;'>"
        "<div style='max-width:640px; margin:0 auto;'>"
        "<div style='background-color:#991B1B; color:#ffffff; padding:14px 18px; border-radius:8px 8px 0 0;'>"
        "<h2 style='margin:0; font-size:18px;'>🗑️ Cancelamento de Agendamento — Internos</h2>"
        "</div>"
        "<div style='border:1px solid #e5d5d5; border-top:none; border-radius:0 0 8px 8px; padding:18px;'>"
        f"<p style='margin-top:0;'>Prezado(a) <strong>Dr(a). {html.escape(nome_adv_limpo)}</strong>{sufixo_oab_html},</p>"
        "<p>Confirmamos o <strong>cancelamento</strong> do agendamento abaixo, solicitado dentro do prazo previsto:</p>"
        "<div style='border:1px solid #f0caca; border-radius:8px; padding:12px 14px; "
        "margin-bottom:12px; background-color:#fef7f7;'>"
        f"<div style='font-weight:bold; color:#991B1B; margin-bottom:6px;'>"
        f"Agendamento Cancelado — Nº {html.escape(num_reg)}"
        "</div>"
        "<div style='font-size:14px; line-height:1.6; color:#1f2937;'>"
        f"{detalhes_html}"
        "</div>"
        "</div>"
        "<div style='background-color:#eef3fb; border-left:4px solid #002B7F; padding:12px 16px; "
        "border-radius:4px; margin-top:16px; font-size:14px; line-height:1.5;'>"
        f"Caso o cancelamento tenha ocorrido por engano, um novo agendamento para "
        f"<strong>{html.escape(data_agenda_br)}</strong> pode ser registrado até "
        f"<strong>{html.escape(fim_janela_br)}</strong> (horário da Bahia)."
        "</div>"
        "</div>"
        "</div>"
        "</body></html>"
    )

    msg = EmailMessage()
    msg["From"] = formataddr(("SAAP - Agendamento Advocacia", usuario_smtp))
    msg["To"] = email_destino
    msg["Subject"] = assunto
    msg.set_content("\n".join(linhas_texto))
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
        print(f"[ERRO SMTP AUTH CANCELAMENTO] {exc}")
        return False, "Falha de autenticação no servidor de e-mail (verifique GMAIL_USER e GMAIL_APP_PASSWORD)."
    except Exception as exc:
        print(f"[ERRO SMTP ENVIO CANCELAMENTO] {exc}")
        return False, "Falha ao conectar ou enviar pelo servidor de e-mail."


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


def _checar_duplicidade_agendamento(
    supabase: Client,
    data_agenda_iso: str,
    nome_interno_limpo: str,
    campo_filtro: str,
    valor_filtro: str,
) -> tuple[bool, bool]:
    try:
        res_dup = (
            supabase.table(TABELA_AGENDA)
            .select("num_reg")
            .eq("data_agenda", data_agenda_iso)
            .eq("nome_interno", nome_interno_limpo)
            .eq(campo_filtro, valor_filtro)
            .limit(1)
            .execute()
        )
        return True, bool(res_dup.data)
    except Exception as exc:
        print(f"[ERRO SUPABASE AGENDA CHECK DUPLICIDADE] {exc}")
        return False, False


def _encerrar_sessao(supabase_client: Client | None, usuario: dict) -> None:
    nome_adv_sessao = normalizar_espacos(usuario.get("nome"))
    oab_sessao = normalizar_espacos(usuario.get("oab"))
    email_adv_sessao = str(usuario.get("email") or "").strip().lower()
    campo_filtro, valor_filtro = _obter_filtro_advogado(email_adv_sessao, nome_adv_sessao)

    if not valor_filtro:
        st.error("❌ Não foi possível identificar o advogado(a) da sessão. A sessão não foi encerrada.")
        return

    supabase = supabase_client if supabase_client is not None else obter_supabase()
    if not supabase:
        st.error("❌ Não foi possível verificar os agendamentos pendentes antes de encerrar a sessão.")
        return

    with st.spinner("Verificando agendamentos e encerrando a sessão..."):
        try:
            res_pendentes = (
                supabase.table(TABELA_AGENDA)
                .select(
                    f"num_reg, data_agenda, nome_adv, email, nome_interno, mae, data_nasc, cpf, data_reg, {COLUNA_ENVIO_EMAIL}"
                )
                .eq(campo_filtro, valor_filtro)
                .eq(COLUNA_ENVIO_EMAIL, False)
                .order("data_agenda", desc=False)
                .order("num_reg", desc=False)
                .execute()
            )
            pendentes = res_pendentes.data or []
        except Exception as exc:
            print(f"[ERRO SUPABASE AGENDA SELECT PENDENTES] {exc}")
            st.error("❌ Não foi possível verificar os agendamentos pendentes antes de encerrar a sessão. Tente novamente.")
            return

        if pendentes:
            ids_pendentes = [item["num_reg"] for item in pendentes if item.get("num_reg") is not None]
            email_destino = email_adv_sessao
            if not email_destino:
                for item in pendentes:
                    candidato_email = str(item.get("email") or "").strip().lower()
                    if candidato_email:
                        email_destino = candidato_email
                        break

            if not email_destino or not validar_email(email_destino):
                _registrar_evento_log(
                    supabase,
                    acao="RESUMO_AGENDA_EMAIL_INVALIDO",
                    usuario_dict=usuario,
                    info_atual={"qtd_pendentes": len(pendentes), "ids_pendentes": ids_pendentes},
                    resultado="FALHA",
                    detalhe="Agendamentos pendentes sem e-mail válido; sessão mantida aberta",
                )
                st.error(
                    "❌ Existem agendamentos pendentes de envio, mas nenhum e-mail válido foi encontrado "
                    "para o advogado(a). A sessão não foi encerrada."
                )
                return

            enviado_ok, erro_email = _enviar_email_resumo_agendamentos(
                email_destino=email_destino,
                nome_adv=nome_adv_sessao,
                oab=oab_sessao,
                agendamentos=pendentes,
            )
            if not enviado_ok:
                _registrar_evento_log(
                    supabase,
                    acao="RESUMO_AGENDA_EMAIL_FALHA",
                    usuario_dict=usuario,
                    info_atual={"qtd_pendentes": len(pendentes), "ids_pendentes": ids_pendentes},
                    resultado="FALHA",
                    detalhe="Falha ao enviar e-mail de resumo dos agendamentos; sessão mantida aberta",
                )
                st.error(
                    f"❌ Não foi possível enviar o e-mail dos agendamentos: {erro_email} "
                    "A sessão não foi encerrada para que você possa tentar novamente."
                )
                return

            if ids_pendentes:
                try:
                    res_update = (
                        supabase.table(TABELA_AGENDA)
                        .update({COLUNA_ENVIO_EMAIL: True})
                        .in_("num_reg", ids_pendentes)
                        .eq(campo_filtro, valor_filtro)
                        .eq(COLUNA_ENVIO_EMAIL, False)
                        .execute()
                    )
                    ids_atualizados = {
                        row.get("num_reg")
                        for row in (res_update.data or [])
                        if row.get("num_reg") is not None
                    }
                    if not set(ids_pendentes).issubset(ids_atualizados):
                        print(
                            "[AVISO SUPABASE AGENDA UPDATE ENVIO] "
                            f"Esperados={ids_pendentes} Atualizados={sorted(ids_atualizados)}"
                        )
                        _registrar_evento_log(
                            supabase,
                            acao="RESUMO_AGENDA_MARCACAO_FALHA",
                            usuario_dict=usuario,
                            info_atual={
                                "esperados": ids_pendentes,
                                "atualizados": sorted(ids_atualizados),
                            },
                            resultado="FALHA",
                            detalhe="E-mail enviado, mas confirmação envio_email=True ficou incompleta",
                        )
                        st.warning(
                            "⚠️ O e-mail dos agendamentos foi enviado, mas não foi possível confirmar "
                            "a marcação de todos os registros como enviados no banco de dados. "
                            "Contate o administrador antes de tentar novamente."
                        )
                        return
                except Exception as exc:
                    print(f"[ERRO SUPABASE AGENDA UPDATE ENVIO] {exc}")
                    _registrar_evento_log(
                        supabase,
                        acao="RESUMO_AGENDA_MARCACAO_FALHA",
                        usuario_dict=usuario,
                        info_atual={"ids_pendentes": ids_pendentes},
                        resultado="FALHA",
                        detalhe=f"E-mail enviado, mas erro ao atualizar envio_email ({type(exc).__name__})",
                    )
                    st.warning(
                        "⚠️ O e-mail dos agendamentos foi enviado, mas houve falha ao marcar os registros "
                        "como enviados no banco de dados. Contate o administrador antes de tentar novamente."
                    )
                    return

            qtd = len(pendentes)
            palavra = "agendamento" if qtd == 1 else "agendamentos"
            _registrar_evento_log(
                supabase,
                acao="RESUMO_AGENDA_ENVIADO",
                usuario_dict=usuario,
                campos_alterados=[COLUNA_ENVIO_EMAIL],
                info_ant={COLUNA_ENVIO_EMAIL: False, "ids_pendentes": ids_pendentes},
                info_atual={
                    COLUNA_ENVIO_EMAIL: True,
                    "ids_pendentes": ids_pendentes,
                    "qtd": qtd,
                },
                resultado="SUCESSO",
                detalhe=f"Resumo com {qtd} {palavra} enviado e sessão encerrada",
            )
            mensagem_toast = f"Resumo com {qtd} {palavra} enviado para {email_destino}. Sessão encerrada com segurança."
            icone_toast = "📧"
        else:
            _registrar_evento_log(
                supabase,
                acao="SESSAO_ENCERRADA",
                usuario_dict=usuario,
                resultado="SUCESSO",
                detalhe="Sessão encerrada sem agendamentos pendentes de envio de e-mail",
            )
            mensagem_toast = "Sessão encerrada com segurança."
            icone_toast = "🔒"

    st.session_state.pop("usuario_logado", None)
    st.session_state.pop("ultimo_agendamento", None)
    st.session_state.pop("agenda_data_exibida", None)
    _limpar_estado_exclusao_agenda()
    _limpar_avisos_pos_exclusao()
    st.session_state["pagina"] = "menu"
    st.query_params.clear()
    st.toast(mensagem_toast, icon=icone_toast)
    st.rerun()


def encerrar_sessao_adv(
    supabase_client: Client | None = None,
    usuario: dict | None = None,
) -> None:
    """Função pública para encerramento seguro de sessão (ex.: a partir do menu em app.py)."""
    usuario_alvo = usuario if usuario is not None else st.session_state.get("usuario_logado")
    if not usuario_alvo:
        st.session_state.pop("usuario_logado", None)
        st.session_state.pop("ultimo_agendamento", None)
        st.session_state.pop("agenda_data_exibida", None)
        _limpar_estado_exclusao_agenda()
        _limpar_avisos_pos_exclusao()
        st.session_state["pagina"] = "menu"
        st.query_params.clear()
        st.toast("Sessão encerrada com segurança.", icon="🔒")
        st.rerun()
        return
    _encerrar_sessao(supabase_client, usuario_alvo)


@st.fragment(run_every=1)
def _render_contador_agendamento(data_referencia_iso: str) -> None:
    agora = datetime.now(FUSO_BAHIA)
    data_alvo_atual, fim_janela = _calcular_fim_janela_agendamento(agora)
    restante_seg = max(0, int(math.ceil((fim_janela - agora).total_seconds())))

    tempo_fmt = _formatar_contagem(restante_seg)
    data_alvo_br = data_alvo_atual.strftime("%d/%m/%Y")
    fim_janela_br = fim_janela.strftime("%d/%m/%Y às %H:%M")

    if data_alvo_atual.isoformat() != data_referencia_iso:
        st.warning(
            f"⏰ **O horário limite das 16:30 foi atingido!** "
            f"Novos agendamentos confirmados agora serão registrados para **{data_alvo_br}**.\n\n"
            f"⏳ Próximo encerramento em **{tempo_fmt}** ({fim_janela_br} — horário da Bahia)."
        )
    elif restante_seg <= 3600:
        st.warning(
            f"⏳ **Agendamento para {data_alvo_br}:** encerra em **{tempo_fmt}** "
            f"(limite em {fim_janela_br} — horário da Bahia)."
        )
    else:
        st.info(
            f"⏳ **Agendamento para {data_alvo_br}:** encerra em **{tempo_fmt}** "
            f"(limite em {fim_janela_br} — horário da Bahia)."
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

            function atualizarPlaceholderData() {
                const camposData = doc.querySelectorAll('[data-testid="stDateInput"]');
                camposData.forEach(container => {
                    const label = container.querySelector('label');
                    const input = container.querySelector('input');
                    if (!input) return;

                    const textoLabel = (label ? label.textContent : '').toLowerCase();
                    const ariaLabel = (input.getAttribute('aria-label') || '').toLowerCase();
                    if (!textoLabel.includes('data de nascimento') && !ariaLabel.includes('data de nascimento')) return;

                    const placeholderAtual = input.getAttribute('placeholder') || '';
                    if (placeholderAtual.toUpperCase() === 'DD/MM/YYYY') {
                        input.setAttribute('placeholder', 'DD/MM/AAAA');
                    }
                });
            }

            atualizarPlaceholderData();

            if (!doc._datePlaceholderObserverBound) {
                doc._datePlaceholderObserverBound = true;
                const observer = new MutationObserver(() => {
                    atualizarPlaceholderData();
                });
                observer.observe(doc.body, {
                    childList: true,
                    subtree: true,
                    attributes: true,
                    attributeFilter: ['placeholder'],
                });
            }

            if (doc._enterAgendaFormBound) return;
            doc._enterAgendaFormBound = true;

            function ehFormAgenda(form) {
                if (!form) return false;
                if (form.querySelector('.saap-form-agenda-marker')) return true;
                const btn = form.querySelector('[data-testid="stFormSubmitButton"] button');
                const textoBtn = (btn ? btn.textContent : '').toLowerCase();
                return textoBtn.includes('confirmar agendamento');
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
                if (!ehFormAgenda(form)) return;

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


def render_agendamento_adv(supabase_client: Client | None = None) -> None:
    usuario = st.session_state.get("usuario_logado")

    if usuario:
        status_sessao = str(usuario.get("status") or "").strip().upper()
        if status_sessao != STATUS_ATIVO:
            usuario = None
            st.session_state.pop("usuario_logado", None)

    if not usuario:
        st.session_state.pop("ultimo_agendamento", None)
        st.session_state.pop("agenda_data_exibida", None)
        _limpar_estado_exclusao_agenda()
        _limpar_avisos_pos_exclusao()
        modulo_login, erro_login = _carregar_modulo_login()
        fn_login = getattr(modulo_login, "render_tela_login", None) if modulo_login else None
        if callable(fn_login):
            try:
                fn_login("Agendamento de Entrevista", supabase_client)
            except TypeError:
                fn_login("Agendamento de Entrevista")
        else:
            st.error(f"❌ Não foi possível carregar o módulo de login: {erro_login}")
        return

    nome_adv_sessao = normalizar_espacos(usuario.get("nome"))
    oab_sessao = normalizar_espacos(usuario.get("oab"))
    email_adv_sessao = str(usuario.get("email") or "").strip().lower()
    campo_filtro, valor_filtro = _obter_filtro_advogado(email_adv_sessao, nome_adv_sessao)

    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>📅 Agendamento de Entrevista — Internos</h2>",
        unsafe_allow_html=True,
    )

    detalhes_adv = []
    if oab_sessao:
        detalhes_adv.append(f"OAB: {html.escape(oab_sessao)}")
    if email_adv_sessao:
        detalhes_adv.append(f"E-mail: {html.escape(email_adv_sessao)}")
    sufixo_adv = f" ({' | '.join(detalhes_adv)})" if detalhes_adv else ""
    nome_adv_html = html.escape(nome_adv_sessao)
    st.markdown(
        "<p style='text-align: center; font-size: 1.1rem; line-height: 1.5; "
        "margin: 0 0 1.1rem 0; padding: 0 0.5rem; color: inherit;'>"
        f"Advogado(a) autenticado(a): <strong>Dr(a). {nome_adv_html}</strong>{sufixo_adv}"
        "</p>",
        unsafe_allow_html=True,
    )

    ultimo_agendamento = st.session_state.get("ultimo_agendamento")
    if ultimo_agendamento:
        if ultimo_agendamento.get("data_anterior"):
            st.warning(
                f"⏰ O horário limite das 16:30 foi atingido durante o preenchimento. "
                f"A data do agendamento foi ajustada de **{ultimo_agendamento['data_anterior']}** "
                f"para **{ultimo_agendamento['data_agenda']}**."
            )
        st.success(
            "✅ **Agendamento efetuado com sucesso!**\n\n"
            f"- **Data:** {ultimo_agendamento['data_agenda']}\n"
            f"- **Advogado(a):** {ultimo_agendamento['nome_adv']}\n"
            f"- **Interno:** {ultimo_agendamento['nome_interno']}\n"
            f"- **Mãe:** {ultimo_agendamento.get('mae', '-')}\n"
            f"- **Nascimento:** {ultimo_agendamento.get('data_nasc', '-')}\n"
            f"- **CPF:** {ultimo_agendamento.get('cpf', '-')}"
        )
        st.info(_montar_orientacoes_md())
        col_novo, col_encerrar = st.columns(2, gap="small")
        with col_novo:
            if st.button("📅 Novo Agendamento", key="btn_novo_agendamento", width="stretch"):
                st.session_state.pop("ultimo_agendamento", None)
                st.session_state.pop("agenda_data_exibida", None)
                _limpar_estado_exclusao_agenda()
                _limpar_avisos_pos_exclusao()
                st.rerun()
        with col_encerrar:
            if st.button("🔒 Encerrar Sessão", key="btn_encerrar_sessao_pos_agenda", width="stretch"):
                _encerrar_sessao(supabase_client, usuario)
        return

    agora_render = datetime.now(FUSO_BAHIA)
    hoje_ba = agora_render.date()
    data_agenda_calculada, fim_janela_agenda = _calcular_fim_janela_agendamento(agora_render)
    data_agenda_iso = data_agenda_calculada.isoformat()
    data_agenda_br = data_agenda_calculada.strftime("%d/%m/%Y")
    fim_janela_br = fim_janela_agenda.strftime("%d/%m/%Y às %H:%M")
    data_exibida_anterior = st.session_state.get("agenda_data_exibida")

    _render_contador_agendamento(data_agenda_iso)

    with st.form("form_agenda_adv", clear_on_submit=False):
        st.markdown('<div class="saap-form-agenda-marker" style="display:none;"></div>', unsafe_allow_html=True)
        st.caption(
            "Informe o **Nome do Interno** e pelo menos um dos seguintes dados: "
            "**Nome da Mãe**, **Data de Nascimento** ou **CPF**."
        )
        # Linha 1 (travados): Data do Agendamento | Nome do Advogado
        row1_col1, row1_col2 = st.columns(2, gap="small")
        with row1_col1:
            st.date_input(
                "Data do Agendamento *",
                value=data_agenda_calculada,
                format="DD/MM/YYYY",
                disabled=True,
                key=f"data_agenda_travada_{data_agenda_iso}",
            )
        with row1_col2:
            st.text_input(
                "Nome do Advogado *",
                value=nome_adv_sessao,
                disabled=True,
                key=f"nome_adv_travado_{nome_adv_sessao}",
            )

        # Linha 2: Nome do Interno | Nome da Mãe
        row2_col1, row2_col2 = st.columns(2, gap="small")
        with row2_col1:
            nome_interno = st.text_input(
                "Nome do Interno *",
                placeholder="Nome completo do interno",
            )
        with row2_col2:
            mae = st.text_input(
                "Nome da Mãe",
                placeholder="Nome completo da mãe",
            )

        # Linha 3: Data de Nascimento | CPF
        row3_col1, row3_col2 = st.columns(2, gap="small")
        with row3_col1:
            data_nasc = st.date_input(
                "Data de Nascimento",
                value=None,
                min_value=date(1900, 1, 1),
                max_value=hoje_ba,
                format="DD/MM/YYYY",
            )
        with row3_col2:
            cpf = st.text_input(
                "CPF",
                placeholder="000.000.000-00",
                max_chars=14,
            )

        # Linha 4: Ações do formulário
        btn_col1, btn_col2 = st.columns(2, gap="small")
        with btn_col1:
            enviado = st.form_submit_button("Confirmar Agendamento", width="stretch")
        with btn_col2:
            encerrar_no_form = st.form_submit_button("🔒 Encerrar Sessão", width="stretch")

    _ativar_enter_proximo_campo()

    supabase = supabase_client if supabase_client is not None else obter_supabase()

    if encerrar_no_form:
        _encerrar_sessao(supabase, usuario)
    elif enviado:
        data_agenda_final = _calcular_data_agendamento()
        st.session_state["agenda_data_exibida"] = data_agenda_final.isoformat()
        nome_adv_limpo = nome_adv_sessao
        nome_interno_limpo = normalizar_espacos(nome_interno).upper()
        mae_limpo = normalizar_espacos(mae).upper()
        cpf_digitado = cpf.strip()
        cpf_limpo, erro_cpf = validar_e_formatar_cpf(cpf_digitado)

        erros = []
        if not data_agenda_final:
            erros.append("O campo **Data do Agendamento** é obrigatório.")
        if not nome_adv_limpo:
            erros.append("O campo **Nome do Advogado** é obrigatório.")
        if not nome_interno_limpo:
            erros.append("O campo **Nome do Interno** é obrigatório.")
        if erro_cpf:
            erros.append(erro_cpf)
        if not (mae_limpo or data_nasc or cpf_digitado):
            erros.append(
                "Informe pelo menos um dos campos: **Nome da Mãe**, **Data de Nascimento** ou **CPF**."
            )

        if erros:
            st.warning(
                "⚠️ **Corrija as pendências abaixo antes de salvar:**\n\n"
                + "\n".join(f"- {erro}" for erro in erros)
            )
        elif not supabase:
            st.error("❌ Cliente do Supabase indisponível.")
        elif not valor_filtro:
            st.error("❌ Não foi possível identificar o advogado(a) da sessão.")
        else:
            consulta_ok, ja_existe = _checar_duplicidade_agendamento(
                supabase=supabase,
                data_agenda_iso=data_agenda_final.isoformat(),
                nome_interno_limpo=nome_interno_limpo,
                campo_filtro=campo_filtro,
                valor_filtro=valor_filtro,
            )
            if not consulta_ok:
                st.error(
                    "❌ Não foi possível verificar agendamentos duplicados no Supabase. Tente novamente."
                )
            elif ja_existe:
                _registrar_evento_log(
                    supabase,
                    acao="AGENDAMENTO_DUPLICADO",
                    usuario_dict=usuario,
                    info_atual={
                        "data_agenda": data_agenda_final.isoformat(),
                        "nome_interno": nome_interno_limpo,
                    },
                    resultado="BLOQUEADO",
                    detalhe="Tentativa de agendamento duplicado para o mesmo interno na mesma data",
                )
                st.warning(
                    f"⚠️ Já existe um agendamento registrado para **{nome_interno_limpo}** "
                    f"na data **{data_agenda_final.strftime('%d/%m/%Y')}**."
                )
            else:
                payload = {
                    "data_agenda": data_agenda_final.isoformat(),
                    "nome_adv": nome_adv_limpo,
                    "email": email_adv_sessao or None,
                    "nome_interno": nome_interno_limpo,
                    "mae": mae_limpo or None,
                    "data_nasc": data_nasc.isoformat() if data_nasc else None,
                    "cpf": cpf_limpo or None,
                    COLUNA_ENVIO_EMAIL: False,
                    "data_reg": datetime.now(timezone.utc).isoformat(),
                }

                try:
                    res_ins = supabase.table(TABELA_AGENDA).insert(payload).execute()
                    num_reg_agenda = None
                    if res_ins.data and isinstance(res_ins.data, list) and len(res_ins.data) > 0:
                        num_reg_agenda = res_ins.data[0].get("num_reg")

                    detalhe_ag = "Agendamento de entrevista registrado"
                    if (
                        data_exibida_anterior
                        and data_exibida_anterior != data_agenda_final.isoformat()
                    ):
                        detalhe_ag += (
                            f" | Data ajustada após 16:30 de {data_exibida_anterior} "
                            f"para {data_agenda_final.isoformat()}"
                        )

                    _registrar_evento_log(
                        supabase,
                        acao="AGENDAMENTO_ADV",
                        usuario_dict=usuario,
                        num_reg_alvo=num_reg_agenda,
                        campos_alterados=list(payload.keys()),
                        info_atual=payload,
                        resultado="SUCESSO",
                        detalhe=detalhe_ag,
                    )

                    dados_confirmacao = {
                        "data_agenda": data_agenda_final.strftime("%d/%m/%Y"),
                        "nome_adv": nome_adv_limpo,
                        "nome_interno": nome_interno_limpo,
                        "mae": mae_limpo or "-",
                        "data_nasc": data_nasc.strftime("%d/%m/%Y") if data_nasc else "-",
                        "cpf": cpf_limpo or "-",
                    }
                    if (
                        data_exibida_anterior
                        and data_exibida_anterior != data_agenda_final.isoformat()
                    ):
                        dados_confirmacao["data_anterior"] = _formatar_data_br(data_exibida_anterior)

                    st.session_state["ultimo_agendamento"] = dados_confirmacao
                    st.session_state.pop("agenda_data_exibida", None)
                    _limpar_estado_exclusao_agenda()
                    _limpar_avisos_pos_exclusao()
                    st.rerun()
                except Exception as exc:
                    msg_erro = str(exc)
                    if "23505" in msg_erro or "duplicate key" in msg_erro.lower():
                        _registrar_evento_log(
                            supabase,
                            acao="AGENDAMENTO_DUPLICADO",
                            usuario_dict=usuario,
                            info_atual={
                                "data_agenda": data_agenda_final.isoformat(),
                                "nome_interno": nome_interno_limpo,
                            },
                            resultado="BLOQUEADO",
                            detalhe="Bloqueio de duplicidade pelo banco (23505)",
                        )
                        st.warning(
                            f"⚠️ Já existe um agendamento registrado para **{nome_interno_limpo}** "
                            f"na data **{data_agenda_final.strftime('%d/%m/%Y')}**."
                        )
                    else:
                        print(f"[ERRO SUPABASE AGENDA INSERT] {exc}")
                        _registrar_evento_log(
                            supabase,
                            acao="AGENDAMENTO_ADV",
                            usuario_dict=usuario,
                            info_atual={
                                "data_agenda": data_agenda_final.isoformat(),
                                "nome_interno": nome_interno_limpo,
                            },
                            resultado="FALHA",
                            detalhe=f"Erro ao inserir agendamento ({type(exc).__name__})",
                        )
                        st.error("❌ Erro ao registrar o agendamento no Supabase. Tente novamente ou contate o administrador.")
    else:
        st.session_state["agenda_data_exibida"] = data_agenda_iso

    aviso_pos_exclusao = st.session_state.pop("agenda_aviso_pos_exclusao", None)
    if aviso_pos_exclusao:
        tipo_aviso, texto_aviso = aviso_pos_exclusao
        if tipo_aviso == "warning":
            st.warning(texto_aviso)
        elif tipo_aviso == "success":
            st.success(texto_aviso)

    linhas: list[dict] = []
    erro_lista = False
    if supabase and valor_filtro:
        try:
            res_lista = (
                supabase.table(TABELA_AGENDA)
                .select(
                    f"num_reg, data_agenda, nome_adv, email, nome_interno, mae, data_nasc, cpf, data_reg, {COLUNA_ENVIO_EMAIL}"
                )
                .eq(campo_filtro, valor_filtro)
                .eq("data_agenda", data_agenda_iso)
                .order("num_reg", desc=True)
                .limit(50)
                .execute()
            )
            linhas = res_lista.data or []
        except Exception as exc:
            erro_lista = True
            print(f"[ERRO SUPABASE AGENDA SELECT] {exc}")

    linhas_excluiveis = [item for item in linhas if item.get("num_reg") is not None]
    mapa_registros = {item["num_reg"]: item for item in linhas_excluiveis}
    opcoes_ids = list(mapa_registros.keys())

    col_lista, col_btn_excluir = st.columns([3, 1], gap="small", vertical_alignment="top")
    with col_lista:
        with st.expander(f"📋 Meus agendamentos registrados ({data_agenda_br})", expanded=False):
            if not supabase:
                st.info("Conexão com o Supabase indisponível.")
            elif not valor_filtro:
                st.info("Não foi possível identificar o advogado(a) para listar os agendamentos.")
            elif erro_lista:
                st.error("❌ Não foi possível carregar os agendamentos.")
            elif not linhas:
                st.info(f"Nenhum agendamento registrado para {data_agenda_br}.")
            else:
                tabela_exibicao = [
                    {
                        "Nº": item.get("num_reg"),
                        "Data Agenda": _formatar_data_br(item.get("data_agenda")),
                        "Interno": item.get("nome_interno") or "-",
                        "Mãe": item.get("mae") or "-",
                        "Nascimento": _formatar_data_br(item.get("data_nasc")),
                        "CPF": item.get("cpf") or "-",
                        "Registrado em": _formatar_datahora_br(item.get("data_reg")),
                    }
                    for item in linhas
                ]
                st.dataframe(tabela_exibicao, width="stretch", hide_index=True)

    with col_btn_excluir:
        if st.button(
            "🗑️ Excluir agendamento",
            key="btn_abrir_excluir_agendamento",
            width="stretch",
            disabled=(not supabase or not valor_filtro or erro_lista or not opcoes_ids),
            help=(
                f"Não há agendamentos registrados para {data_agenda_br}."
                if (supabase and valor_filtro and not erro_lista and not opcoes_ids)
                else f"Cancelar um agendamento de {data_agenda_br} (disponível até {fim_janela_br})."
            ),
        ):
            if st.session_state.get("agenda_excluir_aberto"):
                _limpar_estado_exclusao_agenda()
            else:
                st.session_state["agenda_excluir_aberto"] = True
                st.session_state["agenda_excluir_data_ref"] = data_agenda_iso
            st.rerun()

    if st.session_state.get("agenda_excluir_aberto"):
        data_ref_excluir = st.session_state.get("agenda_excluir_data_ref")
        if data_ref_excluir and data_ref_excluir != data_agenda_iso:
            _limpar_estado_exclusao_agenda()
            st.warning(
                f"⏰ O horário limite das 16:30 foi atingido. Não é mais possível cancelar agendamentos "
                f"da data **{_formatar_data_br(data_ref_excluir)}**. A lista foi atualizada para "
                f"**{data_agenda_br}**; reabra a exclusão se desejar cancelar um registro dessa nova data."
            )
            return

        if not supabase or not valor_filtro or erro_lista or not opcoes_ids:
            _limpar_estado_exclusao_agenda()
            return

        if st.session_state.get("select_excluir_agendamento") not in opcoes_ids:
            st.session_state.pop("select_excluir_agendamento", None)

        with st.container(border=True):
            st.markdown(f"**🗑️ Excluir agendamento de {data_agenda_br}**")
            st.info(
                f"⏳ O cancelamento só é permitido dentro do horário do agendamento previsto "
                f"(até **{fim_janela_br}** — horário da Bahia). Um e-mail de confirmação de "
                "cancelamento será enviado após a exclusão."
            )
            num_reg_selecionado = st.selectbox(
                "Selecione o agendamento que deseja excluir:",
                options=opcoes_ids,
                format_func=lambda num_id: _formatar_opcao_exclusao(mapa_registros[num_id]),
                key="select_excluir_agendamento",
            )
            registro_sel = mapa_registros[num_reg_selecionado]

            st.caption(
                f"**Interno:** {registro_sel.get('nome_interno') or '-'} | "
                f"**Mãe:** {registro_sel.get('mae') or '-'} | "
                f"**Nascimento:** {_formatar_data_br(registro_sel.get('data_nasc'))} | "
                f"**CPF:** {registro_sel.get('cpf') or '-'}"
            )
            if registro_sel.get(COLUNA_ENVIO_EMAIL) is True:
                st.warning(
                    "⚠️ O e-mail de resumo deste agendamento já foi enviado anteriormente; "
                    "ao confirmar, um novo e-mail informando o cancelamento será enviado."
                )

            col_conf_del, col_canc_del = st.columns(2, gap="small")
            with col_conf_del:
                confirmar_exclusao = st.button(
                    "🗑️ Confirmar exclusão",
                    key="btn_confirmar_exclusao_agendamento",
                    type="primary",
                    width="stretch",
                )
            with col_canc_del:
                cancelar_exclusao = st.button(
                    "Cancelar",
                    key="btn_cancelar_exclusao_agendamento",
                    width="stretch",
                )

        if cancelar_exclusao:
            _limpar_estado_exclusao_agenda()
            st.rerun()
        elif confirmar_exclusao:
            agora_confirmacao = datetime.now(FUSO_BAHIA)
            data_alvo_agora, fim_janela_agora = _calcular_fim_janela_agendamento(agora_confirmacao)
            data_agenda_registro = str(registro_sel.get("data_agenda") or "")[:10]
            fim_janela_agora_br = fim_janela_agora.strftime("%d/%m/%Y às %H:%M")

            # Garante que o cancelamento só ocorra dentro da janela do agendamento previsto
            if (
                data_agenda_registro != data_agenda_iso
                or data_alvo_agora.isoformat() != data_agenda_registro
                or agora_confirmacao >= fim_janela_agora
            ):
                _registrar_evento_log(
                    supabase,
                    acao="EXCLUSAO_AGENDAMENTO_BLOQUEADA",
                    usuario_dict=usuario,
                    num_reg_alvo=num_reg_selecionado,
                    info_ant=registro_sel,
                    info_atual={
                        "data_agenda_registro": data_agenda_registro,
                        "data_alvo_atual": data_alvo_agora.isoformat(),
                    },
                    resultado="BLOQUEADO",
                    detalhe=(
                        f"Tentativa de cancelamento fora do horário previsto para "
                        f"{_formatar_data_br(data_agenda_registro)}"
                    ),
                )
                _limpar_estado_exclusao_agenda()
                st.warning(
                    "⏰ O horário limite das 16:30 foi atingido. Não é mais possível cancelar "
                    f"agendamentos da data **{_formatar_data_br(data_agenda_registro)}**."
                )
                return

            email_destino = email_adv_sessao or str(registro_sel.get("email") or "").strip().lower()
            if not email_destino or not validar_email(email_destino):
                _registrar_evento_log(
                    supabase,
                    acao="CANCELAMENTO_EMAIL_INVALIDO",
                    usuario_dict=usuario,
                    num_reg_alvo=num_reg_selecionado,
                    info_ant=registro_sel,
                    resultado="FALHA",
                    detalhe="Cancelamento não efetuado: nenhum e-mail válido encontrado para notificação",
                )
                st.error(
                    "❌ Nenhum e-mail válido foi encontrado para enviar o aviso de cancelamento. "
                    "O agendamento não foi excluído."
                )
                return

            with st.spinner("Cancelando agendamento e enviando e-mail de confirmação..."):
                try:
                    res_del = (
                        supabase.table(TABELA_AGENDA)
                        .delete()
                        .eq("num_reg", num_reg_selecionado)
                        .eq(campo_filtro, valor_filtro)
                        .eq("data_agenda", data_agenda_registro)
                        .execute()
                    )
                except Exception as exc:
                    print(f"[ERRO SUPABASE AGENDA DELETE] {exc}")
                    _registrar_evento_log(
                        supabase,
                        acao="EXCLUSAO_AGENDAMENTO_ADV",
                        usuario_dict=usuario,
                        num_reg_alvo=num_reg_selecionado,
                        info_ant=registro_sel,
                        resultado="FALHA",
                        detalhe=f"Erro ao excluir agendamento ({type(exc).__name__})",
                    )
                    st.error(
                        "❌ Erro ao excluir o agendamento no Supabase. Tente novamente ou contate o administrador."
                    )
                    return

                if not res_del.data:
                    _registrar_evento_log(
                        supabase,
                        acao="EXCLUSAO_AGENDAMENTO_ADV",
                        usuario_dict=usuario,
                        num_reg_alvo=num_reg_selecionado,
                        info_ant=registro_sel,
                        resultado="FALHA",
                        detalhe=(
                            f"Nenhum registro excluído para Nº {num_reg_selecionado} "
                            f"(data {data_agenda_registro}; verificar existência/RLS DELETE)"
                        ),
                    )
                    st.error(
                        "❌ Não foi possível confirmar a exclusão do agendamento no Supabase. "
                        "Verifique se o registro ainda existe ou se a política de exclusão (DELETE) "
                        "está liberada na tabela."
                    )
                    return

                data_cancelamento_iso = agora_confirmacao.astimezone(timezone.utc).isoformat()
                data_cancelamento_br = agora_confirmacao.strftime("%d/%m/%Y às %H:%M")

                enviado_ok, erro_email = _enviar_email_cancelamento_agendamento(
                    email_destino=email_destino,
                    nome_adv=nome_adv_sessao,
                    oab=oab_sessao,
                    agendamento=registro_sel,
                    data_cancelamento_br=data_cancelamento_br,
                    fim_janela_br=fim_janela_agora_br,
                )

                nome_interno_reg = registro_sel.get("nome_interno") or "-"
                data_reg_agenda_br = _formatar_data_br(data_agenda_registro)

                if enviado_ok:
                    _registrar_evento_log(
                        supabase,
                        acao="EXCLUSAO_AGENDAMENTO_ADV",
                        usuario_dict=usuario,
                        num_reg_alvo=num_reg_selecionado,
                        info_ant=registro_sel,
                        info_atual={
                            "cancelado": True,
                            "email_cancelamento_enviado": True,
                            "data_cancelamento": data_cancelamento_iso,
                        },
                        resultado="SUCESSO",
                        detalhe=(
                            f"Agendamento Nº {num_reg_selecionado} ({nome_interno_reg}) excluído "
                            f"para {data_reg_agenda_br} | E-mail de cancelamento enviado com sucesso"
                        ),
                    )
                    _limpar_estado_exclusao_agenda()
                    st.session_state["agenda_aviso_pos_exclusao"] = (
                        "success",
                        f"✅ Agendamento **Nº {num_reg_selecionado}** ({nome_interno_reg}) excluído "
                        f"e e-mail de cancelamento enviado para **{email_destino}**.",
                    )
                    st.toast(
                        f"Agendamento Nº {num_reg_selecionado} excluído. E-mail enviado!",
                        icon="📧",
                    )
                    st.rerun()
                else:
                    _registrar_evento_log(
                        supabase,
                        acao="EXCLUSAO_AGENDAMENTO_ADV",
                        usuario_dict=usuario,
                        num_reg_alvo=num_reg_selecionado,
                        info_ant=registro_sel,
                        info_atual={
                            "cancelado": True,
                            "email_cancelamento_enviado": False,
                            "data_cancelamento": data_cancelamento_iso,
                        },
                        resultado="SUCESSO",
                        detalhe=(
                            f"Agendamento Nº {num_reg_selecionado} ({nome_interno_reg}) excluído "
                            f"para {data_reg_agenda_br} | Falha no envio do e-mail de cancelamento"
                        ),
                    )
                    _registrar_evento_log(
                        supabase,
                        acao="CANCELAMENTO_EMAIL_FALHA",
                        usuario_dict=usuario,
                        num_reg_alvo=num_reg_selecionado,
                        info_atual={
                            "data_agenda": data_agenda_registro,
                            "nome_interno": nome_interno_reg,
                            "email_cancelamento_enviado": False,
                        },
                        resultado="FALHA",
                        detalhe=(
                            f"Agendamento Nº {num_reg_selecionado} excluído do banco, "
                            f"mas falhou o envio do e-mail de cancelamento: {erro_email}"
                        ),
                    )
                    _limpar_estado_exclusao_agenda()
                    st.session_state["agenda_aviso_pos_exclusao"] = (
                        "warning",
                        f"⚠️ O agendamento **Nº {num_reg_selecionado}** ({nome_interno_reg}) foi "
                        f"excluído do banco de dados, mas não foi possível enviar o e-mail de "
                        f"cancelamento para **{email_destino}**: {erro_email}",
                    )
                    st.rerun()