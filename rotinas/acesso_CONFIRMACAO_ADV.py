# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import bcrypt
import secrets
import streamlit as st
from supabase import Client

try:
    from rotinas.db import obter_supabase
except ModuleNotFoundError as exc:
    if exc.name not in ("rotinas", "rotinas.db"):
        raise
    from db import obter_supabase

try:
    from rotinas.validacoes import validar_email
except ModuleNotFoundError as exc:
    if exc.name not in ("rotinas", "rotinas.validacoes"):
        raise
    from validacoes import validar_email

try:
    from rotinas.acesso_LOG import mascarar_identificador, registrar_log_evento
except ModuleNotFoundError:
    try:
        from acesso_LOG import mascarar_identificador, registrar_log_evento
    except Exception:
        mascarar_identificador = None
        registrar_log_evento = None
except Exception:
    mascarar_identificador = None
    registrar_log_evento = None


TABELA_ADVOGADOS = "advogados"
ROTINA_LOG = "acesso_CONFIRMACAO_ADV"
STATUS_PENDENTE = "PENDENTE_CONFIRMACAO"
STATUS_ATIVO = "ATIVO"


def _registrar_evento_log(
    supabase: Client | None,
    acao: str,
    email_alvo: str | None = None,
    *,
    num_reg_alvo=None,
    campos_alterados: list[str] | None = None,
    info_ant: dict | None = None,
    info_atual: dict | None = None,
    resultado: str = "SUCESSO",
    detalhe: str | None = None,
) -> None:
    if not callable(registrar_log_evento):
        return
    try:
        usuario_log = (
            mascarar_identificador(email_alvo)
            if callable(mascarar_identificador)
            else "ANONIMO"
        )
        registrar_log_evento(
            supabase_client=supabase,
            rotina=ROTINA_LOG,
            acao=acao,
            usuario=usuario_log,
            tabela_afetada=TABELA_ADVOGADOS,
            num_reg_alvo=num_reg_alvo,
            campos_alterados=campos_alterados,
            info_ant=info_ant,
            info_atual=info_atual,
            resultado=resultado,
            detalhe=detalhe,
        )
    except Exception as exc_log:
        print(f"[AVISO LOG CONFIRMACAO ADV] {exc_log}")


def _verificar_senha(senha_digitada: str, senha_hash: str) -> bool:
    if not senha_digitada or not senha_hash:
        return False
    try:
        return bcrypt.checkpw(
            senha_digitada.encode("utf-8"),
            senha_hash.encode("utf-8"),
        )
    except Exception:
        return False


def _buscar_email_pendente_por_token(supabase: Client, token_url: str) -> str:
    candidatos_token = [token_url]
    for variante in (token_url.lower(), token_url.upper()):
        if variante != token_url and variante not in candidatos_token:
            candidatos_token.append(variante)

    for tok in candidatos_token:
        try:
            res_email = (
                supabase.table(TABELA_ADVOGADOS)
                .select("email")
                .eq("token", tok)
                .eq("status", STATUS_PENDENTE)
                .order("num_reg", desc=True)
                .limit(1)
                .execute()
            )
            if res_email.data:
                email_encontrado = str(res_email.data[0].get("email") or "").strip().lower()
                if email_encontrado:
                    return email_encontrado
        except Exception as exc:
            print(f"[ERRO BUSCA EMAIL POR TOKEN] {exc}")
            break
    return ""


def _voltar_ao_menu() -> None:
    st.session_state["ativacao_concluida"] = False
    st.session_state.pop("ultimo_token_ativado", None)
    st.session_state["pagina"] = "menu"
    st.query_params.clear()
    st.rerun()


def _limpar_parametros_ativacao() -> None:
    st.session_state["ativacao_concluida"] = False
    st.session_state.pop("ultimo_token_ativado", None)
    st.session_state["pagina"] = "confirmar_acesso"
    st.query_params.clear()
    st.rerun()


def _ativar_enter_confirmacao() -> None:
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
            if (doc._enterConfirmFormBound) return;
            doc._enterConfirmFormBound = true;

            function ehFormConfirmacao(form) {
                if (!form) return false;
                const btn = form.querySelector('[data-testid="stFormSubmitButton"] button');
                const textoBtn = (btn ? btn.textContent : "").toLowerCase();
                return textoBtn.includes("confirmar e ativar cadastro");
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
                if (!ehFormConfirmacao(form)) return;

                e.preventDefault();
                e.stopImmediatePropagation();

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
                if (form._lastEnterConfirmSubmit && agora - form._lastEnterConfirmSubmit < 600) return;
                form._lastEnterConfirmSubmit = agora;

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


def render_confirmar_acesso(supabase_client: Client | None = None) -> None:
    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>✅ Confirmação de Token / Ativação</h2>",
        unsafe_allow_html=True,
    )
    st.markdown(
        "<p style='text-align: center;'>Informe o e-mail cadastrado, o token recebido por e-mail e sua senha cadastrada para ativar seu acesso.</p>",
        unsafe_allow_html=True,
    )

    if "ativacao_concluida" not in st.session_state:
        st.session_state["ativacao_concluida"] = False

    token_url = str(st.query_params.get("token", "")).strip()
    email_url = str(
        st.query_params.get("email") or st.query_params.get("mail") or ""
    ).strip().lower()

    ultimo_token_ativado = str(st.session_state.get("ultimo_token_ativado") or "").strip().lower()
    if (
        token_url
        and st.session_state.get("ativacao_concluida")
        and token_url.lower() != ultimo_token_ativado
    ):
        st.session_state["ativacao_concluida"] = False
        st.session_state.pop("ultimo_token_ativado", None)

    if st.session_state["ativacao_concluida"]:
        st.success(
            "🎉 **Cadastro confirmado e ativado com sucesso!**\n\n"
            "Seu e-mail e senha foram validados, e o sistema já está liberado para uso."
        )
        if st.button("Voltar ao Menu", key="btn_pos_ativacao_menu", width="stretch"):
            _voltar_ao_menu()
        return

    supabase_lookup = None
    if token_url and not email_url:
        supabase_lookup = supabase_client if supabase_client is not None else obter_supabase()
        if supabase_lookup:
            email_url = _buscar_email_pendente_por_token(supabase_lookup, token_url)

    with st.form("form_confirmacao"):
        email_digitado = st.text_input(
            "E-mail Cadastrado *",
            value=email_url,
            autocomplete="email",
            disabled=bool(email_url),
            key=f"confirm_email_{'locked' if email_url else 'free'}",
        )
        token_digitado = st.text_input(
            "Token de Ativação recebido por e-mail *",
            value=token_url,
            autocomplete="off",
            disabled=bool(token_url),
            key=f"confirm_token_{'locked' if token_url else 'free'}",
        )
        senha_digitada = st.text_input(
            "Senha *",
            type="password",
            placeholder="Digite sua senha cadastrada",
            help="Digite a sua senha cadastrada no formulário de primeiro acesso para confirmar a ativação.",
            autocomplete="current-password",
            key="confirm_senha",
        )
        btn_confirmar = st.form_submit_button("Confirmar e Ativar Cadastro", width="stretch")

    _ativar_enter_confirmacao()

    if email_url or token_url:
        if st.button(
            "🔄 Digitar outro e-mail / token",
            key="btn_liberar_campos_ativacao",
            width="stretch",
        ):
            _limpar_parametros_ativacao()

    if not btn_confirmar:
        return

    email_alvo = (email_url or email_digitado).strip().lower()
    token_alvo = (token_url or token_digitado).strip()

    if not email_alvo or not token_alvo or not senha_digitada:
        st.error("❌ Preencha o e-mail, o token de ativação e a senha cadastrada.")
        return

    if not validar_email(email_alvo):
        st.error("❌ Informe um e-mail cadastrado válido.")
        return

    supabase = (
        supabase_client
        if supabase_client is not None
        else (supabase_lookup if supabase_lookup is not None else obter_supabase())
    )
    if not supabase:
        return

    try:
        resposta = (
            supabase.table(TABELA_ADVOGADOS)
            .select("num_reg, email, senha, token, status")
            .eq("email", email_alvo)
            .order("num_reg", desc=True)
            .limit(20)
            .execute()
        )
        registros = resposta.data if resposta.data else []

        if not registros:
            _registrar_evento_log(
                supabase,
                acao="CONFIRMACAO_EMAIL_NAO_ENCONTRADO",
                email_alvo=email_alvo,
                resultado="FALHA",
                detalhe="E-mail não localizado na confirmação de token",
            )
            st.error("❌ E-mail não encontrado na base de advogados cadastrados.")
            return

        token_alvo_norm = token_alvo.lower()
        pendentes = [
            reg
            for reg in registros
            if str(reg.get("status") or "").strip().upper() == STATUS_PENDENTE
        ]
        correspondencias_token = [
            reg
            for reg in pendentes
            if reg.get("token")
            and secrets.compare_digest(
                str(reg.get("token")).strip().lower(),
                token_alvo_norm,
            )
        ]

        if not correspondencias_token:
            if not pendentes and any(
                str(reg.get("status") or "").strip().upper() == STATUS_ATIVO
                for reg in registros
            ):
                _registrar_evento_log(
                    supabase,
                    acao="CONFIRMACAO_JA_ATIVO",
                    email_alvo=email_alvo,
                    resultado="BLOQUEADO",
                    detalhe="Tentativa de ativação em cadastro já ATIVO",
                )
                st.info(
                    "ℹ️ Este cadastro já está **ATIVO**. "
                    "Você já pode acessar o sistema normalmente pela opção **AGENDAMENTO**."
                )
            else:
                _registrar_evento_log(
                    supabase,
                    acao="CONFIRMACAO_TOKEN_INVALIDO",
                    email_alvo=email_alvo,
                    resultado="FALHA",
                    detalhe="Token de ativação inválido ou já utilizado",
                )
                st.error(
                    "❌ Token de ativação inválido ou já utilizado. "
                    "Verifique o código recebido em seu e-mail."
                )
            return

        registro_valido = None
        for reg in correspondencias_token:
            senha_hash = str(reg.get("senha") or "").strip()
            if _verificar_senha(senha_digitada, senha_hash):
                registro_valido = reg
                break

        if not registro_valido:
            _registrar_evento_log(
                supabase,
                acao="CONFIRMACAO_SENHA_INVALIDA",
                email_alvo=email_alvo,
                num_reg_alvo=correspondencias_token[0].get("num_reg"),
                resultado="FALHA",
                detalhe="Senha incorreta na confirmação de ativação",
            )
            st.error("❌ Senha incorreta. Informe a mesma senha definida no cadastro.")
            return

        num_reg_alvo = registro_valido.get("num_reg")
        if num_reg_alvo is None:
            st.error("❌ Não foi possível identificar o registro para ativação.")
            return

        res_update = (
            supabase.table(TABELA_ADVOGADOS)
            .update({"status": STATUS_ATIVO, "token": None})
            .eq("num_reg", num_reg_alvo)
            .eq("status", STATUS_PENDENTE)
            .execute()
        )
        if not res_update.data:
            _registrar_evento_log(
                supabase,
                acao="CONFIRMACAO_ADV",
                email_alvo=email_alvo,
                num_reg_alvo=num_reg_alvo,
                resultado="FALHA",
                detalhe="UPDATE de ativação não retornou registros",
            )
            st.error(
                "❌ Não foi possível concluir a ativação no banco de dados. "
                "Tente novamente ou contate o administrador."
            )
            return

        _registrar_evento_log(
            supabase,
            acao="CONFIRMACAO_ADV",
            email_alvo=email_alvo,
            num_reg_alvo=num_reg_alvo,
            campos_alterados=["status", "token"],
            info_ant={"status": STATUS_PENDENTE, "token": "[PRESENTE]"},
            info_atual={"status": STATUS_ATIVO, "token": None},
            resultado="SUCESSO",
            detalhe="Cadastro confirmado e ativado via token e senha",
        )

        st.session_state["ativacao_concluida"] = True
        st.session_state["ultimo_token_ativado"] = token_alvo
        st.query_params.clear()
        st.toast("Cadastro ativado com sucesso!", icon="✅")
        st.rerun()

    except Exception as exc:
        print(f"[ERRO CONFIRMACAO SUPABASE] {exc}")
        _registrar_evento_log(
            supabase,
            acao="CONFIRMACAO_ADV",
            email_alvo=email_alvo,
            resultado="FALHA",
            detalhe=f"Erro ao confirmar cadastro ({type(exc).__name__})",
        )
        st.error(
            "❌ Erro ao confirmar o cadastro no Supabase. "
            "Tente novamente ou contate o administrador."
        )
