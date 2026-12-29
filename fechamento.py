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
    a, z = [f.conta(f.anexo(x, 1))[0] for x in (ant, dez)]
    base = f.calc(z, a)
    if base is None:
        base = faltantes(p).get("Receita arrecadada")
    st.caption(
        f"Arrecadação de {fim+1:02d} a 12/{p['ano']-1}. O sistema corrige somente esses meses. Confira a base antes de alterá-la."
    )
    valor = st.number_input(
        "Arrecadação dos meses equivalentes (R$)",
        value=base,
        format="%.2f",
        key=f"historico_{chave}_{base}",
    )
    if valor is None:
        st.caption(
            "Sem histórico completo de receita. Informe os meses equivalentes para projetar a receita."
        )
        return None
    return (p["taxa_cenario"], valor)


def cenarios_despesa(mes, dotacao, empenhado, receita):
    from decimal import Decimal, ROUND_HALF_UP

    if not 1 <= mes <= 12:
        raise ValueError("Mês inválido")

    if mes == 12:
        saldo = media = 0.0
    else:
        saldo = f.calc(dotacao, empenhado)
        if saldo is not None and saldo < 0:
            saldo = None  # Não projetar novos empenhos negativos.
        media = None if empenhado is None else float(
            (Decimal(str(empenhado)) * (12 - mes) / mes).quantize(
                Decimal(".01"), rounding=ROUND_HALF_UP
            )
        )
    saida = []
    for nome, novos in [("Uso integral da dotação", saldo), ("Média mensal dos empenhos", media)]:
        anual = ap.soma(empenhado, novos)
        saida.append((nome, novos, anual, f.calc(receita, anual)))
    return saida


def metodologia_despesa(mes):
    decorridos = "1 mês executado" if mes == 1 else f"{mes} meses executados"
    restantes = "1 mês em aberto" if mes == 11 else f"{12-mes} meses em aberto"
    return (
        "Uso integral da dotação • Subtraia os empenhos acumulados da dotação atualizada. Todo o saldo será empenhado neste cenário.\n"
        f"Média mensal dos empenhos • Divida os empenhos acumulados por {decorridos} e multiplique por {restantes}."
    )


def projecoes(
    mes, dotacao, empenhado, receita, realizada, previsao, taxa, historico, ano
):
    def situacao(v, positivo, negativo):
        if v is None:
            return "Pendente"
        return positivo if v > 0 else negativo if v < 0 else "Equilíbrio"

    aberto = mes < 12
    linhas, notas = [], []
    receitas = []
    if realizada is not None:
        if aberto:
            anual = ap.projetar(realizada, historico, taxa, mes)
            receitas = [("Projeção da receita", anual)]
            if anual is None:
                notas.append("Histórico incompleto. Informe a receita dos meses restantes do ano anterior.")
            else:
                meses = ap.MESES[mes:]
                periodo = meses[0] if len(meses)==1 else meses[0]+(" e " if len(meses)==2 else " a ")+meses[-1]
                notas.append(f"{periodo.capitalize()} de {ano-1 if ano else 'ano anterior'} • R$ {fmt(historico)} corrigidos em {fmt(taxa)}%.")
        else:
            receitas = [("Arrecadação", realizada)]
        for nome, anual in receitas:
            delta = f.calc(anual, previsao)
            leitura = situacao(delta, "Excesso", "Frustração")
            linhas.append([nome, fmt(anual), fmt(realizada), fmt(f.calc(anual, realizada)), leitura])
            if delta is not None:
                notas.append(f"{nome.split(' • ')[0]} • {leitura} de R$ {fmt(abs(delta))} frente à previsão.")
        if previsao is None:
            notas.append("Sem previsão para comparar com a arrecadação.")
        else:
            notas.append(f"Previsão de R$ {fmt(previsao)}.")
    if empenhado is not None:
        despesas = cenarios_despesa(mes, dotacao, empenhado, receita)
        if aberto:
            notas.append(metodologia_despesa(mes))
            if dotacao is not None and empenhado > dotacao:
                notas.append("Empenhos superiores à dotação. Confira o saldo.")
        else:
            despesas = despesas[:1]
        for metodo, novos, total, _ in despesas:
            nome = metodo if aberto else "Empenhos"
            delta = f.calc(total, dotacao)
            leitura = "Na dotação" if delta == 0 else situacao(delta, "Acima da dotação", "Abaixo da dotação")
            linhas.append([nome, fmt(total), fmt(empenhado), fmt(novos), leitura])
        if dotacao is not None:
            notas.append(f"Dotação atualizada de R$ {fmt(dotacao)}.")
        else:
            notas.append("Sem dotação atualizada na seleção.")
        atual = f.calc(realizada, empenhado)
        for r, (_, anual) in enumerate(receitas, 1):
            for d, (_, novos, total, _) in enumerate(despesas, 1):
                saldo = f.calc(anual, total)
                nome = ("Resultado • uso integral da dotação" if d == 1 else "Resultado • média dos empenhos") if aberto else "Resultado"
                linhas.append([nome, fmt(saldo), fmt(atual), fmt(f.calc(saldo, atual)),
                               situacao(saldo, "Superávit", "Déficit")])
    if not linhas:
        linhas.append(["Execução incompleta", "—", "—", "—", "Pendente"])
    return (
        "Projeções para 31/12" if aberto else "Encerramento em 31/12",
        ["Indicador", "Até 31/12", "Acumulado", "Meses em aberto", "Leitura"],
        linhas,
        " ".join(notas),
    )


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
    geral = ap.projetar(r, cenario[1], taxa, m) if cenario else ap.projetar(r, None, taxa, m)
    tes = dict(p, filtro_fonte=("Fonte de recurso", "01"))
    tabela = an.filtrar(tes, "rec")
    orc = an.soma_cent(tabela, orcamento.RECEITA[1]) if tabela is not None else None
    t = an.soma_cent(tabela, orcamento.RECEITA[3]) if tabela is not None else None
    if t is None:
        t = consultoria.movimentos(tes).get("Receita arrecadada")
    resto = faltantes(tes).get("Receita arrecadada")
    sazonal = resto is not None
    total = ap.projetar(t, resto, taxa, m) if sazonal else ap.projetar(t, None, taxa, m)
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
    if m < 12 and cenario:
        mensais = []
        for i in range(m + 1, 13):
            anterior = p.get("anterior", {})
            if (i, "receitas") not in anterior.get("partes", {}):
                break
            v = consultoria.movimentos(
                dict(p, ano=ano - 1, inicio=i, fim=i, tcesp=anterior)
            ).get("Receita arrecadada")
            if v is None:
                break
            mensais.append((i, v))
        if len(mensais) == 12 - m and ap.soma(*[v for _, v in mensais]) == cenario[1]:
            for i, v in mensais:
                linha(
                    f"  {ap.MESES[i-1].capitalize()}/{ano-1} • TCE-SP",
                    v,
                    consultoria.movimentos(
                        dict(tes, ano=ano - 1, inicio=i, fim=i, tcesp=p["anterior"])
                    ).get("Receita arrecadada"),
                )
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
        else f"Correção de {fmt(taxa)}% somente nos meses restantes do exercício anterior."
        + (" Sem histórico geral completo." if not cenario else "")
        + (" Sem histórico completo da Fonte 01." if not sazonal else "")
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
