# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import re
import bcrypt
import importlib
from datetime import datetime, timezone
import streamlit as st
import streamlit.components.v1 as components
from supabase import Client


UFS_VALIDAS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA",
    "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN",
    "RS", "RO", "RR", "SC", "SP", "SE", "TO",
}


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


def _normalizar_e_validar_oab(oab: str):
    """
    Aceita formatos como: BA12345, BA-12345, 12.345/BA, BA12345S
    Retorna (valido: bool, oab_padronizada: str, oab_uf: str, oab_numero: str)
    """
    limpa = re.sub(r"[^A-Za-z0-9]", "", str(oab)).upper()

    # Caso 1: UF no início -> ex: BA12345 ou BA12345S
    m1 = re.match(r"^([A-Z]{2})(\d{1,6})([A-Z]?)$", limpa)
    if m1:
        uf, num, sufixo = m1.groups()
        if uf in UFS_VALIDAS:
            return True, f"{uf}{num}{sufixo}", uf, f"{num}{sufixo}"

    # Caso 2: UF no final -> ex: 12345BA ou 12345SBA
    m2 = re.match(r"^(\d{1,6})([A-Z]?)([A-Z]{2})$", limpa)
    if m2:
        num, sufixo, uf = m2.groups()
        if uf in UFS_VALIDAS:
            return True, f"{uf}{num}{sufixo}", uf, f"{num}{sufixo}"

    return False, "", "", ""


def _validar_email(email: str) -> bool:
    padrao = r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$"
    return re.match(padrao, email) is not None


def _validar_forca_senha(senha: str) -> bool:
    if len(senha) < 8:
        return False
    if not re.search(r"[A-Z]", senha):
        return False
    if not re.search(r"[a-z]", senha):
        return False
    if not re.search(r"\d", senha):
        return False
    if not re.search(r"[^A-Za-z0-9\s]", senha):
        return False
    return True


def _hash_senha(senha: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(senha.encode("utf-8"), salt).decode("utf-8")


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
            oab_input = st.text_input(
                "OAB *",
                placeholder="Ex.: BA12345",
                help="Informe a UF e o número da OAB (ex.: BA12345 ou 12345/BA).",
            )
            cpf = st.text_input("CPF *", placeholder="Apenas números ou 000.000.000-00")
            telefone = st.text_input("Telefone / WhatsApp *", placeholder="(75) 99999-9999")

        with col2:
            email = st.text_input("E-mail profissional *", placeholder="advogado@escritorio.com.br")
            confirmar_email = st.text_input("Confirmar e-mail *", placeholder="Repita o e-mail informado")
            senha = st.text_input(
                "Senha de acesso * (Modelo: Adv@2026)",
                type="password",
                placeholder="Modelo: Adv@2026",
                help="Modelo: Adv@2026 — Mínimo de 8 caracteres, com letra maiúscula, minúscula, número e caractere especial.",
            )
            st.caption("Modelo de senha: **Adv@2026** (mín. 8 caracteres, maiúscula, minúscula, número e caractere especial)")
            confirmar_senha = st.text_input("Confirmar senha *", type="password")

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
    oab_valida, oab_padrao, oab_uf, oab_num_limpo = _normalizar_e_validar_oab(oab_input)
    cpf_limpo = _apenas_digitos(cpf)
    telefone_limpo = _apenas_digitos(telefone)
    email_limpo = email.strip().lower()
    confirmar_email_limpo = confirmar_email.strip().lower()

    # Coleta TODAS as pendências do formulário
    erros = []

    if not nome_limpo:
        erros.append("O campo **Nome completo** é obrigatório.")

    if not oab_input.strip():
        erros.append("O campo **OAB** é obrigatório.")
    elif not oab_valida:
        erros.append("A **OAB** é inválida. Utilize o modelo com UF e número (ex.: BA12345 ou 12345/BA).")

    if not cpf_limpo:
        erros.append("O campo **CPF** é obrigatório.")
    elif len(cpf_limpo) != 11 or not _validar_cpf(cpf_limpo):
        erros.append("O **CPF** informado é inválido. Confira os 11 dígitos.")

    if not telefone_limpo:
        erros.append("O campo **Telefone / WhatsApp** é obrigatório.")
    elif len(telefone_limpo) < 10:
        erros.append("Informe um **Telefone / WhatsApp** válido com DDD.")

    if not email_limpo:
        erros.append("O campo **E-mail profissional** é obrigatório.")
    elif not _validar_email(email_limpo):
        erros.append("Informe um **E-mail profissional** válido.")

    if not confirmar_email_limpo:
        erros.append("O campo **Confirmar e-mail** é obrigatório.")
    elif email_limpo and email_limpo != confirmar_email_limpo:
        erros.append("A **confirmação de e-mail** não confere com o e-mail informado.")

    if not senha:
        erros.append("O campo **Senha de acesso** é obrigatório.")
    elif not _validar_forca_senha(senha):
        erros.append(
            "A **Senha de acesso** não atende ao modelo exigido (ex.: Adv@2026): "
            "mínimo de 8 caracteres, com pelo menos 1 letra maiúscula, 1 letra minúscula, "
            "1 número e 1 caractere especial."
        )

    if not confirmar_senha:
        erros.append("O campo **Confirmar senha** é obrigatório.")
    elif senha and senha != confirmar_senha:
        erros.append("A **confirmação de senha** não confere com a senha informada.")

    if not lgpd_ok:
        erros.append("É obrigatório aceitar os termos da **LGPD (Lei nº 13.709/2018)**.")

    if erros:
        st.warning(
            "⚠️ **Foram encontradas as seguintes pendências no formulário:**\n\n"
            + "\n".join(f"- {erro}" for erro in erros)
        )
        return

    if supabase_client is None:
        st.error("❌ Cliente do Supabase indisponível. Verifique `st.secrets`.")
        return

    payload = {
        "nome_completo": nome_limpo,
        "oab": oab_padrao,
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