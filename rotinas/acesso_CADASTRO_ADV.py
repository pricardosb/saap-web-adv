# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import re
import hashlib
import importlib
from datetime import datetime, timezone
import streamlit as st
import streamlit.components.v1 as components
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


def _ativar_enter_proximo_campo() -> None:
    components.html(
        """
        <script>
        (function() {
            const doc = window.parent.document;
            if (doc._enterNextFieldBound) return;
            doc._enterNextFieldBound = true;

            doc.addEventListener("keydown", function(e) {
                if (e.key !== "Enter") return;
                const el = e.target;
                if (!el || el.tagName !== "INPUT") return;
                if (el.type === "checkbox" || el.type === "submit" || el.type === "button") return;

                const form = el.closest('[data-testid="stForm"]');
                if (!form) return;

                e.preventDefault();
                e.stopPropagation();

                const focusables = Array.from(
                    form.querySelectorAll('input:not([disabled]):not([type="hidden"]), select:not([disabled])')
                ).filter(item => item.offsetParent !== null);

                const idx = focusables.indexOf(el);
                if (idx > -1 && idx + 1 < focusables.length) {
                    focusables[idx + 1].focus();
                    if (typeof focusables[idx + 1].select === "function") {
                        focusables[idx + 1].select();
                    }
                }
            }, true);
        })();
        </script>
        """,
        height=0,
        width=0,
    )


def render_cadastrar_acesso(supabase_client: Client | None = None) -> None:
    st.markdown(
        """
        <style>
            [data-testid="stForm"] [data-testid="stVerticalBlock"] {
                gap: 0.35rem !important;
            }
            [data-testid="stForm"] .stTextInput,
            [data-testid="stForm"] .stSelectbox {
                margin-bottom: 0.15rem !important;
            }
            [data-testid="stForm"] label {
                margin-bottom: 0.1rem !important;
                font-size: 0.88rem !important;
            }
            [data-testid="stForm"] input {
                padding-top: 0.32rem !important;
                padding-bottom: 0.32rem !important;
                min-height: 2.1rem !important;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.subheader("Cadastro de Acesso — Advocacia")
    st.caption("Preencha os dados profissionais para solicitar acesso ao SAAP - WEB.")

    unidade = st.session_state.get("unidade_selecionada", "CPFS")

    with st.form("form_cadastro_adv", clear_on_submit=False):
        col1, col2 = st.columns(2, gap="small")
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
            telefone = st.text_input("Telefone / WhatsApp *", placeholder="(75) 99999-9999")

        with col2:
            email = st.text_input("E-mail profissional *", placeholder="advogado@escritorio.com.br")
            confirmar_email = st.text_input("Confirmar e-mail *", placeholder="Repita o e-mail informado")
            senha = st.text_input("Senha de acesso *", type="password", help="Mínimo de 8 caracteres.")
            confirmar_senha = st.text_input("Confirmar senha *", type="password")

        # Caixa fechada por padrão; abre ao clicar na seta para baixo e chama render_politica_privacidade()
        with st.expander("LGPD — Lei nº 13.709/2018 (clique para ler)", expanded=False):
            _render_conteudo_lgpd(supabase_client)

        lgpd_ok = st.checkbox(
            "Li, compreendi e aceito os termos da Lei nº 13.709/2018 (LGPD)."
        )

        enviado = st.form_submit_button("Solicitar cadastro", use_container_width=True)

    _ativar_enter_proximo_campo()

    if not enviado:
        return

    nome_limpo = " ".join(nome_completo.strip().split())
    oab_num_limpo = _apenas_digitos(oab_numero)
    cpf_limpo = _apenas_digitos(cpf)
    telefone_limpo = _apenas_digitos(telefone)
    email_limpo = email.strip().lower()
    confirmar_email_limpo = confirmar_email.strip().lower()

    if not nome_limpo or not oab_num_limpo or len(cpf_limpo) != 11 or "@" not in email_limpo:
        st.warning("⚠️ Verifique nome completo, número da OAB, CPF (11 dígitos) e e-mail.")
        return

    if not _validar_cpf(cpf_limpo):
        st.warning("⚠️ CPF inválido. Confira os dígitos informados.")
        return

    if len(telefone_limpo) < 10:
        st.warning("⚠️ Informe um telefone válido com DDD.")
        return

    if email_limpo != confirmar_email_limpo:
        st.warning("⚠️ A confirmação de e-mail não confere.")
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