"""Agrupamento gerencial do VS Con. Preserva a identificação da fonte original."""
import re

import pandas as pd

FONTES_PROPRIAS_TESOURO = ["01", "91"]
STN_PARA_LOCAL = {"1500": "01", "1501": "01", "2500": "91", "2501": "91"}


def normalizar_fonte_01_91(valor) -> str:
    """Aceita códigos locais, compostos, STN e números inteiros de planilha."""
    if not pd.api.types.is_scalar(valor) or pd.isna(valor):
        return "OUTRAS"
    texto = str(valor).strip()
    texto = re.sub(r"^([0-9]{1,2}|[0-9]{4}|[0-9]{7,8})[.,]0+$", r"\1", texto)
    codigo = re.fullmatch(r"([0-9]+(?:[. -][0-9]+)*)(?:\s*[-–—:/]?\s+[A-Za-zÀ-ÿ].*|[-–—:/][A-Za-zÀ-ÿ].*)?", texto)
    if not codigo:
        return "OUTRAS"
    digitos = re.sub(r"[. -]", "", codigo[1])
    if digitos in ("1", "001"):
        return "01"
    if digitos == "091":
        return "91"
    if digitos[:2] in FONTES_PROPRIAS_TESOURO:
        return digitos[:2]
    return STN_PARA_LOCAL.get(digitos[:4], "OUTRAS")


def aplicar_padrao_tesouro(df: pd.DataFrame, col_fonte: str = "fonte_recurso") -> pd.DataFrame:
    """Acrescenta a classificação em uma cópia, sem alterar o valor recebido."""
    if df is None:
        return None
    saida = df.copy()
    saida["fonte_padronizada"] = (
        df[col_fonte].map(normalizar_fonte_01_91) if col_fonte in df else "OUTRAS"
    )
    saida["is_tesouro_01_91"] = saida["fonte_padronizada"].isin(FONTES_PROPRIAS_TESOURO)
    return saida
