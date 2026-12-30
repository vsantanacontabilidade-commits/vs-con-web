"""Identificação de fontes, sem conversão entre classificações."""

import re
import unicodedata

import pandas as pd

CAMPOS = {"Fonte de recurso": "ds_fonte_recurso", "Fonte STN": "fonte_stn"}
ALIAS = {
    "ds_fonte_recurso": [
        "dsfonterecurso",
        "fonterecurso",
        "fontederecurso",
        "fontederecursos",
        "fonterecursos",
        "cdfonterecurso",
        "codigofonterecurso",
        "cdfr",
    ],
    "fonte_stn": [
        "fontestn",
        "dsfontestn",
        "cdfontestn",
        "codigofontestn",
        "fonterecursostn",
        "fontederecursostn",
        "cdfonterecursostn",
        "dsfonterecursostn",
        "frstn",
    ],
}


def codigo(v, campo):
    if pd.isna(v):
        return ""
    valor = str(v).strip()
    if campo == "ds_fonte_recurso":
        # Excel pode representar códigos locais inteiros como 1.0.
        inteiro = re.fullmatch(r"(\d{1,2})[.,]0+", valor)
        if inteiro:
            return inteiro[1].zfill(2)
    m = re.match(r"^(\d+(?:[.]\d+)*)(?=$|\s|[-–—:/])", valor)
    if not m:
        return ""
    cod = m[1]
    if campo == "ds_fonte_recurso":
        return cod.zfill(2) if re.fullmatch(r"\d{1,2}",cod) else ""
    return cod


def normalizar(df):
    for campo, aliases in ALIAS.items():
        colunas = [
            c
            for c in df
            if re.sub("[^a-z0-9]", "", unicodedata.normalize("NFKD", str(c)).lower())
            in aliases
        ]
        if colunas:
            series = [df[c].map(lambda v: codigo(v, campo)) for c in colunas]
            cod = series[0]
            conflito = pd.Series(False,index=df.index)
            for outra in series[1:]:
                conflito |= cod.ne("") & outra.ne("") & cod.ne(outra)
                cod = cod.where(cod.ne(""), outra)
            cod = cod.mask(conflito, "")
            df[campo + "_codigo"] = cod
            if campo not in df:
                df[campo] = df[colunas[0]]


def codigos(df, campo):
    if campo + "_codigo" in df:
        return df[campo + "_codigo"].fillna("")
    if campo in df:
        return df[campo].map(lambda v: codigo(v, campo))
    return pd.Series("", index=df.index, dtype=str)


def rotulo(par):
    return " • ".join(f"{nome} {valor}" for nome, valor in zip(CAMPOS, par) if valor)


def validar(fr, stn):
    valores = []
    for valor, campo in zip((fr, stn), CAMPOS.values()):
        if valor and not re.fullmatch(r"\d+(?:\.\d+)*", valor):
            raise ValueError(
                "Informe somente o código da fonte, com pontos se necessário."
            )
        cod = codigo(valor, campo)
        if valor and not cod:
            raise ValueError("Informe o código local da fonte com dois dígitos.")
        valores.append(cod)
    return tuple(valores)
