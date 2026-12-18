# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import bcrypt
import secrets
import streamlit as st
from supabase import create_client, Client


TABELA_ADVOGADOS = "advogados"
STATUS_PENDENTE = "PENDENTE_CONFIRMACAO"
STATUS_ATIVO = "ATIVO"  # Ajuste para "CONFIRMADO" ou "ATIVA" se acesso_LOGIN_ADV.py exigir outro valor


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
        st.error(f"❌ Falha ao conectar ao Supabase: {exc}")
        return None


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


def _voltar_ao_menu() -> None:
    st.session_state["ativacao_concluida"] = False
    st.session_state["pagina"] = "menu"
    st.query_params.clear()
    st.rerun()


def render_confirmar_acesso(supabase_client: Client | None = None) -> None:
    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>✅ Confirmação de Token / Ativação</h2>",
        unsafe_allow_html=True,
    )
    st.markdown(
        "<p style='text-align: center;'>Informe o e-mail cadastrado, o token recebido por e-mail e sua senha cadastrada para ativar seu acesso.</p>",
        unsafe_allow_html=True,
    )

    if "ativacao_concluida" not in st.session_state:
        st.session_state["ativacao_concluida"] = False

    token_url = str(st.query_params.get("token", "")).strip()
    email_url = str(
        st.query_params.get("email") or st.query_params.get("mail") or ""
    ).strip().lower()

    supabase_lookup = supabase_client if supabase_client is not None else obter_supabase()

    if token_url and not email_url and supabase_lookup:
        try:
            res_email = (
                supabase_lookup.table(TABELA_ADVOGADOS)
                .select("email")
                .eq("token", token_url)
                .limit(1)
                .execute()
            )
            if res_email.data:
                email_url = str(res_email.data[0].get("email") or "").strip().lower()
        except Exception as exc:
            print(f"[ERRO BUSCA EMAIL POR TOKEN] {exc}")

    if st.session_state["ativacao_concluida"]:
        st.success(
            "🎉 **Cadastro confirmado e ativado com sucesso!**\n\n"
            "Seu e-mail e senha foram validados, e o sistema já está liberado para uso."
        )
        if st.button("Voltar ao Menu", key="btn_pos_ativacao_menu", use_container_width=True):
            _voltar_ao_menu()
        return

    with st.form("form_confirmacao"):
        email_digitado = st.text_input(
            "E-mail Cadastrado *",
            value=email_url,
            autocomplete="email",
            disabled=bool(email_url),
        )
        token_digitado = st.text_input(
            "Token de Ativação recebido por e-mail *",
            value=token_url,
            autocomplete="off",
            disabled=bool(token_url),
        )
        senha_digitada = st.text_input(
            "Senha *",
            type="password",
            placeholder="Digite sua senha cadastrada",
            help="Digite a sua senha cadastrada no formulário de primeiro acesso para confirmar a ativação.",
            autocomplete="current-password",
        )
        btn_confirmar = st.form_submit_button("Confirmar e Ativar Cadastro", use_container_width=True)

    if not btn_confirmar:
        return

    email_alvo = (email_url or email_digitado).strip().lower()
    token_alvo = (token_url or token_digitado).strip()

    if not email_alvo or not token_alvo or not senha_digitada:
        st.error("❌ Preencha o e-mail, o token de ativação e a senha cadastrada.")
        return

    supabase = supabase_lookup if supabase_lookup is not None else obter_supabase()
    if not supabase:
        return

    try:
        resposta = (
            supabase.table(TABELA_ADVOGADOS)
            .select("num_reg, email, senha, token, status")
            .eq("email", email_alvo)
            .limit(1)
            .execute()
        )
        registros = resposta.data if resposta.data else []

        if not registros:
            st.error("❌ E-mail não encontrado na base de dados.")
            return

        usuario = registros[0]
        num_reg = usuario.get("num_reg")
        status_atual = str(usuario.get("status") or "").strip().upper()
        token_salvo = str(usuario.get("token") or "").strip()
        senha_hash = str(usuario.get("senha") or "").strip()

        if status_atual == STATUS_ATIVO.upper():
            st.info("ℹ️ Este cadastro já foi ativado anteriormente e está liberado para uso.")
            return

        if status_atual != STATUS_PENDENTE.upper():
            st.warning("⚠️ Este cadastro não está pendente de ativação. Contate o administrador.")
            return

        if not _verificar_senha(senha_digitada, senha_hash):
            st.error("❌ Senha incorreta. Digite a sua senha cadastrada.")
            return

        if not token_salvo or not secrets.compare_digest(token_salvo, token_alvo):
            st.error("❌ Token inválido ou incorreto.")
            return

        query_update = supabase.table(TABELA_ADVOGADOS).update(
            {"status": STATUS_ATIVO, "token": ""}
        )
        if num_reg is not None:
            query_update = query_update.eq("num_reg", num_reg)
        else:
            query_update = query_update.eq("email", email_alvo)

        atualizacao = query_update.execute()

        if not atualizacao.data:
            st.warning("⚠️ Não foi possível concluir a ativação. Verifique se o token já foi utilizado.")
            return

        st.session_state["ativacao_concluida"] = True
        st.rerun()

    except Exception as exc:
        print(f"[ERRO ATIVACAO SUPABASE] {exc}")
        st.error(f"❌ Erro ao processar a ativação no Supabase: {exc}")