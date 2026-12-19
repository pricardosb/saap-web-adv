# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import bcrypt
import streamlit as st
from supabase import create_client, Client


TABELA_ADVOGADOS = "advogados"
STATUS_PENDENTE = "PENDENTE_CONFIRMACAO"
STATUS_ATIVO = "ATIVO"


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


def render_tela_login(
    modulo_destino: str = "Agendamento de Entrevista",
    supabase_client: Client | None = None,
) -> None:
    titulo_modulo = modulo_destino.replace("_", " ").title()
    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>🔐 Acesso Restrito — Advocacia</h2>",
        unsafe_allow_html=True,
    )
    st.markdown(
        f"<p style='text-align: center; color: #555;'>Para acessar <b>{titulo_modulo}</b>, confirme seu e-mail e senha cadastrados:</p>",
        unsafe_allow_html=True,
    )

    _, col2, _ = st.columns([1, 2, 1])

    with col2:
        with st.form(key="form_login_usuario"):
            email_input = st.text_input(
                "E-mail de Acesso",
                placeholder="advogado@escritorio.com.br",
                autocomplete="email",
            )
            senha_input = st.text_input(
                "Senha",
                type="password",
                placeholder="Digite sua senha cadastrada",
                autocomplete="current-password",
            )
            submit_login = st.form_submit_button("Entrar no Sistema", use_container_width=True)

        if submit_login:
            email_limpo = email_input.strip().lower()

            if not email_limpo or not senha_input:
                st.error("❌ Preencha o e-mail e a senha.")
            else:
                supabase = supabase_client if supabase_client is not None else obter_supabase()
                if not supabase:
                    return

                try:
                    resposta = (
                        supabase.table(TABELA_ADVOGADOS)
                        .select("num_reg, nome, oab, cpf, email, senha, status")
                        .eq("email", email_limpo)
                        .limit(1)
                        .execute()
                    )
                    registros = resposta.data if resposta.data else []

                    if not registros:
                        st.error("❌ E-mail não encontrado na base de advogados cadastrados.")
                        return

                    usuario_encontrado = registros[0]
                    senha_hash = str(usuario_encontrado.get("senha") or "").strip()
                    status_conta = str(usuario_encontrado.get("status") or "").strip().upper()

                    senha_valida = False
                    try:
                        if senha_hash:
                            senha_valida = bcrypt.checkpw(
                                senha_input.encode("utf-8"),
                                senha_hash.encode("utf-8"),
                            )
                    except Exception:
                        senha_valida = False

                    if not senha_valida:
                        st.error("❌ Senha incorreta.")
                        return

                    if status_conta == STATUS_PENDENTE:
                        st.warning(
                            "⚠️ **Cadastro pendente de ativação.** "
                            "Abra seu e-mail, copie o token recebido e clique no link de confirmação para ativar seu acesso."
                        )
                        return

                    if status_conta != STATUS_ATIVO:
                        st.warning("⚠️ **Atenção:** Seu cadastro não está ativo. Contate o administrador.")
                        return

                    dados_sessao = {k: v for k, v in usuario_encontrado.items() if k != "senha"}
                    st.session_state["usuario_logado"] = dados_sessao

                    st.success(f"✅ Bem-vindo(a), {dados_sessao.get('nome', '')}!")
                    st.rerun()

                except Exception as exc:
                    print(f"[ERRO LOGIN SUPABASE] {exc}")
                    st.error("❌ Erro ao consultar o Supabase. Tente novamente ou contate o administrador.")

    st.markdown("---")
    col_a, col_b = st.columns(2)
    with col_a:
        if st.button("📝 Fazer Cadastro", use_container_width=True, key="btn_ir_cadastro_login"):
            st.session_state["pagina"] = "cadastrar_acesso"
            st.rerun()
    with col_b:
        if st.button("🔑 Esqueci a Senha", use_container_width=True, key="btn_ir_esqueci_senha_login"):
            st.session_state["pagina"] = "esqueci_senha"
            st.rerun()