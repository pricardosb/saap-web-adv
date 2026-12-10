# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import re
import hashlib
import importlib
from datetime import datetime, timezone
import streamlit as st
from supabase import Client


def _apenas_digitos(valor: str) -> str:
    return re.sub(r"\D", "", valor or "")


def _validar_cpf(cpf: str) -> bool:
    digitos = _apenas_digitos(cpf)
    if len(digitos) != 11 or digitos == digitos[0] * 11:
        return False

    soma1 = sum(int(digitos[i]) * (10 - i) for i in range(9))
    d1 = (soma1 * 10) % 11
    d1 = 0 if d1 == 10 else d1

    soma2 = sum(int(digitos[i]) * (11 - i) for i in range(10))
    d2 = (soma2 * 10) % 11
    d2 = 0 if d2 == 10 else d2

    return digitos[-2:] == f"{d1}{d2}"


def _hash_senha(senha: str) -> str:
    return hashlib.sha256(senha.encode("utf-8")).hexdigest()


def _carregar_modulo_lgpd():
    for candidato in ("rotinas.LGPD", "LGPD"):
        try:
            return importlib.import_module(candidato), None
        except ModuleNotFoundError:
            continue
        except Exception as exc:
            return None, str(exc)
    return None, "Arquivo LGPD.py não encontrado em rotinas/ nem na raiz."


def _render_conteudo_lgpd(supabase_client: Client | None = None) -> None:
    modulo_lgpd, erro = _carregar_modulo_lgpd()

    if modulo_lgpd is not None:
        for nome_fn in (
            "render_politica_privacidade",
            "render_lgpd",
            "render",
            "exibir_lgpd",
            "mostrar_lgpd",
        ):
            fn = getattr(modulo_lgpd, nome_fn, None)
            if callable(fn):
                try:
                    fn(supabase_client)
                except TypeError:
                    fn()
                return

        for nome_var in ("TEXTO_LGPD", "LGPD_TEXTO", "TEXTO"):
            texto = getattr(modulo_lgpd, nome_var, None)
            if isinstance(texto, str) and texto.strip():
                st.markdown(texto)
                return

    if erro:
        st.caption(f"Aviso ao carregar LGPD.py: {erro}")

    st.markdown(
        "Termo de Ciência e Consentimento — Lei Geral de Proteção de Dados "
        "(Lei nº 13.709/2018): os dados coletados serão utilizados exclusivamente "
        "para validação de cadastro, controle de acesso e agendamento institucional."
    )

def render_cadastrar_acesso(supabase_client: Client | None = None) -> None:
    st.subheader("Cadastro de Acesso — Advocacia")
    st.caption("Preencha os dados profissionais para solicitar acesso ao SAAP - WEB.")

    unidade_padrao = st.session_state.get("unidade_selecionada", "CPFS")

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
            cpf = st.text_input("CPF *", placeholder="Apenas números ou 000.000.000-00")

        with col2:
            email = st.text_input("E-mail profissional *", placeholder="advogado@escritorio.com.br")
            telefone = st.text_input("Telefone / WhatsApp *", placeholder="(75) 99999-9999")
            senha = st.text_input("Senha de acesso *", type="password", help="Mínimo de 8 caracteres.")
            confirmar_senha = st.text_input("Confirmar senha *", type="password")

        unidade = st.text_input("Unidade prisional", value=unidade_padrao, disabled=True)

        # Caixa fechada por padrão; abre ao clicar na seta para baixo
        with st.expander("LGPD — Lei nº 13.709/2018 (clique para ler)", expanded=False):
            _render_conteudo_lgpd(supabase_client)

        # Aceite dos termos logo após a caixa e antes do botão de envio
        lgpd_ok = st.checkbox(
            "Li, compreendi e aceito os termos da Lei nº 13.709/2018 (LGPD)."
        )

        enviado = st.form_submit_button("Solicitar cadastro", use_container_width=True)

    if not enviado:
        return

    nome_limpo = " ".join(nome_completo.strip().split())
    oab_num_limpo = _apenas_digitos(oab_numero)
    cpf_limpo = _apenas_digitos(cpf)
    telefone_limpo = _apenas_digitos(telefone)
    email_limpo = email.strip().lower()

    if not nome_limpo or not oab_num_limpo or len(cpf_limpo) != 11 or "@" not in email_limpo:
        st.warning("⚠️ Verifique nome completo, número da OAB, CPF (11 dígitos) e e-mail.")
        return

    if not _validar_cpf(cpf_limpo):
        st.warning("⚠️ CPF inválido. Confira os dígitos informados.")
        return

    if len(telefone_limpo) < 10:
        st.warning("⚠️ Informe um telefone válido com DDD.")
        return

    if len(senha) < 8 or senha != confirmar_senha:
        st.warning("⚠️ A senha deve ter pelo menos 8 caracteres e coincidir com a confirmação.")
        return

    if not lgpd_ok:
        st.warning("⚠️ É obrigatório aceitar os termos da LGPD (Lei nº 13.709/2018) para concluir o cadastro.")
        return

    if supabase_client is None:
        st.error("❌ Cliente do Supabase indisponível. Verifique `st.secrets`.")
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
        "lgpd_aceite": True,
        "lgpd_aceite_em": datetime.now(timezone.utc).isoformat(),
    }

    try:
        supabase_client.table("advogados_acesso").insert(payload).execute()
        st.success("✅ Cadastro enviado com sucesso. Prossiga para **Confirmar Cadastro**.")
    except Exception as exc:
        st.error(f"❌ Falha ao salvar no Supabase: {exc}")