"""Janela móvel do TCE. Os acumulados do exercício usam só o ano da consulta."""

from zipfile import BadZipFile

import pandas as pd
import requests
import streamlit as st

import dados_abertos as bases
import tcesp


@st.cache_data(ttl=21600, max_entries=8, show_spinner=False)
def receitas_anuais(ano, municipio):
    return bases.ler_base(
        bases.baixar(f"receitas-{ano}.zip"),
        "receitas",
        dict(ano=ano, mun_nome=municipio, inicio=1, fim=12, tcesp={}),
    )["partes"]


def buscar(
    slug,
    nome,
    ano,
    fim,
    atuais=None,
    anteriores=None,
    cancelar=None,
    progresso=None,
    usar_csv=True,
):
    atual = tcesp.consultar(
        slug, ano, fim, atuais, cancelar=cancelar, progresso=progresso
    )
    anterior = {}
    if fim < 12:
        anterior = tcesp.consultar(
            slug,
            ano - 1,
            12,
            anteriores,
            primeiro=fim + 1,
            cancelar=cancelar,
            progresso=progresso,
        )
    falhas = []
    for y, base, meses in [
        (ano, atual, range(1, fim + 1)),
        (ano - 1, anterior, range(fim + 1, 13)),
    ]:
        faltam = [m for m in meses if (m, "receitas") not in base["partes"]]
        if not usar_csv or tcesp.espera() or (cancelar and cancelar.is_set()):
            break
        if not faltam:
            continue
        try:
            dados = receitas_anuais(y, nome)
            for m in faltam:
                key = (m, "receitas")
                if key in dados:
                    base["partes"][key] = dados[key]
                    base["status"][key] = "CSV anual do TCE-SP"
        except (
            requests.RequestException,
            ValueError,
            KeyError,
            TypeError,
            OverflowError,
            BadZipFile,
        ):
            falhas.append(
                f"Base anual de receitas de {y} indisponível ou incompatível."
            )
    return atual, anterior, falhas


def cobertura(p):
    linhas = []
    fim = p["fim"]
    for i in range(fim - 11, fim + 1):
        y, m, base = (
            (p["ano"], i, p["tcesp"])
            if i > 0
            else (p["ano"] - 1, i + 12, p.get("anterior", {}))
        )
        linhas.append(
            [
                f"{m:02d}/{y}",
                *[
                    base.get("status", {}).get((m, t), "Sem retorno")
                    for t in tcesp.TIPOS
                ],
            ]
        )
    return pd.DataFrame(linhas, columns=["Competência", "Receitas", "Despesas"])


def movimentos(p):
    import fontes_recurso as fr
    from conferencia import numero

    linhas = []
    for i in range(p["fim"] - 11, p["fim"] + 1):
        ano, m, base = (
            (p["ano"], i, p["tcesp"])
            if i > 0
            else (p["ano"] - 1, i + 12, p.get("anterior", {}))
        )
        linha = {"Competência": f"{m:02d}/{ano}"}
        for tipo in tcesp.TIPOS:
            df = base.get("partes", {}).get((m, tipo))
            if df is None or df.empty:
                continue
            if p.get("orgao"):
                df = df[df.orgao.str.strip().eq(p["orgao"])]
            if p.get("filtro_fonte"):
                campo, valor = p["filtro_fonte"]
                df = df[fr.codigos(df, fr.CAMPOS[campo]).eq(valor)]
            if df.empty:
                continue
            if tipo == "receitas":
                linha["Arrecadação"] = numero(df.centavos.sum() / 100)
            else:
                for evento, valor in df.groupby("evento").centavos.sum().items():
                    linha["Despesa • " + evento] = numero(valor / 100)
        linhas.append(linha)
    return pd.DataFrame(linhas).fillna("—")


def resumo(p):
    import fiscal
    from conferencia import numero

    if p.get("orgao") or p.get("filtro_fonte"):
        return
    anterior = p.get("referencia_anterior")
    if anterior is not None:
        b, dados = anterior
    elif tcesp.compativel(p):
        b, dados = p["bimestre"], p["df_rreo"]
    else:
        return
    a = fiscal.anexo(dados, 1)
    rec, emp, pago = fiscal.conta(a)
    liq = fiscal.liquidada(a)
    if all(x is None for x in [rec, emp, liq, pago]):
        return
    if anterior is not None:
        st.warning(
            f"Período anterior para referência • RREO até {b * 2:02d}/{p['ano']}. Os valores abaixo não incluem meses posteriores."
        )
    st.markdown(
        f"**Siconfi • consolidado de janeiro a {tcesp.MESES[b * 2 - 1]} de {p['ano']}**"
    )
    linhas = []
    for k in ("rec", "des"):
        blocos, _ = fiscal.totais_execucao({**p, "df_rreo": dados}, k)
        if blocos:
            tab = blocos[0][1]
            linhas.extend(
                [
                    (c, numero(tab[c].iloc[0]) if pd.notna(tab[c].iloc[0]) else "—")
                    for c in tab.columns[1:]
                ]
            )
    st.table(pd.DataFrame(linhas, columns=["Indicador", "R$"]).set_index("Indicador"))
    if rec is not None and emp is not None:
        st.info(
            "Comparação com a arrecadação • "
            + (
                "Os empenhos superam a receita em "
                if emp > rec
                else "A receita cobre os empenhos com diferença de "
            )
            + f"R$ {numero(abs(rec - emp))}. Confira fontes vinculadas e créditos financiados por saldos anteriores."
        )
