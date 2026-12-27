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


def quadros(d, rgf, b, ref):
    a = f.anexo(d, 1)
    s = f.anexo(d, 14)
    g = f.anexo(rgf, 1)
    rec, emp, pago = f.conta(a)
    liq = f.liquidada(a)

    def ler(c, col):
        return f.cel(a, c, col + ".*")

    def receita(c):
        return [
            ler(c, col)
            for col in ("PREVISÃO INICIAL", "PREVISÃO ATUALIZADA", "Até o Bimestre")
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
    dot = ler("TotalDespesas", "DOTAÇÃO ATUALIZADA")
    fix = ler("TotalDespesas", "DOTAÇÃO INICIAL")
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
        + " O total segue o Anexo 1, inclusive eventuais operações intraorçamentárias.",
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
            else " Divergência com o Anexo 14. Confira os dados."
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
    limites = []
    for titulo, c in [
        (
            "Ensino • MDE",
            "MinimoAnualDasReceitasDeImpostosNaManutencaoEDesenvolvimentoDoEnsinoDemonstrativoSimplificado",
        ),
        (
            "Fundeb • remuneração",
            "MinimoAnualDoFUNDEBNaRemuneracaoDoMagisterioComEducacaoInfantilEnsinoFundamentalEMedioDemonstrativoSimplificado",
        ),
        ("Saúde • ASPS", "AplicacaoTotalDasDespesasComAcoesEServicosPublicosDeSaude"),
    ]:
        minimo = f.cel(s, c, "% Mínimo.*")
        v = f.cel(s, c, "% Aplicado.*")
        status = (
            "Sem apuração"
            if None in (minimo, v)
            else ("Atende" if v >= minimo else "Abaixo do mínimo")
            + (" no período" if b < 6 else " no ano")
        )
        limites.append([titulo, "Mín. " + pct(minimo), pct(v), status])

    def valor(c):
        return f.cel(g, c, "Valor")

    base = valor("ReceitaCorrenteLiquidaAjustada")
    dtp = valor("DespesaComPessoalTotal")
    maximo = valor("LimiteMaximoDespesaComPessoalTotal")
    limite = conf.percentual(maximo, base)
    situacao = "Sem apuração"
    if limite is not None and dtp is not None:
        situacao = "Dentro do limite"
        for nome, c in [
            ("Alerta", "LimiteDeAlerta"),
            ("Prudencial", "LimitePrudencial"),
            ("Acima do máximo", "LimiteMaximo"),
        ]:
            teto = valor(c + "DespesaComPessoalTotal")
            if teto is not None and dtp > teto:
                situacao = nome
    limites.append(
        [
            "Pessoal • Executivo",
            "Máx. " + pct(limite),
            pct(conf.percentual(dtp, base)),
            situacao,
        ]
    )
    nota = (
        "Pisos anuais do município. A apuração parcial não certifica o encerramento. "
        if b < 6
        else "Pisos do município conforme o Anexo 14. "
    )
    nota += (
        f"Pessoal em 12 meses até {ref} • R$ {fmt(dtp)} sobre RCL ajustada de R$ {fmt(base)}."
        if ref
        else "RGF do Executivo indisponível até o período."
    )
    q5 = (
        "Limites e aplicações",
        ["Indicador", "Referência", "Apurado", "Situação"],
        limites,
        nota,
    )
    fiscais = []
    for nome, c in [
        ("Primário • acima da linha", "ResultadoPrimarioAcimaDaLinha"),
        ("Nominal • abaixo da linha", "ResultadoNominalAbaixoDaLinha"),
    ]:
        chave = c + "SemRPPSDemonstrativoSimplificado"
        valor_atual = f.cel(s, chave, "Resultado Apurado.*")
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
    pr, pe = f.proj(rec, b), f.proj(emp, b)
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
            altura = 19 if i == 0 else 23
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
            y -= 13 if i == 0 else 23
        texto(
            31,
            18,
            "Siconfi   /   RREO, anexos 1 e 14   •   RGF, anexo 1 do Executivo   •   Traço indica dado indisponível.",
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
    if not d.empty:
        for mes in sorted(
            set(range(4, b * 2 + 1, 4)) | set(range(6, b * 2 + 1, 6)), reverse=True
        ):
            for freq, tam in [("Q", 4), ("S", 6)]:
                if mes % tam:
                    continue
                g = buscar(ibge, ano, mes // tam, "E", freq)
                if not f.anexo(g, 1).empty:
                    return d, g, f"{mes:02d}/{ano}"
    return d, g, ref


def tela(nome, ibge, ano):
    st.subheader("Relatório gerencial do Executivo")
    st.caption(
        "Orçamento e indicadores municipais consolidados. Pessoal e restos a pagar exclusivos do Executivo. Valores em reais."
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
    ativo = ss.get("resumo_chave") == chave
    if st.button(
        "Atualizar consulta" if ativo else "Consultar dados oficiais", type="primary"
    ):
        with st.spinner("Conferindo orçamento, limites e resultados no Siconfi…"):
            d, g, ref = consultar(ibge, ano, b, ativo)
            if d.empty:
                st.warning(
                    "O Siconfi não retornou o RREO deste período. Escolha um fechamento publicado ou tente novamente."
                )
                ss.pop("resumo_chave", None)
                return
            ss.resumo_quadros = quadros(d, g, b, ref)
            ss.resumo_pdf = pdf(nome, ano, b, ss.resumo_quadros)
            ss.resumo_chave = chave
            st.rerun()
    if not ativo:
        return
    previa.exibir(
        ss.resumo_pdf, f"VS_Executivo_{ibge}_{ano}_{2 * b:02d}.pdf", "Consulta"
    )
    st.caption(
        "Traço indica informação indisponível. Fonte • Siconfi, RREO 1 e 14 e RGF 1."
    )
    for pagina in ss.resumo_quadros:
        for titulo, cols, rows, nota in pagina:
            st.markdown("#### " + titulo)
            st.table(pd.DataFrame(rows, columns=cols), hide_index=True)
            st.write(nota)
