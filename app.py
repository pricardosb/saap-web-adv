# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import sys
import time
import json
import base64
import importlib
from pathlib import Path
import streamlit as st
from supabase import create_client, Client

UNIDADE_PADRAO = "CPFS"

st.set_page_config(page_title="ADVOGADOS | Agendamento | Versão 1", layout="wide")

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Carrega as rotinas de forma isolada, registrando eventuais erros reais de importação
ERROS_IMPORT_ROTINAS: dict[str, str] = {}

def _carregar_rotina(nome_modulo: str):
    try:
        return importlib.import_module(f"rotinas.{nome_modulo}")
    except Exception as exc:
        ERROS_IMPORT_ROTINAS[nome_modulo] = str(exc)
        return None

if not st.session_state.get("_rotinas_carregadas"):
    st.session_state["_rotinas_carregadas"] = True

acesso_CADASTRO_ADV = _carregar_rotina("acesso_CADASTRO_ADV")
acesso_CONFIRMACAO_ADV = _carregar_rotina("acesso_CONFIRMACAO_ADV")
acesso_LOGIN_ADV = _carregar_rotina("acesso_LOGIN_ADV")
acesso_EXCLUSAO_ADV = _carregar_rotina("acesso_EXCLUSAO_ADV")
acesso_AGENDA_ADV = _carregar_rotina("acesso_AGENDA_ADV")
visitante_AGENDAR_ADV = _carregar_rotina("visitante_AGENDAR_ADV")

# --- INICIALIZAÇÃO SEGURA DO ESTADO DA SESSÃO ---
if "ultimo_acesso" not in st.session_state:
    st.session_state["ultimo_acesso"] = time.time()
if "pagina" not in st.session_state:
    st.session_state["pagina"] = "menu"
if "usuario_logado" not in st.session_state:
    st.session_state["usuario_logado"] = None
st.session_state["unidade_selecionada"] = UNIDADE_PADRAO

# --- RECUPERAÇÃO DE SESSÃO VIA TOKEN APÓS RECARREGAMENTO HTML ---
if "tk" in st.query_params:
    try:
        tk = st.query_params.get("tk")
        tk_padded = tk + "=" * ((4 - len(tk) % 4) % 4)
        decoded = base64.urlsafe_b64decode(tk_padded.encode()).decode()
        usr_decoded = json.loads(decoded)
        if usr_decoded:
            st.session_state["usuario_logado"] = usr_decoded
    except Exception:
        pass

if "nav" in st.query_params:
    nav_alvo = st.query_params.get("nav")
    if nav_alvo:
        st.session_state["pagina"] = nav_alvo

# --- DESATIVADO TEMPORARIAMENTE: manter parâmetros visíveis na URL ---
# for _param in ("tk", "nav"):
#     if _param in st.query_params:
#         del st.query_params[_param]

def obter_supabase() -> Client | None:
    try:
        url = st.secrets["SUPABASE_URL"]
        key = st.secrets["SUPABASE_KEY"]
        return create_client(url, key)
    except KeyError:
        st.error("❌ Credenciais do Supabase não configuradas no st.secrets.")
        return None
    except Exception as exc:
        st.error(f"❌ Erro ao ler configurações ou conectar ao Supabase: {exc}")
        return None

def realizar_navegacao(destino: str) -> None:
    st.session_state["pagina"] = destino
    st.session_state["ultimo_acesso"] = time.time()
    st.session_state["unidade_selecionada"] = UNIDADE_PADRAO
    st.query_params.clear()
    st.rerun()

BAHIA_FLAG_SVG = (
    "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 900 600'>"
    "<rect width='900' height='600' fill='%23ffffff'/>"
    "<rect y='150' width='900' height='150' fill='%23c8102e'/>"
    "<rect y='450' width='900' height='150' fill='%23c8102e'/>"
    "<rect width='300' height='300' fill='%23002b7f'/>"
    "<polygon points='150,60 225,225 75,225' fill='%23ffffff'/>"
    "</svg>"
)

st.markdown(f"""
<style>
    div.block-container {{ padding-top: 1.5rem !important; padding-bottom: 1rem !important; }}
    header[data-testid="stHeader"] {{ height: 0px !important; display: none !important; }}
    .stApp {{ background-image: linear-gradient(rgba(255, 255, 255, 0.90), rgba(255, 255, 255, 0.90)), url("{BAHIA_FLAG_SVG}") !important; background-repeat: repeat !important; background-position: top left !important; background-size: 300px 200px !important; background-attachment: fixed !important; }}
    [data-testid="stAppViewContainer"], [data-testid="stMain"], .main {{ background: transparent !important; }}
    
    div.stButton > button {{ width: 100% !important; height: 56px !important; border-radius: 8px !important; border: 2px solid #CE1126 !important; background-color: #FFFFFF !important; color: #CE1126 !important; font-weight: 700 !important; font-size: 16px !important; transition: all 0.25s ease-in-out !important; box-shadow: 0 4px 10px rgba(0, 0, 0, 0.08) !important; }}
    div.stButton > button:hover {{ background-color: #002B7F !important; border-color: #002B7F !important; color: #FFFFFF !important; transform: translateY(-2px) !important; }}
    
    div.element-container:has(.btn-voltar-fixo) + div.element-container button {{ position: fixed !important; top: 20px !important; left: 20px !important; right: auto !important; z-index: 999999 !important; width: auto !important; height: 46px !important; padding: 0 1.2rem !important; background-color: #CE1126 !important; border: 2px solid #FFFFFF !important; color: #FFFFFF !important; border-radius: 8px !important; font-weight: 700 !important; font-size: 14px !important; box-shadow: 0 4px 12px rgba(0, 0, 0, 0.25) !important; transition: all 0.25s ease-in-out !important; }}
    div.element-container:has(.btn-voltar-fixo) + div.element-container button:hover {{ background-color: #002B7F !important; border-color: #FFFFFF !important; color: #FFFFFF !important; transform: scale(1.05) !important; }}
    
    .menu-nav-container {{ display: flex; justify-content: center; gap: 20px; margin: 20px 0 30px 0; flex-wrap: wrap; position: relative; z-index: 99999; }}
    .nav-dropdown {{ position: relative; display: inline-block; width: 100%; }}
    .nav-dropbtn {{ background-color: #FFFFFF; color: #CE1126; height: 56px; display: flex; align-items: center; justify-content: center; font-size: 16px; font-weight: 700; border: 2px solid #CE1126; border-radius: 8px; cursor: pointer; box-shadow: 0 4px 10px rgba(0, 0, 0, 0.08); transition: all 0.25s ease-in-out; text-align: center; width: 100%; box-sizing: border-box; }}
    
    .nav-dropdown-content {{ display: none; position: absolute; background-color: #FFFFFF; width: 100%; min-width: 220px; box-shadow: 0px 8px 16px rgba(0,0,0,0.2); z-index: 999999; border-radius: 8px; border: 1px solid #ddd; left: 0; top: 100%; }}
    .nav-dropdown-content a {{ color: #002B7F; padding: 12px 18px; text-decoration: none; display: block; font-weight: 600; font-size: 14px; transition: background 0.2s, color 0.2s; border-bottom: 1px solid #f0f0f0; cursor: pointer; background-color: #FFFFFF; }}
    .nav-dropdown-content a:hover {{ background-color: #002B7F !important; color: #FFFFFF !important; }}
    
    .nav-dropdown:hover .nav-dropdown-content {{ display: block !important; }}
    .nav-dropdown:hover .nav-dropbtn {{ background-color: #002B7F; color: #FFFFFF; border-color: #002B7F; transform: translateY(-2px); }}
</style>
""", unsafe_allow_html=True)

# --- VERIFICAÇÃO DE INATIVIDADE (5 MINUTOS) ---
TEMPO_LIMITE_SEGUNDOS = 300
tempo_inativo = time.time() - st.session_state["ultimo_acesso"]

if tempo_inativo > TEMPO_LIMITE_SEGUNDOS and st.session_state["usuario_logado"] is not None:
    st.session_state["usuario_logado"] = None
    st.session_state["pagina"] = "menu"
    st.toast("⏳ Sessão expirada por inatividade (5 minutos).", icon="🔒")

st.session_state["ultimo_acesso"] = time.time()

# --- TELA PRINCIPAL (MENU) ---
if st.session_state["pagina"] == "menu":
    st.markdown(
        """
        <div style='text-align: center; padding: 1.5rem 1rem; background: linear-gradient(135deg, #002B7F 0%, #1E3C72 100%); color: white; border-radius: 12px; margin-bottom: 2.5rem; box-shadow: 0 6px 15px rgba(0, 0, 0, 0.18); border-bottom: 4px solid #CE1126;'>
            <div style='background-color: rgba(255, 255, 255, 0.15); padding: 4px 16px; border-radius: 20px; font-size: 0.85rem; font-weight: 700; letter-spacing: 1px; text-transform: uppercase; color: #FFD700; display: inline-block; margin-bottom: 8px;'>
                ADVOGADOS | Agendamento | Versão 1.0
            </div>
            <h1 style='margin: 4px 0 8px 0; font-size: 1.75rem; font-weight: 800; text-transform: uppercase; letter-spacing: 0.5px; text-shadow: 0 2px 4px rgba(0,0,0,0.3);'>
                AGENDAMENTO ONLINE PARA ATENDIMENTO A INTERNOS - CPFS
            </h1>
            <p style='margin: 0; font-size: 1.05rem; font-weight: 400; opacity: 0.95; font-style: italic; color: #F0F4F8;'>
                'Portal de Acesso de Advogados - Agendamentos'
            </p>
        </div>
        """,
        unsafe_allow_html=True
    )

    usr_data = st.session_state.get("usuario_logado")
    token_str = ""
    if usr_data:
        try:
            b64 = base64.urlsafe_b64encode(json.dumps(dict(usr_data)).encode()).decode()
            token_str = f"&tk={b64}"
        except Exception:
            pass

    _, col1, col2, col3, _ = st.columns([0.5, 2, 2, 2, 0.5])

    with col1:
        st.markdown(f"""
        <div class="nav-dropdown">
            <div class="nav-dropbtn">PRIMEIRO ACESSO</div>
            <div class="nav-dropdown-content">
                <a href="?nav=cadastrar_acesso{token_str}" target="_self">Cadastrar Dados Pessoais</a>
                <a href="?nav=confirmar_acesso{token_str}" target="_self">Confirmar Cadastro - ATIVAR</a>
                <a href="?nav=alterar_cadastro{token_str}" target="_self">Alterar Cadastro</a>
                <a href="?nav=esqueci_senha{token_str}" target="_self">Esqueci a Senha</a>
                <a href="?nav=excluir_cadastro{token_str}" target="_self">Excluir Cadastro</a>
            </div>
        </div>
        """, unsafe_allow_html=True)

    with col2:
        if st.button("AGENDAMENTO", key="menu_btn_agendamento", use_container_width=True):
            realizar_navegacao("agenda_adv")

    with col3:
        usr = st.session_state.get("usuario_logado")
        btn_label = "SAIR" if not usr else "ENCERRAR SESSÃO"
        if st.button(btn_label, key="menu_btn_sair", use_container_width=True):
            st.session_state["usuario_logado"] = None
            st.session_state["unidade_selecionada"] = UNIDADE_PADRAO
            st.session_state["pagina"] = "menu"
            st.query_params.clear()
            st.cache_data.clear()
            st.cache_resource.clear()
            st.toast("Sessão encerrada com segurança.", icon="🔒")
            st.rerun()

# --- ROTEAMENTO DAS PÁGINAS ---
else:
    pagina_atual = st.session_state["pagina"]

    st.markdown('<div class="btn-voltar-fixo"></div>', unsafe_allow_html=True)
    if st.button("⬅️ VOLTAR AO MENU", key=f"btn_voltar_{pagina_atual}", use_container_width=True):
        realizar_navegacao("menu")

    st.markdown("<div style='margin-top: 3.5rem;'></div>", unsafe_allow_html=True)

    if pagina_atual == "cadastrar_acesso":
        fn = getattr(acesso_CADASTRO_ADV, "render_cadastrar_acesso", None)
        if callable(fn):
            supabase_client = obter_supabase()
            if supabase_client:
                try:
                    fn(supabase_client)
                except Exception as e:
                    st.error(f"Erro ao carregar a rotina de cadastro: {e}")
            else:
                st.error("❌ Falha na conexão com o Supabase.")
        else:
            detalhe = ERROS_IMPORT_ROTINAS.get("acesso_CADASTRO_ADV")
            msg = f" — Detalhe: {detalhe}" if detalhe else ""
            st.error(f"❌ Rotina `render_cadastrar_acesso` indisponível em `rotinas/acesso_CADASTRO_ADV.py`{msg}.")

    elif pagina_atual == "confirmar_acesso":
        fn = getattr(acesso_CONFIRMACAO_ADV, "render_confirmar_acesso", None)
        if callable(fn):
            fn()
        else:
            detalhe = ERROS_IMPORT_ROTINAS.get("acesso_CONFIRMACAO_ADV")
            msg = f" — Detalhe: {detalhe}" if detalhe else ""
            st.info(f"🚧 Módulo de confirmação indisponível{msg}.")

    elif pagina_atual == "excluir_cadastro":
        fn = getattr(acesso_EXCLUSAO_ADV, "render_exclusao_cadastro", None)
        if callable(fn):
            supabase_client = obter_supabase()
            if supabase_client:
                fn(supabase_client)
            else:
                st.error("❌ Falha na conexão com o Supabase.")
        else:
            detalhe = ERROS_IMPORT_ROTINAS.get("acesso_EXCLUSAO_ADV")
            msg = f" — Detalhe: {detalhe}" if detalhe else ""
            st.info(f"🚧 Módulo de exclusão indisponível{msg}.")

    elif pagina_atual in ["alterar_cadastro", "esqueci_senha"]:
        nome_amigavel = pagina_atual.replace("_", " ").title()
        st.info(f"🚧 Rotina **{nome_amigavel}** em desenvolvimento.")

    elif pagina_atual == "agenda_adv":
        fn = getattr(acesso_AGENDA_ADV, "render_agendamento_adv", None)
        if callable(fn):
            supabase_client = obter_supabase()
            if supabase_client:
                try:
                    fn(supabase_client)
                except Exception as e:
                    st.error(f"Erro ao carregar a rotina de agendamento: {e}")
            else:
                st.error("❌ Falha na conexão com o Supabase.")
        else:
            detalhe = ERROS_IMPORT_ROTINAS.get("acesso_AGENDA_ADV")
            msg = f" — Detalhe: {detalhe}" if detalhe else ""
            st.error(f"❌ Rotina `render_agendamento_adv` indisponível em `rotinas/acesso_AGENDA_ADV.py`{msg}.")

    elif pagina_atual == "visitante_agendar":
        fn = getattr(visitante_AGENDAR_ADV, "render_agendar_visita", None)
        if callable(fn):
            try:
                fn()
            except Exception as e:
                st.error(f"Erro ao carregar a rotina de agendamento: {e}")
        else:
            detalhe = ERROS_IMPORT_ROTINAS.get("visitante_AGENDAR_ADV")
            msg = f" — Detalhe: {detalhe}" if detalhe else ""
            st.info(f"🚧 Módulo de agendamento indisponível{msg}.")