"""Síntese municipal do Executivo. A mesma estrutura alimenta a tela e o PDF."""

from io import BytesIO
from zipfile import BadZipFile
from decimal import Decimal
from datetime import date
import pandas as pd
import streamlit as st
import requests
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import simpleSplit
from reportlab.lib.colors import HexColor

from marca import LOGO
import fiscal as f
import apuracao as ap
import conferencia as conf
import previa
import controles
import dados_abertos
import coleta
import tcesp
import analises as an
import consultoria
import fechamento
import repasses
import matriz
import base_fiscal as db


def fmt(x):
    return "—" if x is None else conf.numero(x)


def pct(x):
    return "—" if x is None else fmt(x) + "%"


def posicao(v, positivo, negativo):
    if v is None:
        return "Sem dados suficientes"
    if v == 0:
        return "Equilíbrio"
    return positivo if v > 0 else negativo


def subtracao(a, b):
    if a is None or b is None:
        return "—"
    parcela = f"({fmt(b)})" if b < 0 else fmt(b)
    return f"{fmt(a)} - {parcela}"


def conferir_natureza(a, code):
    """Recupera somente colunas ausentes com os saldos da mesma linha do Anexo 1."""
    from decimal import Decimal
    linha = a.loc[a.cod_conta.eq(code)]
    padroes = [r"DOTAÇÃO INICIAL.*", r"DOTAÇÃO ATUALIZADA.*",
               r"DESPESAS EMPENHADAS ATÉ O BIMESTRE.*",
               r"DESPESAS LIQUIDADAS ATÉ O BIMESTRE.*",
               r"DESPESAS PAGAS ATÉ O BIMESTRE.*",
               r"SALDO \(g\) = \(e-f\)", r"SALDO \(i\) = \(e-h\)"]
    dados = []
    for padrao in padroes:
        serie = linha.loc[linha.coluna.str.fullmatch(padrao, case=False, na=False), "valor"]
        if len(serie) > 1 or serie.isna().any():
            return [f.cel(linha, code, x) for x in padroes[:5]], "conflito"
        dados.append(Decimal(str(serie.iloc[0])) if len(serie) else None)
    ini, dot, emp, liq, pago, sg, si = dados
    candidatos = [x+y for x,y in ((emp,sg),(liq,si)) if x is not None and y is not None]
    if dot is None and len(candidatos) == 2:
        dot = candidatos[0]
    if dot is not None:
        if any(v != dot for v in candidatos):
            return dados[:5], "conflito"
        if emp is None and sg is not None:
            emp = dot - sg
        if liq is None and si is not None:
            liq = dot - si
    ordem = [x for x in (dot, emp, liq, pago) if x is not None]
    if any(x < 0 for x in ordem) or ordem != sorted(ordem, reverse=True):
        return dados[:5], "conflito"
    saida = [ini, dot, emp, liq, pago]
    return saida, "recuperado" if saida != dados[:5] else ""


def quadros(
    d, rgf, b, ref, saldos=None, ano=None, leg=None, cenario=None, taxa_projecao=None
):
    saldos = saldos or {}
    if leg is None:
        leg = pd.DataFrame()

    def pick(x, k):
        return saldos.get(k) if x is None else x

    a = f.anexo(d, 1)
    s = f.anexo(d, 14)
    g = f.anexo(rgf, 1)
    rec, emp, pago = f.conta(a)
    rec = pick(rec, "Total - Arrecadada")
    emp = pick(emp, ap.DESPESAS[2])
    liq = pick(f.liquidada(a), ap.DESPESAS[3])
    pago = pick(pago, ap.DESPESAS[4])

    def ler(c, col):
        return f.cel(a, c, col + ".*")

    def receita(c):
        tipo = {
            "ReceitasCorrentes": "Correntes",
            "ReceitasDeCapital": "De capital",
            "TotalReceitas": "Total",
        }[c]
        return [
            pick(ler(c, col), tipo + " - " + etapa)
            for col, etapa in zip(
                ("PREVISÃO INICIAL", "PREVISÃO ATUALIZADA", "Até o Bimestre"), ap.ETAPAS
            )
        ]

    linhas = []
    for nome, c in [
        ("Correntes", "ReceitasCorrentes"),
        ("De capital", "ReceitasDeCapital"),
        ("Total declarado", "TotalReceitas"),
    ]:
        ini, prev, v = receita(c)
        linhas.append(
            [nome, fmt(ini), fmt(prev), fmt(v), pct(conf.percentual(v, prev))]
        )
    previsao = receita("TotalReceitas")[1]
    dot = pick(ler("TotalDespesas", "DOTAÇÃO ATUALIZADA"), ap.DESPESAS[1])
    fix = pick(ler("TotalDespesas", "DOTAÇÃO INICIAL"), ap.DESPESAS[0])
    restante = f.calc(previsao, rec)
    nota = "Previsão ou realização indisponível."
    if restante is not None:
        nota = (
            f"Faltam R$ {fmt(restante)} para atingir a previsão anual."
            if restante > 0
            else f"A arrecadação atingiu a previsão anual e a diferença é de R$ {fmt(-restante)}."
        )
    capital = receita("ReceitasDeCapital")
    if capital[1] is not None and capital[2] is not None and capital[2] > capital[1]:
        nota = (
            nota.split(" O total")[0]
            + f" Receitas de capital superam a previsão em R$ {fmt(f.calc(capital[2], capital[1]))}."
        )
    q1 = (
        "Receitas por natureza",
        ["Categoria", "Prevista", "Atualizada", "Arrecadada", "Execução"],
        linhas,
        nota
        + " Totais consolidados, com rubricas importadas quando faltarem dados oficiais.",
    )
    saldo = f.calc(dot, emp)
    pendente = f.calc(liq, pago)
    nota = (
        "Sem saldo calculável."
        if saldo is None
        else (
            f"Saldo a empenhar de R$ {fmt(saldo)}."
            if saldo >= 0
            else f"Empenhos excedem a dotação em R$ {fmt(-saldo)}."
        )
    )
    if pendente is not None:
        nota += f" Diferença entre liquidações e pagamentos de R$ {fmt(pendente)}."
    if (liq is not None and emp is not None and liq > emp) or (
        pendente is not None and pendente < 0
    ):
        nota += " Confira a ordem dos estágios da despesa."
    despesas = []
    for label, code in [
        ("Correntes", "DespesasCorrentes"),
        ("De capital", "DespesasDeCapital"),
    ]:
        valores, situacao = conferir_natureza(a, code)
        despesas.append([label, *map(fmt, valores)])
        if situacao == "recuperado":
            nota += f" {label}: recomposição pelos saldos (g) e/ou (i) do Anexo 1."
        elif situacao == "conflito":
            nota += f" {label}: confira os saldos e estágios do Anexo 1."
    despesas.append(["Total declarado", *map(fmt, [fix, dot, emp, liq, pago])])
    ausentes = [nome for i,nome in enumerate(("fixada","atualizada","empenhada","liquidada","paga"),1)
                if any(linha[i] == "—" for linha in despesas)]
    if ausentes:
        nota += " Sem valor confirmado em parte do quadro para a despesa " + ", ".join(ausentes) + "."
    q2 = (
        "Despesas por natureza",
        ["Categoria", "Fixada", "Atualizada", "Empenhada", "Liquidada", "Paga"],
        despesas,
        nota + " Total do Anexo 1 ou dos saldos informados.",
    )
    # Conferência independente. O resumo do Anexo 14 pode incluir outras
    # linhas de despesa por função, com identificadores diferentes.
    def confrontar(quadro, campos):
        diferentes=[]
        for nome,codigo,valor in campos:
            declarado=f.cel(s,codigo+"DemonstrativoSimplificadoBalancoOrcamentario","Até o Bimestre")
            if valor is not None and declarado is not None and fmt(valor)!=fmt(declarado):
                diferentes.append(f"{nome} R$ {fmt(declarado)}")
        if diferentes:
            return (*quadro[:3], quadro[3]+" Valores divergentes no Anexo 14 do RREO: "+", ".join(diferentes)+".")
        return quadro
    q1=confrontar(q1,[("previsão atualizada","PrevisaoAtualizada",previsao),
                      ("arrecadação","ReceitasRealizadas",rec)])
    q2=confrontar(q2,[("dotação inicial","DotacaoInicial",fix),
                      ("dotação atualizada","DotacaoAtualizada",dot),
                      ("empenhos","DespesasEmpenhadas",emp),
                      ("liquidações","DespesasLiquidadas",liq),
                      ("pagamentos","DespesasPagas",pago)])
    rp = []
    for tipo in ["Processados", "NaoProcessados"]:
        cod = "RestosAPagar" + tipo + "PoderExecutivoDemonstrativoSimplificado"
        rp.append(
            [
                f.cel(s, cod, c)
                for c in (
                    "Inscrição",
                    "Pagamento Até o Bimestre",
                    "Cancelamento Até o Bimestre",
                    "Saldo a Pagar",
                )
            ]
        )
        prefixo = "RP processados" if tipo == "Processados" else "RP não processados"
        rp[-1] = [
            pick(x, prefixo + " - " + rotulo) for x, rotulo in zip(rp[-1], ap.RPS)
        ]
        if rp[-1][3] is None:
            rp[-1][3] = conf.diferenca(*rp[-1][:3])
    totais = [conf.soma(*v) for v in zip(*rp)]
    dif = f.calc(conf.diferenca(*totais[:3]), totais[3])
    rpnota = "Faltam dados do Executivo para conferir o saldo."
    if dif is not None:
        rpnota = (
            "Saldo confere com as inscrições menos pagamentos e cancelamentos."
            if dif == 0
            else f"Confira a divergência de R$ {fmt(dif)} entre saldo calculado e declarado."
        )
        if totais[0] > 0:
            rpnota += (
                " Pagamentos equivalem a "
                + pct(conf.percentual(totais[1], totais[0]))
                + " das inscrições."
            )
    q3 = (
        "Restos a pagar do Executivo",
        ["Tipo", "Inscritos", "Pagos", "Cancelados", "Saldo"],
        [
            [n, *map(fmt, v)]
            for n, v in zip(["Processados", "Não processados", "Total"], [*rp, totais])
        ],
        rpnota,
    )
    orc = f.calc(rec, emp)
    ger = f.calc(rec, liq)
    por_liquidacao = [
        "Receita arrecadada - despesa liquidada",
        subtracao(rec, liq),
        fmt(ger),
        posicao(ger, "Superávit", "Déficit"),
    ]
    por_empenho = [
        "Receita arrecadada - despesa empenhada",
        subtracao(rec, emp),
        fmt(orc),
        posicao(orc, "Superávit", "Déficit"),
    ]
    oficial = ger if b < 6 else orc
    informado = f.cel(
        s,
        "SuperavitOrcamentarioDemonstrativoSimplificadoBalancoOrcamentario",
        "Até o Bimestre",
    )
    deficit = f.cel(
        s,
        "DeficitOrcamentarioDemonstrativoSimplificadoBalancoOrcamentario",
        "Até o Bimestre",
    )
    if deficit and not informado:
        informado = -abs(deficit)
    nota = "Até o 5º bimestre, o RREO considera a despesa liquidada. No encerramento, considera a empenhada."
    if informado is not None and oficial is not None:
        nota += (
            " O cálculo confere com o Anexo 14."
            if f.calc(oficial, informado) == 0
            else f" Anexo 14 indica R$ {fmt(informado)}. Conciliar antes de concluir."
        )
    q4 = (
        "Resultados da Execução",
        ["Comparativo", "Cálculo (R$)", "Resultado (R$)", "Situação"],
        [por_liquidacao, por_empenho] if b < 6 else [por_empenho, por_liquidacao],
        nota,
    )
    rcl = f.cel(f.anexo(d, 3), "RREO3ReceitaCorrenteLiquida", "TOTAL .*")
    if rcl is None:
        rcl = conf.diferenca(
            saldos.get("Receitas correntes brutas 12 meses"),
            saldos.get("Deduções da RCL 12 meses"),
        )
    if rcl is not None:
        q4[2].append(["Receita corrente líquida", "—", fmt(rcl), "Últimos 12 meses"])
    fluxo = f.calc(rec, pago)
    if fluxo is not None:
        q4[2].append(
            [
                "Receita arrecadada - despesa paga",
                subtracao(rec, pago),
                fmt(fluxo),
                "Fluxo do exercício",
            ]
        )
    caixa = conf.diferenca(
        conf.soma(
            saldos.get("Saldo financeiro inicial"),
            rec,
            saldos.get("Ingressos adicionais"),
        ),
        pago,
        saldos.get("Saídas adicionais inclusive RP"),
    )
    if caixa is not None:
        q4[2].append(
            ["Saldo financeiro final", "—", fmt(caixa), "Com fluxos adicionais"]
        )
    limites = []
    divergencias = []
    falha_anexo = False
    if ano is None and "exercicio" in d and not d.empty:
        ano = int(d.exercicio.iloc[0])
    codigos = [
        "MinimoAnualDasReceitasDeImpostosNaManutencaoEDesenvolvimentoDoEnsinoDemonstrativoSimplificado",
        "MinimoAnualDoFUNDEBNaRemuneracaoDoMagisterioComEducacaoInfantilEnsinoFundamentalEMedioDemonstrativoSimplificado",
        "AplicacaoTotalDasDespesasComAcoesEServicosPublicosDeSaude",
    ]
    for i, (nome, (base, uso, local, piso)) in enumerate(
        ap.calcular(saldos or {}, ano).items()
    ):
        oficial_pct = publicado = None
        conflito = False
        if not s.empty:
            from tce_aplicacoes import normal
            linhas = s[s.cod_conta.eq(codigos[i])] if i < 3 else s.iloc[:0]
            if linhas.empty:
                termos = s.conta.fillna("").map(normal)
                alvos = (
                    termos.str.contains("MANUTENCAO E DESENVOLVIMENTO DO ENSINO") & ~termos.str.contains("FUNDEB"),
                    termos.str.contains("FUNDEB") & termos.str.contains("REMUNERACAO") & ~termos.str.contains("VAAT|VAAR"),
                    termos.str.contains(r"ACOES E SERVICOS PUBLICOS DE SAUDE|\bASPS\b"),
                    # Indicadores explícitos, sem confundir transferências com execução.
                    termos.str.fullmatch(r"(?:EXECUCAO|APLICACAO) TOTAL (?:DOS RECURSOS )?DO FUNDEB(?: \(90%\))?"),
                    termos.str.fullmatch(r"(?:ETI|EDUCACAO EM TEMPO INTEGRAL) (?:COM RECURSOS DO |[-] )?FUNDEB"),
                )
                linhas = s.loc[alvos[i]]
            colunas = linhas.coluna.fillna("").map(normal)
            def unico(padrao):
                nonlocal conflito, falha_anexo
                from math import isfinite
                try:
                    serie = pd.to_numeric(linhas.loc[colunas.str.fullmatch(padrao),"valor"].dropna(), errors="raise").unique()
                    if any(not isfinite(x) or x < 0 for x in serie):
                        raise ValueError("Valor fora do domínio")
                except (TypeError, ValueError, OverflowError):
                    import logging
                    logging.getLogger(__name__).exception("RREO anexo 14 ano=%s bimestre=%s indicador=%s",ano,b,nome)
                    falha_anexo=True
                    conflito=True
                    return None
                if len(serie)>1:
                    conflito=True
                return float(serie[0]) if len(serie)==1 else None
            periodo = r"(?: ATE O BIMESTRE| NO EXERCICIO)?(?: \([A-Z]\))?"
            oficial_pct = unico(r"(?:% APLICAD[OA]|PERCENTUAL APLICAD[OA])"+periodo)
            publicado = unico(r"VALOR APURADO"+periodo)
            base_rreo = unico(r"BASE DE CALCULO"+periodo)
            if linhas[["cod_conta","conta"]].drop_duplicates().shape[0]>1:
                conflito=True
                publicado=oficial_pct=base_rreo=None
            if base_rreo is not None:
                if base is not None and fmt(base)!=fmt(base_rreo):
                    conflito=True
                elif not conflito:
                    base=base_rreo
        if uso is None and not conflito:
            uso=publicado
        local=conf.percentual(uso,base)
        indice = local if local is not None else oficial_pct
        if publicado is not None and uso is not None and fmt(uso)!=fmt(publicado):
            conflito=True
        status = (
            "Sem apuração"
            if indice is None
            else ("Atende no período" if indice >= piso else "Abaixo do mínimo")
        )
        if (
            local is not None
            and oficial_pct is not None
            and fmt(local) != fmt(oficial_pct)
        ):
            divergencias.append(nome.split(" •")[0] + " no Siconfi " + pct(oficial_pct))
            status = "Divergência • conferir"
        if conflito:
            status="Divergência a conferir"
            divergencias.append(nome.split(" •")[0] + " no Anexo 14")
        limites.append(
            [nome, fmt(base), fmt(uso), "Mín. " + pct(piso), pct(indice), status]
        )
    for nome, base, montante, teto in ap.limites_divida(rgf):
        if base is None or (
            montante is None
            and saldos.get("RCL ajustada para dívida") is not None
            and ref == f"{2 * b:02d}/{ano}"
        ):
            base = saldos.get("RCL ajustada para dívida")
            montante = saldos.get(
                "DCL para limite" if nome == "Dívida consolidada líquida" else nome
            )
            if base is not None and teto is None:
                taxa = {
                    "Dívida consolidada líquida": 120,
                    "Operações de crédito": 16,
                    "Antecipação de receita": 7,
                }.get(nome)
                if taxa:
                    teto = round(base * taxa / 100, 2)
        indice = conf.percentual(montante, base)
        maximo = conf.percentual(teto, base)
        status = "Sem apuração"
        if None not in (indice, maximo):
            status = (
                "Acima do máximo"
                if montante > teto
                else (
                    "Alerta • acima de 90%"
                    if montante > 0.90 * teto and not nome.startswith("Antecipação")
                    else "Dentro do limite"
                )
            )
        limites.append(
            [nome, fmt(base), fmt(montante), "Máx. " + pct(maximo), pct(indice), status]
        )

    def valor(c):
        return f.cel(g, c, "Valor")

    base = valor("ReceitaCorrenteLiquidaAjustada")
    dtp = ap.pessoal(g)
    declarado = valor("DespesaComPessoalTotal")
    if dtp is None:
        dtp = declarado
    if ref is None:
        dtp = pick(dtp, "Pessoal Executivo 12 meses")
        base = pick(base, "RCL ajustada para pessoal")
    for poder, den, num, max_pct, perc, status in ap.pessoal_adicional(
        leg, dtp, base, saldos if ref is None else None
    ):
        limites.append(
            [
                "Pessoal • " + poder,
                fmt(den),
                fmt(num),
                "Máx. " + pct(max_pct),
                pct(perc),
                status,
            ]
        )
    maximo = valor("LimiteMaximoDespesaComPessoalTotal")
    if maximo is None and base is not None:
        maximo = round(base * 0.54, 2)
    limite = conf.percentual(maximo, base)
    situacao = "Sem apuração"
    if limite is not None and dtp is not None:
        situacao = "Dentro do limite"
        for nome, c, fator in [
            ("Alerta • art. 59", "LimiteDeAlerta", 0.90),
            ("Prudencial • art. 22", "LimitePrudencial", 0.95),
            ("Acima do máximo", "LimiteMaximo", 1),
        ]:
            teto = valor(c + "DespesaComPessoalTotal")
            if dtp > (teto if teto is not None else round(fator * maximo, 2)):
                situacao = nome
        if declarado is not None and dtp != declarado:
            divergencias.append("Pessoal declarado R$ " + fmt(declarado))
            situacao = "Divergência • conferir"
    limites.append(
        [
            "Pessoal • Executivo",
            fmt(base),
            fmt(dtp),
            "Máx. " + pct(limite),
            pct(conf.percentual(dtp, base)),
            situacao,
        ]
    )
    nota = (
        (
            "Pisos anuais • saldos municipais e Siconfi."
            if saldos
            else "Pisos anuais • Siconfi."
        )
        + (" RGF até " + ref + "." if ref else " RGF indisponível.")
        + " Sem apuração não significa zero."
    )
    if falha_anexo:
        from msc_liquidez import ALERTA
        nota += " " + ALERTA
    if divergencias:
        nota += " Conciliar " + ", ".join(divergencias) + "."
    if saldos:
        bs, us, _, _ = ap.calcular(saldos, ano)["Saúde • ASPS"]
        if bs and us is not None:
            nota += f" Saúde • diferença para o piso de 15% de R$ {fmt(round(us - bs * 0.15, 2))}."
    if any("Prudencial" in r[-1] for r in limites):
        nota += " Verificar vedações do art. 22 da LRF."
    if any("Acima do máximo" in r[-1] and r[0].startswith("Pessoal") for r in limites):
        nota += " Apurar recondução e prazos do art. 23 da LRF."
    q5 = (
        "Limites e aplicações • acompanhamento",
        ["Indicador", "Base", "Computado", "Referência", "Apurado", "Situação"],
        limites,
        nota,
    )
    calculados = ap.resultados(d)
    alternativos = [
        conf.diferenca(
            *[
                saldos.get(k)
                for k in (
                    "Receitas primárias sem RPPS",
                    "Despesas primárias pagas sem RPPS",
                    "RPP primários pagos sem RPPS",
                    "RPNP primários pagos sem RPPS",
                )
            ]
        ),
        f.calc(saldos.get("DCL inicial sem RPPS"), saldos.get("DCL final sem RPPS")),
    ]
    calculados = [x if x is not None else y for x, y in zip(calculados, alternativos)]
    checagens = []
    fiscais = []
    for nome, c in [
        ("Primário • acima da linha", "ResultadoPrimarioAcimaDaLinha"),
        ("Nominal • abaixo da linha", "ResultadoNominalAbaixoDaLinha"),
    ]:
        chave = c + "SemRPPSDemonstrativoSimplificado"
        valor_atual = f.cel(s, chave, "Resultado Apurado.*")
        recalculado = calculados[len(fiscais)]
        if recalculado is not None:
            if valor_atual is not None and f.calc(recalculado, valor_atual) != 0:
                checagens.append("Conferir " + nome.split(" •")[0] + " com o Anexo 14.")
            valor_atual = recalculado
        meta = f.cel(s, chave, "Meta Fixada.*")
        delta = f.calc(valor_atual, meta)
        fiscais.append(
            [
                nome,
                fmt(valor_atual),
                fmt(meta),
                fmt(delta),
                (
                    posicao(delta, "Acima da meta", "Abaixo da meta")
                    if delta != 0
                    else "Na meta"
                ),
            ]
        )
    q6 = (
        "Resultados fiscais",
        ["Indicador", "Apurado", "Meta anual", "Diferença", "Comparação"],
        fiscais,
        (
            "Comparação com a meta anual da LDO. Uma diferença parcial não determina o cumprimento no encerramento."
            if b < 6
            else "Comparação dos valores anuais com as metas da LDO, conforme o Anexo 14."
        ),
    )
    q6 = (
        *q6[:3],
        (
            " ".join(checagens)
            if checagens
            else "Cálculo pelo Anexo 6 quando disponível. " + q6[3]
        ),
    )
    taxa = cenario[0] if cenario else (taxa_projecao or 0.0)
    historico = cenario[1] if cenario else None
    pr = (
        ap.projetar(rec, historico, taxa, b * 2)
        if historico is not None
        else rec if b == 6 else None
    )
    q7 = fechamento.projecoes(2 * b, dot, emp, pr, rec, previsao, taxa, historico, ano)
    return [[q1, q2, q3, q4], [q5, q6, q7]]


def ordenar(q):
    receita, despesa, restos, resultado = q[0]
    limites, metas, projecoes = q[1]
    if projecoes[0].startswith("Projeções para"):
        # No resumo municipal de duas páginas, os saldos cruzados ficam no quadro avulso.
        t, c, rows, nota = projecoes
        projecoes = t, c, [r for r in rows if not r[0].startswith("Resultado")], nota
    return [[resultado, metas, projecoes, restos], [limites, receita, despesa]]


SECAO_PARECER = "Parecer técnico • achados e recomendações"


def incluir_parecer(exportar, selecao, preventivo):
    """Mantém o parecer por último, inclusive com metodologia habilitada."""
    if preventivo and selecao in ("Relatório resumido", "Relatório completo",
                                  "Parecer técnico • minuta"):
        exportar.pop("Parecer técnico • minuta", None)
        exportar[SECAO_PARECER] = [preventivo[0]]


def avancos_parecer(linhas):
    """Distância em pontos entre as linhas de base do parecer."""
    for i, (estilo, _) in enumerate(linhas):
        if i == 0:
            yield 0
        elif estilo == "assinatura":
            yield 3.5 * 72 / 2.54
        elif i + 1 < len(linhas) and linhas[i+1][0] == "assinatura":
            yield 32
        elif estilo == "titulo":
            yield 27
        elif linhas[i-1][0] == "titulo":
            yield 16
        else:
            yield 13.5


def paginas_parecer(quadro, largura):
    """Reserva o espaço de assinatura e mantém a data junto da empresa."""
    _, _, linhas, _ = quadro
    paginas, pagina = [], []
    anterior = None
    def cabe(itens):
        return len(itens) <= 27 and sum(avancos_parecer(itens)) <= 456

    from parecer_vs import paragrafos
    for tema, texto in paragrafos(linhas):
        if tema == "Responsável":
            continue
        if tema == "Emissão":
            empresa = next((v for k, v in linhas if k == "Responsável"), "")
            bloco = [("texto", texto), ("assinatura", empresa)]
            if not cabe(pagina + bloco):
                # Leva as últimas recomendações para a folha de assinatura.
                corte = next((i for i in range(len(pagina)-1,0,-1)
                              if pagina[i][0]=="titulo" and cabe(pagina[i:]+bloco)),None)
                if corte is None:
                    corte = max(1,len(pagina)-4)
                    pagina.insert(corte,("titulo", (anterior or "Parecer")+" • continuação"))
                paginas.append(pagina[:corte])
                pagina=pagina[corte:]
            pagina.extend(bloco)
            continue
        titulo = "Objeto da análise" if tema == "Assunto" else tema
        bloco = [] if tema == "Base" or tema == anterior else [("titulo", titulo)]
        partes = simpleSplit(texto.replace("R$ ", "R$~"), "Helvetica", 11, largura)
        for j, parte in enumerate(partes):
            estilo = "justificado" if j+1<len(partes) else "texto"
            bloco.append((estilo, parte.replace("R$~", "R$ ")))
        if pagina and (not cabe(pagina+bloco) or
                       (tema == "Situações desfavoráveis" and tema != anterior
                        and len(pagina) >= 17)):
            paginas.append(pagina)
            pagina = []
            if tema == anterior:
                bloco.insert(0, ("titulo", tema + " • continuação"))
        for item in bloco:
            if not cabe(pagina+[item]):
                paginas.append(pagina)
                pagina=[("titulo",titulo+" • continuação")]
            pagina.append(item)
        anterior = tema
    return paginas + ([pagina] if pagina else [])


def titulo_exibicao(titulo):
    import re
    if titulo in ("Movimentos mensais • receitas","Movimentos mensais • despesas"):
        return "Movimentos mensais"
    titulo=titulo.replace(" • Prefeitura, Fonte 01"," - Fonte 01")
    titulo=re.sub(r" • (Prefeitura|Município)$","",titulo)
    titulo=re.sub(r" • (20[0-9]{2})$",r" - \1",titulo)
    return titulo.replace("Despesas por fonte - ","Despesa por fonte - ").replace(" • "," - ")


def pdf(nome, ano, b, paginas, *, recorte=None, secoes=None):
    if recorte is None and secoes is None:
        paginas = ordenar(paginas)
    mes = 2 * b if recorte is None else recorte["fim"]
    titulos = (
        ["Resultados e restos a pagar", "Limites e execução"]
        if recorte is None
        else ["Análise do recorte", "Referência municipal"]
    )
    meses = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()
    inicio = recorte["inicio"] if recorte else 1
    periodo = meses[inicio-1].capitalize()
    if inicio != mes:
        periodo += " a " + meses[mes-1]
    periodo += f" de {ano}"
    uf = (recorte or {}).get("uf","SP")
    stn = (recorte or {}).get("exclusivo_stn")
    identificacao = [("Município", f"{nome} - {uf}"), ("Período analisado", periodo), ("Moeda", "Real (R$)")]
    if recorte:
        fonte = " ".join(recorte.get("filtro_fonte") or ("Todas as fontes",))
        identificacao.append(("Abrangência", (recorte.get("orgao") or "Consolidado") + " - " + fonte))
    out = BytesIO()
    w, h = landscape(A4)
    doc = Canvas(out, pagesize=(w, h), invariant=True)
    doc.setTitle(f"VS Con | {nome} | Análise gerencial | {mes:02d}/{ano}")
    azul = "#112D49"
    verde = "#086B62"

    def texto(x, y, s, tam=10, cor=azul, negrito=False, direita=False, largura=None):
        s = str(s).replace("Tesouro • 01 + 91","Tesouro (01 + 91)").replace("•","-").replace("·","-")
        fonte = "Helvetica-Bold" if negrito else "Helvetica"
        if largura:
            tam = min(tam, tam * largura / max(1, doc.stringWidth(s, fonte, tam)))
        doc.setFont(fonte, tam)
        doc.setFillColor(HexColor(cor))
        (doc.drawRightString if direita else doc.drawString)(x, y, s)

    compacto = "Resultados e limites" in (secoes or [])
    folhas = []
    for idx, pag in enumerate(paginas):
        secao = (
            (secoes or titulos)[idx]
            if idx < len(secoes or titulos)
            else "Análises complementares"
        )
        if secao == SECAO_PARECER:
            folhas.extend((secao, parte) for parte in paginas_parecer(pag[0], w - 68))
            continue
        atual = []
        livre = h - 124 - (27 if recorte else 13) if not folhas else h - 124
        for nomeq, cols, rows, nota in pag:
            capacidade = max(
                2,
                min(
                    24,
                    int(
                        (
                            h
                            - 124
                            - 34
                            - 12 * len(simpleSplit(nota, "Helvetica", 10, w - 64))
                        )
                        / 15
                    )
                    - 1,
                ),
            )
            partes = max(1, (len(rows) + capacidade - 1) // capacidade)
            tamanho = max(1, (len(rows) + partes - 1) // partes)
            for n in range(0, max(1, len(rows)), tamanho):
                bloco = rows[n : n + tamanho]
                custo = (
                    34
                    + (12 if secao.startswith("Resultado financeiro") else 11.4 if compacto and secao in ("Receitas","Despesas","Despesas por fonte e restos a pagar") else 13 if secao in ("Receitas","Despesas") else 15) * (1 + len(bloco))
                    + 12 * len(simpleSplit(nota, "Helvetica", 10, w - 64))
                )
                if atual and custo > livre:
                    folhas.append((secao, atual))
                    atual = []
                    livre = h - 124 - (27 if recorte else 13) if not folhas else h - 124
                atual.append(
                    (nomeq + (" • continuação" if n else ""), cols, bloco, nota)
                )
                livre -= custo
        if atual:
            folhas.append((secao, atual))
    for i, (secao, quadros_pagina) in enumerate(folhas):
        if quadros_pagina[0][0].startswith("Despesas por função"):
            secao = "Despesas por função"
        doc.setFillColor(HexColor(azul))
        doc.rect(0, h - 40, w, 40, fill=1, stroke=0)
        doc.drawImage(str(LOGO), 31, h - 34, 49, 28, mask=[0, 100, 0, 146, 0, 182])
        texto(90, h - 26, "VS Con", 17, "#ffffff", True)
        if i == 0:
            for k, (rotulo, valor) in enumerate(identificacao):
                texto(31, h-55-14*k, rotulo, 11, azul, True)
                texto(150, h-55-14*k, valor, 11, azul, largura=w-455 if k<3 else w-185)
            texto(w-31, h-69, titulo_exibicao(secao), 15, azul, True, True, largura=265)
            y = h-65-14*len(identificacao)
        else:
            texto(31, h-65, titulo_exibicao(secao), 16, azul, True, largura=w-62)
            y = h-90
        doc.setStrokeColor(HexColor("#c6d4de"))
        doc.line(31,y+18,w-31,y+18)
        if secao == SECAO_PARECER:
            for (estilo, linha), espaco in zip(quadros_pagina, avancos_parecer(quadros_pagina)):
                linha = linha.replace("•","-").replace("·","-")
                y -= espaco
                if estilo == "assinatura":
                    doc.setFont("Helvetica-Bold", 11)
                    doc.setFillColor(HexColor(azul))
                    doc.drawCentredString(w/2, y, linha)
                    continue
                if estilo=="justificado" and " " in linha:
                    livre=w-64-doc.stringWidth(linha,"Helvetica",11)
                    if 0 <= livre <= 5*linha.count(" "):
                        doc.saveState()
                        corpo=doc.beginText(32,y)
                        corpo.setFont("Helvetica",11)
                        corpo.setFillColor(HexColor(azul))
                        corpo.setWordSpace(livre/linha.count(" "))
                        corpo.textOut(linha)
                        doc.drawText(corpo)
                        doc.restoreState()
                        continue
                destaque = estilo in ("titulo", "assinatura")
                tamanho = {"titulo": 12, "nota": 10}.get(estilo, 11)
                texto(32, y, linha, tamanho, verde if destaque else azul, destaque, largura=w-64)
            quadros_pagina = []
        linhas = sum(len(rows) + 1 for _, _, rows, _ in quadros_pagina)
        notas = sum(
            len(simpleSplit(nota, "Helvetica", 10, w - 64))
            for *_, nota in quadros_pagina
        )
        altura = min(
            21, (y - 26 - 33 * len(quadros_pagina) - 12 * notas) / max(1, linhas)
        )
        for titulo, cols, rows, nota in quadros_pagina:
            texto(31, y, titulo_exibicao(titulo), 13, verde, True, largura=w - 62)
            y -= 7
            larguras = [1] * len(cols)
            if stn and len(cols)==10:
                larguras=[.55,1.25,1.12,1.08,1.08]*2
            elif stn and cols[0]=="Tema":
                larguras=[1,3.4]
            elif stn and cols[-1]=="Critério":
                larguras=[1.5,1,2.1]
            elif cols[-2:] == ["Avaliação", "Situação"]:
                larguras = [1.55, 1.1, 1.1, 0.86, 0.7, 1.18, 1.25]
            elif titulo.startswith("Impostos e transferências"):
                larguras = [1.28]+[1]*(len(cols)-1)
            elif titulo.startswith("Restos a pagar por fonte"):
                larguras = [1,1,1.15,1,1,1]
            elif titulo.startswith("Projeções para"):
                larguras = [1.5, 1, 1, 1, 1.1]
            elif titulo.startswith("Minuta para"):
                larguras = [1, 3.3]
            elif titulo.startswith("TCESP • acompanhamento"):
                larguras = [1,1.4,1.45,0.7,1.4,3]
            elif titulo.startswith("Alertas preventivos"):
                larguras = [1.25, 1.7, 2.6]
            elif titulo.startswith("Como os indicadores"):
                larguras = [1, 4.8]
            elif titulo.startswith("Memória dos percentuais"):
                larguras = [1.7, 2.6, 0.8, 1, 1.35]
            elif titulo.startswith("Resultados da Execução"):
                larguras = [2.4, 2, 1.2, 1.4]
            elif titulo == "Saldos do recorte":
                larguras = [2.35, 1.95, 1, 0.85, 1, 0.95]
            elif cols[0] in ("Indicador", "Tipo", "Controle"):
                larguras[0] = 1.6
                larguras[-1] = 1.45
            if titulo.startswith("Movimentos mensais") and len(cols) in (4,6):
                larguras = [0.65,1,1,1] if len(cols)==4 else [0.55,1,1.1]*2
            if cols[-1]=="Tesouro • 01 + 91":
                larguras=[2.3,1,1]
            if titulo=="Projeção da despesa" and len(cols)==6:
                larguras = [1.86,1.15,1,1,1,1.15]
            if titulo=="Receita até 31/12" and cols[0]=="Indicador":
                larguras = [1.88,1,1,1,1.38]
            passo = (w - 62) / sum(larguras)
            for j, row in enumerate([cols] + rows):
                doc.setFillColor(
                    HexColor("#d9e6ef" if not j else "#f0f6f9" if j % 2 else "#f8fafc")
                )
                doc.rect(31, y - altura, w - 62, altura, fill=1, stroke=0)
                x = 31
                for k, (s, t) in enumerate(zip(row, larguras)):
                    if k == 3 and cols[0] == "Mês" and len(cols) == 6:
                        doc.setStrokeColor(HexColor("#ABC4D4"))
                        doc.line(x, y, x, y-altura)
                    right = (k != 0 or cols[0] == "Fixada") and not (cols[k].startswith("Mês")) and cols[-1] not in (
                        "Método",
                        "Análise",
                        "Providência",
                    )
                    texto(
                        x + t * passo - 8 if right else x + 8,
                        y - altura / 2 - 3.5,
                        s,
                        10.5,
                        (
                            "#9C351D"
                            if any(
                                a in s
                                for a in (
                                    "Déficit",
                                    "Divergência",
                                    "Abaixo do mínimo",
                                    "Acima do máximo",
                                    "Prudencial",
                                    "Alerta",
                                )
                            )
                            else azul
                        ),
                        not j or row[0].startswith(("Total", "Resultado •", "(=)")),
                        right,
                        t * passo - 16,
                    )
                    x += t * passo
                y -= altura
            y -= 14
            for linha in simpleSplit(nota, "Helvetica", 10, w - 64):
                texto(32, y, linha, 10, "#354d5f")
                y -= 12
            y -= 12
        texto(
            31,
            18,
            "VS Con • Acompanhamento gerencial | Dados financeiros do Siconfi / STN" if stn else "VS Con • Acompanhamento gerencial | TCE-SP, Siconfi e dados complementares quando informados.",
            9,
            "#405970",
        )
        texto(w - 105, 18, "VS Santana Contabilidade LTDA", 9, verde, True, True)
        texto(w - 31, 18, f"{i+1} de {len(folhas)}", 10, azul, True, True)
        doc.showPage()
    doc.save()
    return out.getvalue()


def consultar(ibge, ano, b, atualizar=False, legislativo=False, rreo=None):
    def buscar(*args):
        try:
            if atualizar:
                f.consultar.clear(*args)
                return f.consultar(*args)
            return f.consultar_oficial(*args)
        except (requests.RequestException, ValueError, KeyError, TypeError):
            return pd.DataFrame()

    if legislativo:
        d = pd.DataFrame()
    elif not atualizar and rreo_util(rreo, ibge, ano, b):
        d = rreo
    else:
        d = buscar(ibge, ano, b, "", "B")
    g = pd.DataFrame()
    ref = None
    for mes in sorted(
        set(range(4, b * 2 + 1, 4)) | set(range(6, b * 2 + 1, 6)), reverse=True
    ):
        for freq, tam in [("Q", 4), ("S", 6)]:
            if mes % tam:
                continue
            if legislativo:
                leg = buscar(ibge, ano, mes // tam, "L", freq)
                if not f.anexo(leg, 1).empty:
                    return d, pd.DataFrame(), f"{mes:02d}/{ano}", leg
                continue
            g = buscar(ibge, ano, mes // tam, "E", freq)
            leg = buscar(ibge, ano, mes // tam, "L", freq)
            if not f.anexo(g, 1).empty:
                return d, g, f"{mes:02d}/{ano}", leg
            if not f.anexo(leg, 1).empty and ref is None:
                ref = (d, pd.DataFrame(), f"{mes:02d}/{ano}", leg)
    return ref or (d, pd.DataFrame(), None, pd.DataFrame())


def trilha_tce(p, rcl_oficial=None):
    rcl = (
        dict(p["rcl_tce"].itertuples(index=False, name=None))
        if p.get("rcl_tce") is not None
        else {}
    )
    final = rcl.get(f"{p['fim']:02d}/{p['ano']}")

    registros = []
    campos = ("Receita arrecadada", "Empenhada", "Liquidada", "Paga")
    movimentos = []
    supridas = []
    for mes in range(1, p["fim"] + 1):
        saldos, _, _, _ = recortar({**p, "inicio": mes, "fim": mes, "quadros": {}})
        extra = matriz.movimentos(p, mes)
        faltantes = [nome for nome in extra if saldos.get(nome) is None]
        if faltantes:
            supridas.append(f"{mes:02d} (" + ", ".join(faltantes) + ")")
            saldos.update({nome: extra[nome] for nome in faltantes})
        valores = [saldos.get(k) for k in campos]
        movimentos.append(valores)
        registros.append(
            [
                f"{mes:02d}/{p['ano']}",
                *map(fmt, valores),
                fmt(rcl.get(f"{mes:02d}/{p['ano']}")),
            ]
        )
    totais = [conf.soma(*coluna) for coluna in zip(*movimentos)]
    registros.append(["Total do período", *map(fmt, totais), "—"])
    anteriores = any(
        msg.startswith("Consulta anterior")
        for msg in p["tcesp"].get("status", {}).values()
    )
    importados = any(
        msg.startswith("Importado") for msg in p["tcesp"].get("status", {}).values()
    )
    nota = "Traço indica ausência de lançamento identificado. Empenhos incluem reforços e descontam anulações. Não some as etapas da despesa."
    if None in totais:
        nota += " Total omitido nas colunas com competências ausentes."
    if final is not None:
        nota += " A RCL cobre 12 meses e não é somada."
        if rcl_oficial is not None:
            nota += (
                " RCL final confere com o RREO."
                if f.calc(final, rcl_oficial) == 0
                else " Diferença de R$ "
                + fmt(f.calc(final, rcl_oficial))
                + " frente à RCL do RREO."
            )
    else:
        nota += " RCL final indisponível no TCE-SP."
    if p.get("rcl_origem") == "Arquivo enviado pelo usuário":
        nota += " RCL importada pelo usuário."
    if anteriores:
        nota += " Há retornos de consulta anterior."
    if importados:
        nota += " Inclui arquivos importados."
    if supridas:
        nota += (
            " Complemento da MSC por diferença de saldos consecutivos nos meses "
            + ", ".join(supridas)
            + "."
        )
    bloco = (
        "Movimentos mensais • órgãos com registros",
        ["Mês", "Arrecadação", "Empenhos líquidos", "Liquidações", "Pagamentos", "RCL"],
        registros,
        nota,
    )
    df = p["tcesp"]["receitas"]
    origem = "TCE-SP"
    base = matriz.recorte(p, p["fim"])
    if (
        df.empty or "ds_alinea" not in df or df.competencia.nunique() < p["fim"]
    ) and base is not None:
        tab = base[base.grupo.eq("rec")]
        if not tab.empty:
            df = tab.rename(columns={"natureza": "ds_alinea", "execucao": "centavos"})
            origem = "MSC acumulada • valores líquidos por natureza e fonte, sem detalhamento dos rendimentos Fundeb"
    if df.empty or "ds_alinea" not in df:
        return [
            bloco,
            (
                "Receitas identificadas",
                ["Origem", "Situação"],
                [["TCE-SP e MSC", "Sem dados classificados"]],
                "Aguardando as naturezas da receita.",
            ),
        ]
    cod = df.ds_alinea.fillna("").str.strip()
    aplic = df.get("ds_cd_aplicacao_fixo", pd.Series("", index=df.index)).fillna("")
    linhas = []
    for nome, mascara in [
        ("Impostos", cod.str.startswith("111")),
        ("FPM • todas as parcelas", cod.str.startswith("171151")),
        ("ITR", cod.str.startswith("171152")),
        ("ICMS", cod.str.startswith("172150")),
        ("IPVA", cod.str.startswith("172151")),
        ("IPI • exportação", cod.str.startswith("172152")),
        ("Transferência Fundeb", cod.str.startswith("175150")),
        (
            "Rendimentos Fundeb",
            cod.str.startswith("1321") & aplic.str.contains("FUNDEB", case=False),
        ),
    ]:
        vals = df.loc[mascara, "centavos"]
        totais = (
            [int(x.sum()) / 100 for x in [vals[vals > 0], vals[vals < 0], vals]]
            if not vals.empty
            else [None] * 3
        )
        linhas.append([nome, *map(fmt, totais)])
    return [
        bloco,
        (
            "Receitas identificadas • competências recebidas",
            ["Indicador", "Créditos", "Valores negativos", "Líquido"],
            linhas,
            origem
            + ". Conferência por alínea. Para calcular os pisos, separe o FPM extraordinário, as retenções do Fundeb, estornos e demais ajustes. Não use o líquido desta tabela como base automática.",
        ),
    ]


def complementar_saldos(p, saldos):
    """Usa uma única posição municipal da MSC, sem somar estágios ou competências."""
    valores = dict(saldos)
    if p.get("orgao") or p.get("filtro_fonte") or p.get("inicio") != 1:
        return valores
    inicial = matriz.recorte(p, p["fim"], 5)
    if inicial is not None and valores.get(ap.DESPESAS[0]) is None:
        fixada = inicial.loc[inicial.grupo.eq("des"), "inicial"]
        if not fixada.empty and fixada.notna().all():
            valores[ap.DESPESAS[0]] = int(fixada.sum()) / 100
    df = matriz.recorte(p,p["fim"])
    if df is None:
        return valores
    for grupo, campos in (("rec",["Total - Atualizada","Total - Arrecadada"]),("des",ap.DESPESAS[1:])):
        parte = df[df.grupo.eq(grupo)]
        if parte.empty:
            continue
        for coluna,k in zip(matriz.COLS[1:],campos):
            if valores.get(k) is None and parte[coluna].notna().all():
                valores[k] = int(parte[coluna].sum())/100
    return valores


def completar_execucao(p,saldos):
    """Usa os dois conjuntos de dados sem adicionar uma fonte à outra."""
    dados=dict(saldos)
    if p.get("orgao") or p.get("filtro_fonte") or p.get("inicio")!=1:
        return dados
    v,_,completos,_=recortar(p)
    for key,nome in (("Total - Atualizada","Previsão atualizada"),
                     (ap.DESPESAS[0],"Dotação fixada"),
                     (ap.DESPESAS[1],"Dotação atualizada"),
                     ("Total - Arrecadada","Receita arrecadada"),
                     *zip(ap.DESPESAS[2:],("Empenhada","Liquidada","Paga"))):
        if dados.get(key) is not None or v.get(nome) is None:
            continue
        if nome in completos or nome in ("Previsão atualizada","Dotação fixada","Dotação atualizada"):
            dados[key]=v[nome]
    return dados


def relatorio_municipal(p, d, g, ref, leg, saldos, cenario, documentos):
    b = p["fim"] // 2
    a = f.anexo(d, 1)
    rec, emp, pago = f.conta(a)
    oficiais = [rec, emp, f.liquidada(a), pago]
    v, m, proj, _ = recortar({**p, "quadros": {}, "inicio": 1})
    valores = dict(saldos)
    usados = []
    for chave, nome in zip(
        ["Total - Arrecadada", *ap.DESPESAS[2:]],
        ["Receita arrecadada", "Empenhada", "Liquidada", "Paga"],
    ):
        if nome in proj and valores.get(chave) is None:
            if (
                oficiais[
                    ["Receita arrecadada", "Empenhada", "Liquidada", "Paga"].index(nome)
                ]
                is None
            ):
                valores[chave] = v[nome]
                usados.append(nome)
    taxa = p.get("taxa_cenario", 3.0)
    calculo = quadros(d, g, b, ref, valores, p["ano"], leg, cenario, taxa)
    paginas = ordenar(calculo)
    paginas[0][2] = calculo[1][2]
    aviso = db.aviso(d, g, leg, p.get("rcl_tce"))
    if any(
        str(v).startswith("Consulta anterior")
        for v in p["tcesp"].get("status", {}).values()
    ):
        aviso += " Há competências recuperadas do histórico do TCE-SP."
    if aviso:
        q = paginas[0][0]
        paginas[0][0] = (*q[:3], q[3] + " " + aviso)
    if usados:
        q = paginas[0][0]
        paginas[0][0] = (
            *q[:3],
            q[3]
            + " Movimentos do TCE-SP usados em "
            + ", ".join(usados)
            + ". Conferir abrangência dos órgãos.",
        )
    inicial = f.cel(a, "TotalReceitas", "PREVISÃO INICIAL.*")
    if inicial is None:
        inicial = saldos.get("Total - Prevista")
    if rec is None:
        rec = valores.get("Total - Arrecadada")
    prevista = (
        ap.projetar(rec, cenario[1], cenario[0], 2 * b)
        if cenario and b < 6
        else rec if b == 6 else None
    )
    paginas.append(
        [
            controles.confronto(p, v, m, proj, oficiais),
            controles.excesso(documentos, inicial, prevista),
            controles.suplementacao(documentos),
            controles.camara(documentos, p["ano"], p["fim"]),
        ]
    )
    paginas.append(
        trilha_tce(p, f.cel(f.anexo(d, 3), "RREO3ReceitaCorrenteLiquida", "TOTAL .*"))
    )
    categorias = []
    for label, cod in [
        ("Correntes", "ReceitasCorrentes"),
        ("De capital", "ReceitasDeCapital"),
    ]:
        valor = f.cel(a, cod, "Até o Bimestre.*")
        categorias.append(
            (
                label,
                valor if valor is not None else valores.get(label + " - Arrecadada"),
            )
        )
    categorias.append(("Total", rec))
    atualizada = f.cel(a, "TotalReceitas", "PREVISÃO ATUALIZADA.*")
    if atualizada is None:
        atualizada = valores.get("Total - Atualizada")
    paginas.append(
        [
            an.receita_projetada(categorias, p["fim"], taxa, cenario),
            an.diferencas(rec, atualizada, prevista, p["fim"], p.get("meta_periodo")),
            an.memoria_fiscal(d, valores),
            an.rcl(d, p["ano"], p["fim"]),
        ]
    )
    paginas.append([an.aplicacoes(paginas[1][0], valores, p["ano"])])
    fontes = []
    for k in ("rec", "des"):
        fonte, cat = an.por_grupo(p, k, classificar)
        if fonte:
            fontes.append(fonte)
            if an.filtrar(p, k) is not None:
                fontes.append(cat)
        else:
            fontes.append(
                (
                    ("Receitas" if k == "rec" else "Despesas") + " por fonte",
                    ["Fonte", "Situação"],
                    [["—", "Sem dados"]],
                    "Importe a planilha de conferência com os códigos das fontes.",
                )
            )

    paginas.append([q for q in fontes if q] + [an.creditos(documentos), an.emendas(p)])
    return paginas


def emitir(nome, ibge, ano, b, paginas, titulos, recorte=None):
    if len(titulos) != len(paginas):
        raise ValueError("Seção sem título")
    opcoes = {t: q for t, q in zip(titulos, paginas)}
    quadros_avulsos = {
        "Quadro • " + quadro[0]: (titulo, quadro)
        for titulo, pagina in opcoes.items()
        for quadro in pagina
    }
    preventivo = opcoes.get("Parecer técnico • minuta")
    if preventivo:
        linhas = preventivo[1][2]
        if linhas[0][0] != "Acompanhamento":
            principal = linhas[0]
            st.warning(f"{principal[0]} - {principal[1]}. {principal[2]}".replace("•","-"))
        else:
            st.caption(
                "Nenhum alerta nos testes aplicáveis. Consulte o parecer para conferir o escopo."
            )
    saida = st.container(border=True, key="saida")
    metodo = saida.toggle(
        "Incluir metodologia", value=False, key="metodo_relatorio"
    )
    escolha, acoes = saida.columns([1, 1], vertical_alignment="bottom")
    consolidado = not recorte or (
        recorte.get("inicio") == 1 and not recorte.get("orgao") and not recorte.get("filtro_fonte")
    )
    selecao = escolha.selectbox(
        "PDF e impressão",
        (
            [
                "Relatório resumido",
                *[
                    x
                    for x in (
                        "Projeção até 31/12",
                        "Duodécimos da Câmara",
                        "Parecer técnico • minuta",
                    )
                    if x in opcoes
                ],
                "Relatório completo",
                *[
                    x
                    for x in opcoes
                    if x
                    not in (
                        "Projeção até 31/12",
                        "Duodécimos da Câmara",
                        "Parecer técnico • minuta",
                    )
                ],
                *quadros_avulsos,
            ]
            if consolidado
            else ["Relatório completo", "Relatório resumido", *opcoes, *quadros_avulsos]
        ),
        format_func=lambda x: x.replace(" • ", " - "),
        key="saida_" + str((ibge, ano, b, titulos)),
    )
    if selecao == "Relatório resumido":
        iniciais = ("Receitas", "Despesas", "Despesas por fonte", "Restos a pagar", "Resultado financeiro")
        if recorte and tcesp.categoria(recorte.get("orgao") or "")=="Câmara":
            iniciais+=("Duodécimos da Câmara",)
        exportar = {k:opcoes[k] for k in iniciais if k in opcoes}
        resumo = [q for q in an.sintese(paginas)
                  if not q[0].startswith("Divergências entre MSC")]
        if not consolidado:
            resumo.extend(q for pg in paginas for q in pg if q[0]=="Projeção sazonal até 31/12" and q not in resumo and not any(q in grupo for grupo in exportar.values()))
        if resumo:
            exportar["Indicadores e análise"] = resumo
    elif selecao == "Parecer técnico • minuta":
        exportar = {selecao: preventivo[:1]}
    elif selecao in quadros_avulsos:
        titulo, quadro = quadros_avulsos[selecao]
        exportar = {titulo: [quadro]}
    else:
        exportar = (
            {k:[q for q in pg if not q[0].startswith("Divergências entre MSC")]
             for k,pg in opcoes.items() if k != "Parecer técnico • minuta"}
            if selecao == "Relatório completo" else {selecao: opcoes[selecao]}
        )
    exportar = {k:v for k,v in exportar.items() if v}
    if metodo:
        metodologia = an.metodologia()
        if recorte and recorte.get("orgao"):
            perfil = tcesp.categoria(recorte["orgao"])
            if perfil != "Prefeitura":
                temas = {"Despesa", "Cenários de despesa", "Créditos", "Restos a pagar"}
                temas.update(
                    {"Pessoal"}
                    if perfil == "Câmara"
                    else {"Receita", "Projeção", "Orçamento", "Emendas"}
                )
                metodologia = (
                    *metodologia[:2],
                    [r for r in metodologia[2] if r[0] in temas],
                    metodologia[3],
                )
        exportar = {**exportar, "Metodologia": [metodologia]}
    incluir_parecer(exportar, selecao, preventivo)
    if selecao == "Relatório resumido" and consolidado:
        from resumo_vs import organizar
        fonte = dict(opcoes)
        if SECAO_PARECER in exportar:
            fonte[SECAO_PARECER] = exportar[SECAO_PARECER]
        reduzido = organizar(fonte, ano, (recorte or {}).get("fim", 2*b), SECAO_PARECER)
        if reduzido is not fonte:
            exportar = reduzido
            if metodo:
                final = exportar.pop(SECAO_PARECER, None)
                exportar["Metodologia"] = [metodologia]
                if final:
                    exportar[SECAO_PARECER] = final
    from resumo_vs import distinguir, CREDITOS
    for secao, quadros in list(exportar.items()):
        quadros = exportar[secao] = list(quadros)
        for j, quadro in enumerate(quadros):
            if quadro[0]=="Resultados da Execução" and any("despesa empenhada" in r[0] for r in quadro[2]):
                quadros[j]=distinguir(quadro)
            if quadro[0].startswith("Movimentos mensais • receitas") and not any(CREDITOS in q[3] for q in quadros):
                quadros[j]=(*quadro[:3],quadro[3]+" "+CREDITOS)
    if selecao in ("Relatório resumido","Relatório completo","Resultado financeiro","Parecer técnico • minuta"):
        from capacidade_vs import integrar
        integrar(st, exportar, opcoes, recorte or {}, ano, (recorte or {}).get("fim",2*b),
                 ibge, SECAO_PARECER, selecao)
    aviso_corte=(recorte or {}).get("aviso_corte")
    if aviso_corte:
        if SECAO_PARECER in exportar:
            from parecer_vs import PERGUNTAS
            t,c,rs,n=exportar[SECAO_PARECER][0]
            tema=rs[0][0] if rs and rs[0][0]=="Assunto" else PERGUNTAS[0]
            exportar[SECAO_PARECER]=[(t,c,[[tema,aviso_corte],*rs],n)]
        primeira=next((pg for nome_pg,pg in exportar.items() if nome_pg!=SECAO_PARECER and pg),None)
        if primeira:
            t,c,rs,n=primeira[0]
            primeira[0]=(t,c,rs,aviso_corte+" "+n)
    dados = pdf(
        nome, ano, b, list(exportar.values()), recorte=recorte, secoes=list(exportar)
    )
    arquivo = (
        "Parecer_Minuta"
        if selecao == "Parecer técnico • minuta"
        else ("Resumo" if selecao == "Relatório resumido" else "Gerencial")
    )
    with acoes:
        if SECAO_PARECER in exportar:
            import parecer_vs
            st.download_button("Baixar parecer em Word", parecer_vs.word(nome,exportar[SECAO_PARECER]),
                               f"Parecer_{ibge}_{ano}_{(recorte or {}).get('fim',2*b):02d}.docx",
                               "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                               on_click="ignore")
        previa.exibir(
            dados,
            f"VS_{arquivo}_{ibge}_{ano}_{(recorte or {}).get('fim',2*b):02d}.pdf",
            "Consulta",
        )
    def limpar(s):
        return str(s).replace("Tesouro • 01 + 91","Tesouro (01 + 91)").replace("•","-").replace("·","-")
    with st.container(key="quadros"):
        for i, (secao, pagina) in enumerate(exportar.items()):
            if secao == SECAO_PARECER:
                st.divider()
                st.subheader(limpar(secao))
                anterior = None
                from html import escape
                from parecer_vs import paragrafos
                for tema, valor in paragrafos(pagina[0][2]):
                    if tema != anterior and tema not in ("Base", "Emissão", "Responsável"):
                        if anterior is not None:
                            st.space("medium")
                        st.markdown("#### " + tema)
                    if tema == "Emissão":
                        st.space("large")
                    if tema == "Responsável":
                        st.space(132)
                    if tema in ("Emissão","Responsável"):
                        st.write(valor)
                    else:
                        corpo=escape(valor).replace("R$ ", "R$&nbsp;")
                        st.markdown(f'<p style="text-align:justify;line-height:1.5">{corpo}</p>',unsafe_allow_html=True)
                    anterior = tema
                continue
            with st.expander(limpar(secao), expanded=i == 0 or secao == "Metodologia"):
                for titulo, cols, rows, nota in pagina:
                    st.markdown("#### " + titulo_exibicao(titulo))
                    st.table(pd.DataFrame([[limpar(v) for v in r] for r in rows], columns=list(map(limpar,cols))), hide_index=True)
                    if nota:
                        st.caption(limpar(nota))



@st.cache_data(ttl=300, show_spinner=False, max_entries=128)
def extrato_entregas(ibge,ano):
    for tentativa in range(2):
        try:
            r=requests.get(f.API+"extrato_entregas",
                           params={"id_ente":ibge,"an_referencia":ano},timeout=(4,10))
            r.raise_for_status()
            break
        except (requests.Timeout, requests.ConnectionError):
            if tentativa:
                raise
    dados=r.json()
    itens=dados["items"]
    if (not itens or dados.get("hasMore") is not False or dados.get("offset")!=0
        or dados.get("count")!=len(itens) or any(str(i["cod_ibge"])!=str(ibge)
        or int(i["exercicio"])!=ano for i in itens)):
        raise ValueError("Extrato incompleto")
    return itens


def situacao_envio(p,fim):
    """O extrato positivo comprova registro. A ausência não prova omissão."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    hoje=datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    ano=p["ano"]
    faltam=range(fim+1,p["fim"]+1)
    def listar(ms):
        return ", ".join(f"{m:02d}/{ano}" for m in ms)
    aviso=f"Sem base suficiente para o cálculo em {listar(faltam)}."
    encerrados=[m for m in faltam if (ano,m)<(hoje.year,hoje.month)]
    if len(encerrados)<len(faltam):
        aviso+=" O período solicitado inclui mês ainda não encerrado."
    if not encerrados:
        return aviso
    ressalva=" A falta de dados públicos não comprova falta de envio. Confira os protocolos do AUDESP e do Siconfi."
    if not p.get("ibge") or p.get("orgao") or p.get("filtro_fonte"):
        return aviso+ressalva
    try:
        itens=extrato_entregas(str(p["ibge"]),ano)
        msc=set()
        rreo=set()
        for i in itens:
            m=int(i["periodo"])
            if i["periodicidade"]=="M" and i["entregavel"]=="MSC Agregada" and i["instituicao"].startswith("Prefeitura "):
                msc.add(m)
            if i["periodicidade"]=="B" and i["entregavel"] in ("Relatório Resumido de Execução Orçamentária","Relatório Resumido da Execução Orçamentária"):
                rreo.add(2*m)
        if not msc and not rreo:
            raise ValueError
    except (requests.RequestException,ValueError,KeyError,TypeError,AttributeError):
        return aviso+" Não foi possível confirmar o extrato do Siconfi."+ressalva
    aviso+=f" No extrato do Siconfi consultado em {hoje:%d/%m/%Y},"
    frases=[]
    for nome,registros,periodos in (("MSC da Prefeitura",msc,encerrados),
                                    ("RREO do bimestre encerrado",rreo,[m for m in encerrados if m%2==0])):
        for existe,verbo in ((True,"consta"),(False,"não foi localizado")):
            grupo=[m for m in periodos if (m in registros)==existe]
            if grupo:
                frases.append(f"{verbo} registro de {nome} em {listar(grupo)}")
    return aviso+" "+" e ".join(frases)+"."+ressalva


def rreo_util(df,ibge,ano,b):
    if df is None or df.empty:
        return False
    try:
        if not (df.cod_ibge.astype(str).eq(str(ibge)) & df.exercicio.eq(ano)
                & df.periodo.eq(b) & df.periodicidade.eq("B")).fillna(False).all():
            return False
        a=f.anexo(df,1)
        return not a.empty and all(pd.notna(v) for v in (*f.conta(a),f.liquidada(a)))
    except (KeyError,AttributeError,TypeError,ValueError):
        return False


def saldo_msc(p,m):
    if p.get("orgao") or p.get("filtro_fonte"):
        return False
    tab=matriz.recorte(p,m)
    return tab is not None and {"rec","des"}.issubset(set(tab.grupo))


def periodo_disponivel(p):
    """Não misturar saldos de cortes distintos nem imputar zero a meses ausentes."""
    import fontes_recurso as fr
    fim = p["fim"]
    if p.get("inicio",1)!=1 or p.get("quadros") or p.get("anexos") or p.get("locais"):
        return fim
    if not p.get("orgao") and not p.get("filtro_fonte"):
        rreo=p.get("df_rreo")
        if fim%2==0 and rreo_util(rreo,p.get("ibge"),p["ano"],fim//2):
            return fim
        if saldo_msc(p,fim):
            return fim
    conjuntos=[]
    for tipo in tcesp.TIPOS:
        if tipo=="receitas" and tcesp.categoria(p.get("orgao") or "")=="Câmara":
            continue
        df=tcesp.movimentos(p,tipo)
        if df.empty:
            continue
        if p.get("filtro_fonte"):
            campo,codigo=p["filtro_fonte"]
            df=df.loc[fr.codigos(df,fr.CAMPOS[campo]).eq(codigo)]
        if not df.empty:
            conjuntos.append(set(df.competencia))
    if not conjuntos:
        return fim
    for m in range(1,fim+1):
        if any(f"{m:02d}/{p['ano']}" not in meses for meses in conjuntos):
            return m-1 if m>1 else fim
    return fim


def sem_execucao(p):
    if (p.get("inicio",1)!=1 or any(p.get(k) for k in
        ("orgao","filtro_fonte","quadros","anexos","locais"))):
        return False
    fim=p["fim"]
    if saldo_msc(p,fim) or (not fim%2 and rreo_util(p.get("df_rreo"),p.get("ibge"),p["ano"],fim//2)):
        return False
    # Um movimento de março não comprova o acumulado desde janeiro.
    janeiro=f"01/{p['ano']}"
    for tipo in tcesp.TIPOS:
        df=tcesp.movimentos(p,tipo)
        if df.empty or not df.competencia.eq(janeiro).any():
            return True
    return False


def recuperar_corte(p):
    if not p.get("ibge") or p.get("inicio",1)!=1 or any(p.get(k) for k in
            ("orgao","filtro_fonte","quadros","anexos","locais")):
        return None
    limite=0 if sem_execucao(p) else periodo_disponivel(p)
    for m in range(p["fim"]-1,limite,-1):
        if saldo_msc(p,m):
            return m,None
        if m%2:
            continue
        try:
            df=f.consultar_oficial(p["ibge"],p["ano"],m//2,"","B")
            if rreo_util(df,p["ibge"],p["ano"],m//2):
                return m,df
        except (requests.RequestException,ValueError,KeyError,TypeError,AttributeError):
            continue
    return None


def ajustar_periodo(p,fim=None):
    if fim is None:
        fim=periodo_disponivel(p)
    if fim==p["fim"]:
        return p
    mes=("","janeiro","fevereiro","março","abril","maio","junho","julho","agosto",
         "setembro","outubro","novembro","dezembro")[fim]
    intervalo="em janeiro" if fim==1 else f"de janeiro a {mes}"
    aviso=(f"Execução apurada {intervalo} de {p['ano']}. "
           +situacao_envio(p,fim))
    if fim+1<p["fim"] and not p.get("filtro_fonte") and any(not tcesp.movimentos(dict(p,inicio=fim+2),tipo).empty for tipo in tcesp.TIPOS):
        aviso+=" Há movimentos posteriores ao corte, excluídos do acumulado por falta de série contínua."
    st.info(aviso)
    q=dict(p,fim=fim,bimestre=(fim+1)//2,periodo=(fim+1)//2,aviso_corte=aviso)
    for k in ("ref_gerencial","caixa","rubricas","msc_mensal","rcl_tce","rcl_origem","orcamentos_tesouro","meta_periodo"):
        q.pop(k,None)
    for k in ("df_rreo","df_rgf_e","df_rgf_l"):
        q[k]=pd.DataFrame()
    return q


def corte_mensal(ano, periodo_col):
    hoje = date.today()
    ss = st.session_state
    padrao = 12 if ano < hoje.year else max(1, hoje.month - 1)
    if ss.get("ano_corte")==ano and ss.get("ate_mes") in range(1,13):
        padrao=ss.ate_mes
    return periodo_col.selectbox(
        "Acumulado até", list(range(1,13)), index=padrao-1,
        format_func=lambda m: tcesp.MESES[m-1].capitalize(), key=f"ger_mes_{ano}"
    )


def tela(nome, ibge, ano, slug, periodo_col, buscar_col, mes, mensal=None):
    ss = st.session_state
    b = mes // 2
    ss.ano_corte, ss.de_mes, ss.ate_mes = ano, 1, 2 * b
    chave = (ibge, ano, b)
    ctx = f"{ibge} / {ano} / B{b}"
    if ss.get("ctx") != ctx:
        coleta.interromper()
        for item in ("pack", "arquivo_atual", "pdf_atual", "resumo_chave"):
            ss.pop(item, None)
        ss.ctx = ctx
    ativo = (ss.get("resumo_chave") == chave and "pack" in ss and "retorno_fiscal" in ss
             and ss.pack.get("ibge") == ibge and ss.pack.get("ano") == ano and ss.pack.get("fim") == 2*b)
    if buscar_col.button(
        "Atualizar consulta" if ativo else "Consultar dados oficiais",
        width="stretch",
        type="primary",
        disabled="busca_portal" in ss,
    ):
        import tce_aplicacoes
        tce_aplicacoes.consultar.clear(nome,slug,ano,2*b)
        extrato_entregas.clear(str(ibge), ano)
        ss.pop(f"vs_fontes_{ibge}_{ano-1}_{2*b}", None)
        ss.pop(f"orc_msc_{ibge}_{ano}_{2*b}", None)
        ss.pop(f"msc_{ibge}_{ano}_{2*b}", None)
        ss.pop(f"hist_msc_{ibge}_{ano-1}_{2*b}", None)
        ss.pop(f"comparativo_{ibge}_{ano}_12", None)
        ss.pop(f"comparativo_{ibge}_{ano}_{2*b}", None)
        base = dict(ibge=ibge, ano=ano, fim=2 * b, inicio=1, mun_nome=nome)
        coleta.iniciar(slug, base, ss.get("pack", {}))
        mantidos = {
            k: ss.pack[k]
            for k in ("quadros", "rcl_tce", "rcl_origem", "anexos", "caixa")
            if k in ss.get("pack", {})
        }
        ss.pack = dict(
            **base,
            bimestre=b,
            freq="B",
            periodo=b,
            anexos={},
            avisos=[],
            df_rreo=pd.DataFrame(),
            df_rgf_e=pd.DataFrame(),
            df_rgf_l=pd.DataFrame(),
            consultado=True,
        )
        ss.pack.update(mantidos)
        with st.spinner("Consultando o TCE-SP e conferindo as declarações do Siconfi…"):
            ss.retorno_fiscal = consultar(ibge, ano, b, ativo)
            ss.pack["df_rreo"] = ss.retorno_fiscal[0]
            if ss.pack.get("rcl_origem") != "Arquivo enviado pelo usuário":
                ss.pack.pop("rcl_tce", None)
                try:
                    ss.pack["rcl_tce"] = db.rcl(
                        ibge,
                        ano,
                        2 * b,
                        lambda: dados_abertos.consultar_rcl(nome, ano, 2 * b),
                        ativo,
                    )
                    ss.pack["rcl_origem"] = "TCE-SP • Base aberta"
                except (
                    requests.RequestException,
                    ValueError,
                    KeyError,
                    TypeError,
                    ArithmeticError,
                    OSError,
                    BadZipFile,
                ):
                    ss.pack["avisos"].append(
                        "RCL do TCE-SP indisponível. Confira a referência do RREO."
                    )
            ss.resumo_chave = chave
        st.rerun()
    if "busca_portal" in ss:
        coleta.acompanhar()
        st.caption(
            "Atualizando o relatório…"
        )
    if not ativo:
        return
    pack=ss.pack
    retorno=ss.retorno_fiscal
    if "busca_portal" not in ss and (periodo_disponivel(pack)<mes or sem_execucao(pack)):
        # Procurar saldos acumulados da data solicitada antes de recuar.
        pack=matriz.carregar(pack)
        anterior=recuperar_corte(pack)
        if not anterior and sem_execucao(pack):
            st.warning(situacao_envio(pack,0))
            return
        pack=ajustar_periodo(pack,anterior[0] if anterior else None)
        if pack["fim"]!=mes:
            if pack["fim"]%2:
                if mensal is None:
                    return
                return mensal(pack)
            b=pack["fim"]//2
            retorno=consultar(ibge,ano,b,rreo=anterior[1] if anterior else None)
            pack["df_rreo"]=retorno[0]
            if ss.pack.get("rcl_tce") is not None:
                tab=ss.pack["rcl_tce"]
                if isinstance(tab,pd.DataFrame) and "Competência" in tab:
                    meses={f"{i:02d}/{ano}" for i in range(1,pack["fim"]+1)}
                    pack["rcl_tce"]=tab.loc[tab["Competência"].isin(meses)].copy()
                    pack["rcl_origem"]=ss.pack.get("rcl_origem","TCE-SP")
            pack=matriz.carregar(pack)
    return exibir_consolidado(pack,retorno)


def exibir_consolidado(pack,retorno):
    ss=st.session_state
    nome,ibge,ano,b=pack["mun_nome"],pack["ibge"],pack["ano"],pack["fim"]//2
    st.subheader(f"{nome} - até {2*b:02d}/{ano}", anchor=False)
    st.caption(
        "Valores em reais. Orçamento consolidado, pessoal por Poder e restos a pagar do Executivo."
    )
    indicadores = st.container()
    complementos = st.container()
    with complementos.expander("Dados complementares e ajustes da projeção"):
        extras = st.container(horizontal=True)
        with extras:
            documentos = controles.entrada(nome, ano, 2 * b)
        if documentos is None:
            return
        with extras.popover("Apurar com balancetes"):
            st.write(
                "Envie o balancete da receita por fonte 01 e o AGRREO municipal em PDF no leiaute compatível, ou o modelo preenchido em CSV ou Excel."
            )
            st.caption(
                "Informe os acumulados elegíveis líquidos de estornos, sem duplicar totais. Até outubro, use liquidações. Em dezembro, informe os ajustes de restos a pagar, disponibilidade e deduções. Registre zero somente quando conferido."
            )
            st.download_button(
                "Baixar modelo de rubricas",
                ap.modelo(nome, ano, 2 * b),
                "Rubricas.csv",
                "text/csv",
                on_click="ignore",
            )
            arquivos = st.file_uploader(
                "Documentos para cálculo",
                type=["pdf", "csv", "xlsx"],
                accept_multiple_files=True,
                key=f"rubricas_{ibge}_{ano}_{b}",
                max_upload_size=15,
            )
        saldos = {}
        if arquivos:
            try:
                saldos = ap.importar(arquivos, nome, ano, 2 * b)
            except Exception as e:
                st.error(
                    str(e)
                    if isinstance(e, ValueError)
                    and str(e).startswith(
                        (
                            "Bases municipais",
                            "Rubrica repetida",
                            "No encerramento",
                            "Inclua também",
                        )
                    )
                    else "Confira município, período, rubricas e leiaute dos documentos. Os dados não foram incorporados."
                )
                return
            st.caption(
                f"{len(saldos)} rubricas dos arquivos selecionados. Confira as bases e os valores computados."
            )
        import orcamento

        orcamento.entrada(pack)
        pack["taxa_cenario"], pack["meta_periodo"] = an.parametros(pack)
        ant, dez = fechamento.anteriores(pack)
        cenario = fechamento.parametros(coleta.com_historico(pack), ant, dez)
        with st.popover("Saldos para a projeção financeira"):
            st.caption(
                "Informe saldos líquidos da mesma data e abrangência. Use zero apenas se confirmado."
            )
            caixas = fechamento.caixa(pack)
        with st.popover("Orçamento da Fonte 01"):
            st.caption(
                "Informe a previsão atualizada do Tesouro se precisar complementar a planilha. O valor digitado tem prioridade."
            )
            pack["orcamentos_tesouro"] = [
                st.number_input(
                    f"Orçamento {y} (R$)",
                    value=None,
                    min_value=0.0,
                    format="%.2f",
                    key=f"tes_{ibge}_{ano}_{b}_{y}",
                )
                for y in (ano - 1, ano)
            ]

    ss.base_gerencial = (ibge, ano, b, saldos)
    d, g, ref, leg = retorno
    visao = coleta.com_historico(pack)
    db.exibir_origem(visao, d, g, leg, pack.get("rcl_tce"))
    if d.empty:
        st.warning(
            "RREO indisponível. A execução usa a MSC da competência, séries completas do TCE-SP ou saldos conferidos."
        )
    if not pack["tcesp"]["partes"] and "busca_portal" not in ss:
        st.warning(
            "Sem movimentos do TCE-SP. Confira as declarações disponíveis ou importe os arquivos do município."
        )
    if not visao.get("matriz"):
        visao = matriz.carregar(visao)
    msc = complementar_saldos(visao, saldos)
    calculo = completar_execucao(visao,msc)
    evolucao(visao)
    paginas = relatorio_municipal(visao, d, g, ref, leg, calculo, cenario, documentos)
    if msc.keys() - saldos.keys() and any(x is None for x in f.conta(f.anexo(d,1))):
        quadro = paginas[0][0]
        paginas[0][0] = (*quadro[:3], quadro[3] + " Saldos acumulados da MSC do Siconfi.")
    titulos = [
        "Resultados e restos a pagar",
        "Limites e execução",
        "TCE-SP e controles legais",
        "Movimentos do TCE-SP",
        "Receita e memória fiscal",
        "Cálculo dos percentuais",
        "Fontes, créditos e emendas",
    ]
    paginas[2].pop()
    paginas.append(repasses.relatorio(visao, documentos))
    titulos.append("Duodécimos da Câmara")
    memoria, geral, tesouro = fechamento.quadro(visao, d, ant, dez, cenario, calculo)
    paginas.append(
        [
            memoria,
            paginas[0].pop(2),
            paginas[4].pop(1),
        ]
    )
    titulos.append("Projeção até 31/12")
    with indicadores:
        for col, label, montante in zip(
            st.columns(3),
            [
                "Receita até 31/12" if b == 6 else "Receita projetada",
                "Excesso (+) ou frustração (-)",
                "Repasses acumulados à Câmara",
            ],
            [fmt(geral), memoria[2][-1][1], paginas[-2][0][2][-1][4]],
        ):
            col.metric(
                label, "R$ " + montante if montante != "—" else "Pendente", border=True
            )

    paginas.insert(0, paginas.pop(3))
    titulos.pop(3)
    titulos.insert(0, "Movimentos mensais e receitas identificadas")
    matriz.complementar(visao, d, paginas, titulos)
    consultoria.incluir(visao, paginas, titulos, d, caixas)
    emitir(nome, ibge, ano, b, paginas, titulos, visao if visao.get("aviso_corte") else None)
    st.caption(
        "Traço indica dado indisponível. Valores parciais não certificam o fechamento anual."
    )
    if saldos:
        st.download_button(
            "Baixar rubricas conferidas",
            ap.modelo(nome, ano, 2 * b, saldos),
            f"Rubricas_{ibge}_{ano}_{2*b:02d}.csv",
            "text/csv",
            on_click="ignore",
        )
    if ano == 2026:
        st.caption(
            "TCESP • SDG 04/2026 • confira a atualização das normas de educação integral até 01/07/2026. GP 15/2026 • confira o plano de trabalho, a finalidade e a rastreabilidade das emendas. Esses controles exigem documentos próprios."
        )


def classificar(df):
    import unicodedata

    eventos = df.evento.map(
        lambda x: unicodedata.normalize("NFKD", str(x))
        .encode("ascii", "ignore")
        .decode()
        .lower()
        .strip()
    )
    mapa = {
        "empenho": "Empenhada",
        "empenhado": "Empenhada",
        "valor empenhado": "Empenhada",
        "reforco": "Empenhada",
        "anulacao": "Empenhada",
        "anulacao de empenho": "Empenhada",
        "anulacao de liquidacao": "Liquidada",
        "estorno de liquidacao": "Liquidada",
        "anulacao de pagamento": "Paga",
        "estorno de pagamento": "Paga",
        "estorno de empenho": "Empenhada",
        "liquidado": "Liquidada",
        "valor liquidado": "Liquidada",
        "liquidacao": "Liquidada",
        "pago": "Paga",
        "pagamento": "Paga",
        "valor pago": "Paga",
    }
    eventos = eventos.str.replace(r"\s+", " ", regex=True)
    etapas = eventos.map(mapa)
    return df.assign(
        etapa=etapas,
        valor=df.centavos.mask(eventos.str.startswith(("anulacao","estorno")), -df.centavos.abs()),
    )


def recortar(p):
    """Saldos por órgão e fonte. Planilha acumulada tem prioridade sobre movimentos."""
    import tcesp
    import fontes_recurso as fr
    import orcamento
    import unicodedata

    filtro = p.get("filtro_fonte")
    inicio, fim = p["inicio"], p["fim"]
    totais, mensal, proj, notas = {}, {}, {}, []
    camara = tcesp.categoria(p.get("orgao") or "") == "Câmara"
    for k, tipo in [("rec", "receitas"), ("des", "despesas")]:
        if camara and k == "rec":
            continue
        tabela = p.get("quadros", {}).get(k)
        valores = {}
        completo = inicio == 1
        if tabela is not None and inicio == 1:
            if p.get("orgao"):
                tabela = tabela[tabela["Órgão"] == p["orgao"]]
            if filtro:
                campo, codigo = filtro
                if tabela[campo].fillna("").eq("").any():
                    completo = False
                    notas.append(f"{tipo.capitalize()} com fonte incompleta.")
                tabela = tabela[tabela[campo] == codigo]
            if not tabela.empty:

                def total(c):
                    col = tabela[orcamento.CAMPOS[k][c]]
                    return int(col.sum()) / 100 if col.notna().all() else None

                if k == "rec":
                    valores = {"Receita arrecadada": total(3)}
                    mensal["Receita arrecadada"] = total(2)
                    totais["Previsão atualizada"] = total(1)
                else:
                    valores = dict(
                        zip(["Empenhada", "Liquidada", "Paga"], map(total, [3, 4, 5]))
                    )
                    totais["Dotação fixada"] = total(0)
                    totais["Dotação atualizada"] = total(1)
                notas.append(tipo.capitalize() + " dos saldos acumulados.")
        if not valores:
            df = tcesp.movimentos(p, tipo)
            if filtro:
                campo, codigo = filtro
                codigos = fr.codigos(df, fr.CAMPOS[campo])
                if codigos.eq("").any():
                    completo = False
                    notas.append(f"{tipo.capitalize()} com registros sem código.")
                df = df.loc[codigos.eq(codigo)]
            if df.empty:
                notas.append("Sem registros de " + tipo + " para esta seleção.")
                continue
            n = df.competencia.nunique()
            completo = completo and n == fim
            if any(
                msg.startswith("Consulta anterior")
                for (mes, t), msg in p["tcesp"].get("status", {}).items()
                if t == tipo and inicio <= mes <= fim
            ):
                notas.append("Há dados de consulta anterior em " + tipo + ".")
                completo = False
            notas.append(
                f"{tipo.capitalize()} com registros em {n} de {fim-inicio+1} meses."
            )
            if k == "rec":
                grupos = [("Receita arrecadada", df)]
            else:
                classificado = classificar(df)
                if classificado.etapa.isna().any():
                    completo = False
                    notas.append(
                        "Há eventos sem classificação. Confira o detalhamento."
                    )
                grupos = classificado.groupby("etapa")
            for nome, sub in grupos:
                col = "centavos" if k == "rec" else "valor"
                valores[nome] = int(sub[col].sum()) / 100
                mes = sub[sub.competencia.eq(f"{fim:02d}/{p['ano']}")]
                if not mes.empty:
                    mensal[nome] = int(mes[col].sum()) / 100
        if (k == "des" and completo and tabela is not None and not tabela.empty
                and any(x is None for x in valores.values())
                and not p.get("tcesp", {}).get(tipo, pd.DataFrame()).empty):
            # Mesma seleção, sem a planilha. Só unir séries com estágio comum conciliado.
            mov, meses, cobertura, _ = recortar(dict(p, quadros={}, msc_mensal=None))
            conhecidos = {x:v for x,v in valores.items() if v is not None}
            if any(conhecidos.values()) and all(x in cobertura and mov[x] == v for x,v in conhecidos.items()):
                candidato = {x:mov[x] if v is None and x in cobertura else v
                             for x,v in valores.items()}
                ordem = [x for x in candidato.values() if x is not None]
                if candidato != valores and min(ordem) >= 0 and ordem == sorted(ordem, reverse=True):
                    novos = [x for x in candidato if valores[x] is None and candidato[x] is not None]
                    mensal.update({x:meses[x] for x in novos if x in meses})
                    valores = candidato
                    notas.append("Estágios conciliados com os movimentos mensais: " + ", ".join(novos) + ".")
        totais.update(valores)
        if completo:
            for nome, v in valores.items():
                if v is not None:
                    if nome == "Receita arrecadada":
                        proj[nome] = v if fim == 12 else None  # chave indica cobertura, projeção exige histórico
                    else:
                        proj[nome] = f.proj(v, Decimal(fim) / 2)
    if p.get("msc_mensal") is not None and inicio == 1:
        mensal.update(p["msc_mensal"])
        notas = ["Saldos acumulados da MSC no recorte selecionado ou da planilha informada."] + [
            n for n in notas if "saldos acumulados" not in n
        ]
    return totais, mensal, proj, " ".join(notas)


def analise_recorte(p, municipal=None, referencia=None):
    import tcesp

    orgao = p.get("orgao")
    perfil = tcesp.categoria(orgao) if orgao else "Consolidado"
    titulo = (
        (orgao or "Todos os órgãos")
        + " • "
        + " ".join(p.get("filtro_fonte", ("Todas as fontes",)))
    )
    v, m, proj, nota = recortar(p)
    nomes = ["Receita arrecadada", "Empenhada", "Liquidada", "Paga"]
    if not any(v.get(n) is not None for n in (nomes[1:] if perfil=="Câmara" else nomes)):
        return []
    base_hist = None
    taxa = p.get("taxa_cenario", 3.0)
    if "Receita arrecadada" in proj and perfil != "Câmara":
        base_hist = fechamento.faltantes(p).get(nomes[0]) if p["fim"] < 12 else None
        proj[nomes[0]] = (
            ap.projetar(v[nomes[0]], base_hist, taxa, p["fim"])
            if base_hist is not None
            else v[nomes[0]] if p["fim"] == 12 else None
        )
    if perfil == "Câmara":
        v.pop(nomes[0], None)
        proj.pop(nomes[0], None)
    linhas = []
    for n in nomes:
        if perfil == "Câmara" and n == nomes[0]:
            continue
        base = v.get(
            {
                "Receita arrecadada": "Previsão atualizada",
                "Empenhada": "Dotação atualizada",
            }.get(n)
        )
        linhas.append([n, fmt(base), fmt(m.get(n)), fmt(v.get(n)), fmt(proj.get(n))])
    if nomes[0] in proj and p["fim"] < 12:
        nota += f" Correção sobre a receita dos meses restantes de {pct(p.get('taxa_cenario',3.0))}."
    if p["inicio"] != 1 or p["fim"] < 12 and not proj:
        nota += " Sem projeção anual. Confira se há dados desde janeiro."
    pagina = [
        (
            titulo,
            [
                "Execução",
                "Orç. atualizado",
                "No mês",
                "Acumulado",
                "Projeção 31/12" if p["fim"] < 12 else "Em 31/12",
            ],
            linhas,
            nota,
        )
    ]
    saldos = []
    for nome, x, y in [
        ("Receita arrecadada - despesa empenhada", nomes[0], "Empenhada"),
        ("Receita arrecadada - despesa liquidada", nomes[0], "Liquidada"),
        ("A liquidar", "Empenhada", "Liquidada"),
        ("Liquidado a pagar", "Liquidada", "Paga"),
    ]:
        if x == nomes[0] and perfil == "Câmara":
            continue
        atual = (
            f.calc(v.get(x), v.get(y))
            if p["inicio"] != 1 or (x in proj and y in proj)
            else None
        )
        futuro = f.calc(proj.get(x), proj.get(y))

        def ler(valor):
            if valor is None:
                return "—"
            if x == nomes[0]:
                return posicao(valor, "Superávit", "Déficit")
            return "Conferir" if valor < 0 else "Saldo" if valor > 0 else "Sem saldo"

        calculo = subtracao(v.get(x), v.get(y)) if atual is not None else "—"
        saldos.append([nome, calculo, fmt(atual), ler(atual), fmt(futuro), ler(futuro)])
    obs = (
        "Despesa pela média mensal executada. Receita pelos meses equivalentes corrigidos do ano anterior. Sem histórico, a receita projetada fica pendente."
        if p["fim"] < 12
        else "Em dezembro a última coluna mostra o realizado desde janeiro, se completo."
    )
    obs += " Traço indica dado indisponível. Saldos do recorte excluem transferências financeiras e saldos anteriores."
    if perfil == "Câmara":
        obs = "Projeção dos empenhos pela média mensal." if p["fim"] < 12 and "Empenhada" in proj else "Execução do Legislativo."
        obs += " Para avaliar o caixa, confira duodécimos e devoluções."
    pagina.append(
        (
            "Saldos do recorte",
            [
                "Comparativo",
                "Cálculo (R$)",
                "Acumulado",
                "Situação",
                "Até 31/12",
                "Situação anual",
            ],
            saldos,
            obs,
        )
    )
    comparacoes = []
    for n, base, mais, menos in [
        (nomes[0], "Previsão atualizada", "Excesso", "Frustração"),
        ("Empenhada", "Dotação atualizada", "Acima da dotação", "Abaixo da dotação"),
    ]:
        delta = f.calc(proj.get(n), v.get(base))
        if delta is not None:
            comparacoes.append(
                [n, fmt(v[base]), fmt(proj[n]), fmt(delta), posicao(delta, mais, menos)]
            )
    if comparacoes:
        pagina.append(
            (
                "Comparação com o orçamento",
                ["Indicador", "Atualizado", "Até 31/12", "Diferença", "Leitura"],
                comparacoes,
                "Valores restritos à seleção acima.",
            )
        )
    if perfil != "Câmara" and p["inicio"] == 1 and nomes[0] in proj:
        pagina.append(
            an.receita_projetada(
                [("Total", v[nomes[0]])],
                p["fim"],
                taxa,
                (taxa, base_hist) if base_hist is not None else None,
            )
        )
        pagina.append(
            an.diferencas(
                v[nomes[0]],
                v.get("Previsão atualizada"),
                proj[nomes[0]],
                p["fim"],
                p.get("meta_periodo"),
            )
        )
    if (
        p["inicio"] == 1
        and ("Empenhada" in proj or (nomes[0] in proj and perfil != "Câmara"))
    ):
        pagina.append(
            fechamento.projecoes(
                p["fim"],
                v.get("Dotação atualizada"),
                v.get("Empenhada") if "Empenhada" in proj else None,
                proj.get(nomes[0]) if perfil != "Câmara" else None,
                v.get(nomes[0]) if nomes[0] in proj and perfil != "Câmara" else None,
                v.get("Previsão atualizada"),
                taxa,
                base_hist,
                p["ano"],
            )
        )
    paginas = [pagina]
    if perfil in ("Prefeitura", "Consolidado", "Câmara"):
        if municipal is None:
            pagina.append(
                (
                    "Referência fiscal",
                    ["Abrangência", "Situação"],
                    [[perfil, "Sem demonstrativo compatível"]],
                    "Os movimentos isolados não permitem testar as metas e os limites municipais.",
                )
            )
        else:
            limites, metas, _ = municipal[1]
            if perfil == "Câmara":
                legislativo = [r for r in limites[2] if r[0] == "Pessoal • Legislativo"]
                pagina.append(
                    (
                        "Pessoal do Legislativo • todas as fontes",
                        limites[1],
                        legislativo,
                        "RGF do Poder Legislativo. " + referencia,
                    )
                )
            else:
                paginas.append(
                    [
                        (
                            "Município • resultados fiscais sem RPPS",
                            *metas[1:3],
                            referencia
                            + " Valores consolidados de todas as fontes. "
                            + metas[3],
                        ),
                        (("Referência bimestral de limites",*limites[1:3],referencia+" "+limites[3])
                         if p["fim"]%2 else limites),
                    ]
                )
    return paginas


def serie_mensal(p):
    linhas = []
    for mes in tcesp.intervalo(p):
        dados, _, _, _ = recortar({**p, "inicio": mes, "fim": mes, "quadros": {}})
        for k, v in matriz.movimentos(p, mes).items():
            if dados.get(k) is None:
                dados[k] = v
        linhas.append(
            {
                "Mês": f"{mes:02d}/{p['ano']}",
                **{
                    k: dados.get(k)
                    for k in ("Receita arrecadada", "Empenhada", "Liquidada", "Paga")
                },
            }
        )
    return pd.DataFrame(linhas)


def evolucao(p):
    if not p.get("tcesp", {}).get("partes") and not p.get("matriz"):
        return
    with st.expander(
        "Evolução mensal • receitas e despesas", on_change="rerun", key="grafico_fiscal"
    ) as secao:
        if not secao.open:
            return
        serie = serie_mensal(p)
        disponiveis = [c for c in serie.columns[1:] if serie[c].notna().any()]
        if not disponiveis:
            st.info("Sem movimentos mensais para os filtros escolhidos.")
            return
        etapas = [n for n in disponiveis if n != "Receita arrecadada"]
        colunas = ["Receita arrecadada"] if "Receita arrecadada" in disponiveis else []
        if etapas:
            colunas.append(
                st.selectbox(
                    "Etapa da despesa",
                    etapas,
                    index=etapas.index("Liquidada") if "Liquidada" in etapas else 0,
                )
            )
        if st.toggle("Acumular no período", key="acumular_grafico"):
            for col in colunas:
                serie[col] = serie[col].cumsum(skipna=False)
            st.caption(
                "O acumulado é interrompido no primeiro mês sem valor identificado em cada série."
            )
        modo = st.radio(
            "Visualização",
            ["Colunas", "Linhas", "Tabela"],
            horizontal=True,
            key="grafico_tipo",
        )
        if len(colunas) == 2 and st.toggle("Mostrar receita menos despesa"):
            serie["Saldo"] = serie[colunas[0]] - serie[colunas[1]]
            colunas.append("Saldo")
        cores = ["#164A79", "#05756A", "#B8550D"][: len(colunas)]
        if modo == "Tabela":
            st.dataframe(
                serie[["Mês", *colunas]].assign(
                    **{
                        k: serie[k].map(lambda x: fmt(x) if pd.notna(x) else "—")
                        for k in colunas
                    }
                ),
                hide_index=True,
            )
        elif modo == "Linhas":
            st.line_chart(
                serie, x="Mês", y=colunas, color=cores, y_label="Valores em R$"
            )
        else:
            st.bar_chart(
                serie,
                x="Mês",
                y=colunas,
                stack=False,
                color=cores,
                y_label="Valores em R$",
            )
        st.caption(
            "Movimentos do TCE-SP ou arquivos mensais da seleção, com complemento da MSC quando disponível. Ausências ficam em branco. O gráfico não usa saldos anuais da planilha."
        )
