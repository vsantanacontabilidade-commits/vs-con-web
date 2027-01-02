"""Entrada única do Gerencial oficial. Valores em reais, sem dependência de dados locais."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from decimal import Decimal as D
import logging
import time
import re
import pandas as pd
import requests
import streamlit as st

import fiscal
from fontes_recurso import fonte_msc
from normalizador_tesouro import STN_PARA_LOCAL

LOG = logging.getLogger(__name__)
LIVRES = frozenset(STN_PARA_LOCAL)
CAMPOS = ["po", "fr", "conta", "funcao", "sub", "nd", "nr", "co", "v"]
UFS = dict(
    zip(
        "11 12 13 14 15 16 17 21 22 23 24 25 26 27 28 29 31 32 33 35 41 42 43 50 51 52 53".split(),
        "RO AC AM RR PA AP TO MA PI CE RN PB PE AL SE BA MG ES RJ SP PR SC RS MS MT GO DF".split(),
    )
)


@dataclass(frozen=True)
class Ente:
    ibge: str
    nome: str
    ano: int
    mes: int

    def __post_init__(self):
        if (
            not re.fullmatch(r"[0-9]{7}", self.ibge)
            or self.ibge[:2] not in UFS
            or not 1 <= self.mes <= 12
        ):
            raise ValueError("IBGE ou competência inválida")

    @property
    def uf(self):
        return UFS[self.ibge[:2]]


@dataclass
class Dados:
    ente: Ente
    matrizes: dict = field(default_factory=dict)
    demonstrativos: dict = field(default_factory=dict)
    falhas: list = field(default_factory=list)


def paginas(endpoint, params):
    offset = 0
    for _ in range(100):
        for tentativa in range(2):
            try:
                r = requests.get(fiscal.API + endpoint, params=params, timeout=(18, 40))
                r.raise_for_status()
                break
            except requests.RequestException as erro:
                resp = erro.response
                if tentativa or (
                    resp is not None
                    and resp.status_code < 500
                    and resp.status_code != 429
                ):
                    raise
                LOG.warning(
                    "Repetindo consulta %s %s offset=%s",
                    endpoint,
                    params,
                    offset,
                    exc_info=True,
                )
                time.sleep(2)
        doc = r.json(parse_float=D)
        itens = doc["items"]
        if (
            not isinstance(itens, list)
            or doc["offset"] != offset
            or doc["count"] != len(itens)
        ):
            raise ValueError("Paginação inconsistente")
        yield from itens
        if doc["hasMore"] is False:
            return
        if not itens or doc["hasMore"] is not True:
            break
        offset += len(itens)
        params = dict(params, offset=offset)
    raise ValueError("Resposta incompleta")


@st.cache_data(ttl=86400, show_spinner=False)
def _cadastro():
    return {
        str(r["cod_ibge"]): r["ente"]
        for r in paginas("entes", {})
        if r["esfera"] == "M"
        and re.fullmatch(r"[0-9]{7}", str(r["cod_ibge"]))
        and r["ente"]
        and str(r["cod_ibge"])[:2] in UFS
        and r["uf"] == UFS[str(r["cod_ibge"])[:2]]
    }


def cadastro():
    try:
        return _cadastro()
    except Exception:
        LOG.exception("Cadastro Siconfi indisponível")
        return {}


def normalizar(itens, ibge, ano, mes, classe):
    vistos = set()
    linhas = []
    for r in itens:
        if (
            str(r["cod_ibge"]),
            r["exercicio"],
            r["mes_referencia"],
            r["classe_conta"],
            r["tipo_matriz"],
            r["tipo_valor"],
        ) != (ibge, ano, mes, classe, "MSCC", "ending_balance"):
            raise ValueError("MSC fora do recorte")
        chave = r["entrada_msc"]
        if chave is None or chave in vistos:
            raise ValueError("Identificador MSC inválido ou repetido")
        vistos.add(chave)
        c = str(r["conta_contabil"]).replace(".", "")
        if not re.fullmatch(str(classe) + r"[0-9]{8}", c):
            raise ValueError("Conta PCASP incompatível")
        if not c.startswith(
            (
                "111",
                "6211",
                "6212",
                "6213",
                "62211",
                "62212",
                "6221301",
                "6221302",
                "6221303",
                "6221304",
                "6311",
                "6312",
                "6313",
                "6321",
            )
        ):
            continue
        v = D(str(r["valor"]))
        po = str(r["poder_orgao"])
        if (
            not v.is_finite()
            or v < 0
            or v != v.quantize(D(".01"))
            or r["natureza_conta"] not in ("C", "D")
            or not po.isdigit()
        ):
            raise ValueError("Saldo, natureza ou poder inválido")
        if r["natureza_conta"] != ("D" if classe == 1 else "C"):
            v = -v
        fr = fonte_msc(r)
        co = str(r.get("complemento_fonte") or fr[4:] or "")
        linhas.append(
            (
                po,
                fr[:4] or "Sem FR",
                c,
                str(r.get("funcao") or "").zfill(2),
                str(r.get("subfuncao") or "").zfill(3),
                str(r.get("natureza_despesa") or ""),
                str(r.get("natureza_receita") or ""),
                co,
                v,
            )
        )
    if not linhas:
        raise ValueError("Não há saldos MSC na referência")
    return pd.DataFrame(linhas, columns=CAMPOS)


@st.cache_data(ttl=3600, max_entries=150, show_spinner=False)
def buscar(ibge, ano, mes, tipo):
    if tipo in (1, 6):
        url = "msc_patrimonial" if tipo == 1 else "msc_orcamentaria"
        params = dict(
            id_ente=ibge,
            an_referencia=ano,
            me_referencia=mes,
            co_tipo_matriz="MSCC",
            classe_conta=tipo,
            id_tv="ending_balance",
        )
        return normalizar(paginas(url, params), ibge, ano, mes, tipo)
    poder = "" if tipo == "RREO" else tipo
    df = fiscal._obter(
        ibge, ano, mes // (4 if poder else 2), poder, "Q" if poder else "B"
    )
    if df.empty:
        raise ValueError("Demonstrativo ausente")
    return df


def ingerir(ente, atualizar=False, leitor=buscar):
    d = Dados(ente)
    y, m = ente.ano, ente.mes
    pedidos = [(y, m, 1)] + [(y, n, 6) for n in range(m, 0, -1)]
    if m < 12:
        pedidos.extend(
            (a, n, 6) for a in range(y - 1, max(2021, y - 4), -1) for n in (m, 12)
        )
    if m >= 2:
        pedidos.append((y, m - m % 2, "RREO"))
    if m >= 4:
        pedidos.extend((y, m - m % 4, t) for t in ("E", "L"))

    def obter(chave):
        a, n, t = chave
        args = (ente.ibge, a, n, t)
        try:
            if atualizar and a == y and hasattr(leitor, "clear"):
                leitor.clear(*args)
            df = leitor(*args)
            if df is None or df.empty:
                raise ValueError("Resposta vazia")
            if isinstance(t, str):
                df = fiscal.entidade_municipal(
                    df,
                    ente.ibge,
                    a,
                    n // (2 if t == "RREO" else 4),
                    "" if t == "RREO" else t,
                    "B" if t == "RREO" else "Q",
                )
                if df.empty:
                    raise ValueError("Instituição ausente")
            return df
        except Exception:
            LOG.exception("Siconfi IBGE=%s ano=%s mês=%s tipo=%s", *args)
            return None

    with ThreadPoolExecutor(max_workers=3) as pool:
        for (a, n, t), df in zip(pedidos, pool.map(obter, pedidos)):
            if df is None:
                d.falhas.append(
                    f"{'MSC '+str(t) if isinstance(t,int) else 'RREO' if t=='RREO' else 'RGF '+t} {n:02}/{a}"
                )
            elif isinstance(t, int):
                d.matrizes[a, n, t] = df
                if (
                    df.fr.eq("Sem FR").any()
                    and df.loc[df.fr.eq("Sem FR"), "v"].ne(0).any()
                ):
                    d.falhas.append(f"FR incompleta na MSC {t} em {n:02}/{a}")
            else:
                d.demonstrativos[t] = df
    return d


def recorte(d, ano, mes, classe=6, po=None, fonte=None):
    df = d.matrizes.get((ano, mes, classe))
    if df is None:
        return pd.DataFrame(columns=CAMPOS)
    if po:
        df = df[df.po.eq(po)]
    if fonte:
        df = df[df.fr.isin(LIVRES) if fonte == "Livres" else df.fr.eq(fonte)]
    return df


def soma(df, prefixos, ausente=None):
    if df.empty:
        return None
    v = df.loc[df.conta.str.startswith(prefixos), "v"]
    return sum(v, D(0)) if len(v) else ausente


def saldos(df, caixa):
    z = (
        D(0)
        if not df.empty
        and df.conta.str.startswith(("6311", "6312", "6313", "6321")).any()
        else None
    )
    return dict(
        rec=soma(df, ("6212", "6213")),
        dot=soma(df, ("62211", "62212", "6221301", "6221302", "6221303", "6221304")),
        emp=soma(df, "62213"),
        liq=soma(df, ("6221303", "6221304")),
        pago=soma(df, "6221304"),
        proc=soma(df, "6321", z),
        nproc=soma(df, ("6311", "6312", "6313"), z),
        disp=soma(caixa, "111"),
    )
