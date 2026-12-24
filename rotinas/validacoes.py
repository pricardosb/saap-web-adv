# © 2026 Paulo Ricardo da Silva Brito. Todos os direitos reservados.
import re
from typing import Any


UFS_VALIDAS: frozenset[str] = frozenset({
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA",
    "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN",
    "RS", "RO", "RR", "SC", "SP", "SE", "TO",
})

REGEX_EMAIL = re.compile(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+")
REGEX_CPF_FORMATO = re.compile(r"(?:[0-9]{11}|[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2})")
REGEX_CPF_CARACTERES = re.compile(r"[\d.\-\s]+")
REGEX_OAB_UF_INICIO = re.compile(r"^([A-Z]{2})(\d{1,6})([A-Z]?)$")
REGEX_OAB_UF_FINAL = re.compile(r"^(\d{1,6})([A-Z]?)([A-Z]{2})$")


def normalizar_espacos(valor: Any) -> str:
    """Remove espaços excedentes no início, fim e entre palavras."""
    return " ".join(str(valor or "").split())


def apenas_digitos(valor: Any) -> str:
    """Mantém apenas os dígitos numéricos de uma string."""
    return re.sub(r"\D", "", str(valor or ""))


def formatar_cpf(valor: Any) -> str:
    """Formata um CPF de 11 dígitos como 000.000.000-00."""
    digitos = apenas_digitos(valor)
    if len(digitos) == 11:
        return f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"
    return str(valor or "").strip()


def validar_cpf_digitos(digitos: str) -> bool:
    """Valida uma string contendo exclusivamente os 11 dígitos do CPF."""
    if not isinstance(digitos, str) or len(digitos) != 11 or not digitos.isdigit():
        return False
    if len(set(digitos)) == 1:
        return False

    soma1 = sum(int(digitos[i]) * (10 - i) for i in range(9))
    resto1 = (soma1 * 10) % 11
    dv1 = 0 if resto1 == 10 else resto1
    if dv1 != int(digitos[9]):
        return False

    soma2 = sum(int(digitos[i]) * (11 - i) for i in range(10))
    resto2 = (soma2 * 10) % 11
    dv2 = 0 if resto2 == 10 else resto2
    return dv2 == int(digitos[10])


def validar_cpf(cpf: str | None) -> bool:
    """Valida um CPF com ou sem pontuação (pontos e traço)."""
    return validar_cpf_digitos(apenas_digitos(cpf))


def validar_e_formatar_cpf(valor: str | None) -> tuple[str | None, str | None]:
    """
    Valida um CPF opcional no formato 11 dígitos ou 000.000.000-00.
    Retorna (cpf_formatado, mensagem_erro). Campo vazio retorna (None, None).
    """
    texto = (valor or "").strip()
    if not texto:
        return None, None

    if not REGEX_CPF_FORMATO.fullmatch(texto):
        return (
            None,
            "O **CPF** deve conter apenas 11 números (ex.: 12345678901) "
            "ou seguir o formato **000.000.000-00**.",
        )

    digitos = apenas_digitos(texto)
    if not validar_cpf_digitos(digitos):
        return None, "O **CPF** informado é inválido. Confira os dígitos e tente novamente."

    return f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}", None


def validar_email(email: str | None) -> bool:
    """Valida o formato básico de um endereço de e-mail."""
    return REGEX_EMAIL.fullmatch(str(email or "").strip()) is not None


def normalizar_e_validar_oab(oab: str | None) -> tuple[bool, str]:
    """
    Aceita formatos como: BA12345, BA-12345, 12.345/BA, BA12345S.
    Retorna (valido: bool, oab_padronizada: str).
    """
    limpa = re.sub(r"[^A-Za-z0-9]", "", str(oab or "")).upper()

    # Caso 1: UF no início -> ex: BA12345 ou BA12345S
    m1 = REGEX_OAB_UF_INICIO.match(limpa)
    if m1:
        uf, num, sufixo = m1.groups()
        if uf in UFS_VALIDAS:
            return True, f"{uf}{num}{sufixo}"

    # Caso 2: UF no final -> ex: 12345BA ou 12345SBA
    m2 = REGEX_OAB_UF_FINAL.match(limpa)
    if m2:
        num, sufixo, uf = m2.groups()
        if uf in UFS_VALIDAS:
            return True, f"{uf}{num}{sufixo}"

    return False, ""


def identificar_credencial(valor: str | None) -> tuple[str | None, str]:
    """
    Identifica se o texto informado é E-mail, OAB ou CPF.
    Retorna (campo_banco, valor_normalizado) ou (None, "").
    """
    texto = (valor or "").strip()
    if not texto:
        return None, ""

    if "@" in texto:
        email_limpo = texto.lower()
        if validar_email(email_limpo):
            return "email", email_limpo
        return None, ""

    oab_valida, oab_padrao = normalizar_e_validar_oab(texto)
    if oab_valida:
        return "oab", oab_padrao

    if REGEX_CPF_CARACTERES.fullmatch(texto):
        cpf_limpo = apenas_digitos(texto)
        if validar_cpf_digitos(cpf_limpo):
            return "cpf", cpf_limpo

    return None, ""
