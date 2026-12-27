"""Acesso a indicadores de referência e a recortes CSV do Portal Municipal."""

import io
import json
import re
import unicodedata
from zipfile import ZipFile, is_zipfile

import pandas as pd
import requests
import streamlit as st

import fontes_recurso as fr
import tcesp

PORTAL = "https://transparenciasp.com.br/portal/"
CATALOGO = tcesp.BASE + "/conjunto-de-dados"
BASE = tcesp.BASE + "/sites/default/files/conjunto-dados/"
CAMPOS = {
    "tcereceita": "Receita arrecadada",
    "empenhado": "Empenhos informados",
    "reforco": "Reforços",
    "anulacao": "Anulações",
    "tcedespesa": "Despesa informada ao TCE-SP",
    "liquidado": "Despesa liquidada",
    "pago": "Despesa paga",
}


@st.cache_data(ttl=3600, show_spinner=False)
def cidades():
    r = requests.get(PORTAL + "api/cidades.php", timeout=(15, 25))
    r.raise_for_status()
    dados = r.json()
    if not isinstance(dados, dict) or not dados.get("cidades") or not dados.get("ref"):
        raise ValueError("Dados indisponíveis")
    return dados


def referencia(dados, slug):
    itens = [x for x in dados["cidades"] if x["slug"] == slug]
    if len(itens) != 1:
        raise ValueError("Município sem correspondência única")
    x = itens[0]
    ano = int(x["ano"])
    m = int(x["mes_referencia"])
    if (
        not 1 <= m <= 12
        or ano != int(dados["ref"]["ano"])
        or m > int(dados["ref"]["mes"])
    ):
        raise ValueError("Referência inválida")
    vals = {
        k: tcesp.centavos(x[k]) / 100 if x.get(k) is not None else None for k in CAMPOS
    }
    if not any(v is not None for v in vals.values()):
        raise ValueError("Sem saldos")
    return ano, m, vals


def quadro(vals, k):
    chaves = {"rec": ["tcereceita"], "des": list(CAMPOS)[1:], "aud": list(CAMPOS)}[k]
    tabela = pd.DataFrame(
        [(CAMPOS[c], vals[c]) for c in chaves], columns=["Especificação", "Valor (R$)"]
    )
    return (
        "Transparência SP • Indicadores municipais",
        "Fonte comunitária baseada no AUDESP. Valores acumulados publicados pelo portal, sem ajustes. As linhas da despesa não devem ser somadas. Confira a abrangência com os balancetes.",
        [("Execução acumulada", tabela)] if tabela.iloc[:, 1].notna().any() else [],
    )


def normal(v):
    return re.sub("[^a-z0-9]", "", unicodedata.normalize("NFKD", str(v)).lower())


def baixar(nome):
    if not re.fullmatch(r"(receitas-\d{4}|rcl_completo)\.zip", nome):
        raise ValueError
    with requests.get(BASE + nome, stream=True, timeout=(5, 30)) as r:
        r.raise_for_status()
        buf = io.BytesIO()
        for pedaco in r.iter_content(262144):
            buf.write(pedaco)
            if buf.tell() > 75000000:
                raise ValueError
    if not is_zipfile(buf):
        raise ValueError
    return buf.getvalue()


def converter_arquivo(data):
    if len(data) > 75_000_000:
        raise ValueError("Envie um recorte menor.")
    if is_zipfile(io.BytesIO(data)):
        with ZipFile(io.BytesIO(data)) as z:
            if "xl/workbook.xml" not in z.namelist():
                return data
            if sum(x.file_size for x in z.infolist()) > 100_000_000:
                raise ValueError("Planilha muito grande.")
        with pd.ExcelFile(io.BytesIO(data), engine="openpyxl") as book:
            if len(book.sheet_names) != 1:
                raise ValueError("Use um arquivo com uma única aba de movimentos.")
            df = book.parse(dtype=str, keep_default_na=False)
    elif data.lstrip().startswith((b"{", b"[")):
        obj = json.loads(data)
        if isinstance(obj, dict):
            obj = next(
                (
                    obj[k]
                    for k in ("items", "data", "dados", "receitas", "despesas")
                    if k in obj
                ),
                None,
            )
        if (
            not isinstance(obj, list)
            or not obj
            or not all(isinstance(x, dict) for x in obj)
        ):
            raise ValueError("JSON sem lista de movimentos.")
        df = pd.DataFrame(obj)
    else:
        return data
    return df.to_csv(index=False, sep=";").encode()


def abrir(data):
    arq = io.BytesIO(data)
    if is_zipfile(arq):
        with ZipFile(arq) as z:
            arquivos = [
                i
                for i in z.infolist()
                if i.filename.lower().endswith(".csv") and not i.is_dir()
            ]
            if len(arquivos) != 1 or arquivos[0].file_size > 600000000:
                raise ValueError("Envie um único CSV filtrado pelo município.")
            with z.open(arquivos[0]) as stream:
                yield stream
    else:
        arq.seek(0)
        yield arq


def ler_base(data, tipo, p, *, substituir=False):
    aliases = {
        "municipio": [
            "municipio",
            "dsmunicipio",
            "nmmunicipio",
            "nomemunicipio",
            "cidade",
            "municipionome",
            "slug",
        ],
        "ano": [
            "ano",
            "exercicio",
            "anexercicio",
            "anoexercicio",
            "nrexercicio",
            "anoaudesp",
            "nuexercicio",
            "exercicioaudesp",
        ],
        "mes": [
            "mes",
            "mesreferencia",
            "mesexercicio",
            "nrmes",
            "dsmes",
            "nmmes",
            "numes",
            "mesaudesp",
        ],
        "orgao": ["orgao", "dsorgao", "nmorgao", "nomeorgao", "entidade", "nmentidade"],
        "evento": ["evento", "dsevento", "nmevento", "tpevento", "dseventodespesa"],
        "vl_arrecadacao": [
            "vlarrecadacao",
            "vlarrecadado",
            "vlreceita",
            "valorarrecadado",
            "valorarrecadacao",
        ],
        "vl_despesa": ["vldespesa", "valordespesa"],
        "rcl": [
            "rcl",
            "vlrcl",
            "valorrcl",
            "rclmensal",
            "vlrclmensal",
            "receitacorrenteliquida",
        ],
        **fr.ALIAS,
        "ds_alinea": ["dsalinea", "alinea"],
    }
    converter = {v: k for k, vs in aliases.items() for v in vs}
    req = {"ano", "mes", "municipio"}
    if tipo == "rcl":
        req.add("rcl")
    else:
        req.update(["orgao", tcesp.TIPOS[tipo]])
        if tipo == "despesas":
            req.add("evento")
    partes = []
    n = 0
    for stream in abrir(converter_arquivo(data)):
        amostra = stream.read(65536)
        stream.seek(0)
        try:
            head = amostra.decode("utf-8-sig")
            enc = "utf-8-sig"
        except UnicodeDecodeError:
            head = amostra.decode("latin1")
            enc = "latin1"
        sep = max(";\t,|", key=head.splitlines()[0].count)
        for df in pd.read_csv(
            stream,
            sep=sep,
            encoding=enc,
            chunksize=25000,
            dtype=str,
            keep_default_na=False,
            usecols=lambda c: normal(c) in converter,
        ):
            df.columns = [converter[normal(c)] for c in df]
            if not req.issubset(df.columns) or df.columns.has_duplicates:
                raise ValueError(
                    "Cabeçalho incompatível. Confira município, ano, mês e campos de valor."
                )
            df = df[
                df.ano.str.strip().eq(str(p["ano"]))
                & df.municipio.map(normal).eq(normal(p["mun_nome"]))
            ].copy()
            if df.empty:
                continue
            meses = {normal(m): i for i, m in enumerate(tcesp.MESES, 1)}
            df["mes"] = df.mes.map(
                lambda v: meses.get(normal(v), int(v) if v.strip().isdigit() else 0)
            )
            if not df.mes.between(1, 12).all():
                raise ValueError("Mês inválido")
            df = df[df.mes.isin(tcesp.intervalo(p))]
            n += len(df)
            if n > 350000:
                raise ValueError("Use um recorte menor.")
            partes.append(df)
    if not n:
        raise ValueError("Não há registros para esta seleção.")
    df = pd.concat(partes, ignore_index=True)
    if tipo == "rcl":
        if df.mes.duplicated().any():
            raise ValueError("Mais de uma RCL na mesma competência.")
        return pd.DataFrame(
            [
                (f"{m:02d}/{p['ano']}", tcesp.centavos(v) / 100)
                for m, v in df.sort_values("mes")[["mes", "rcl"]].values
            ],
            columns=["Competência", "RCL mensal (R$)"],
        )
    t = p["tcesp"]
    bases = dict(t.get("partes", {}))
    status = dict(t.get("status", {}))
    for m, g in df.groupby("mes"):
        if (m, tipo) in bases and not substituir:
            continue
        if g.orgao.str.strip().eq("").any() or (
            tipo == "despesas" and g.evento.str.strip().eq("").any()
        ):
            raise ValueError
        trecho = tcesp.decodificar(
            g.to_json(orient="records").encode(), tipo, p["ano"], int(m)
        )
        bases[m, tipo] = trecho
        status[m, tipo] = f"CSV • {len(trecho)} registros"
    if not substituir and len(bases) == len(t.get("partes", {})):
        raise ValueError("As competências importadas já estão preenchidas.")
    return tcesp.montar(bases, status, tcesp.intervalo(p)[-1])
