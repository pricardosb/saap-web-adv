# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import re
import bcrypt
import streamlit as st
from supabase import create_client, Client


TABELA_ADVOGADOS = "advogados"
STATUS_PENDENTE = "PENDENTE_CONFIRMACAO"
STATUS_ATIVO = "ATIVO"

UFS_VALIDAS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA",
    "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN",
    "RS", "RO", "RR", "SC", "SP", "SE", "TO",
}


def _apenas_digitos(valor: str) -> str:
    return re.sub(r"\D", "", valor or "")


def _validar_email(email: str) -> bool:
    padrao = r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$"
    return re.match(padrao, email) is not None


def _normalizar_e_validar_oab(oab: str) -> tuple[bool, str]:
    """
    Aceita formatos como: BA12345, BA-12345, 12.345/BA, BA12345S
    Retorna (valido: bool, oab_padronizada: str)
    """
    limpa = re.sub(r"[^A-Za-z0-9]", "", str(oab)).upper()

    # Caso 1: UF no início -> ex: BA12345 ou BA12345S
    m1 = re.match(r"^([A-Z]{2})(\d{1,6})([A-Z]?)$", limpa)
    if m1:
        uf, num, sufixo = m1.groups()
        if uf in UFS_VALIDAS:
            return True, f"{uf}{num}{sufixo}"

    # Caso 2: UF no final -> ex: 12345BA ou 12345SBA
    m2 = re.match(r"^(\d{1,6})([A-Z]?)([A-Z]{2})$", limpa)
    if m2:
        num, sufixo, uf = m2.groups()
        if uf in UFS_VALIDAS:
            return True, f"{uf}{num}{sufixo}"

    return False, ""


def _identificar_credencial(valor: str) -> tuple[str | None, str]:
    """
    Identifica se o texto informado é E-mail, OAB ou CPF.
    Retorna (campo_banco, valor_normalizado) ou (None, "").
    """
    texto = (valor or "").strip()
    if not texto:
        return None, ""

    if "@" in texto:
        email_limpo = texto.lower()
        if _validar_email(email_limpo):
            return "email", email_limpo
        return None, ""

    oab_valida, oab_padrao = _normalizar_e_validar_oab(texto)
    if oab_valida:
        return "oab", oab_padrao

    if re.fullmatch(r"[\d.\-\s]+", texto):
        cpf_limpo = _apenas_digitos(texto)
        if len(cpf_limpo) == 11:
            return "cpf", cpf_limpo

    return None, ""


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


def _ativar_enter_login() -> None:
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

            const doc = window.parent.document;
            if (doc._enterLoginFormBound) return;
            doc._enterLoginFormBound = true;

            function ehFormLogin(form) {
                if (!form) return false;
                const btn = form.querySelector('[data-testid="stFormSubmitButton"] button');
                const textoBtn = (btn ? btn.textContent : "").toLowerCase();
                const temCredenciais =
                    !!form.querySelector('input[autocomplete="username"]') &&
                    !!form.querySelector('input[autocomplete="current-password"]');
                return temCredenciais || textoBtn.includes("entrar no sistema");
            }

            doc.addEventListener("keydown", function(e) {
                if (e.key !== "Enter" || e.isComposing) return;
                const el = e.target;
                if (!el || el.tagName !== "INPUT") return;
                if (
                    el.type === "checkbox" ||
                    el.type === "radio" ||
                    el.type === "submit" ||
                    el.type === "button" ||
                    el.type === "hidden"
                ) return;

                const form = el.closest('[data-testid="stForm"]');
                if (!ehFormLogin(form)) return;

                e.preventDefault();
                e.stopPropagation();

                const focusables = Array.from(
                    form.querySelectorAll(
                        'input:not([disabled]):not([readonly]):not([type="hidden"]):not([type="checkbox"]):not([type="radio"]):not([type="submit"]):not([type="button"])'
                    )
                ).filter(item => item.offsetParent !== null);

                const idx = focusables.indexOf(el);
                if (idx === -1) return;

                if (idx + 1 < focusables.length) {
                    focusables[idx + 1].focus();
                    if (typeof focusables[idx + 1].select === "function") {
                        focusables[idx + 1].select();
                    }
                    return;
                }

                if (e.repeat) return;
                const agora = Date.now();
                if (form._lastEnterSubmit && agora - form._lastEnterSubmit < 600) return;
                form._lastEnterSubmit = agora;

                const btnSubmit =
                    form.querySelector('[data-testid="stFormSubmitButton"] button') ||
                    form.querySelector('button[type="submit"]');
                if (!btnSubmit || btnSubmit.disabled) return;

                el.blur();
                setTimeout(function() {
                    if (doc.body.contains(btnSubmit) && !btnSubmit.disabled) {
                        btnSubmit.click();
                    }
                }, 60);
            }, true);
        })();
        </script>
        """,
        height=1,
        width=1,
    )


def render_tela_login(
    modulo_destino: str = "Agendamento de Entrevista",
    supabase_client: Client | None = None,
) -> None:
    titulo_modulo = modulo_destino.replace("_", " ").title()
    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>🔐 Acesso Restrito — Advogados</h2>",
        unsafe_allow_html=True,
    )
    st.markdown(
        f"<p style='text-align: center; color: #555;'>Para acessar <b>{titulo_modulo}</b>, informe seu e-mail, OAB ou CPF e sua senha cadastrada:</p>",
        unsafe_allow_html=True,
    )

    _, col2, _ = st.columns([1, 2, 1])

    with col2:
        with st.form(key="form_login_usuario"):
            identificador_input = st.text_input(
                "E-mail, OAB ou CPF",
                placeholder="Ex.: advogado@escritorio.com.br, BA12345 ou 000.000.000-00",
                autocomplete="username",
            )
            senha_input = st.text_input(
                "Senha",
                type="password",
                placeholder="Digite sua senha cadastrada",
                autocomplete="current-password",
            )
            submit_login = st.form_submit_button("Entrar no Sistema", width="stretch")

        _ativar_enter_login()

        if submit_login:
            identificador_bruto = identificador_input.strip()

            if not identificador_bruto or not senha_input:
                st.error("❌ Preencha o e-mail, OAB ou CPF e a senha.")
            else:
                campo_busca, valor_busca = _identificar_credencial(identificador_bruto)
                if not campo_busca:
                    st.error("❌ Informe um e-mail, OAB (ex.: BA12345) ou CPF (11 dígitos) válido.")
                    return

                supabase = supabase_client if supabase_client is not None else obter_supabase()
                if not supabase:
                    return

                try:
                    resposta = (
                        supabase.table(TABELA_ADVOGADOS)
                        .select("num_reg, nome, oab, cpf, email, senha, status")
                        .eq(campo_busca, valor_busca)
                        .limit(1)
                        .execute()
                    )
                    registros = resposta.data if resposta.data else []

                    if not registros:
                        msgs_nao_encontrado = {
                            "email": "E-mail não encontrado",
                            "oab": "OAB não encontrada",
                            "cpf": "CPF não encontrado",
                        }
                        st.error(f"❌ {msgs_nao_encontrado[campo_busca]} na base de advogados cadastrados.")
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
        if st.button("📝 Fazer Cadastro", width="stretch", key="btn_ir_cadastro_login"):
            st.session_state["pagina"] = "cadastrar_acesso"
            st.rerun()
    with col_b:
        if st.button("🔑 Esqueci a Senha", width="stretch", key="btn_ir_esqueci_senha_login"):
            st.session_state["pagina"] = "esqueci_senha"
            st.rerun()