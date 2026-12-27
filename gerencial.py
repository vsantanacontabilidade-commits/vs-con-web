"""Síntese municipal do Executivo. A mesma estrutura alimenta a tela e o PDF."""

from io import BytesIO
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


def quadros(d, rgf, b, ref, saldos=None, ano=None, leg=None, cenario=None):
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
        "Receitas do município",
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
    q2 = (
        "Despesas do município",
        ["Fixada", "Atualizada", "Empenhada", "Liquidada", "Paga"],
        [list(map(fmt, [fix, dot, emp, liq, pago]))],
        nota,
    )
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
        "Arrecadação menos liquidações",
        fmt(ger),
        posicao(ger, "Cobre as liquidações", "Insuficiente para as liquidações"),
    ]
    por_empenho = [
        "Arrecadação menos empenhos",
        fmt(orc),
        posicao(orc, "Cobre os empenhos", "Empenhos acima da receita"),
    ]
    oficial = ger if b < 6 else orc
    criterio = "liquidações" if b < 6 else "empenhos"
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
        "Resultados acumulados do município",
        ["Critério", "Resultado", "Leitura"],
        [
            [
                "Orçamentário • arrecadação menos " + criterio,
                fmt(oficial),
                posicao(oficial, "Superávit", "Déficit"),
            ],
            por_empenho if b < 6 else por_liquidacao,
        ],
        nota,
    )
    rcl = f.cel(f.anexo(d, 3), "RREO3ReceitaCorrenteLiquida", "TOTAL .*")
    if rcl is None:
        rcl = conf.diferenca(
            saldos.get("Receitas correntes brutas 12 meses"),
            saldos.get("Deduções da RCL 12 meses"),
        )
    if rcl is not None:
        q4[2].append(["Receita corrente líquida", fmt(rcl), "Últimos 12 meses"])
    fluxo = f.calc(rec, pago)
    if fluxo is not None:
        q4[2].append(["Arrecadação menos pagamentos", fmt(fluxo), "Fluxo do exercício"])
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
        q4[2].append(["Saldo financeiro final", fmt(caixa), "Com fluxos adicionais"])
    limites = []
    divergencias = []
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
        oficial_pct = f.cel(s, codigos[i], "% Aplicado.*") if i < 3 else None
        indice = local if local is not None else oficial_pct
        if local is None and oficial_pct is not None:
            base = uso = None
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
                else "Alerta • acima de 90%"
                if montante > 0.90 * teto and not nome.startswith("Antecipação")
                else "Dentro do limite"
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
                posicao(delta, "Acima da meta", "Abaixo da meta")
                if delta != 0
                else "Na meta",
            ]
        )
    q6 = (
        "Resultados fiscais sem RPPS",
        ["Indicador", "Apurado", "Meta anual", "Diferença", "Comparação"],
        fiscais,
        "Comparação com a meta anual da LDO. Uma diferença parcial não determina o cumprimento no encerramento."
        if b < 6
        else "Comparação dos valores anuais com as metas da LDO, conforme o Anexo 14.",
    )
    q6 = (
        *q6[:3],
        (
            " ".join(checagens)
            if checagens
            else "Cálculo pelo Anexo 6 quando disponível. " + q6[3]
        ),
    )
    pr, pe = f.proj(rec, b), f.proj(emp, b)
    if cenario is not None and b < 6:
        taxa, ar, ae, pg = cenario
        pr = ap.projetar(rec, ar, taxa, b * 2)
        pe = ap.projetar(emp, ae, taxa, b * 2)
    proj = []
    for n, v, base, mais, menos in [
        ("Arrecadação", pr, previsao, "Excesso", "Frustração"),
        ("Empenhos", pe, dot, "Acima da dotação", "Abaixo da dotação"),
    ]:
        dif = f.calc(v, base)
        proj.append(
            [
                n,
                fmt(v),
                fmt(base),
                fmt(dif),
                posicao(dif, mais, menos) if dif != 0 else "Igual ao orçamento",
            ]
        )
    resultado = f.calc(pr, pe)
    nota = (
        "Média mensal acumulada × 12, sem ajuste sazonal. Estimativa de "
        if b < 6
        else "Exercício encerrado. Resultado de "
    )
    if cenario is not None and b < 6:
        nota = (
            f"Meses restantes de {ano - 1} corrigidos por {pct(taxa)}. Estimativa de "
        )
    nota += (
        posicao(resultado, "superávit", "déficit").lower()
        + " de R$ "
        + fmt(abs(resultado))
        + "."
        if resultado is not None
        else "resultado indisponível."
    )
    if b < 6 and pr is not None and emp is not None:
        margem = f.calc(pr, emp)
        nota += (
            f" Para equilíbrio, a margem sobre os empenhos atuais é de R$ {fmt(margem)}."
            if margem >= 0
            else f" Os empenhos atuais já excedem a receita estimada em R$ {fmt(-margem)}."
        )
    if cenario is not None and b < 6:
        proj_pag = ap.projetar(pago, pg, taxa, b * 2)
        fluxo = f.calc(pr, proj_pag)
        if fluxo is not None:
            nota += f" Receita menos pagamentos projetados de R$ {fmt(fluxo)}."
    if b < 6 and resultado is not None and resultado < 0:
        nota += " Reavaliar a programação e o risco às metas da LDO (LRF, art. 9º)."
    q7 = (
        ("Projeções para 31/12" if b < 6 else "Encerramento em 31/12"),
        [
            "Indicador",
            "Estimativa" if b < 6 else "Realizado",
            "Orç. atualizado",
            "Diferença",
            "Leitura",
        ],
        proj,
        nota,
    )
    return [[q1, q2, q3, q4], [q5, q6, q7]]


def pdf(nome, ano, b, paginas):
    out = BytesIO()
    w, h = landscape(A4)
    doc = Canvas(out, pagesize=(w, h), invariant=True)
    doc.setTitle(f"VS Con | {nome} | Gestão do Executivo | {2 * b:02d}/{ano}")
    azul = "#112D49"
    verde = "#086B62"

    def texto(x, y, s, tam=10, cor=azul, negrito=False, direita=False, largura=None):
        fonte = "Helvetica-Bold" if negrito else "Helvetica"
        if largura:
            tam = min(tam, tam * largura / max(1, doc.stringWidth(s, fonte, tam)))
        doc.setFont(fonte, tam)
        doc.setFillColor(HexColor(cor))
        (doc.drawRightString if direita else doc.drawString)(x, y, s)

    for i, quadros_pagina in enumerate(paginas):
        doc.setFillColor(HexColor(azul))
        doc.rect(0, h - 70, w, 70, fill=1, stroke=0)
        doc.drawImage(str(LOGO), 31, h - 53, 65, 37, mask="auto")
        texto(
            112,
            h - 31,
            ["Execução orçamentária", "Limites, metas e projeções"][i],
            19,
            "#ffffff",
            True,
        )
        texto(
            112,
            h - 51,
            f"{nome}  /  SP     •     Acumulado até {2 * b:02d}/{ano}     •     Valores em R$",
            11,
            "#d5e5f3",
        )
        texto(w - 31, h - 31, "VS CON   /   EXECUTIVO", 11, "#ffffff", True, True)
        texto(w - 31, h - 51, f"{i + 1}  /  2", 11, "#ffffff", False, True)
        y = h - 94
        for titulo, cols, rows, nota in quadros_pagina:
            texto(31, y, titulo, 13, verde, True)
            y -= 7
            larguras = [1] * len(cols)
            if titulo.startswith("Resultados acumulados"):
                larguras = [2.4, 1, 1.9]
            elif cols[0] in ("Indicador", "Tipo"):
                larguras[0] = 1.6
                larguras[-1] = 1.45
            passo = (w - 62) / sum(larguras)
            altura = 19 if i == 0 else 15.5
            for j, row in enumerate([cols] + rows):
                doc.setFillColor(
                    HexColor("#d9e6ef" if not j else "#f0f6f9" if j % 2 else "#f8fafc")
                )
                doc.rect(31, y - altura, w - 62, altura, fill=1, stroke=0)
                x = 31
                for k, (s, t) in enumerate(zip(row, larguras)):
                    right = k != 0 or cols[0] == "Fixada"
                    texto(
                        x + t * passo - 8 if right else x + 8,
                        y - altura / 2 - 3.5,
                        s,
                        10.5,
                        azul,
                        not j or row[0].startswith("Total"),
                        right,
                        t * passo - 16,
                    )
                    x += t * passo
                y -= altura
            y -= 14
            for linha in simpleSplit(nota, "Helvetica", 10, w - 64):
                texto(32, y, linha, 10, "#354d5f")
                y -= 12
            y -= 13 if i == 0 else 9
        texto(
            31,
            18,
            "RREO 1, 6 e 14  •  RGF 1 e 6  •  LC 141/2012, Lei 14.113/2020, LRF e Resoluções SF 40 e 43/2001.",
            9,
            "#405970",
        )
        texto(w - 31, 18, "VS Santana Contabilidade LTDA", 9, verde, True, True)
        doc.showPage()
    doc.save()
    return out.getvalue()


def consultar(ibge, ano, b, atualizar=False):
    def buscar(*args):
        try:
            if atualizar:
                f.consultar.clear(*args)
            return f.consultar(*args)
        except (requests.RequestException, ValueError, KeyError, TypeError):
            return pd.DataFrame()

    d = buscar(ibge, ano, b, "", "B")
    g = pd.DataFrame()
    ref = None
    for mes in sorted(
        set(range(4, b * 2 + 1, 4)) | set(range(6, b * 2 + 1, 6)), reverse=True
    ):
        for freq, tam in [("Q", 4), ("S", 6)]:
            if mes % tam:
                continue
            g = buscar(ibge, ano, mes // tam, "E", freq)
            if not f.anexo(g, 1).empty:
                return (
                    d,
                    g,
                    f"{mes:02d}/{ano}",
                    buscar(ibge, ano, mes // tam, "L", freq),
                )
    return d, g, ref, pd.DataFrame()


def tela(nome, ibge, ano):
    st.subheader("Relatório gerencial do Executivo")
    st.caption(
        "Orçamento municipal consolidado, pessoal por Poder e restos a pagar do Executivo. Valores em reais."
    )
    hoje = date.today()
    padrao = 6 if ano < hoje.year else max(1, (hoje.month - 1) // 2)
    b = st.selectbox(
        "Acumulado até",
        list(range(1, 7)),
        index=padrao - 1,
        format_func=lambda x: [
            "Fevereiro",
            "Abril",
            "Junho",
            "Agosto",
            "Outubro",
            "Dezembro",
        ][x - 1],
        key=f"ger_b_{ano}",
    )
    ss = st.session_state
    chave = (ibge, ano, b)
    with st.popover("Apurar com balancetes"):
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
    cenario = None
    if b < 6:
        with st.popover("Projeção até 31/12"):
            if st.toggle("Usar histórico corrigido", key=f"op_{chave}"):
                st.caption(
                    f"Use apenas os movimentos de {2 * b + 1:02d} a 12/{ano - 1}. A taxa é uma hipótese ajustável, sem correção automática do realizado."
                )
                if st.button("Obter meses equivalentes no Siconfi"):
                    try:
                        ss["ant_" + str(chave)] = ap.encerramento_anterior(ibge, ano, b)
                    except (requests.RequestException, ValueError, TypeError, KeyError):
                        st.warning(
                            "Não foi possível obter o histórico. Preencha os campos abaixo."
                        )
                bases = ss.get("ant_" + str(chave), (None, None, None))
                taxa = st.number_input(
                    "Correção anual (%)",
                    value=3.0,
                    min_value=-100.0,
                    key="tx" + str(chave),
                )
                cenario = (
                    taxa,
                    *[
                        st.number_input(
                            label, value=x, format="%.2f", key=f"{chave}_{label}_{x}"
                        )
                        for label, x in zip(
                            [
                                "Arrecadação anterior",
                                "Empenhos anteriores",
                                "Pagamentos anteriores",
                            ],
                            bases,
                        )
                    ],
                )
    chave = (*chave, tuple(sorted(saldos.items())), cenario)
    ativo = ss.get("resumo_chave") == chave
    if st.button(
        "Atualizar consulta" if ativo else "Consultar dados oficiais", type="primary"
    ):
        with st.spinner("Conferindo orçamento, limites e resultados no Siconfi…"):
            d, g, ref, leg = consultar(ibge, ano, b, ativo)
            if d.empty and g.empty and not saldos:
                st.warning(
                    "O Siconfi não retornou o RREO deste período. Escolha um fechamento publicado ou tente novamente."
                )
                ss.pop("resumo_chave", None)
                return
            ss.base_gerencial = (ibge, ano, b, saldos)
            ss.resumo_quadros = quadros(d, g, b, ref, saldos, ano, leg, cenario)
            ss.resumo_pdf = pdf(nome, ano, b, ss.resumo_quadros)
            ss.resumo_chave = chave
            st.rerun()
    if not ativo:
        return
    if saldos:
        st.download_button(
            "Baixar rubricas conferidas",
            ap.modelo(nome, ano, 2 * b, saldos),
            f"Rubricas_{ibge}_{ano}_{2 * b:02d}.csv",
            "text/csv",
            on_click="ignore",
        )
    previa.exibir(
        ss.resumo_pdf, f"VS_Executivo_{ibge}_{ano}_{2 * b:02d}.pdf", "Consulta"
    )
    st.caption(
        "Traço indica dado indisponível. Valores parciais não certificam o fechamento anual."
    )
    for pagina in ss.resumo_quadros:
        for titulo, cols, rows, nota in pagina:
            st.markdown("#### " + titulo)
            st.table(pd.DataFrame(rows, columns=cols), hide_index=True)
            st.write(nota)

    if ano == 2026:
        st.caption(
            "TCESP • SDG 04/2026 • confira a atualização das normas de educação integral até 01/07/2026. GP 15/2026 • confira o plano de trabalho, a finalidade e a rastreabilidade das emendas. Esses controles exigem documentos próprios."
        )
