# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import importlib
from datetime import date, datetime, time, timedelta, timezone
import streamlit as st
from supabase import create_client, Client


TABELA_AGENDA = "agenda_adv"
STATUS_ATIVO = "ATIVO"
FUSO_BAHIA = timezone(timedelta(hours=-3))
HORA_LIMITE_AGENDAMENTO = time(16, 30)


def _hoje_bahia() -> date:
    return datetime.now(FUSO_BAHIA).date()


def _calcular_data_agendamento(agora: datetime | None = None) -> date:
    if agora is None:
        agora = datetime.now(FUSO_BAHIA)

    data_alvo = agora.date()

    # Se o horário for maior que 16:30, avança para o dia seguinte
    if agora.time() > HORA_LIMITE_AGENDAMENTO:
        data_alvo += timedelta(days=1)

    # Se cair em sexta (4), sábado (5) ou domingo (6), avança para a segunda seguinte
    if data_alvo.weekday() in (4, 5, 6):
        data_alvo += timedelta(days=7 - data_alvo.weekday())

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


def _encerrar_sessao() -> None:
    st.session_state.pop("usuario_logado", None)
    st.session_state.pop("ultimo_agendamento", None)
    st.session_state["pagina"] = "menu"
    st.query_params.clear()
    st.toast("Sessão encerrada com segurança.", icon="🔒")
    st.rerun()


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

    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>📅 Agendamento de Entrevista — Advocacia</h2>",
        unsafe_allow_html=True,
    )

    identificacao = f"**Dr(a). {nome_adv_sessao}**" + (f" (OAB: {oab_sessao})" if oab_sessao else "")
    st.caption(f"Advogado(a) autenticado(a): {identificacao}")

    ultimo_agendamento = st.session_state.get("ultimo_agendamento")
    if ultimo_agendamento:
        ref_num = (
            f" (nº **{ultimo_agendamento['num_reg']}**)"
            if ultimo_agendamento.get("num_reg") is not None
            else ""
        )
        st.success(
            f"✅ **Agendamento efetuado com sucesso{ref_num}!**\n\n"
            f"- **Data:** {ultimo_agendamento['data_agenda']}\n"
            f"- **Advogado(a):** {ultimo_agendamento['nome_adv']}\n"
            f"- **Interno:** {ultimo_agendamento['nome_interno']}\n"
            f"- **Mãe:** {ultimo_agendamento.get('mae', '-')}\n"
            f"- **Nascimento:** {ultimo_agendamento.get('data_nasc', '-')}\n"
            f"- **Pavilhão:** {ultimo_agendamento.get('pavilhao', '-')}"
        )
        st.info(
            "📌 **Orientações importantes:**\n\n"
            "- O acesso aos internos ocorrerá **a partir das 9h**, por **ordem de agendamento**.\n"
            "- Ao final do dia, quando a **segurança confirmar o agendamento**, "
            "você receberá um **e-mail de confirmação de agendamento**."
        )
        col_novo, col_encerrar = st.columns(2, gap="small")
        with col_novo:
            if st.button("📅 Novo Agendamento", key="btn_novo_agendamento", use_container_width=True):
                st.session_state.pop("ultimo_agendamento", None)
                st.rerun()
        with col_encerrar:
            if st.button("🔒 Encerrar Sessão", key="btn_encerrar_sessao_pos_agenda", use_container_width=True):
                _encerrar_sessao()
        return

    hoje_ba = _hoje_bahia()
    data_agenda_calculada = _calcular_data_agendamento()

    with st.form("form_agenda_adv", clear_on_submit=False):
        st.caption(
            "Informe o **Nome do Interno** e pelo menos um dos seguintes dados: "
            "**Nome da Mãe**, **Data de Nascimento** ou **Pavilhão**."
        )
        col1, col2 = st.columns(2, gap="small")
        with col1:
            st.date_input(
                "Data do Agendamento *",
                value=data_agenda_calculada,
                format="DD/MM/YYYY",
                disabled=True,
                key=f"data_agenda_travada_{data_agenda_calculada.isoformat()}",
            )
            st.text_input(
                "Nome do Advogado *",
                value=nome_adv_sessao,
                disabled=True,
            )
            pavilhao = st.text_input(
                "Pavilhão",
                placeholder="Informe o pavilhão",
            )

        with col2:
            nome_interno = st.text_input(
                "Nome do Interno *",
                placeholder="Nome completo do interno",
            )
            mae = st.text_input(
                "Nome da Mãe",
                placeholder="Nome completo da mãe",
            )
            data_nasc = st.date_input(
                "Data de Nascimento",
                value=None,
                min_value=date(1900, 1, 1),
                max_value=hoje_ba,
                format="DD/MM/YYYY",
            )

        enviado = st.form_submit_button("Confirmar Agendamento", use_container_width=True)

    supabase = supabase_client if supabase_client is not None else obter_supabase()

    if enviado:
        data_agenda_final = _calcular_data_agendamento()
        nome_adv_limpo = " ".join(nome_adv_sessao.strip().split())
        nome_interno_limpo = " ".join(nome_interno.strip().split()).upper()
        mae_limpo = " ".join(mae.strip().split()).upper()
        pavilhao_limpo = " ".join(pavilhao.strip().split()).upper()

        erros = []
        if not data_agenda_final:
            erros.append("O campo **Data do Agendamento** é obrigatório.")
        if not nome_adv_limpo:
            erros.append("O campo **Nome do Advogado** é obrigatório.")
        if not nome_interno_limpo:
            erros.append("O campo **Nome do Interno** é obrigatório.")
        if not (mae_limpo or data_nasc or pavilhao_limpo):
            erros.append(
                "Informe pelo menos um dos campos: **Nome da Mãe**, **Data de Nascimento** ou **Pavilhão**."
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
                "nome_interno": nome_interno_limpo,
                "mae": mae_limpo or None,
                "data_nasc": data_nasc.isoformat() if data_nasc else None,
                "pavilhao": pavilhao_limpo or None,
                "data_reg": datetime.now(timezone.utc).isoformat(),
            }

            try:
                res = supabase.table(TABELA_AGENDA).insert(payload).execute()
                num_gerado = res.data[0].get("num_reg") if res.data else None

                st.session_state["ultimo_agendamento"] = {
                    "num_reg": num_gerado,
                    "data_agenda": data_agenda_final.strftime("%d/%m/%Y"),
                    "nome_adv": nome_adv_limpo,
                    "nome_interno": nome_interno_limpo,
                    "mae": mae_limpo or "-",
                    "data_nasc": data_nasc.strftime("%d/%m/%Y") if data_nasc else "-",
                    "pavilhao": pavilhao_limpo or "-",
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
                .select("num_reg, data_agenda, nome_adv, nome_interno, mae, data_nasc, pavilhao, data_reg")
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
                        "Interno": item.get("nome_interno") or "-",
                        "Mãe": item.get("mae") or "-",
                        "Nascimento": _formatar_data_br(item.get("data_nasc")),
                        "Pavilhão": item.get("pavilhao") or "-",
                        "Registrado em": _formatar_datahora_br(item.get("data_reg")),
                    }
                    for item in linhas
                ]
                st.dataframe(tabela_exibicao, use_container_width=True, hide_index=True)
        except Exception as exc:
            print(f"[ERRO SUPABASE AGENDA SELECT] {exc}")
            st.error("❌ Não foi possível carregar os agendamentos.")