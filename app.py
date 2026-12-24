# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import sys
import time
import importlib
from pathlib import Path
import streamlit as st
from supabase import create_client, Client


UNIDADE_PADRAO = "CPFS"
TEMPO_LIMITE_SEGUNDOS = 300
PAGINAS_VALIDAS = {
    "menu",
    "cadastrar_acesso",
    "confirmar_acesso",
    "alterar_cadastro",
    "esqueci_senha",
    "excluir_cadastro",
    "agenda_adv",
}

st.set_page_config(page_title="ADVOGADOS | Agendamento | Versão 1.0", layout="wide")

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

ROTINAS_COM_ERRO: set[str] = set()


def _carregar_rotina(nome_modulo: str):
    try:
        return importlib.import_module(f"rotinas.{nome_modulo}")
    except Exception as exc:
        ROTINAS_COM_ERRO.add(nome_modulo)
        print(f"[ERRO IMPORT ROTINA] {nome_modulo}: {exc}")
        return None


acesso_CADASTRO_ADV = _carregar_rotina("acesso_CADASTRO_ADV")
acesso_CONFIRMACAO_ADV = _carregar_rotina("acesso_CONFIRMACAO_ADV")
acesso_EXCLUSAO_ADV = _carregar_rotina("acesso_EXCLUSAO_ADV")
acesso_AGENDA_ADV = _carregar_rotina("acesso_AGENDA_ADV")


# --- INICIALIZAÇÃO SEGURA DO ESTADO DA SESSÃO ---
if "ultimo_acesso" not in st.session_state:
    st.session_state["ultimo_acesso"] = time.time()
if "pagina" not in st.session_state:
    st.session_state["pagina"] = "menu"
if "usuario_logado" not in st.session_state:
    st.session_state["usuario_logado"] = None
if "pagina_fechada" not in st.session_state:
    st.session_state["pagina_fechada"] = False
st.session_state["unidade_selecionada"] = UNIDADE_PADRAO


# --- ROTEAMENTO VIA QUERY PARAM (COM ALLOWLIST) ---
nav_raw = str(st.query_params.get("nav", "")).strip().lower()
nav_alvo = ""
if nav_raw:
    if nav_raw in PAGINAS_VALIDAS:
        nav_alvo = nav_raw
        st.session_state["pagina"] = nav_alvo
        st.session_state["pagina_fechada"] = False
    else:
        st.session_state["pagina"] = "menu"
        st.query_params.clear()


# --- FLAG DE RECARREGAMENTO COMPLETO AO VOLTAR AO MENU ---
deve_recarregar_pagina = bool(st.session_state.pop("_recarregar_pagina_completa", False))
if deve_recarregar_pagina:
    nav_alvo = ""
    st.session_state["pagina"] = "menu"
    st.session_state["pagina_fechada"] = False
    st.query_params.clear()


@st.cache_resource(show_spinner=False)
def _criar_cliente_supabase(url: str, key: str) -> Client:
    return create_client(url, key)


def obter_supabase() -> Client | None:
    try:
        url = str(st.secrets["SUPABASE_URL"]).strip()
        key = str(st.secrets["SUPABASE_KEY"]).strip()
        if not url or not key:
            st.error("❌ Credenciais do Supabase não configuradas no st.secrets.")
            return None
        return _criar_cliente_supabase(url, key)
    except KeyError:
        st.error("❌ Credenciais do Supabase não configuradas no st.secrets.")
        return None
    except Exception as exc:
        print(f"[ERRO SUPABASE INIT] {exc}")
        st.error("❌ Falha ao conectar ao Supabase.")
        return None


def _limpar_sessao_local() -> None:
    st.session_state["usuario_logado"] = None
    st.session_state.pop("ultimo_agendamento", None)
    st.session_state.pop("agenda_data_exibida", None)
    st.session_state.pop("login_tentativas_falhas", None)
    st.session_state.pop("login_bloqueio_expira", None)
    st.session_state["unidade_selecionada"] = UNIDADE_PADRAO


def realizar_navegacao(destino: str) -> None:
    st.session_state["pagina"] = destino if destino in PAGINAS_VALIDAS else "menu"
    st.session_state["pagina_fechada"] = False
    st.session_state["ultimo_acesso"] = time.time()
    st.session_state["unidade_selecionada"] = UNIDADE_PADRAO
    st.query_params.clear()
    st.rerun()


def voltar_ao_menu_com_reload() -> None:
    _limpar_sessao_local()
    st.session_state["pagina"] = "menu"
    st.session_state["pagina_fechada"] = False
    st.session_state["ultimo_acesso"] = time.time()
    st.session_state["_recarregar_pagina_completa"] = True
    st.query_params.clear()
    st.rerun()


def _recarregar_pagina_completa_navegador() -> None:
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

            function obterJanelaAlvo() {
                const candidatas = [window.parent, window.top, window];
                for (const win of candidatas) {
                    try {
                        if (win && win.location && win.location.href) {
                            return win;
                        }
                    } catch (e) {}
                }
                return window;
            }

            setTimeout(function() {
                try {
                    const targetWin = obterJanelaAlvo();
                    const urlObj = new URL(targetWin.location.href);
                    const urlLimpa = urlObj.origin + urlObj.pathname;
                    if (targetWin.location.href !== urlLimpa) {
                        targetWin.location.replace(urlLimpa);
                    } else {
                        targetWin.location.reload();
                    }
                } catch (e) {
                    try { window.location.reload(); } catch (_) {}
                }
            }, 60);
        })();
        </script>
        """,
        height=1,
        width=1,
    )


def _tentar_fechar_aba() -> None:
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

            try { window.parent.open("", "_self"); } catch (e) {}
            try { window.parent.close(); } catch (e) {}
            try { window.top.close(); } catch (e) {}
            try { window.close(); } catch (e) {}
        })();
        </script>
        """,
        height=1,
        width=1,
    )


BAHIA_FLAG_SVG = (
    "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 900 600'>"
    "<rect width='900' height='600' fill='%23ffffff'/>"
    "<rect y='150' width='900' height='150' fill='%23c8102e'/>"
    "<rect y='450' width='900' height='150' fill='%23c8102e'/>"
    "<rect width='300' height='300' fill='%23002b7f'/>"
    "<polygon points='150,60 225,225 75,225' fill='%23ffffff'/>"
    "</svg>"
)

st.markdown(
    f"""
<style>
    div.block-container {{ padding-top: 1.5rem !important; padding-bottom: 1rem !important; }}
    header[data-testid="stHeader"] {{ height: 0px !important; display: none !important; }}
    .stApp {{
        background-image: linear-gradient(rgba(255, 255, 255, 0.90), rgba(255, 255, 255, 0.90)), url("{BAHIA_FLAG_SVG}") !important;
        background-repeat: repeat !important;
        background-position: top left !important;
        background-size: 300px 200px !important;
        background-attachment: fixed !important;
    }}
    [data-testid="stAppViewContainer"], [data-testid="stMain"], .main {{ background: transparent !important; }}

    /* Oculta os marcadores auxiliares sem deixar espaço residual */
    div.element-container:has(.saap-menu-btn-marker),
    [data-testid="stElementContainer"]:has(.saap-menu-btn-marker),
    div.element-container:has(.btn-voltar-fixo),
    [data-testid="stElementContainer"]:has(.btn-voltar-fixo),
    div.element-container:has(.saap-menu-popover-marker),
    [data-testid="stElementContainer"]:has(.saap-menu-popover-marker) {{
        display: none !important;
        height: 0 !important;
        margin: 0 !important;
        padding: 0 !important;
    }}

    /* Remove qualquer gap/margem vertical residual nas 3 colunas do menu */
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) > [data-testid="stVerticalBlock"],
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) > div > [data-testid="stVerticalBlock"],
    [data-testid="column"]:has(.saap-menu-btn-marker) > [data-testid="stVerticalBlock"],
    [data-testid="column"]:has(.saap-menu-btn-marker) > div > [data-testid="stVerticalBlock"] {{
        gap: 0 !important;
        margin: 0 !important;
        padding-top: 0 !important;
        padding-bottom: 0 !important;
    }}

    /* Garante 100% de largura para st.button e st.popover dentro das colunas do menu */
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) div.stButton,
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stButton"],
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) div.stPopover,
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopover"],
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] > div,
    [data-testid="column"]:has(.saap-menu-btn-marker) div.stButton,
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stButton"],
    [data-testid="column"]:has(.saap-menu-btn-marker) div.stPopover,
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopover"],
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] > div {{
        width: 100% !important;
        display: block !important;
        margin: 0 !important;
        padding: 0 !important;
    }}

    /* Aparência e dimensões idênticas para PRIMEIRO ACESSO, AGENDAMENTO e SAIR */
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) div.stButton > button,
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stButton"] > button,
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button,
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopoverButton"],
    [data-testid="column"]:has(.saap-menu-btn-marker) div.stButton > button,
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stButton"] > button,
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button,
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopoverButton"] {{
        box-sizing: border-box !important;
        position: relative !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
        width: 100% !important;
        height: 56px !important;
        min-height: 56px !important;
        max-height: 56px !important;
        margin: 0 !important;
        padding: 0 2.2rem !important;
        border-radius: 8px !important;
        border: 2px solid #CE1126 !important;
        background-color: #FFFFFF !important;
        color: #CE1126 !important;
        font-weight: 700 !important;
        font-size: 16px !important;
        line-height: 1.2 !important;
        letter-spacing: 0.3px !important;
        text-align: center !important;
        box-shadow: 0 4px 10px rgba(0, 0, 0, 0.08) !important;
        transition: all 0.25s ease-in-out !important;
        outline: none !important;
        cursor: pointer !important;
    }}

    /* Padroniza tipografia e cor do texto interno nos 3 botões */
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) div.stButton > button [data-testid="stMarkdownContainer"],
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button [data-testid="stMarkdownContainer"],
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) div.stButton > button p,
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button p,
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) div.stButton > button span:not([data-testid="stIconMaterial"]),
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button span:not([data-testid="stIconMaterial"]),
    [data-testid="column"]:has(.saap-menu-btn-marker) div.stButton > button [data-testid="stMarkdownContainer"],
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button [data-testid="stMarkdownContainer"],
    [data-testid="column"]:has(.saap-menu-btn-marker) div.stButton > button p,
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button p,
    [data-testid="column"]:has(.saap-menu-btn-marker) div.stButton > button span:not([data-testid="stIconMaterial"]),
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button span:not([data-testid="stIconMaterial"]) {{
        margin: 0 !important;
        padding: 0 !important;
        font-size: 16px !important;
        font-weight: 700 !important;
        line-height: 1.2 !important;
        color: inherit !important;
        text-align: center !important;
        width: auto !important;
    }}

    /* Fixa a seta do dropdown à direita sem deslocar o texto centralizado */
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button > :not([data-testid="stMarkdownContainer"]):not(:has([data-testid="stMarkdownContainer"])),
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button [data-testid="stMarkdownContainer"] ~ svg,
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button [data-testid="stMarkdownContainer"] ~ [data-testid="stIconMaterial"],
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button > :not([data-testid="stMarkdownContainer"]):not(:has([data-testid="stMarkdownContainer"])),
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button [data-testid="stMarkdownContainer"] ~ svg,
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button [data-testid="stMarkdownContainer"] ~ [data-testid="stIconMaterial"] {{
        position: absolute !important;
        right: 14px !important;
        top: 50% !important;
        transform: translateY(-50%) !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
        margin: 0 !important;
        padding: 0 !important;
        color: inherit !important;
        pointer-events: none !important;
    }}
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button svg,
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button svg {{
        color: inherit !important;
        width: 18px !important;
        height: 18px !important;
        flex-shrink: 0 !important;
    }}

    /* Hover e estado aberto do dropdown idênticos nos 3 botões */
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) div.stButton > button:hover,
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stButton"] > button:hover,
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button:hover,
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopoverButton"]:hover,
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button[aria-expanded="true"],
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) [data-testid="stPopoverButton"][aria-expanded="true"],
    [data-testid="column"]:has(.saap-menu-btn-marker) div.stButton > button:hover,
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stButton"] > button:hover,
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button:hover,
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopoverButton"]:hover,
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopover"] button[aria-expanded="true"],
    [data-testid="column"]:has(.saap-menu-btn-marker) [data-testid="stPopoverButton"][aria-expanded="true"] {{
        background-color: #002B7F !important;
        border-color: #002B7F !important;
        color: #FFFFFF !important;
        transform: translateY(-2px) !important;
    }}

    [data-testid="stColumn"]:has(.saap-menu-btn-marker) button:focus,
    [data-testid="column"]:has(.saap-menu-btn-marker) button:focus {{
        outline: none !important;
        box-shadow: 0 4px 10px rgba(0, 0, 0, 0.12) !important;
    }}
    [data-testid="stColumn"]:has(.saap-menu-btn-marker) button:focus-visible,
    [data-testid="column"]:has(.saap-menu-btn-marker) button:focus-visible {{
        outline: none !important;
        box-shadow: 0 0 0 3px rgba(0, 43, 127, 0.25), 0 4px 10px rgba(0, 0, 0, 0.12) !important;
    }}

    /* Estilo compacto para os itens do dropdown PRIMEIRO ACESSO */
    body [data-testid="stPopoverBody"]:has(.saap-menu-popover-marker) {{
        padding: 0.4rem !important;
        min-width: 240px !important;
        border-radius: 8px !important;
        border: 1px solid #ddd !important;
        box-shadow: 0 8px 16px rgba(0, 0, 0, 0.16) !important;
    }}
    body [data-testid="stPopoverBody"]:has(.saap-menu-popover-marker) div.stButton > button {{
        box-sizing: border-box !important;
        width: 100% !important;
        height: auto !important;
        min-height: 42px !important;
        max-height: none !important;
        justify-content: flex-start !important;
        text-align: left !important;
        background-color: #FFFFFF !important;
        color: #002B7F !important;
        border: none !important;
        border-bottom: 1px solid #f0f0f0 !important;
        border-radius: 6px !important;
        font-weight: 600 !important;
        font-size: 14px !important;
        padding: 0.55rem 0.9rem !important;
        box-shadow: none !important;
        transform: none !important;
        transition: background-color 0.2s, color 0.2s !important;
    }}
    body [data-testid="stPopoverBody"]:has(.saap-menu-popover-marker) div.stButton > button p,
    body [data-testid="stPopoverBody"]:has(.saap-menu-popover-marker) div.stButton > button span {{
        font-size: 14px !important;
        font-weight: 600 !important;
        color: inherit !important;
        text-align: left !important;
        margin: 0 !important;
    }}
    body [data-testid="stPopoverBody"]:has(.saap-menu-popover-marker) div.stButton > button:hover {{
        background-color: #002B7F !important;
        color: #FFFFFF !important;
        transform: none !important;
    }}

    /* Botão fixo VOLTAR AO MENU */
    div.element-container:has(.btn-voltar-fixo) + div.element-container button,
    [data-testid="stElementContainer"]:has(.btn-voltar-fixo) + [data-testid="stElementContainer"] button {{
        position: fixed !important;
        top: 20px !important;
        left: 20px !important;
        right: auto !important;
        z-index: 999 !important;
        width: auto !important;
        height: 46px !important;
        padding: 0 1.2rem !important;
        background-color: #CE1126 !important;
        border: 2px solid #FFFFFF !important;
        color: #FFFFFF !important;
        border-radius: 8px !important;
        font-weight: 700 !important;
        font-size: 14px !important;
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.25) !important;
        transition: all 0.25s ease-in-out !important;
    }}
    div.element-container:has(.btn-voltar-fixo) + div.element-container button:hover,
    [data-testid="stElementContainer"]:has(.btn-voltar-fixo) + [data-testid="stElementContainer"] button:hover {{
        background-color: #002B7F !important;
        border-color: #FFFFFF !important;
        color: #FFFFFF !important;
        transform: scale(1.05) !important;
    }}
</style>
""",
    unsafe_allow_html=True,
)


if deve_recarregar_pagina:
    _recarregar_pagina_completa_navegador()


# --- VERIFICAÇÃO DE INATIVIDADE (5 MINUTOS) ---
tempo_inativo = time.time() - float(st.session_state["ultimo_acesso"])
if tempo_inativo > TEMPO_LIMITE_SEGUNDOS and st.session_state["usuario_logado"] is not None:
    _limpar_sessao_local()
    if not (nav_alvo == "confirmar_acesso" and "token" in st.query_params):
        st.session_state["pagina"] = "menu"
        st.query_params.clear()
    st.toast("⏳ Sessão expirada por inatividade (5 minutos).", icon="🔒")

st.session_state["ultimo_acesso"] = time.time()

if st.session_state["pagina"] not in PAGINAS_VALIDAS:
    st.session_state["pagina"] = "menu"


# --- TELA DE SAÍDA (FECHAR PÁGINA) ---
if st.session_state.get("pagina_fechada"):
    _tentar_fechar_aba()
    _, col_msg, _ = st.columns([1, 2, 1])
    with col_msg:
        st.markdown(
            """
            <div style='text-align: center; padding: 2rem 1.5rem; margin-top: 3rem; background: #FFFFFF; border-radius: 12px; box-shadow: 0 6px 15px rgba(0, 0, 0, 0.12); border-top: 4px solid #002B7F;'>
                <h2 style='color: #002B7F; margin-top: 0;'>Sessão finalizada</h2>
                <p style='color: #374151; font-size: 1rem; margin-bottom: 0.5rem;'>
                    Você já pode fechar esta aba do navegador com segurança.
                </p>
                <p style='color: #6b7280; font-size: 0.88rem; margin-bottom: 0;'>
                    (Alguns navegadores bloqueiam o fechamento automático de abas abertas diretamente pelo usuário.)
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.markdown("<div style='margin-top: 1rem;'></div>", unsafe_allow_html=True)
        if st.button("↩️ Voltar ao Portal", key="btn_reabrir_portal", width="stretch"):
            voltar_ao_menu_com_reload()

# --- TELA PRINCIPAL (MENU) ---
elif st.session_state["pagina"] == "menu":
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
                Portal de Acesso de Advogados - Agendamentos
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    _, col1, col2, col3, _ = st.columns([0.5, 2, 2, 2, 0.5], vertical_alignment="center")

    with col1:
        st.markdown('<div class="saap-menu-btn-marker"></div>', unsafe_allow_html=True)
        with st.popover("PRIMEIRO ACESSO", width="stretch"):
            st.markdown('<div class="saap-menu-popover-marker"></div>', unsafe_allow_html=True)
            if st.button("Cadastrar Dados Pessoais", key="menu_pop_cadastrar", width="stretch"):
                realizar_navegacao("cadastrar_acesso")
    _, col1, col2, col3, _ = st.columns([0.5, 2, 2, 2, 0.5], vertical_alignment="center")

    with col1:
        st.markdown('<div class="saap-menu-btn-marker"></div>', unsafe_allow_html=True)
        with st.popover("PRIMEIRO ACESSO", width="stretch"):
            st.markdown('<div class="saap-menu-popover-marker"></div>', unsafe_allow_html=True)
            if st.button("Cadastrar Dados Pessoais", key="menu_pop_cadastrar", width="stretch"):
                realizar_navegacao("cadastrar_acesso")
            if st.button("Confirmar Cadastro - ATIVAR", key="menu_pop_confirmar", width="stretch"):
                realizar_navegacao("confirmar_acesso")
            if st.button("Alterar Cadastro", key="menu_pop_alterar", width="stretch"):
                realizar_navegacao("alterar_cadastro")
            if st.button("Esqueci a Senha", key="menu_pop_esqueci", width="stretch"):
                realizar_navegacao("esqueci_senha")
            if st.button("Excluir Cadastro", key="menu_pop_excluir", width="stretch"):
                realizar_navegacao("excluir_cadastro")

    with col2:
        st.markdown('<div class="saap-menu-btn-marker"></div>', unsafe_allow_html=True)
        if st.button("AGENDAMENTO", key="menu_btn_agendamento", width="stretch"):
            realizar_navegacao("agenda_adv")

    with col3:
        st.markdown('<div class="saap-menu-btn-marker"></div>', unsafe_allow_html=True)
        if st.button("SAIR", key="menu_btn_sair", width="stretch"):
            _limpar_sessao_local()
            st.session_state["pagina"] = "menu"
            st.session_state["pagina_fechada"] = True
            st.query_params.clear()
            st.rerun()

# --- ROTEAMENTO DAS PÁGINAS ---
else:
    pagina_atual = st.session_state["pagina"]

    st.markdown('<div class="btn-voltar-fixo"></div>', unsafe_allow_html=True)
    if st.button("⬅️ VOLTAR AO MENU", key=f"btn_voltar_{pagina_atual}", width="stretch"):
        voltar_ao_menu_com_reload()

    st.markdown("<div style='margin-top: 3.5rem;'></div>", unsafe_allow_html=True)

    if pagina_atual == "cadastrar_acesso":
        fn = getattr(acesso_CADASTRO_ADV, "render_cadastrar_acesso", None)
        if callable(fn):
            supabase_client = obter_supabase()
            if supabase_client:
                try:
                    fn(supabase_client)
                except Exception as exc:
                    print(f"[ERRO ROTINA cadastrar_acesso] {exc}")
                    st.error("❌ Erro ao carregar a rotina de cadastro.")
            else:
                st.error("❌ Falha na conexão com o Supabase.")
        else:
            st.error("❌ Rotina de cadastro indisponível no momento.")

    elif pagina_atual == "confirmar_acesso":
        fn = getattr(acesso_CONFIRMACAO_ADV, "render_confirmar_acesso", None)
        if callable(fn):
            supabase_client = obter_supabase()
            if supabase_client:
                try:
                    fn(supabase_client)
                except Exception as exc:
                    print(f"[ERRO ROTINA confirmar_acesso] {exc}")
                    st.error("❌ Erro ao carregar a rotina de confirmação.")
            else:
                st.error("❌ Falha na conexão com o Supabase.")
        else:
            st.info("🚧 Módulo de confirmação indisponível no momento.")

    elif pagina_atual == "excluir_cadastro":
        fn = getattr(acesso_EXCLUSAO_ADV, "render_exclusao_cadastro", None)
        if callable(fn):
            supabase_client = obter_supabase()
            if supabase_client:
                try:
                    fn(supabase_client)
                except Exception as exc:
                    print(f"[ERRO ROTINA excluir_cadastro] {exc}")
                    st.error("❌ Erro ao carregar a rotina de exclusão.")
            else:
                st.error("❌ Falha na conexão com o Supabase.")
        else:
            st.info("🚧 Módulo de exclusão indisponível no momento.")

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
                except Exception as exc:
                    print(f"[ERRO ROTINA agenda_adv] {exc}")
                    st.error("❌ Erro ao carregar a rotina de agendamento.")
            else:
                st.error("❌ Falha na conexão com o Supabase.")
        else:
            st.error("❌ Rotina de agendamento indisponível no momento.")