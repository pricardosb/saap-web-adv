# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import streamlit as st
import bcrypt
from supabase import create_client, Client
from config import LISTA_UNIDADES  # Importando de forma unificada

def obter_supabase() -> Client:
    try:
        url = st.secrets["SUPABASE_URL"]
        key = st.secrets["SUPABASE_KEY"]
        return create_client(url, key)
    except KeyError:
        st.error("❌ Credenciais do Supabase não configuradas no st.secrets.")
        return None

def render_tela_login(modulo_destino):
    st.markdown("<h2 style='text-align: center; color: #002B7F;'>🔐 Acesso Restrito</h2>", unsafe_allow_html=True)
    st.markdown(f"<p style='text-align: center; color: #555;'>Para acessar a rotina <b>{modulo_destino.replace('_', ' ').title()}</b>, selecione sua unidade e faça o login abaixo:</p>", unsafe_allow_html=True)
    
    col1, col2, col3 = st.columns([1, 2, 1])
    
    with col2:
        # Compatibilidade caso LISTA_UNIDADES seja lista ou dicionário
        if isinstance(LISTA_UNIDADES, dict):
            lista_opcoes_unidades = list(LISTA_UNIDADES.keys())
        else:
            lista_opcoes_unidades = LISTA_UNIDADES

        unidade_atual_idx = 0
        sigla_atual_sessao = st.session_state.get("unidade_selecionada", "CPFS")
        
        for idx, opcao in enumerate(lista_opcoes_unidades):
            if sigla_atual_sessao in opcao:
                unidade_atual_idx = idx
                break

        unidade_escolhida = st.selectbox(
            "🏢 Unidade Prisional de Acesso",
            options=lista_opcoes_unidades,
            index=unidade_atual_idx,
            key="selectbox_unidade_modulo_login"
        )
        
        sigla_escolhida = unidade_escolhida
        st.session_state["unidade_selecionada"] = sigla_escolhida

        with st.form(key="form_login_usuario"):
            email_input = st.text_input("E-mail de Acesso")
            senha_input = st.text_input("Senha", type="password")
            
            submit_login = st.form_submit_button("Entrar no Sistema", use_container_width=True)
            
            if submit_login:
                email_limpo = email_input.strip().lower()
                senha_limpa = senha_input.strip()
                
                if not email_limpo or not senha_limpa:
                    st.error("❌ Preencha o e-mail e a senha.")
                else:
                    # 1. VALIDAÇÃO DIRETA DO SUPERMASTER (Independe de unidade e de banco)
                    email_master_config = st.secrets.get("EMAIL_MASTER", "").strip().lower()
                    senha_master_config = st.secrets.get("MASTER_PASSWORD", "")
                    
                    if email_master_config and email_limpo == email_master_config and senha_limpa == senha_master_config:
                        usuario_master_virtual = {
                            "email": email_master_config,
                            "nome": "Supermaster (Criador)",
                            "status": "Master",
                            "unidade": sigla_escolhida
                        }
                        st.session_state["usuario_logado"] = usuario_master_virtual
                        st.session_state["is_master_active"] = True
                        st.success("✅ Acesso Master Global concedido com sucesso!")
                        st.rerun()

                    # 2. FLUXO NORMAL PARA OS DEMAIS USUÁRIOS
                    supabase = obter_supabase()
                    if not supabase:
                        return
                    
                    try:
                        resposta = supabase.table("cadastros").select("*").execute()
                        lista_usuarios = resposta.data if resposta.data else []
                        
                        usuario_encontrado = None
                        for u in lista_usuarios:
                            email_cadastrado = str(u.get("email", "")).strip().lower()
                            unidade_cadastrada = str(u.get("unidade", "")).strip()
                            
                            if email_cadastrado == email_limpo:
                                if unidade_cadastrada in unidade_escolhida or unidade_cadastrada.upper() == unidade_escolhida.upper():
                                    usuario_encontrado = u
                                    break
                        
                        if not usuario_encontrado:
                            st.error("❌ E-mail não encontrado ou não pertence a esta unidade na base de dados.")
                        else:
                            senha_salva = str(usuario_encontrado.get("senha", "")).strip().encode('utf-8')
                            status_conta = str(usuario_encontrado.get("status", "")).strip().lower()
                            status_senha = str(usuario_encontrado.get("senha_st", "")).strip().lower()
                            
                            tipo_usuario = str(usuario_encontrado.get("status", "")).strip().capitalize()
                            is_master = tipo_usuario == "Master" or (email_master_config and email_limpo == email_master_config)

                            # Verificação de senha robusta compatível com bcrypt
                            senha_valida = False
                            try:
                                senha_valida = bcrypt.checkpw(senha_limpa.encode('utf-8'), senha_salva)
                            except Exception:
                                senha_valida = (senha_salva.decode('utf-8') == senha_limpa)

                            if not senha_valida:
                                st.error("❌ Senha incorreta.")
                            elif not is_master and (status_senha != "ativa" and status_conta not in ["confirmado", "ativo", "aprovado"]):
                                st.warning("⚠️ **Atenção:** Seu cadastro ainda precisa ser liberado/aprovado pela administração da unidade.")
                            else:
                                st.session_state["usuario_logado"] = usuario_encontrado
                                st.session_state["is_master_active"] = True if is_master else False
                                    
                                st.success(f"✅ Bem-vindo(a), {usuario_encontrado.get('nome')}!")
                                st.rerun()
                                
                    except Exception as e:
                        st.error(f"Erro ao consultar o Supabase: {e}")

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