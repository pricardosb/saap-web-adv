# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import streamlit as st
from supabase import Client, create_client


def _ler_credenciais_supabase() -> tuple[str, str]:
    """Lê e normaliza SUPABASE_URL e SUPABASE_KEY a partir de st.secrets."""
    url = str(st.secrets["SUPABASE_URL"]).strip()
    key = str(st.secrets["SUPABASE_KEY"]).strip()
    return url, key


@st.cache_resource(show_spinner=False)
def criar_cliente_supabase(url: str, key: str) -> Client:
    """Cria e mantém em cache o cliente Supabase para o par (url, key)."""
    return create_client(url, key)


def obter_supabase(*, silencioso: bool = False) -> Client | None:
    """
    Retorna o cliente Supabase configurado em st.secrets.
    Quando silencioso=True, não exibe mensagens de erro na interface Streamlit.
    """
    try:
        url, key = _ler_credenciais_supabase()
        if not url or not key:
            if not silencioso:
                st.error("❌ Credenciais do Supabase não configuradas no st.secrets.")
            return None
        return criar_cliente_supabase(url, key)
    except KeyError:
        if not silencioso:
            st.error("❌ Credenciais do Supabase não configuradas no st.secrets.")
        return None
    except Exception as exc:
        if not silencioso:
            print(f"[ERRO SUPABASE INIT] {exc}")
            st.error("❌ Falha ao conectar ao Supabase.")
        return None


def obter_supabase_para_log() -> Client | None:
    """Versão silenciosa de obter_supabase(), destinada à gravação de logs."""
    return obter_supabase(silencioso=True)
