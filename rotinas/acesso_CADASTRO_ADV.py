# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import re
import hashlib
import streamlit as st
from supabase import Client


def _apenas_digitos(valor: str) -> str:
    return re.sub(r"\D", "", valor or "")


def _hash_senha(senha: str) -> str:
    return hashlib.sha256(senha.encode("utf-8")).hexdigest()


def render_cadastrar_acesso(supabase_client: Client | None = None) -> None:
    st.subheader("Cadastro de Acesso — Advocacia")
    st.caption("Preencha os dados profissionais para solicitar acesso ao SAAP - WEB.")

    unidade = st.session_state.get("unidade_selecionada", "CPFS")

    with st.form("form_cadastro_adv", clear_on_submit=False):
        col1, col2 = st.columns(2)
        with col1:
            nome_completo = st.text_input("Nome completo *")
            oab_numero = st.text_input("Número da OAB *", placeholder="Ex.: 12345")
            oab_uf = st.selectbox(
                "Seccional (UF) *",
                options=[
                    "BA", "AC", "AL", "AP", "AM", "CE", "DF", "ES", "GO", "MA",
                    "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN",
                    "RS", "RO", "RR", "SC", "SP", "SE", "TO",
                ],
                index=0,
            )
            cpf = st.text_input("CPF *")
        with col2:
            email = st.text_input("E-mail profissional *")
            telefone = st.text_input("Telefone / WhatsApp *")
            senha = st.text_input("Senha *", type="password")
            confirmar_senha = st.text_input("Confirmar senha *", type="password")

        lgpd_ok = st.checkbox("Declaro veracidade das informações e ciência da LGPD.")
        enviado = st.form_submit_button("Solicitar cadastro", use_container_width=True)

    if not enviado:
        return

    nome_limpo = " ".join(nome_completo.strip().split())
    oab_num_limpo = _apenas_digitos(oab_numero)
    cpf_limpo = _apenas_digitos(cpf)
    telefone_limpo = _apenas_digitos(telefone)
    email_limpo = email.strip().lower()

    if not nome_limpo or not oab_num_limpo or len(cpf_limpo) != 11 or "@" not in email_limpo:
        st.warning("⚠️ Verifique nome, OAB, CPF (11 dígitos) e e-mail.")
        return

    if len(telefone_limpo) < 10:
        st.warning("⚠️ Informe um telefone válido com DDD.")
        return

    if len(senha) < 8 or senha != confirmar_senha:
        st.warning("⚠️ A senha deve ter ao menos 8 caracteres e coincidir com a confirmação.")
        return

    if not lgpd_ok:
        st.warning("⚠️ Confirme a declaração da LGPD para continuar.")
        return

    if supabase_client is None:
        st.error("❌ Cliente do Supabase indisponível.")
        return

    oab_formatada = f"OAB/{oab_uf} {oab_num_limpo}"
    payload = {
        "nome_completo": nome_limpo,
        "oab": oab_formatada,
        "oab_numero": oab_num_limpo,
        "oab_uf": oab_uf,
        "cpf": cpf_limpo,
        "email": email_limpo,
        "telefone": telefone_limpo,
        "senha_hash": _hash_senha(senha),
        "unidade": unidade,
        "perfil": "ADVOGADO",
        "ativo": False,
        "status": "PENDENTE_CONFIRMACAO",
    }

    try:
        supabase_client.table("advogados_acesso").insert(payload).execute()
        st.success("✅ Cadastro enviado. Prossiga para **Confirmar Cadastro**.")
    except Exception as exc:
        st.error(f"❌ Falha ao salvar no Supabase: {exc}")