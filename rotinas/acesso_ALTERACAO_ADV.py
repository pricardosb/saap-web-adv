# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import html
import importlib
import re
import smtplib
import uuid
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr
from urllib.parse import quote
import bcrypt
import streamlit as st
from supabase import create_client, Client

try:
    from rotinas.acesso_LOG import registrar_log_comparativo
except Exception:
    registrar_log_comparativo = None


TABELA_ADVOGADOS = "advogados"
UNIDADE_PADRAO = "CPFS"
STATUS_ATIVO = "ATIVO"
STATUS_PENDENTE = "PENDENTE"
URL_CONFIRMACAO_BASE = "https://saap-web-advogado.streamlit.app/"
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
FUSO_BAHIA = timezone(timedelta(hours=-3))

_REGEX_EMAIL = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
_REGEX_SPECIAL = re.compile(r"[^A-Za-z0-9\s]")


def _normalizar_espacos(valor: str | None) -> str:
    return " ".join(str(valor or "").split())


def _so_digitos(valor: str | None) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def _formatar_cpf(digitos: str) -> str:
    if len(digitos) == 11:
        return f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"
    return digitos


def _validar_email(email: str) -> bool:
    return _REGEX_EMAIL.fullmatch((email or "").strip()) is not None


def _validar_telefone(telefone: str) -> bool:
    digitos = _so_digitos(telefone)
    if not digitos:
        return True
    return len(digitos) == 11 and digitos[:2] != "00" and digitos[2] == "9"


def _formatar_telefone(telefone: str) -> str:
    digitos = _so_digitos(telefone)
    if len(digitos) == 11:
        return f"({digitos[:2]}) {digitos[2:7]}-{digitos[7:]}"
    return telefone.strip()


def _validar_forca_senha(senha: str) -> bool:
    if len(senha) < 8:
        return False
    if not re.search(r"[A-Z]", senha):
        return False
    if not re.search(r"[a-z]", senha):
        return False
    if not re.search(r"\d", senha):
        return False
    if not _REGEX_SPECIAL.search(senha):
        return False
    return True


def _gerar_hash_senha(senha: str) -> str:
    return bcrypt.hashpw(senha.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _verificar_senha(senha_digitada: str, hash_salvo: str) -> bool:
    if not senha_digitada or not hash_salvo:
        return False
    try:
        return bcrypt.checkpw(senha_digitada.encode("utf-8"), hash_salvo.encode("utf-8"))
    except ValueError:
        return False


def obter_supabase() -> Client | None:
    try:
        url = str(st.secrets["SUPABASE_URL"]).strip()
        key = str(st.secrets["SUPABASE_KEY"]).strip()
        if not url or not key:
            st.error("❌ Credenciais do Supabase não configuradas no st.secrets.")
            return None
        return create_client(url, key)
    except KeyError:
        st.error("❌ Credenciais do Supabase não configuradas no st.secrets.")
        return None
    except Exception as exc:
        print(f"[ERRO SUPABASE INIT] {exc}")
        st.error("❌ Falha ao conectar ao Supabase.")
        return None


def _carregar_modulo_login():
    for candidato in (
        "rotinas.acesso_LOGIN_ADV",
        "acesso_LOGIN_ADV",
        "rotinas.login_ADV",
        "login_ADV",
    ):
        try:
            return importlib.import_module(candidato), None
        except ModuleNotFoundError:
            continue
        except Exception as exc:
            print(f"[ERRO IMPORT LOGIN] {candidato}: {exc}")
            return None, "Erro ao carregar o módulo de login."
    return None, "Arquivo acesso_LOGIN_ADV.py não encontrado em rotinas/ nem na raiz."


def _buscar_advogado(
    supabase: Client,
    usuario: dict,
) -> tuple[dict | None, str | None, object | None]:
    num_reg = usuario.get("num_reg")
    if num_reg is not None and str(num_reg).strip() != "":
        res = (
            supabase.table(TABELA_ADVOGADOS)
            .select("*")
            .eq("num_reg", num_reg)
            .limit(1)
            .execute()
        )
        if res.data:
            return res.data[0], "num_reg", res.data[0].get("num_reg")

    cpf_bruto = str(usuario.get("cpf") or "").strip()
    if cpf_bruto:
        digitos = _so_digitos(cpf_bruto)
        candidatos = []
        for item in (cpf_bruto, _formatar_cpf(digitos), digitos):
            if item and item not in candidatos:
                candidatos.append(item)
        for cand in candidatos:
            res = (
                supabase.table(TABELA_ADVOGADOS)
                .select("*")
                .eq("cpf", cand)
                .limit(1)
                .execute()
            )
            if res.data:
                row = res.data[0]
                campo_id = "num_reg" if "num_reg" in row and row.get("num_reg") is not None else "cpf"
                return row, campo_id, row.get(campo_id)

    oab = _normalizar_espacos(usuario.get("oab"))
    if oab:
        res = (
            supabase.table(TABELA_ADVOGADOS)
            .select("*")
            .eq("oab", oab)
            .limit(1)
            .execute()
        )
        if res.data:
            row = res.data[0]
            campo_id = "num_reg" if "num_reg" in row and row.get("num_reg") is not None else "oab"
            return row, campo_id, row.get(campo_id)

    email = str(usuario.get("email") or "").strip().lower()
    if email:
        res = (
            supabase.table(TABELA_ADVOGADOS)
            .select("*")
            .eq("email", email)
            .limit(1)
            .execute()
        )
        if res.data:
            row = res.data[0]
            campo_id = "num_reg" if "num_reg" in row and row.get("num_reg") is not None else "email"
            return row, campo_id, row.get(campo_id)

    return None, None, None


def enviar_email_atualizacao_gmail(
    email_destino: str,
    nome: str,
    token: str,
) -> tuple[bool, str | None]:
    if not _validar_email(email_destino):
        return False, "Endereço de e-mail de destino inválido."

    try:
        remetente = str(st.secrets.get("GMAIL_USER", "")).strip()
        senha_raw = str(st.secrets.get("GMAIL_APP_PASSWORD", "")).strip()
        senha_app = re.sub(r"\s+", "", senha_raw)
    except Exception as exc:
        print(f"[ERRO LEITURA SECRETS SMTP] {exc}")
        return False, "Não foi possível ler as credenciais SMTP em st.secrets."

    if not remetente or not senha_app:
        return (
            False,
            "Credenciais SMTP não configuradas em st.secrets (GMAIL_USER / GMAIL_APP_PASSWORD).",
        )

    nome_esc = html.escape(_normalizar_espacos(nome))
    token_esc = html.escape(token)
    url_confirmacao = (
        f"{URL_CONFIRMACAO_BASE}?nav=confirmar_acesso&token={quote(token, safe='')}"
    )

    assunto = "SAAP WEB (Advogados) - Confirmação de Alteração de E-mail"

    corpo_texto = (
        f"Olá, Dr(a). {_normalizar_espacos(nome)}!\n\n"
        "Seu cadastro foi atualizado e, como houve alteração de e-mail, "
        "seu status está temporariamente PENDENTE de confirmação.\n\n"
        f"Token de ativação: {token}\n"
        f"Link direto para confirmação: {url_confirmacao}\n"
    )

    corpo_html = (
        "<!DOCTYPE html>"
        "<html lang='pt-BR'>"
        "<head><meta charset='UTF-8'></head>"
        "<body style='font-family: Arial, sans-serif; background-color: #f4f7f6; margin: 0; padding: 20px;'>"
        "<div style='max-width: 600px; background: #ffffff; padding: 30px; border-radius: 10px; "
        "box-shadow: 0 4px 10px rgba(0,0,0,0.1); margin: auto;'>"
        "<h2 style='color: #002B7F; text-align: center; margin-top: 0;'>SAAP WEB — ADVOGADOS</h2>"
        "<p style='text-align: center; color: #555555; font-size: 14px; margin-top: -5px;'>"
        "Portal de Agendamento de Entrevistas — CPFS</p>"
        f"<p style='font-size: 16px; color: #333333;'>Olá, <strong>Dr(a). {nome_esc}</strong>!</p>"
        "<p style='font-size: 15px; color: #555555;'>Seu cadastro foi atualizado. "
        "Como houve alteração no seu e-mail, seu status está temporariamente "
        "<strong>PENDENTE</strong> de reativação.</p>"
        "<p style='font-size: 15px; color: #555555;'>Para confirmar seu novo e-mail e reativar seu acesso, "
        "copie o token abaixo ou utilize o botão de confirmação:</p>"
        "<div style='text-align: center; margin: 25px 0;'>"
        "<span style='display: inline-block; background: #f0f4f8; border: 2px dashed #002B7F; "
        "color: #002B7F; font-size: 24px; font-weight: bold; padding: 12px 25px; "
        f"border-radius: 6px; letter-spacing: 2px; user-select: all;'>{token_esc}</span>"
        "</div>"
        "<div style='text-align: center; margin-bottom: 20px;'>"
        f"<a href='{html.escape(url_confirmacao)}' target='_blank' "
        "style='display: inline-block; background-color: #002B7F; color: white; "
        "text-decoration: none; padding: 12px 24px; font-size: 15px; font-weight: bold; border-radius: 6px;'>"
        "🔗 Ir Direto para a Página de Confirmação</a>"
        "</div>"
        "<p style='font-size: 12px; color: #777777; text-align: center;'>"
        f"Enviado em {datetime.now(FUSO_BAHIA).strftime('%d/%m/%Y às %H:%M')} (horário da Bahia)."
        "</p>"
        "</div></body></html>"
    )

    msg = EmailMessage()
    msg["From"] = formataddr(("SAAP - Agendamento Advocacia", remetente))
    msg["To"] = email_destino
    msg["Subject"] = assunto
    msg.set_content(corpo_texto)
    msg.add_alternative(corpo_html, subtype="html")

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as servidor:
            servidor.ehlo()
            servidor.starttls()
            servidor.ehlo()
            servidor.login(remetente, senha_app)
            servidor.send_message(msg)
        return True, None
    except smtplib.SMTPAuthenticationError as exc:
        print(f"[ERRO SMTP AUTH ALTERACAO] {exc}")
        return False, "Falha de autenticação no servidor de e-mail (verifique GMAIL_USER e GMAIL_APP_PASSWORD)."
    except Exception as exc:
        print(f"[ERRO SMTP ALTERACAO] {exc}")
        return False, "Falha ao enviar e-mail de confirmação."


def render_atualizar_cadastro(supabase_client: Client | None = None) -> None:
    usuario_logado = st.session_state.get("usuario_logado")

    if usuario_logado:
        status_sessao = str(usuario_logado.get("status") or "").strip().upper()
        if status_sessao and status_sessao != STATUS_ATIVO:
            usuario_logado = None
            st.session_state.pop("usuario_logado", None)

    if not usuario_logado:
        modulo_login, erro_login = _carregar_modulo_login()
        fn_login = getattr(modulo_login, "render_tela_login", None) if modulo_login else None
        if callable(fn_login):
            try:
                fn_login("Alteração de Cadastro", supabase_client)
            except TypeError:
                fn_login("Alteração de Cadastro")
        else:
            st.error(f"🚨 Acesso restrito! Faça login para atualizar seus dados. ({erro_login})")
        return

    supabase = supabase_client if supabase_client is not None else obter_supabase()
    if not supabase:
        return

    try:
        dados_usuario, campo_id, valor_id = _buscar_advogado(supabase, usuario_logado)
    except Exception as exc:
        print(f"[ERRO SUPABASE ALTERACAO SELECT] {exc}")
        st.error("❌ Erro ao buscar os dados cadastrais no banco.")
        return

    if not dados_usuario or not campo_id or valor_id is None:
        st.error("❌ Cadastro não encontrado na base de dados.")
        return

    tem_rg = "rg" in dados_usuario
    tem_telefone = "telefone" in dados_usuario
    tem_oab = "oab" in dados_usuario
    tem_token = "token" in dados_usuario
    tem_status = "status" in dados_usuario
    campo_senha = (
        "senha_hash"
        if "senha_hash" in dados_usuario and "senha" not in dados_usuario
        else "senha"
    )

    cpf_atual = str(dados_usuario.get("cpf") or "")
    email_atual = str(dados_usuario.get("email") or "").strip().lower()
    nome_atual = _normalizar_espacos(dados_usuario.get("nome"))
    oab_atual = _normalizar_espacos(dados_usuario.get("oab"))
    rg_atual = str(dados_usuario.get("rg") or "").strip()
    tel_atual = str(dados_usuario.get("telefone") or "").strip()

    st.markdown(
        "<h2 style='text-align: center; color: #002B7F;'>✏️ Atualização Cadastral (LGPD)</h2>",
        unsafe_allow_html=True,
    )
    st.markdown(
        "<p style='text-align: center;'>Atualize seus dados profissionais e de contato conforme necessário.</p>",
        unsafe_allow_html=True,
    )

    # Fora do st.form para exibir os campos de senha imediatamente ao marcar
    alterar_senha_ck = st.checkbox(
        "🔒 Desejo alterar minha senha atual",
        key="chk_alterar_senha_adv",
    )

    with st.form("form_atualizacao_adv"):
        st.subheader("📋 Informações do Advogado(a)")

        col1, col2 = st.columns(2, gap="small")
        with col1:
            novo_nome = st.text_input("Nome Completo *", value=nome_atual)
            novo_email = st.text_input("E-mail *", value=email_atual)
            confirma_email = st.text_input(
                "Confirme o Novo E-mail",
                value="",
                placeholder="Preencha apenas se alterar o e-mail",
            )
        with col2:
            st.text_input("CPF (não editável)", value=cpf_atual, disabled=True)
            nova_oab = (
                st.text_input("Número da OAB *", value=oab_atual, placeholder="Ex.: 12345/BA ou BA12345")
                if tem_oab
                else oab_atual
            )
            novo_telefone = (
                st.text_input("Telefone / WhatsApp", value=tel_atual, placeholder="(75) 90000-0000")
                if tem_telefone
                else tel_atual
            )
            novo_rg = st.text_input("RG", value=rg_atual) if tem_rg else rg_atual

        senha_antiga = ""
        nova_senha = ""
        confirma_nova_senha = ""

        if alterar_senha_ck:
            st.markdown("---")
            st.subheader("🔒 Alteração de Senha")
            st.info(
                "ℹ️ Requisito de Senha: mínimo de **8 caracteres**, contendo letra **maiúscula**, "
                "**minúscula**, **número** e **caractere especial** (ex.: `Adv@2026`)."
            )
            senha_antiga = st.text_input("Senha Antiga *", type="password")
            col_s1, col_s2 = st.columns(2, gap="small")
            with col_s1:
                nova_senha = st.text_input("Nova Senha *", type="password")
            with col_s2:
                confirma_nova_senha = st.text_input("Confirme a Nova Senha *", type="password")

        submit_atualizacao = st.form_submit_button(
            "Salvar Alterações Cadastrais",
            type="primary",
            width="stretch",
        )

    if not submit_atualizacao:
        return

    novo_nome_limpo = _normalizar_espacos(novo_nome)
    novo_email_limpo = (novo_email or "").strip().lower()
    confirma_email_limpo = (confirma_email or "").strip().lower()
    nova_oab_limpa = _normalizar_espacos(nova_oab)
    novo_tel_limpo = (novo_telefone or "").strip()
    novo_rg_limpo = (novo_rg or "").strip()
    email_alterado = novo_email_limpo != email_atual

    erros = []
    if not novo_nome_limpo:
        erros.append("O campo **Nome Completo** é obrigatório.")
    if not novo_email_limpo:
        erros.append("O campo **E-mail** é obrigatório.")
    elif not _validar_email(novo_email_limpo):
        erros.append("Informe um **e-mail** válido.")
    if email_alterado:
        if not confirma_email_limpo:
            erros.append("Como o e-mail foi alterado, preencha o campo **Confirme o Novo E-mail**.")
        elif novo_email_limpo != confirma_email_limpo:
            erros.append("Os e-mails informados não conferem.")
    if tem_oab and not nova_oab_limpa:
        erros.append("O campo **Número da OAB** é obrigatório.")
    if tem_telefone and not _validar_telefone(novo_tel_limpo):
        erros.append("O **Telefone** deve conter 11 dígitos com DDD e 9º dígito (ou ficar em branco).")

    hash_senha_atual = str(dados_usuario.get(campo_senha) or "")
    if alterar_senha_ck:
        if not senha_antiga:
            erros.append("O campo **Senha Antiga** é obrigatório para realizar a alteração.")
        elif not _verificar_senha(senha_antiga, hash_senha_atual):
            erros.append("A **senha antiga** informada não confere.")

        if not nova_senha:
            erros.append("O campo **Nova Senha** é obrigatório.")
        elif not _validar_forca_senha(nova_senha):
            erros.append(
                "A nova senha não atende aos requisitos mínimos (mín. 8 caracteres, "
                "maiúscula, minúscula, número e caractere especial)."
            )
        elif nova_senha == senha_antiga:
            erros.append("A nova senha deve ser diferente da senha atual.")

        if nova_senha != confirma_nova_senha:
            erros.append("A **nova senha** e a **confirmação** não conferem.")

    if erros:
        st.error("❌ **Corrija as pendências abaixo:**\n\n" + "\n".join(f"- {e}" for e in erros))
        return

    dados_atualizados: dict = {
        "nome": novo_nome_limpo,
        "email": novo_email_limpo,
    }
    if tem_oab:
        dados_atualizados["oab"] = nova_oab_limpa
    if tem_rg:
        dados_atualizados["rg"] = novo_rg_limpo or None
    if tem_telefone:
        dados_atualizados["telefone"] = _formatar_telefone(novo_tel_limpo) if novo_tel_limpo else None
    if alterar_senha_ck and nova_senha:
        dados_atualizados[campo_senha] = _gerar_hash_senha(nova_senha)

    novo_token = ""
    if email_alterado:
        novo_token = str(uuid.uuid4())[:8].upper()
        if tem_token:
            dados_atualizados["token"] = novo_token
        if tem_status:
            dados_atualizados["status"] = STATUS_PENDENTE

        enviado_ok, erro_email = enviar_email_atualizacao_gmail(
            email_destino=novo_email_limpo,
            nome=novo_nome_limpo,
            token=novo_token,
        )
        if not enviado_ok:
            st.error(
                f"❌ Não foi possível enviar o token para o novo e-mail: {erro_email} "
                "Nenhuma alteração foi salva."
            )
            return

    try:
        supabase.table(TABELA_ADVOGADOS).update(dados_atualizados).eq(campo_id, valor_id).execute()

        if callable(registrar_log_comparativo):
            try:
                registrar_log_comparativo(
                    supabase_client=supabase,
                    cpf=cpf_atual,
                    nome=novo_nome_limpo,
                    unidade=UNIDADE_PADRAO,
                    acao="ATUALIZACAO_CADASTRAL_ADV",
                    dados_antigos=dados_usuario,
                    dados_novos=dados_atualizados,
                    senha_alterada=alterar_senha_ck,
                )
            except Exception as exc_log:
                print(f"[AVISO LOG ALTERACAO ADV] {exc_log}")

        if email_alterado:
            st.session_state.pop("usuario_logado", None)
            st.session_state.pop("ultimo_agendamento", None)
            st.session_state.pop("agenda_data_exibida", None)
            st.session_state["pagina"] = "menu"
            st.query_params.clear()
            st.toast(
                "E-mail alterado! Confirme o token enviado para o novo endereço antes de entrar novamente.",
                icon="📧",
            )
            st.rerun()
        else:
            usuario_sessao = dict(usuario_logado)
            usuario_sessao["nome"] = novo_nome_limpo
            usuario_sessao["email"] = novo_email_limpo
            if tem_oab:
                usuario_sessao["oab"] = nova_oab_limpa
            if tem_rg:
                usuario_sessao["rg"] = novo_rg_limpo
            if tem_telefone:
                usuario_sessao["telefone"] = _formatar_telefone(novo_tel_limpo) if novo_tel_limpo else ""
            st.session_state["usuario_logado"] = usuario_sessao
            st.success("✅ Dados atualizados com sucesso!")
    except Exception as exc:
        print(f"[ERRO SUPABASE ALTERACAO UPDATE] {exc}")
        st.error("❌ Erro ao atualizar os dados no banco. Tente novamente ou contate o administrador.")