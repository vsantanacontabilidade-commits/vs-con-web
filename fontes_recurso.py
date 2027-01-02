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
        "fr",
        "codigofonte",
        "fonte",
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




def codigo_msc(valor, ano_fonte=None):
    """Preserva o complemento. Não infere o exercício pela data do relatório."""
    texto = str(valor).strip()
    if not re.fullmatch(r"[0-9]+(?:[. -][0-9]+)*", texto):
        return ""
    digitos = re.sub(r"[. -]", "", texto)
    ano = str(ano_fonte).strip()
    if len(digitos) in (5, 6, 7) and digitos.startswith(TESOURO_STN) and ano not in ("1","2","9"):
        return digitos[:4]
    if len(digitos) in (3, 7) and ano in ("1", "2", "9"):
        digitos = ano + digitos
    if len(digitos) not in (4, 8) or digitos[0] not in "129":
        return ""
    if ano in ("1", "2", "9") and ano != digitos[0]:
        return ""
    return digitos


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
        composto = re.sub(r"[. -]", "", valor)
        if re.fullmatch(r"(?:01|91)[0-9]{2,}", composto) and not re.fullmatch(r"91[.]0+", valor):
            return composto[:2]
        if cod in ("001", "091"):
            return cod[-2:]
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
    if fr and not stn and not codigo(fr, "ds_fonte_recurso") and codigo_msc(fr):
        fr, stn = "", fr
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


# Agrupamento gerencial solicitado pela VS. Não substitui o código local do Audesp.
MAPA_ESTIMADO = {
    "1500": "01", "2500": "91", "1501": "01", "2501": "91",
    "1540": "02", "1541": "02", "1542": "02", "1543": "02",
    "1550": "05", "1600": "05", "1621": "02", "1660": "05",
    "1700": "05", "1701": "02",
    "1800": "04", "1801": "04",
}


def fonte_msc(registro):
    """O campo FR da MSC é nacional. Não completar dígitos por suposição."""
    r = {str(k).lower(): v for k, v in registro.items()}
    candidatos = [r.get(k) for k in ("fonte_recursos", "fonte_recurso", "fr",
                                       "codigo_fonte", "fonte", "recurso")]
    candidatos.extend(r.get(f"ic{i}") for i in range(1, 7)
                      if str(r.get(f"tipo{i}")).strip().upper() == "FR")
    codigos = set()
    for bruto in candidatos:
        if bruto is None or not str(bruto).strip():
            continue
        texto = re.sub(r"^([0-9]{3,4}|[0-9]{7,8})[.]0$", r"\1", str(bruto).strip())
        codigos.add(codigo_msc(texto, r.get("ano_fonte_recursos")))
    if not codigos or "" in codigos or len({v[:4] for v in codigos}) != 1:
        return ""
    detalhes = {v for v in codigos if len(v) == 8}
    return max(codigos, key=len) if len(detalhes) <= 1 else ""


# Recorte gerencial solicitado. O código local informado prevalece sobre o nacional.
TESOURO_STN = ("1500", "2500", "1501", "2501")
TESOURO_LOCAL = ("01", "91")


def tesouro(valor):
    if pd.isna(valor):
        return False
    local = codigo(valor, "ds_fonte_recurso")
    if local:
        return local in TESOURO_LOCAL
    texto = str(valor).strip()
    if not re.fullmatch(r"[0-9]+(?:[. -][0-9]+)*", texto):
        return False
    digitos = re.sub(r"[. -]", "", texto)
    return (4 <= len(digitos) <= 8 and digitos.startswith(TESOURO_STN))


def filtro_tesouro(df, local="Fonte de recurso", stn="Fonte STN"):
    vazio = pd.Series("", index=df.index, dtype=str)
    bruto = df.get(local, vazio)
    presente = bruto.notna() & bruto.astype(str).str.strip().ne("")
    return bruto.map(tesouro).where(presente, df.get(stn, vazio).map(tesouro)).astype(bool)
