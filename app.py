# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import hmac
import inspect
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
    "login_adv",
    "lgpd",
    "seguranca",
}

st.set_page_config(page_title="ADVOGADOS | Agendamento | Versão 1.0", layout="wide")

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

ROTINAS_COM_ERRO: set[str] = set()


def _carregar_rotina(nome_modulo: str):
    for candidato in (f"rotinas.{nome_modulo}", nome_modulo):
        try:
            return importlib.import_module(candidato)
        except ModuleNotFoundError as exc:
            if exc.name in ("rotinas", candidato, nome_modulo):
                continue
            ROTINAS_COM_ERRO.add(nome_modulo)
            print(f"[ERRO DEPENDENCIA ROTINA] {candidato}: {exc}")
            return None
        except Exception as exc:
            ROTINAS_COM_ERRO.add(nome_modulo)
            print(f"[ERRO IMPORT ROTINA] {candidato}: {exc}")
            return None
    ROTINAS_COM_ERRO.add(nome_modulo)
    print(f"[AVISO ROTINA NAO ENCONTRADA] {nome_modulo}")
    return None


acesso_LOG = _carregar_rotina("acesso_LOG")
acesso_CADASTRO_ADV = _carregar_rotina("acesso_CADASTRO_ADV")
acesso_CONFIRMACAO_ADV = _carregar_rotina("acesso_CONFIRMACAO_ADV")
acesso_ALTERACAO_ADV = _carregar_rotina("acesso_ALTERACAO_ADV")
acesso_EXCLUSAO_ADV = _carregar_rotina("acesso_EXCLUSAO_ADV")
acesso_ESQUECI_ADV = _carregar_rotina("acesso_ESQUECI_ADV")
acesso_LOGIN_ADV = _carregar_rotina("acesso_LOGIN_ADV")
acesso_AGENDA_ADV = _carregar_rotina("acesso_AGENDA_ADV")
seguranca_ADV = _carregar_rotina("seguranca_ADV")
LGPD_MOD = _carregar_rotina("LGPD")


# --- INICIALIZAÇÃO SEGURA DO ESTADO DA SESSÃO ---
if "ultimo_acesso" not in st.session_state:
    st.session_state["ultimo_acesso"] = time.time()
if "pagina" not in st.session_state:
    st.session_state["pagina"] = "menu"
if "usuario_logado" not in st.session_state:
    st.session_state["usuario_logado"] = None
if "pagina_fechada" not in st.session_state:
    st.session_state["pagina_fechada"] = False
if "footer_seguranca_aberto" not in st.session_state:
    st.session_state["footer_seguranca_aberto"] = False
if "seguranca_autenticado" not in st.session_state:
    st.session_state["seguranca_autenticado"] = False
st.session_state["unidade_selecionada"] = UNIDADE_PADRAO


# --- ROTEAMENTO VIA QUERY PARAM (COM ALLOWLIST) ---
nav_raw = str(st.query_params.get("nav", "")).strip().lower()
nav_alvo = ""
if nav_raw:
    if nav_raw in PAGINAS_VALIDAS:
        if nav_raw == "seguranca" and not st.session_state.get("seguranca_autenticado"):
            st.session_state["pagina"] = "menu"
            st.session_state["footer_seguranca_aberto"] = True
            st.query_params.clear()
        else:
            nav_alvo = nav_raw
            st.session_state["pagina"] = nav_alvo
            st.session_state["pagina_fechada"] = False
            if nav_alvo != "menu":
                st.session_state["footer_seguranca_aberto"] = False
                st.session_state.pop("erro_senha_seguranca", None)
    else:
        st.session_state["pagina"] = "menu"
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


def _obter_supabase_para_log() -> Client | None:
    try:
        url = str(st.secrets["SUPABASE_URL"]).strip()
        key = str(st.secrets["SUPABASE_KEY"]).strip()
        if not url or not key:
            return None
        return _criar_cliente_supabase(url, key)
    except Exception:
        return None


def _registrar_log_app(
    acao: str,
    usuario_dict: dict | None = None,
    *,
    resultado: str = "SUCESSO",
    detalhe: str | None = None,
    info_atual: dict | None = None,
    tabela_afetada: str = "advogados",
    supabase_client: Client | None = None,
) -> None:
    if acesso_LOG is None or not callable(getattr(acesso_LOG, "registrar_log_evento", None)):
        return
    try:
        client = supabase_client if supabase_client is not None else _obter_supabase_para_log()
        if client is None:
            return
        dados = usuario_dict if isinstance(usuario_dict, dict) else {}
        montar_fn = getattr(acesso_LOG, "montar_usuario_log", None)
        if callable(montar_fn):
            usuario_str = montar_fn(
                nome=dados.get("nome"),
                cpf=dados.get("cpf"),
                email=dados.get("email"),
                oab=dados.get("oab"),
                acao=acao,
            )
        else:
            usuario_str = str(dados.get("nome") or "ANONIMO")
        acesso_LOG.registrar_log_evento(
            supabase_client=client,
            rotina="app",
            acao=acao,
            usuario=usuario_str,
            tabela_afetada=tabela_afetada,
            num_reg_alvo=dados.get("num_reg"),
            info_atual=info_atual,
            resultado=resultado,
            detalhe=detalhe,
        )
    except Exception as exc:
        print(f"[ERRO LOG APP] {type(exc).__name__}: {exc}")


CHAVES_SEGURANCA_ADV = (
    "seg_adv_email_form_aberto",
    "seg_adv_msg_imprimir",
    "seg_adv_feedback_email",
    "seg_adv_visualizar_ativo",
    "seg_adv_visualizar_data",
    "seg_adv_logar_visualizacao",
    "seg_adv_data_relatorio",
    "seg_adv_email_destino",
)


def _limpar_estado_seguranca_adv() -> None:
    for chave in CHAVES_SEGURANCA_ADV:
        st.session_state.pop(chave, None)


def _limpar_sessao_local() -> None:
    st.session_state["usuario_logado"] = None
    st.session_state["seguranca_autenticado"] = False
    st.session_state["footer_seguranca_aberto"] = False
    for chave in (
        "ultimo_agendamento",
        "agenda_data_exibida",
        "login_tentativas_falhas",
        "login_bloqueio_expira",
        "login_bloqueio_contexto",
        "etapa_cpf_exclusao",
        "chk_alterar_senha_adv",
        "esqueci_etapa",
        "esqueci_email_alvo",
        "esqueci_senha_concluida",
        "ultimo_token_redefinido",
        "ativacao_concluida",
        "ultimo_token_ativado",
        "erro_senha_seguranca",
        *CHAVES_SEGURANCA_ADV,
    ):
        st.session_state.pop(chave, None)
    st.session_state["unidade_selecionada"] = UNIDADE_PADRAO


def _senha_seguranca_confere(senha_digitada: str) -> tuple[bool, str | None]:
    try:
        senha_configurada = str(st.secrets.get("SENHA_SEGURANCA", "")).strip()
    except Exception:
        return False, "❌ Não foi possível ler a senha de Segurança em st.secrets."

    if not senha_configurada:
        return False, "❌ SENHA_SEGURANCA não configurada no st.secrets."

    confere = hmac.compare_digest(
        senha_digitada.encode("utf-8"),
        senha_configurada.encode("utf-8"),
    )
    return confere, None


def realizar_navegacao(destino: str) -> None:
    destino_final = destino if destino in PAGINAS_VALIDAS else "menu"
    if st.session_state.get("pagina") == "seguranca" and destino_final != "seguranca":
        st.session_state["seguranca_autenticado"] = False
        _limpar_estado_seguranca_adv()
    if destino_final != "seguranca":
        st.session_state["footer_seguranca_aberto"] = False
        st.session_state.pop("erro_senha_seguranca", None)
    st.session_state["pagina"] = destino_final
    st.session_state["pagina_fechada"] = False
    st.session_state["ultimo_acesso"] = time.time()
    st.session_state["unidade_selecionada"] = UNIDADE_PADRAO
    st.query_params.clear()
    st.rerun()


def _chamar_com_supabase(fn, supabase_client: Client):
    try:
        sig = inspect.signature(fn)
    except (ValueError, TypeError):
        return fn(supabase_client)

    params = sig.parameters
    if "supabase_client" in params:
        return fn(supabase_client=supabase_client)

    aceita_posicional = any(
        p.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.VAR_POSITIONAL,
        )
        for p in params.values()
    )
    if aceita_posicional:
        return fn(supabase_client)
    return fn()


def _executar_rotina(
    modulo,
    nomes_funcoes: tuple[str, ...],
    mensagem_erro: str,
    exige_supabase: bool = True,
) -> None:
    pagina_log = str(st.session_state.get("pagina") or "desconhecida")
    fn = None
    if modulo is not None:
        for nome_fn in nomes_funcoes:
            candidato = getattr(modulo, nome_fn, None)
            if callable(candidato):
                fn = candidato
                break

    if not callable(fn):
        st.error(f"❌ {mensagem_erro}")
        return

    if not exige_supabase:
        try:
            fn()
        except Exception as exc:
            print(f"[ERRO ROTINA {pagina_log}]: {exc}")
            _registrar_log_app(
                acao="ERRO_ROTINA",
                usuario_dict=st.session_state.get("usuario_logado"),
                resultado="FALHA",
                info_atual={"pagina": pagina_log, "erro_tipo": type(exc).__name__},
                detalhe=f"Erro ao executar rotina {pagina_log} ({type(exc).__name__})",
            )
            st.error(f"❌ {mensagem_erro}")
        return

    supabase_client = obter_supabase()
    if not supabase_client:
        return

    try:
        _chamar_com_supabase(fn, supabase_client)
    except Exception as exc:
        print(f"[ERRO ROTINA {pagina_log}]: {exc}")
        _registrar_log_app(
            acao="ERRO_ROTINA",
            usuario_dict=st.session_state.get("usuario_logado"),
            resultado="FALHA",
            info_atual={"pagina": pagina_log, "erro_tipo": type(exc).__name__},
            detalhe=f"Erro ao executar rotina {pagina_log} ({type(exc).__name__})",
            supabase_client=supabase_client,
        )
        st.error(f"❌ {mensagem_erro}")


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


@st.cache_data(show_spinner=False)
def _ler_texto_css(caminho_css: str, mtime: float) -> str:
    return Path(caminho_css).read_text(encoding="utf-8")


def _carregar_css(nome_arquivo: str = "styles.css") -> None:
    caminho_css = ROOT_DIR / "assets" / nome_arquivo
    if not caminho_css.is_file():
        print(f"[AVISO CSS NAO ENCONTRADO] {caminho_css}")
        return
    try:
        css = _ler_texto_css(str(caminho_css), caminho_css.stat().st_mtime)
        st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)
    except Exception as exc:
        print(f"[ERRO AO CARREGAR CSS] {caminho_css}: {exc}")


_carregar_css()


# --- VERIFICAÇÃO DE INATIVIDADE (5 MINUTOS) ---
tempo_inativo = time.time() - float(st.session_state["ultimo_acesso"])
if tempo_inativo > TEMPO_LIMITE_SEGUNDOS and (
    st.session_state["usuario_logado"] is not None
    or st.session_state.get("seguranca_autenticado")
):
    usuario_ant = st.session_state.get("usuario_logado")
    if isinstance(usuario_ant, dict):
        _registrar_log_app(
            acao="SESSAO_ENCERRADA",
            usuario_dict=usuario_ant,
            info_atual={
                "motivo": "INATIVIDADE",
                "tempo_inativo_segundos": int(tempo_inativo),
                "limite_segundos": TEMPO_LIMITE_SEGUNDOS,
            },
            detalhe=(
                f"Sessão expirada por inatividade "
                f"({int(tempo_inativo)}s; limite {TEMPO_LIMITE_SEGUNDOS}s)"
            ),
        )
    _limpar_sessao_local()
    fluxo_token_ativo = nav_alvo in ("confirmar_acesso", "esqueci_senha") and "token" in st.query_params
    if not fluxo_token_ativo:
        st.session_state["pagina"] = "menu"
        st.query_params.clear()
    st.toast("⏳ Sessão expirada por inatividade (5 minutos).", icon="🔒")

st.session_state["ultimo_acesso"] = time.time()

if st.session_state["pagina"] not in PAGINAS_VALIDAS:
    st.session_state["pagina"] = "menu"


# --- TELA DE SAÍDA (FECHAR PÁGINA) ---
if st.session_state.get("pagina_fechada"):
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
            _limpar_sessao_local()
            realizar_navegacao("menu")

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
            usuario_ant = st.session_state.get("usuario_logado")
            if isinstance(usuario_ant, dict):
                _registrar_log_app(
                    acao="SESSAO_ENCERRADA",
                    usuario_dict=usuario_ant,
                    info_atual={"motivo": "SAIDA_MANUAL_MENU"},
                    detalhe="Saída manual pelo botão SAIR no menu principal",
                )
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
        realizar_navegacao("menu")

    st.markdown("<div style='margin-top: 3.5rem;'></div>", unsafe_allow_html=True)

    if pagina_atual == "cadastrar_acesso":
        _executar_rotina(
            acesso_CADASTRO_ADV,
            ("render_cadastrar_acesso",),
            "Rotina de cadastro indisponível no momento.",
        )

    elif pagina_atual == "confirmar_acesso":
        _executar_rotina(
            acesso_CONFIRMACAO_ADV,
            ("render_confirmar_acesso",),
            "Módulo de confirmação indisponível no momento.",
        )

    elif pagina_atual == "alterar_cadastro":
        _executar_rotina(
            acesso_ALTERACAO_ADV,
            ("render_atualizar_cadastro",),
            "Módulo de alteração cadastral indisponível no momento.",
        )

    elif pagina_atual == "esqueci_senha":
        _executar_rotina(
            acesso_ESQUECI_ADV,
            ("render_esqueci_senha",),
            "Módulo de recuperação de senha indisponível no momento.",
        )

    elif pagina_atual == "excluir_cadastro":
        _executar_rotina(
            acesso_EXCLUSAO_ADV,
            ("render_exclusao_cadastro",),
            "Módulo de exclusão indisponível no momento.",
        )

    elif pagina_atual == "login_adv":
        _executar_rotina(
            acesso_LOGIN_ADV,
            ("render_tela_login",),
            "Módulo de login indisponível no momento.",
        )

    elif pagina_atual == "agenda_adv":
        _executar_rotina(
            acesso_AGENDA_ADV,
            ("render_agendamento_adv",),
            "Rotina de agendamento indisponível no momento.",
        )

    elif pagina_atual == "lgpd":
        _executar_rotina(
            LGPD_MOD,
            ("render_politica_privacidade", "render_lgpd", "render"),
            "Política de Privacidade (LGPD) indisponível no momento.",
            exige_supabase=False,
        )

    elif pagina_atual == "seguranca":
        if not st.session_state.get("seguranca_autenticado"):
            st.session_state["footer_seguranca_aberto"] = True
            st.session_state["pagina"] = "menu"
            st.rerun()
        else:
            _executar_rotina(
                seguranca_ADV,
                ("render_seguranca_adv", "render_seguranca", "render"),
                "Módulo de Segurança (seguranca_ADV) indisponível no momento.",
            )


# --- RODAPÉ DA PÁGINA (EXCLUSIVO DA TELA PRINCIPAL) ---
if not st.session_state.get("pagina_fechada") and st.session_state["pagina"] == "menu":
    st.markdown("<div class='saap-footer-marker' style='margin-top: 3rem;'></div>", unsafe_allow_html=True)
    st.divider()

    if not st.session_state.get("footer_seguranca_aberto"):
        _, col_seguranca, _ = st.columns([2.5, 2, 2.5], vertical_alignment="center")
        with col_seguranca:
            st.markdown('<div class="saap-menu-btn-marker"></div>', unsafe_allow_html=True)
            if st.button("SEGURANÇA", key="footer_btn_seguranca", width="stretch"):
                st.session_state["footer_seguranca_aberto"] = True
                st.session_state.pop("erro_senha_seguranca", None)
                st.rerun()
    else:
        _, col_seg_btn, col_seg_form, _ = st.columns([0.5, 2, 4, 0.5], vertical_alignment="bottom")
        with col_seg_btn:
            st.markdown('<div class="saap-menu-btn-marker"></div>', unsafe_allow_html=True)
            if st.button("SEGURANÇA", key="footer_btn_seguranca", width="stretch"):
                st.session_state["footer_seguranca_aberto"] = False
                st.session_state.pop("erro_senha_seguranca", None)
                st.rerun()
        with col_seg_form:
            st.markdown('<div class="saap-footer-form-marker"></div>', unsafe_allow_html=True)
            with st.form("form_senha_seguranca", clear_on_submit=True, border=False):
                col_senha, col_entrar, col_fechar = st.columns(
                    [4.8, 1.6, 1.6],
                    vertical_alignment="bottom",
                )
                with col_senha:
                    senha_digitada = st.text_input(
                        "USO EXCLUSIVO DA SEGURANÇA!!! Digite a senha",
                        type="password",
                        placeholder="Digite a senha",
                        key="input_senha_seguranca",
                    )
                with col_entrar:
                    enviou_senha = st.form_submit_button("ENTRAR", width="stretch")
                with col_fechar:
                    fechou_campo = st.form_submit_button("FECHAR", width="stretch")

        if fechou_campo:
            st.session_state["footer_seguranca_aberto"] = False
            st.session_state.pop("erro_senha_seguranca", None)
            st.rerun()
        elif enviou_senha:
            if not senha_digitada:
                st.session_state["erro_senha_seguranca"] = (
                    "⚠️ Digite a senha para acessar a área de Segurança."
                )
                st.rerun()
            else:
                senha_ok, erro_config = _senha_seguranca_confere(senha_digitada)
                if erro_config:
                    st.session_state["erro_senha_seguranca"] = erro_config
                    st.rerun()
                elif senha_ok:
                    st.session_state["seguranca_autenticado"] = True
                    st.session_state["footer_seguranca_aberto"] = False
                    st.session_state.pop("erro_senha_seguranca", None)
                    _registrar_log_app(
                        acao="ACESSO_SEGURANCA_SUCESSO",
                        usuario_dict=st.session_state.get("usuario_logado"),
                        info_atual={"origem": "RODAPE"},
                        detalhe="Acesso à área de Segurança autorizado por senha do st.secrets",
                    )
                    realizar_navegacao("seguranca")
                else:
                    st.session_state["erro_senha_seguranca"] = "❌ Senha incorreta. Acesso exclusivo da Segurança."
                    _registrar_log_app(
                        acao="ACESSO_SEGURANCA_FALHA",
                        usuario_dict=st.session_state.get("usuario_logado"),
                        resultado="FALHA",
                        info_atual={"origem": "RODAPE"},
                        detalhe="Tentativa de acesso à área de Segurança com senha incorreta",
                    )
                    st.rerun()

        erro_seg = st.session_state.get("erro_senha_seguranca")
        if erro_seg:
            _, col_erro_seg, _ = st.columns([0.5, 6, 0.5])
            with col_erro_seg:
                if erro_seg.startswith("⚠️"):
                    st.warning(erro_seg)
                else:
                    st.error(erro_seg)
