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
    comparar_ano=False,
):
    falhas = []
    saidas = []
    for y, inicio, final, origem in [
        (ano, 1, fim, atuais),
        (ano - 1, 1 if comparar_ano else fim + 1, 12, anteriores),
    ]:
        if inicio > final:
            saidas.append({})
            continue
        partes = dict((origem or {}).get("partes", {}))
        status = dict((origem or {}).get("status", {}))

        def parado():
            return tcesp.espera() > 0 or (cancelar and cancelar.is_set())

        def incorporar(dados, mensagens):
            for chave, df in dados.items():
                if inicio <= chave[0] <= final and chave not in partes and not df.empty:
                    partes[chave] = df
                    status[chave] = mensagens.get(
                        chave, f"CSV anual • {len(df)} registros"
                    )
                    if progresso:
                        progresso(y, chave, df, status[chave])

        if usar_csv:
            for tipo in tcesp.TIPOS:
                if parado() or all(
                    (m, tipo) in partes for m in range(inicio, final + 1)
                ):
                    continue
                try:
                    municipal = bases.arquivo_municipal(slug, nome, y, tipo)
                    incorporar(municipal.get("partes", {}), municipal.get("status", {}))
                except (
                    requests.RequestException,
                    ValueError,
                    KeyError,
                    TypeError,
                    OverflowError,
                    BadZipFile,
                    ArithmeticError,
                    IndexError,
                    OSError,
                ):
                    falhas.append(
                        f"Arquivo municipal de {tipo} de {y} indisponível ou incompatível."
                    )
            if not parado() and any(
                (m, "receitas") not in partes for m in range(inicio, final + 1)
            ):
                try:
                    incorporar(receitas_anuais(y, nome), {})
                except (
                    requests.RequestException,
                    ValueError,
                    KeyError,
                    TypeError,
                    OverflowError,
                    BadZipFile,
                    ArithmeticError,
                    IndexError,
                    OSError,
                ):
                    falhas.append(
                        f"Base anual de receitas de {y} indisponível ou incompatível."
                    )
        # Primeiro preserve a série sazonal necessária à projeção.
        if comparar_ano and y == ano-1 and fim < 12:
            futuro = tcesp.consultar(slug,y,12,dict(partes=partes,status=status),
                primeiro=fim+1,cancelar=cancelar,progresso=progresso)
            partes.update(futuro["partes"])
            status.update(futuro["status"])
            passado = tcesp.consultar(slug,y,fim,dict(partes=partes,status=status),
                primeiro=1,cancelar=cancelar,progresso=progresso)
            partes.update(passado["partes"])
            status.update(passado["status"])
            saidas.append(tcesp.montar(partes,status,12))
            continue
        saidas.append(
            tcesp.consultar(
                slug,
                y,
                final,
                dict(partes=partes, status=status),
                primeiro=inicio,
                cancelar=cancelar,
                progresso=progresso,
            )
        )
    atual, anterior = saidas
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
