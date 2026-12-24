# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import html
import importlib
import re
import smtplib
from datetime import date, datetime, time, timedelta, timezone
from email.message import EmailMessage
import streamlit as st
import streamlit.components.v1 as components
from supabase import create_client, Client


TABELA_AGENDA = "agenda_adv"
COLUNA_ENVIO_EMAIL = "envio_email"
STATUS_ATIVO = "ATIVO"
FUSO_BAHIA = timezone(timedelta(hours=-3))
HORA_LIMITE_AGENDAMENTO = time(16, 30)
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
_REGEX_CPF_FORMATO = re.compile(r"^(?:[0-9]{11}|[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2})$")

ORIENTACOES_MD = (
    "O acesso aos internos ocorrerá **a partir das 9h**, por **ordem de agendamento**.",
    "Ao encerrar a sessão, você receberá um **e-mail dos agendamentos realizados**.",
    "Ao final do dia, caso haja alguma intercorrência, a segurança enviará um **e-mail de AVISO de suspensão de atendimento**; caso contrário, o atendimento segue pelo **cronograma agendado**.",
    "Doutores, lembramos que o agendamento envolve **recursos humanos** para a sua efetivação; tudo isso está sendo feito para **otimizar o atendimento** dos senhores dentro do ambiente prisional.",
)


def _hoje_bahia() -> date:
    return datetime.now(FUSO_BAHIA).date()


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


def _validar_e_formatar_cpf(valor: str | None) -> tuple[str | None, str | None]:
    texto = (valor or "").strip()
    if not texto:
        return None, None

    if not _REGEX_CPF_FORMATO.fullmatch(texto):
        return (
            None,
            "O **CPF** deve conter apenas 11 números (ex.: 12345678901) "
            "ou seguir o formato **000.000.000-00**.",
        )

    digitos = texto.replace(".", "").replace("-", "")

    if len(set(digitos)) == 1:
        return None, "O **CPF** informado é inválido. Confira os dígitos e tente novamente."

    soma1 = sum(int(digitos[i]) * (10 - i) for i in range(9))
    resto1 = (soma1 * 10) % 11
    dv1 = 0 if resto1 == 10 else resto1
    if dv1 != int(digitos[9]):
        return None, "O **CPF** informado é inválido. Confira os dígitos e tente novamente."

    soma2 = sum(int(digitos[i]) * (11 - i) for i in range(10))
    resto2 = (soma2 * 10) % 11
    dv2 = 0 if resto2 == 10 else resto2
    if dv2 != int(digitos[10]):
        return None, "O **CPF** informado é inválido. Confira os dígitos e tente novamente."

    cpf_formatado = f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"
    return cpf_formatado, None


def _enviar_email_resumo_agendamentos(
    email_destino: str,
    nome_adv: str,
    oab: str,
    agendamentos: list[dict],
) -> tuple[bool, str | None]:
    try:
        usuario_smtp = str(st.secrets["GMAIL_USER"]).strip()
        senha_smtp = str(st.secrets["GMAIL_APP_PASSWORD"]).strip()
    except KeyError:
        return (
            False,
            "Credenciais SMTP não configuradas no st.secrets (GMAIL_USER / GMAIL_APP_PASSWORD).",
        )

    if not usuario_smtp or not senha_smtp:
        return (
            False,
            "Credenciais SMTP vazias no st.secrets (GMAIL_USER / GMAIL_APP_PASSWORD).",
        )

    qtd = len(agendamentos)
    nome_adv_limpo = " ".join(nome_adv.split())
    oab_limpa = " ".join(oab.split())
    sufixo_oab_txt = f" (OAB: {oab_limpa})" if oab_limpa else ""
    sufixo_oab_html = f" (OAB: {html.escape(oab_limpa)})" if oab_limpa else ""
    termo_registro = "registro" if qtd == 1 else "registros"
    assunto = f"Resumo de Agendamento(s) de Entrevista ({qtd} {termo_registro})"

    linhas_texto = [
        f"Prezado(a) Dr(a). {nome_adv_limpo}{sufixo_oab_txt},",
        "",
        f"Segue o resumo do(s) {qtd} agendamento(s) pendente(s) de confirmação de envio registrado(s) em sua sessão:",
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
        "<html lang='pt-BR'><body style='font-family:Arial,sans-serif; color:#1f2937; margin:0; padding:16px;'>"
        "<div style='max-width:640px; margin:0 auto;'>"
        "<div style='background-color:#002B7F; color:#ffffff; padding:14px 18px; border-radius:8px 8px 0 0;'>"
        "<h2 style='margin:0; font-size:18px;'>📅 Resumo de Agendamento(s) — Advocacia</h2>"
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
    msg["From"] = f"SAAP - Agendamento Advocacia <{usuario_smtp}>"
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


def obter_supabase() -> Client | None:
    try:
        url = st.secrets["SUPABASE_URL"]
        key = st.secrets["SUPABASE_KEY"]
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
            return None, str(exc)
    return None, "Arquivo acesso_LOGIN_ADV.py não encontrado em rotinas/ nem na raiz."


def _encerrar_sessao(supabase_client: Client | None, usuario: dict) -> None:
    nome_adv_sessao = str(usuario.get("nome") or "").strip()
    oab_sessao = str(usuario.get("oab") or "").strip()
    email_adv_sessao = str(usuario.get("email") or "").strip().lower()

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
                .eq("nome_adv", nome_adv_sessao)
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
            email_destino = email_adv_sessao
            if not email_destino:
                for item in pendentes:
                    candidato_email = str(item.get("email") or "").strip().lower()
                    if candidato_email:
                        email_destino = candidato_email
                        break

            if not email_destino:
                st.error(
                    "❌ Existem agendamentos pendentes de envio, mas nenhum e-mail foi encontrado para o advogado(a). "
                    "A sessão não foi encerrada."
                )
                return

            enviado_ok, erro_email = _enviar_email_resumo_agendamentos(
                email_destino=email_destino,
                nome_adv=nome_adv_sessao,
                oab=oab_sessao,
                agendamentos=pendentes,
            )
            if not enviado_ok:
                st.error(
                    f"❌ Não foi possível enviar o e-mail dos agendamentos: {erro_email} "
                    "A sessão não foi encerrada para que você possa tentar novamente."
                )
                return

            ids_pendentes = [item["num_reg"] for item in pendentes if item.get("num_reg") is not None]
            if ids_pendentes:
                try:
                    (
                        supabase.table(TABELA_AGENDA)
                        .update({COLUNA_ENVIO_EMAIL: True})
                        .in_("num_reg", ids_pendentes)
                        .eq("nome_adv", nome_adv_sessao)
                        .execute()
                    )
                except Exception as exc:
                    print(f"[ERRO SUPABASE AGENDA UPDATE ENVIO] {exc}")
                    st.warning(
                        "⚠️ O e-mail dos agendamentos foi enviado, mas houve falha ao marcar os registros "
                        "como enviados no banco de dados. Contate o administrador antes de tentar novamente."
                    )
                    return

            qtd = len(pendentes)
            palavra = "agendamento" if qtd == 1 else "agendamentos"
            mensagem_toast = f"Resumo com {qtd} {palavra} enviado para {email_destino}. Sessão encerrada com segurança."
            icone_toast = "📧"
        else:
            mensagem_toast = "Sessão encerrada com segurança."
            icone_toast = "🔒"

    st.session_state.pop("usuario_logado", None)
    st.session_state.pop("ultimo_agendamento", None)
    st.session_state["pagina"] = "menu"
    st.query_params.clear()
    st.toast(mensagem_toast, icon=icone_toast)
    st.rerun()


def _ativar_enter_proximo_campo() -> None:
    components.html(
        """
        <script>
        (function() {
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

            if (doc._enterNextFieldBound) return;
            doc._enterNextFieldBound = true;

            doc.addEventListener("keydown", function(e) {
                if (e.key !== "Enter") return;
                const el = e.target;
                if (!el || el.tagName !== "INPUT") return;
                if (el.type === "checkbox" || el.type === "submit" || el.type === "button") return;

                const form = el.closest('[data-testid="stForm"]');
                if (!form) return;

                e.preventDefault();
                e.stopPropagation();

                const focusables = Array.from(
                    form.querySelectorAll('input:not([disabled]):not([type="hidden"]), select:not([disabled])')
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
        height=0,
        width=0,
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

    nome_adv_sessao = str(usuario.get("nome") or "").strip()
    oab_sessao = str(usuario.get("oab") or "").strip()
    email_adv_sessao = str(usuario.get("email") or "").strip().lower()

    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>📅 Agendamento de Entrevista — Advocacia</h2>",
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
            if st.button("📅 Novo Agendamento", key="btn_novo_agendamento", use_container_width=True):
                st.session_state.pop("ultimo_agendamento", None)
                st.rerun()
        with col_encerrar:
            if st.button("🔒 Encerrar Sessão", key="btn_encerrar_sessao_pos_agenda", use_container_width=True):
                _encerrar_sessao(supabase_client, usuario)
        return

    hoje_ba = _hoje_bahia()
    data_agenda_calculada = _calcular_data_agendamento()

    with st.form("form_agenda_adv", clear_on_submit=False):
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
                key=f"data_agenda_travada_{data_agenda_calculada.isoformat()}",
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
            enviado = st.form_submit_button("Confirmar Agendamento", use_container_width=True)
        with btn_col2:
            encerrar_no_form = st.form_submit_button("🔒 Encerrar Sessão", use_container_width=True)

    _ativar_enter_proximo_campo()

    supabase = supabase_client if supabase_client is not None else obter_supabase()

    if encerrar_no_form:
        _encerrar_sessao(supabase, usuario)
    elif enviado:
        data_agenda_final = _calcular_data_agendamento()
        nome_adv_limpo = " ".join(nome_adv_sessao.strip().split())
        nome_interno_limpo = " ".join(nome_interno.strip().split()).upper()
        mae_limpo = " ".join(mae.strip().split()).upper()
        cpf_digitado = cpf.strip()
        cpf_limpo, erro_cpf = _validar_e_formatar_cpf(cpf_digitado)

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
                supabase.table(TABELA_AGENDA).insert(payload).execute()

                st.session_state["ultimo_agendamento"] = {
                    "data_agenda": data_agenda_final.strftime("%d/%m/%Y"),
                    "nome_adv": nome_adv_limpo,
                    "nome_interno": nome_interno_limpo,
                    "mae": mae_limpo or "-",
                    "data_nasc": data_nasc.strftime("%d/%m/%Y") if data_nasc else "-",
                    "cpf": cpf_limpo or "-",
                }
                st.rerun()
            except Exception as exc:
                print(f"[ERRO SUPABASE AGENDA INSERT] {exc}")
                st.error("❌ Erro ao registrar o agendamento no Supabase. Tente novamente ou contate o administrador.")

    with st.expander("📋 Meus agendamentos registrados", expanded=False):
        if not supabase:
            st.info("Conexão com o Supabase indisponível.")
            return
        try:
            res_lista = (
                supabase.table(TABELA_AGENDA)
                .select("num_reg, data_agenda, nome_adv, email, nome_interno, mae, data_nasc, cpf, data_reg")
                .eq("nome_adv", nome_adv_sessao)
                .order("data_agenda", desc=True)
                .order("num_reg", desc=True)
                .limit(50)
                .execute()
            )
            linhas = res_lista.data or []
            if not linhas:
                st.info("Nenhum agendamento registrado até o momento.")
            else:
                tabela_exibicao = [
                    {
                        "Nº": item.get("num_reg"),
                        "Data Agenda": _formatar_data_br(item.get("data_agenda")),
                        "Advogado(a)": item.get("nome_adv") or "-",
                        "E-mail": item.get("email") or "-",
                        "Interno": item.get("nome_interno") or "-",
                        "Mãe": item.get("mae") or "-",
                        "Nascimento": _formatar_data_br(item.get("data_nasc")),
                        "CPF": item.get("cpf") or "-",
                        "Registrado em": _formatar_datahora_br(item.get("data_reg")),
                    }
                    for item in linhas
                ]
                st.dataframe(tabela_exibicao, use_container_width=True, hide_index=True)
        except Exception as exc:
            print(f"[ERRO SUPABASE AGENDA SELECT] {exc}")
            st.error("❌ Não foi possível carregar os agendamentos.")