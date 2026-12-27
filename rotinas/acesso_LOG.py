# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
from datetime import date, datetime, timezone
import re
from typing import Any
import streamlit as st
from supabase import Client

try:
    from rotinas.validacoes import apenas_digitos, normalizar_espacos
except ModuleNotFoundError as exc:
    if exc.name not in ("rotinas", "rotinas.validacoes"):
        raise
    from validacoes import apenas_digitos, normalizar_espacos


TABELA_LOG = "log_adv"
CANAL_PADRAO = "PORTAL_ADV"
RESULTADOS_VALIDOS = {"SUCESSO", "FALHA", "BLOQUEADO"}

_MAPA_ROTINA_POR_ACAO = {
    "ATUALIZACAO_CADASTRAL_ADV": "acesso_ALTERACAO_ADV",
    "ALTERACAO_SENHA_ATUAL_INVALIDA": "acesso_ALTERACAO_ADV",
    "ALTERACAO_EMAIL_FALHA_ENVIO": "acesso_ALTERACAO_ADV",
    "EXCLUSAO_CADASTRO_ADV": "acesso_EXCLUSAO_ADV",
    "EXCLUSAO_FALHA_CPF": "acesso_EXCLUSAO_ADV",
    "EXCLUSAO_EMAIL_FALHA": "acesso_EXCLUSAO_ADV",
    "CADASTRO_ADV": "acesso_CADASTRO_ADV",
    "CADASTRO_ADV_DUPLICADO": "acesso_CADASTRO_ADV",
    "CADASTRO_ADV_ROLLBACK": "acesso_CADASTRO_ADV",
    "CADASTRO_ADV_EMAIL_FALHA": "acesso_CADASTRO_ADV",
    "CONFIRMACAO_ADV": "acesso_CONFIRMACAO_ADV",
    "CONFIRMACAO_EMAIL_NAO_ENCONTRADO": "acesso_CONFIRMACAO_ADV",
    "CONFIRMACAO_JA_ATIVO": "acesso_CONFIRMACAO_ADV",
    "CONFIRMACAO_TOKEN_INVALIDO": "acesso_CONFIRMACAO_ADV",
    "CONFIRMACAO_SENHA_INVALIDA": "acesso_CONFIRMACAO_ADV",
    "ESQUECI_LOGIN_NAO_ENCONTRADO": "acesso_ESQUECI_ADV",
    "ESQUECI_CONTA_BLOQUEADA": "acesso_ESQUECI_ADV",
    "ESQUECI_EMAIL_CADASTRO_INVALIDO": "acesso_ESQUECI_ADV",
    "ESQUECI_TOKEN_EMAIL_FALHA": "acesso_ESQUECI_ADV",
    "ESQUECI_TOKEN_DB_FALHA": "acesso_ESQUECI_ADV",
    "ESQUECI_TOKEN_ENVIADO": "acesso_ESQUECI_ADV",
    "ESQUECI_REDEFINIR_LOGIN_NAO_ENCONTRADO": "acesso_ESQUECI_ADV",
    "ESQUECI_TOKEN_INVALIDO": "acesso_ESQUECI_ADV",
    "ESQUECI_SENHA_REDEFINIDA": "acesso_ESQUECI_ADV",
    "AGENDAMENTO_ADV": "acesso_AGENDA_ADV",
    "AGENDAMENTO_DUPLICADO": "acesso_AGENDA_ADV",
    "SESSAO_ENCERRADA": "acesso_AGENDA_ADV",
    "RESUMO_AGENDA_ENVIADO": "acesso_AGENDA_ADV",
    "RESUMO_AGENDA_EMAIL_INVALIDO": "acesso_AGENDA_ADV",
    "RESUMO_AGENDA_EMAIL_FALHA": "acesso_AGENDA_ADV",
    "RESUMO_AGENDA_MARCACAO_FALHA": "acesso_AGENDA_ADV",
    "EXCLUSAO_AGENDAMENTO_ADV": "acesso_AGENDA_ADV",
    "EXCLUSAO_AGENDAMENTO_BLOQUEADA": "acesso_AGENDA_ADV",
    "CANCELAMENTO_EMAIL_INVALIDO": "acesso_AGENDA_ADV",
    "CANCELAMENTO_EMAIL_FALHA": "acesso_AGENDA_ADV",
    "RELATORIO_SEGURANCA_EMAIL_SUCESSO": "seguranca_ADV",
    "RELATORIO_SEGURANCA_EMAIL_FALHA": "seguranca_ADV",
    "RELATORIO_SEGURANCA_VISUALIZAR": "seguranca_ADV",
    "RELATORIO_SEGURANCA_VISUALIZAR_FALHA": "seguranca_ADV",
    "RELATORIO_SEGURANCA_IMPRIMIR_NAO_IMPLEMENTADO": "seguranca_ADV",
    "LOGIN_ADV": "acesso_LOGIN_ADV",
    "LOGIN_FALHA": "acesso_LOGIN_ADV",
}


def _converter_int_ou_none(valor: Any) -> int | None:
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        return valor
    texto = str(valor).strip()
    if texto.isdigit():
        return int(texto)
    return None


def _eh_valor_cifrado_ou_excluido(texto: str) -> str | None:
    if texto.startswith("gAAAAA"):
        return "[CIFRADO_FERNET]"
    if texto.startswith("[EXCLUIDO-"):
        return "[ANONIMIZADO]"
    return None


def mascarar_cpf(valor: Any) -> str:
    texto = str(valor or "").strip()
    if not texto:
        return ""
    marcador = _eh_valor_cifrado_ou_excluido(texto)
    if marcador:
        return marcador
    digitos = apenas_digitos(texto)
    if len(digitos) == 11:
        return f"***.{digitos[3:6]}.{digitos[6:9]}-**"
    return "***"


def mascarar_email(valor: Any) -> str:
    texto = str(valor or "").strip()
    if not texto:
        return ""
    marcador = _eh_valor_cifrado_ou_excluido(texto)
    if marcador:
        return marcador
    if "@" not in texto:
        return "***"
    local, dominio = texto.split("@", 1)
    prefixo = local[:2] if len(local) > 2 else (local[:1] if local else "")
    return f"{prefixo}***@{dominio.lower()}"


def _mascarar_telefone(valor: Any) -> str:
    texto = str(valor or "").strip()
    if not texto:
        return ""
    marcador = _eh_valor_cifrado_ou_excluido(texto)
    if marcador:
        return marcador
    digitos = apenas_digitos(texto)
    if len(digitos) == 11:
        return f"({digitos[:2]}) *****-{digitos[-4:]}"
    if len(digitos) == 10:
        return f"({digitos[:2]}) ****-{digitos[-4:]}"
    return "***"


def _mascarar_rg(valor: Any) -> str:
    texto = str(valor or "").strip()
    if not texto:
        return ""
    marcador = _eh_valor_cifrado_ou_excluido(texto)
    if marcador:
        return marcador
    if len(texto) <= 3:
        return "***"
    return f"{'*' * (len(texto) - 3)}{texto[-3:]}"


def mascarar_identificador(valor: Any) -> str:
    """Mascara um identificador livre (e-mail, CPF ou OAB) para gravação segura em log."""
    texto = normalizar_espacos(valor)
    if not texto:
        return "ANONIMO"
    if "@" in texto:
        return mascarar_email(texto)
    digitos = apenas_digitos(texto)
    if len(digitos) == 11 and re.fullmatch(r"[\d.\-\s]+", texto):
        return f"CPF: {mascarar_cpf(digitos)}"
    limpa = re.sub(r"[^A-Za-z0-9]", "", texto).upper()
    if re.fullmatch(r"(?:[A-Z]{2}\d{1,6}[A-Z]?|\d{1,6}[A-Z]?[A-Z]{2})", limpa):
        return f"OAB: {limpa}"
    if len(texto) <= 3:
        return "***"
    return f"{texto[:2]}***"


def _reduzir_nome_lgpd(nome: Any) -> str:
    texto = normalizar_espacos(nome)
    if not texto:
        return ""
    if "(Excluído LGPD)" in texto:
        return texto
    partes = texto.split()
    return " ".join(partes[:2]) if len(partes) >= 2 else texto


def _sanitizar_valor(
    chave: str,
    valor: Any,
    *,
    contexto: str = "atual",
    acao: str = "",
) -> Any:
    k = str(chave).strip().lower()
    acao_upper = acao.upper()

    # Token nunca entra em texto real; trata None explicitamente para marcar limpeza
    if k == "token":
        tem_valor = valor is not None and bool(str(valor).strip())
        if contexto == "ant":
            return "[PRESENTE]" if tem_valor else None
        return "[GERADO]" if tem_valor else "[LIMPO]"

    if valor is None:
        return None

    # Segredos nunca entram em texto puro nem em hash real
    if k in ("senha", "senha_hash", "password", "nova_senha"):
        if contexto == "ant":
            return "[HASH_PROTEGIDO]"
        if "EXCLUSAO" in acao_upper:
            return "[INUTILIZADA]"
        if "ESQUECI" in acao_upper or "REDEFIN" in acao_upper:
            return "[REDEFINIDA]"
        if "CADASTRO" in acao_upper:
            return "[CADASTRADA]"
        return "[ALTERADA]"

    if isinstance(valor, dict):
        return {
            str(sub_k): _sanitizar_valor(
                str(sub_k), sub_v, contexto=contexto, acao=acao
            )
            for sub_k, sub_v in valor.items()
        }

    if isinstance(valor, (list, tuple, set)):
        return [
            _sanitizar_valor(k, item, contexto=contexto, acao=acao)
            for item in valor
        ]

    if isinstance(valor, (datetime, date)):
        return valor.isoformat()

    if isinstance(valor, (bool, int, float)):
        return valor

    texto = str(valor).strip()
    if not texto:
        return ""

    marcador = _eh_valor_cifrado_ou_excluido(texto)
    if marcador:
        return marcador

    if k == "nome" and "EXCLUSAO" in acao_upper:
        return _reduzir_nome_lgpd(texto)
    if k == "cpf":
        return mascarar_cpf(texto)
    if k == "email":
        return mascarar_email(texto)
    if k == "telefone":
        return _mascarar_telefone(texto)
    if k == "rg":
        return _mascarar_rg(texto)

    return texto


def _sanitizar_dict(
    dados: dict | None,
    *,
    contexto: str = "atual",
    acao: str = "",
) -> dict | None:
    if dados is None:
        return None
    if not isinstance(dados, dict):
        return {"valor": _sanitizar_valor("valor", dados, contexto=contexto, acao=acao)}
    return {
        str(chave): _sanitizar_valor(str(chave), valor, contexto=contexto, acao=acao)
        for chave, valor in dados.items()
    }


def _normalizar_para_comparacao(valor: Any) -> Any:
    if valor is None:
        return None
    if isinstance(valor, (datetime, date)):
        return valor.isoformat()
    if isinstance(valor, str):
        return valor.strip()
    return valor


def _capturar_ip_usuario() -> str:
    try:
        headers = st.context.headers
        if headers:
            xff = headers.get("X-Forwarded-For") or headers.get("x-forwarded-for")
            if xff:
                return str(xff).split(",")[0].strip()[:64]
            xri = headers.get("X-Real-Ip") or headers.get("x-real-ip")
            if xri:
                return str(xri).strip()[:64]
            cf_ip = headers.get("Cf-Connecting-Ip") or headers.get("cf-connecting-ip")
            if cf_ip:
                return str(cf_ip).strip()[:64]
    except Exception:
        pass
    return "IP não mapeado"


def _capturar_user_agent() -> str:
    try:
        headers = st.context.headers
        if headers:
            ua = headers.get("User-Agent") or headers.get("user-agent")
            if ua:
                return str(ua).strip()[:500]
    except Exception:
        pass
    return "Não identificado"


def montar_usuario_log(
    nome: str | None = None,
    cpf: str | None = None,
    email: str | None = None,
    oab: str | None = None,
    acao: str = "",
    usuario_explicito: str | None = None,
) -> str:
    if usuario_explicito and str(usuario_explicito).strip():
        return normalizar_espacos(usuario_explicito)[:250]

    nome_limpo = normalizar_espacos(nome)
    if "EXCLUSAO" in acao.upper() and nome_limpo:
        nome_limpo = _reduzir_nome_lgpd(nome_limpo)

    cpf_mask = mascarar_cpf(cpf)
    email_mask = mascarar_email(email)
    oab_limpa = normalizar_espacos(oab).upper()

    if nome_limpo and cpf_mask:
        return f"{nome_limpo} (CPF: {cpf_mask})"
    if nome_limpo and oab_limpa:
        return f"{nome_limpo} (OAB: {oab_limpa})"
    if nome_limpo and email_mask:
        return f"{nome_limpo} ({email_mask})"
    if nome_limpo:
        return nome_limpo
    if cpf_mask:
        return f"CPF: {cpf_mask}"
    if oab_limpa:
        return f"OAB: {oab_limpa}"
    if email_mask:
        return email_mask
    return "ANONIMO"


def _resolver_resultado(resultado: str | None) -> str:
    res = str(resultado or "SUCESSO").strip().upper()
    return res if res in RESULTADOS_VALIDOS else "SUCESSO"


def _gravar_log(supabase_client: Client | None, payload: dict[str, Any]) -> bool:
    if supabase_client is None:
        print("[AVISO LOG_ADV] Cliente do Supabase indisponível; evento não registrado.")
        return False
    try:
        supabase_client.table(TABELA_LOG).insert(
            payload,
            returning="minimal",
        ).execute()
        return True
    except Exception as exc:
        print(f"[ERRO LOG_ADV INSERT] {type(exc).__name__}: {exc}")
        return False


def registrar_log_evento(
    supabase_client: Client | None,
    rotina: str,
    acao: str,
    usuario: str,
    *,
    tabela_afetada: str = "advogados",
    num_reg_alvo: int | str | None = None,
    campos_alterados: list[str] | None = None,
    info_ant: dict | None = None,
    info_atual: dict | None = None,
    resultado: str = "SUCESSO",
    detalhe: str | None = None,
    canal: str = CANAL_PADRAO,
) -> bool:
    """Registra eventos gerais de auditoria (cadastro, ativação, token, falhas, agenda, LGPD)."""
    acao_norm = str(acao or "EVENTO").strip().upper()
    rotina_norm = str(rotina or _MAPA_ROTINA_POR_ACAO.get(acao_norm, "sistema")).strip()
    usuario_norm = normalizar_espacos(usuario) or "ANONIMO"

    campos_lista = None
    if campos_alterados:
        campos_lista = sorted({str(c).strip() for c in campos_alterados if str(c).strip()})

    payload: dict[str, Any] = {
        "data_evento": datetime.now(timezone.utc).isoformat(),
        "rotina": rotina_norm,
        "acao": acao_norm,
        "tabela_afetada": str(tabela_afetada or "advogados").strip(),
        "num_reg_alvo": _converter_int_ou_none(num_reg_alvo),
        "usuario": usuario_norm,
        "campos_alterados": campos_lista,
        "info_ant": _sanitizar_dict(info_ant, contexto="ant", acao=acao_norm),
        "info_atual": _sanitizar_dict(info_atual, contexto="atual", acao=acao_norm),
        "resultado": _resolver_resultado(resultado),
        "detalhe": normalizar_espacos(detalhe) or None,
        "ip_origem": _capturar_ip_usuario(),
        "user_agent": _capturar_user_agent(),
        "canal": str(canal or CANAL_PADRAO).strip(),
    }
    return _gravar_log(supabase_client, payload)


def registrar_log_comparativo(
    supabase_client: Client | None,
    cpf: str | None = "",
    nome: str | None = "",
    unidade: str | None = "CPFS",
    acao: str = "ATUALIZACAO_CADASTRAL_ADV",
    dados_antigos: dict | None = None,
    dados_novos: dict | None = None,
    senha_alterada: bool = False,
    *,
    rotina: str | None = None,
    tabela_afetada: str = "advogados",
    num_reg_alvo: int | str | None = None,
    usuario: str | None = None,
    resultado: str = "SUCESSO",
    detalhe: str | None = None,
    canal: str = CANAL_PADRAO,
) -> bool:
    """
    Compara dados_antigos vs dados_novos (apenas chaves enviadas em dados_novos),
    aplica mascaramento LGPD e grava o registro comparativo em public.log_adv.
    """
    acao_norm = str(acao or "ATUALIZACAO_CADASTRAL_ADV").strip().upper()
    rotina_norm = str(
        rotina or _MAPA_ROTINA_POR_ACAO.get(acao_norm, acao_norm)
    ).strip()

    antigos = dados_antigos if isinstance(dados_antigos, dict) else {}
    novos = dados_novos if isinstance(dados_novos, dict) else {}

    id_registro = (
        num_reg_alvo
        if num_reg_alvo is not None
        else antigos.get("num_reg", novos.get("num_reg"))
    )

    campos_alterados: list[str] = []
    info_ant_bruto: dict[str, Any] = {}
    info_atual_bruto: dict[str, Any] = {}

    for chave, valor_novo in novos.items():
        if chave == "senha" and senha_alterada:
            mudou = True
        elif chave not in antigos:
            mudou = valor_novo is not None
        else:
            mudou = _normalizar_para_comparacao(
                antigos.get(chave)
            ) != _normalizar_para_comparacao(valor_novo)

        if mudou:
            campos_alterados.append(str(chave))
            info_ant_bruto[str(chave)] = antigos.get(chave)
            info_atual_bruto[str(chave)] = valor_novo

    if senha_alterada and "senha" not in campos_alterados:
        campos_alterados.append("senha")
        info_ant_bruto["senha"] = antigos.get("senha")
        info_atual_bruto["senha"] = "[ALTERADA]"

    partes_detalhe = []
    if unidade:
        partes_detalhe.append(f"Unidade: {normalizar_espacos(unidade)}")
    if detalhe:
        partes_detalhe.append(normalizar_espacos(detalhe))
    if not campos_alterados:
        partes_detalhe.append("Sem alteração efetiva de campos")

    usuario_ident = montar_usuario_log(
        nome=nome or antigos.get("nome"),
        cpf=cpf or antigos.get("cpf"),
        email=antigos.get("email"),
        oab=antigos.get("oab"),
        acao=acao_norm,
        usuario_explicito=usuario,
    )

    return registrar_log_evento(
        supabase_client=supabase_client,
        rotina=rotina_norm,
        acao=acao_norm,
        usuario=usuario_ident,
        tabela_afetada=tabela_afetada,
        num_reg_alvo=id_registro,
        campos_alterados=campos_alterados or None,
        info_ant=info_ant_bruto,
        info_atual=info_atual_bruto,
        resultado=resultado,
        detalhe=" | ".join(partes_detalhe) if partes_detalhe else None,
        canal=canal,
    )
