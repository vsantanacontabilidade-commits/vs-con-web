"""Projeção sazonal e memória de cálculo da execução."""

import pandas as pd
import streamlit as st
import fiscal as f
import analises as an
import apuracao as ap
import consultoria
import orcamento
import base_fiscal as db
from analises import fmt


def anteriores(p):
    ano, fim = p["ano"], p["fim"]

    def ler(mes):
        chave = f"comparativo_{p['ibge']}_{ano}_{mes}"
        if chave not in st.session_state:
            try:
                st.session_state[chave] = f.consultar_oficial(
                    p["ibge"], ano - 1, mes // 2
                )
            except Exception:
                st.session_state[chave] = pd.DataFrame()
        return st.session_state[chave]

    return ler(fim), ler(12)


def faltantes(p):
    if p["fim"] == 12:
        return dict.fromkeys(consultoria.IND, 0)
    ant = p.get("anterior", {})
    if not ant.get("partes"):
        return {}
    return consultoria.movimentos(
        dict(p, ano=p["ano"] - 1, inicio=p["fim"] + 1, fim=12, tcesp=ant)
    )


def parametros(p, ant, dez):
    fim = p["fim"]
    if fim == 12:
        return None
    chave = str((p["ibge"], p["ano"], fim))
    a, z = [f.conta(f.anexo(x, 1)) for x in (ant, dez)]
    mov = faltantes(p) if any(x is None for x in [*a, *z]) else {}
    bases = [
        f.calc(x, y) if None not in (x, y) else mov.get(k)
        for x, y, k in zip(z, a, ("Receita arrecadada", "Empenhada", "Paga"))
    ]
    if not st.toggle(
        "Usar os meses equivalentes do exercício anterior", True, key="hist" + chave
    ):
        return None
    st.caption(
        f"Movimentos de {fim+1:02d} a 12/{p['ano']-1}. Ajuste somente se tiver valores conferidos."
    )
    entradas = [
        col.number_input(label, value=x, format="%.2f", key=f"{chave}_{label}_{x}")
        for col, label, x in zip(
            st.columns(3),
            ["Arrecadação anterior", "Empenhos anteriores", "Pagamentos anteriores"],
            bases,
        )
    ]
    if entradas[0] is None:
        st.caption(
            "Sem histórico completo de receita. Aplicada a média mensal do ano atual."
        )
        return None
    return (p["taxa_cenario"], *entradas)


def quadro(p, atual, ant, dez, cenario, saldos):
    ano, m, taxa = p["ano"], p["fim"], p["taxa_cenario"]
    a, b, c = [f.anexo(x, 1) for x in (ant, dez, atual)]

    def prev(df):
        return f.cel(df, "TotalReceitas", "PREVISÃO ATUALIZADA.*")

    def rec(df):
        return f.conta(df)[0]

    r = rec(c)
    if r is None:
        r = saldos.get("Total - Arrecadada")
    if r is None:
        r = consultoria.movimentos(p).get("Receita arrecadada")
    pre = prev(c)
    if pre is None:
        pre = saldos.get("Total - Atualizada")
    base = f.calc(rec(b), rec(a))
    geral = ap.projetar(r, cenario[1], taxa, m) if cenario else an.anual(r, m, taxa)
    tes = dict(p, filtro_fonte=("Fonte de recurso", "01"))
    tabela = an.filtrar(tes, "rec")
    orc = an.soma_cent(tabela, orcamento.RECEITA[1]) if tabela is not None else None
    t = an.soma_cent(tabela, orcamento.RECEITA[3]) if tabela is not None else None
    if t is None:
        t = consultoria.movimentos(tes).get("Receita arrecadada")
    resto = faltantes(tes).get("Receita arrecadada")
    sazonal = cenario is not None and resto is not None
    total = ap.projetar(t, resto, taxa, m) if sazonal else an.anual(t, m, taxa)
    import tcesp

    antes = None
    partes = db.carregar_lote(p["ibge"], ano - 1, 1, m, ("receitas",))
    if len(partes) == m:
        antes = consultoria.movimentos(
            dict(tes, ano=ano - 1, tcesp=tcesp.montar(partes, {}, m))
        ).get("Receita arrecadada")
    anual = ap.soma(antes, resto)
    orc_ant, orc_atual = p.get("orcamentos_tesouro", (None, None))
    if orc_atual is not None:
        orc = orc_atual
    linhas = []

    def linha(label, x, y):
        linhas.append([label, fmt(x), fmt(y)])

    linha(f"Previsão atualizada • {ano-1}", prev(b), orc_ant)
    linha(f"Arrecadado até {m:02d}/{ano-1}", rec(a), antes)
    if m < 12:
        linha(f"Arrecadado de {m+1:02d} a 12/{ano-1}", base, resto)
    linha(f"Realizado em {ano-1}", rec(b), anual)
    linha(
        f"Excesso (+) ou frustração (-) • {ano-1}",
        f.calc(rec(b), prev(b)),
        f.calc(anual, orc_ant),
    )
    linha(f"Previsão atualizada • {ano}", pre, orc)
    linha(f"Arrecadado até {m:02d}/{ano}", r, t)
    if m < 12:
        linha(f"Projeção de {m+1:02d} a 12/{ano}", f.calc(geral, r), f.calc(total, t))
    linha("Total até 31/12", geral, total)
    linha("Excesso (+) ou frustração (-)", f.calc(geral, pre), f.calc(total, orc))
    nota = (
        "Exercício encerrado."
        if m == 12
        else f"{12-m} meses restantes • correção de {fmt(taxa)}% só sobre o período futuro. Geral pela "
        + ("base histórica selecionada" if cenario else "média mensal")
        + ". Fonte 01 pela "
        + ("arrecadação histórica" if sazonal else "média mensal")
        + "."
    )
    if orc_ant is not None or orc_atual is not None:
        nota += " Previsão da Fonte 01 complementada pelo usuário."
    if cenario and cenario[1] != base:
        nota += f" Base utilizada para os meses futuros • R$ {fmt(cenario[1])}."
    nota += (
        " Geral pelo RREO ou base complementar. Fonte 01 pelos movimentos do TCE-SP ou planilha de conferência. Sem rateio do orçamento municipal. "
        + db.aviso(ant, dez)
    )
    return (
        (
            "Orçamento e arrecadação • comparação anual",
            ["Receita", "Geral", "Fonte 01 • Tesouro"],
            linhas,
            nota,
        ),
        geral,
        total,
    )


def caixa(p):
    dados = []
    for col, label in zip(st.columns(2), ["Geral", "Fonte 01"]):
        col.markdown("**" + label + "**")
        dados.append(
            [
                col.number_input(
                    x + " • " + label,
                    value=None,
                    format="%.2f",
                    key=f"{p['ibge']}_{p['ano']}_{p['fim']}_{label}_{x}",
                )
                for x in [
                    "Disponibilidade financeira",
                    "Restos a pagar em aberto",
                    "Obrigações extraorçamentárias",
                    "Repasses pendentes à Câmara",
                ]
            ]
        )
    return dados


def financeiro(p, d, saldos, totais, caixas):
    a = f.anexo(d, 1)
    rec, emp, pago = f.conta(a)
    liq = f.liquidada(a)

    def completar(x, k):
        return x if x is not None else saldos.get(k)

    colunas = []
    for i, (total, caixa) in enumerate(zip(totais, caixas)):
        perfil = dict(p, filtro_fonte=("Fonte de recurso", "01")) if i else p
        mov = consultoria.movimentos(perfil)
        if i:
            rr, ee, ll, pp = [mov.get(k) for k in consultoria.IND]
            for k, idxs in [("rec", [3]), ("des", [3, 4, 5])]:
                tab = an.filtrar(perfil, k)
                if tab is not None:
                    vals = [an.soma_cent(tab, orcamento.CAMPOS[k][j]) for j in idxs]
                    if k == "rec":
                        rr = vals[0]
                    else:
                        ee, ll, pp = vals
        else:
            rr, ee, ll, pp = [
                x if x is not None else mov.get(k)
                for x, k in zip(
                    [
                        completar(rec, "Total - Arrecadada"),
                        *[
                            completar(v, k)
                            for v, k in zip((emp, liq, pago), ap.DESPESAS[2:])
                        ],
                    ],
                    consultoria.IND,
                )
            ]
        disp, rp, extra, rep = caixa
        pagar = f.calc(ll, pp)
        liquidar = f.calc(ee, ll)
        saldo = disp
        for v in (rp, pagar, liquidar, extra):
            saldo = f.calc(saldo, v)
        futuro = f.calc(total, rr)
        margem = f.calc(ap.soma(saldo, futuro), rep)
        colunas.append(
            [
                disp,
                rp,
                pagar,
                liquidar,
                extra,
                saldo,
                futuro,
                rep,
                margem,
                total,
                an.anual(ll, p["fim"], 0),
                f.calc(total, an.anual(ll, p["fim"], 0)),
            ]
        )
    rotulos = [
        "Disponibilidade financeira",
        "(-) Restos a pagar",
        "(-) Liquidado a pagar",
        "(-) Empenhado a liquidar",
        "(-) Obrigações extraorçamentárias",
        "Saldo após compromissos",
        "(+) Receita restante",
        "(-) Repasses pendentes à Câmara",
        "Margem antes de novos empenhos",
        "Receita anual estimada",
        "(-) Liquidação pela média mensal",
        "Receita menos liquidação projetada",
    ]
    return (
        "Projeção financeira • margem até 31/12",
        ["Composição", "Geral", "Fonte 01 • Tesouro"],
        [[k, fmt(x), fmt(y)] for k, x, y in zip(rotulos, *colunas)],
        "A margem considera compromissos já empenhados. Informe caixa, restos, obrigações e repasses pendentes sem duplicar transferências internas. A diferença pela liquidação é orçamentária e não representa saldo bancário.",
    )
