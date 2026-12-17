import streamlit as st
import time
from supabase import create_client, Client

LISTA_UNIDADES = {
    "CAE - Casa do Albergado e Egresso": "CAE",
    "CMP - Central Médica Penitenciária": "CMP",
    "COP - Centro de Observação Penal": "COP",
    "CPBA - Conjunto Penal de Barreiras": "CPBA",
    "CPEU - Conjunto Penal de Eunápolis": "CPEU",
    "CPFS - Conjunto Penal de Feira de Santana": "CPFS",
    "CPFS - Conjunto Penal Feminino de Salvador": "CPFS_FEM",
    "CPIL - Conjunto Penal de Ilhéus": "CPIL",
    "CPIR - Conjunto Penal de Irecê": "CPIR",
    "CPIT - Conjunto Penal de Itabuna": "CPIT",
    "CPJE - Conjunto Penal de Jequié": "CPJE",
    "CPJU - Conjunto Penal de Juazeiro": "CPJU",
    "CPLC - Colônia Penal Lafayete Coutinho": "CPLC",
    "CPLF - Conjunto Penal de Lauro de Freitas": "CPLF",
    "CPMC - Conjunto Penal de Morro do Chapéu": "CPMC",
    "CPMS - Conjunto Penal Masculino de Salvador": "CPMS",
    "CPPA - Conjunto Penal de Paulo Afonso": "CPPA",
    "CPSA - Cadeia Pública de Salvador": "CPSA",
    "CPSE - Conjunto Penal de Serrinha": "CPSE",
    "CPSF - Colônia Penal de Simões Filho": "CPSF",
    "CPTF - Conjunto Penal de Teixeira de Freitas": "CPTF",
    "CPV - Conjunto Penal de Valença": "CPV",
    "CPVC I - Conjunto Penal de Vitória da Conquista": "CPVC_I",
    "CPVC II - Conjunto Penal de Vitória da Conquista": "CPVC_II",
    "HCT - Hospital de Custódia e Tratamento": "HCT",
    "PLB - Penitenciária Lemos de Brito": "PLB",
    "PS - Presídio Salvador": "PS",
    "UED - Unidade Especial Disciplinar": "UED"
}

def obter_supabase() -> Client:
    try:
        url = st.secrets["SUPABASE_URL"]
        key = st.secrets["SUPABASE_KEY"]
        return create_client(url, key)
    except KeyError:
        st.error("❌ Credenciais do Supabase não configuradas no st.secrets.")
        return None

def render_confirmar_acesso():
    st.markdown("<h2 style='text-align: center; color: #002B7F;'>✅ Confirmação de Token / Ativação</h2>", unsafe_allow_html=True)
    st.markdown("<p style='text-align: center;'>Selecione sua unidade, insira o e-mail cadastrado e o token recebido para ativar sua senha.</p>", unsafe_allow_html=True)

    # Seletor de Unidade integrado na tela de confirmação
    lista_opcoes_unidades = list(LISTA_UNIDADES.keys())
    unidade_atual_idx = 0
    if st.session_state.get("unidade_selecionada") in LISTA_UNIDADES.values():
        for idx, (k, v) in enumerate(LISTA_UNIDADES.items()):
            if v == st.session_state.get("unidade_selecionada"):
                unidade_atual_idx = idx
                break

    unidade_escolhida = st.selectbox(
        "🏢 Unidade Prisional do Cadastro",
        options=lista_opcoes_unidades,
        index=unidade_atual_idx,
        key="selectbox_unidade_confirmacao"
    )
    
    sigla_escolhida = LISTA_UNIDADES[unidade_escolhida]
    st.session_state["unidade_selecionada"] = sigla_escolhida

    if "ativacao_concluida" not in st.session_state:
        st.session_state.ativacao_concluida = False

    with st.form("form_confirmacao"):
        email_digitado = st.text_input("E-mail Cadastrado", autocomplete="email")
        token_digitado = st.text_input("Token de Ativação recebido por e-mail", autocomplete="off")
        btn_confirmar = st.form_submit_button("Ativar Minha Senha", use_container_width=True)

        if btn_confirmar:
            if not email_digitado or not token_digitado:
                st.error("❌ Preencha todos os campos.")
                return

            supabase = obter_supabase()
            if not supabase:
                return

            email_alvo = email_digitado.strip().lower()
            token_alvo = token_digitado.strip()
            unidade_str = unidade_escolhida.strip()

            try:
                # Busca o cadastro no Supabase filtrando pela unidade e e-mail
                resposta = supabase.table("cadastros").select("*").eq("unidade", unidade_str).eq("email", email_alvo).execute()
                registros = resposta.data if resposta.data else []

                if not registros:
                    st.error("❌ E-mail não encontrado na base de dados desta unidade.")
                    return

                usuario = registros[0]
                reg_id = usuario.get("id")

                if usuario.get("senha_st") == "Ativa":
                    st.info("ℹ️ Sua senha já foi ativada anteriormente. Aguarde a liberação dos aplicativos pela TI.")
                    return

                if str(usuario.get("token", "")).strip() != token_alvo:
                    st.error("❌ Token inválido ou incorreto.")
                    return

                # Atualiza a situação no Supabase (Ativa a senha, limpa o token e atualiza os status correspondentes)
                dados_atualizacao = {
                    "senha_st": "Ativa",
                    "token": "",
                    "email_st": "Confirmado",
                    "cadastro_st": "Confirmado"
                }

                supabase.table("cadastros").update(dados_atualizacao).eq("id", reg_id).execute()
                st.session_state.ativacao_concluida = True

            except Exception as e:
                st.error(f"❌ Erro ao processar a ativação no Supabase: {e}")
                return

    if st.session_state.get("ativacao_concluida", False):
        st.success("🎉 **Sucesso!** Você validou seu e-mail pessoal através do token, validando seu cadastro e ativando sua senha.")
        st.warning("⚠️ **Atenção:** Seus dados serão verificados. O acesso aos aplicativos serão liberados em breve!!! Você será informado por e-mail.")
        
        with st.spinner("🔄 Concluindo e retornando ao menu em instantes..."):
            time.sleep(15)
        
        st.session_state.ativacao_concluida = False
        st.session_state["pagina"] = "menu"
        st.rerun()
