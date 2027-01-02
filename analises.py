"""Quadros gerenciais. Valores ausentes permanecem sem apuração."""

from decimal import Decimal, ROUND_HALF_UP
from datetime import date
import calendar
import pandas as pd
import requests
import streamlit as st
import apuracao as ap
import conferencia as c
import fiscal as f
import fontes_recurso as fr
import orcamento as orc
import tcesp


def fmt(v):
    return "—" if v is None else c.numero(v)


def taxa_ipca(ipca):
    return 3.0 if ipca is None or 1.5 <= ipca <= 4.5 else 1.5 if ipca < 1.5 else 4.5


@st.cache_data(ttl=21600, show_spinner=False)
def ipca_periodo(ano, mes):
    fim = date(ano, mes, calendar.monthrange(ano, mes)[1])
    try:
        r = requests.get(
            "https://api.bcb.gov.br/dados/serie/bcdata.sgs.13522/dados",
            params={
                "formato": "json",
                "dataInicial": fim.strftime("01/%m/%Y"),
                "dataFinal": fim.strftime("%d/%m/%Y"),
            },
            timeout=4,
        )
        r.raise_for_status()
        return float(r.json()[-1]["valor"])
    except (requests.RequestException, ValueError, IndexError, KeyError, TypeError):
        return None


def anual(v, mes, taxa):
    if v is None or mes == 12:
        return v
    x = Decimal(str(v))
    return float(
        (x + x / mes * (12 - mes) * (1 + Decimal(str(taxa)) / 100)).quantize(
            Decimal(".01"), rounding=ROUND_HALF_UP
        )
    )


def diferencas(real, prev, proj, fim, meta):
    base = (
        meta
        if meta is not None
        else round(prev * fim / 12, 2) if prev is not None else None
    )
    linhas = []
    for periodo, v, b in [
        ("Até o mês" if meta is not None else "Até o mês • proporcional", real, base),
        ("Até 31/12", proj, prev),
    ]:
        dif = f.calc(v, b)
        linhas.append(
            [
                periodo,
                fmt(v),
                fmt(b),
                fmt(dif),
                (
                    "Pendente"
                    if dif is None
                    else (
                        "Excesso"
                        if dif > 0
                        else "Frustração" if dif < 0 else "Na previsão"
                    )
                ),
            ]
        )
    return (
        "Excesso ou frustração de receita",
        ["Período", "Receita", "Previsão", "Diferença", "Situação"],
        linhas,
        (
            "Meta acumulada informada."
            if meta is not None
            else "Estimativa proporcional da previsão atualizada. Informe a meta acumulada para considerar a sazonalidade."
        )
        + " Receita menos previsão. A estimativa não autoriza a abertura de créditos.",
    )


def parametros(p):
    chave = str((p["ibge"], p["ano"], p["fim"], p.get("orgao"), p.get("filtro_fonte")))
    with st.popover("Premissas da receita"):
        ipca = ipca_periodo(p["ano"], p["fim"]) if p["fim"] < 12 else None
        if p["fim"] < 12:
            ipca = st.number_input(
                "IPCA em 12 meses (%)", value=ipca, key="ip" + chave, format="%.2f"
            )
            st.caption(
                ("Sem IPCA publicado ou disponível. " if ipca is None else "")
                + f"Taxa do cenário sobre os meses restantes • {fmt(taxa_ipca(ipca))}%."
            )
        meta = st.number_input(
            "Meta de arrecadação acumulada (R$)",
            value=None,
            key="meta" + chave,
            format="%.2f",
        )
    return taxa_ipca(ipca), meta


def memoria_fiscal(d, saldos):
    componentes = ap.componentes_resultados(d)
    chaves = [
        [
            "Receitas primárias sem RPPS",
            "Despesas primárias pagas sem RPPS",
            "RPP primários pagos sem RPPS",
            "RPNP primários pagos sem RPPS",
        ],
        ["DCL inicial sem RPPS", "DCL final sem RPPS"],
    ]
    rows = []
    for nome, dados, campos in zip(["Primário", "Nominal"], componentes, chaves):
        fonte = "Anexo 6"
        if None in dados:
            locais = [saldos.get(k) for k in campos]
            if None not in locais or all(x is None for x in dados):
                dados = locais
                fonte = "Rubricas"
        labels = (
            [
                "Receita primária",
                "(-) Despesa primária paga",
                "(-) RP processados pagos",
                "(-) RP não processados pagos",
            ]
            if nome == "Primário"
            else ["DCL inicial", "(-) DCL final"]
        )
        for label, v in zip(labels, dados):
            rows.append([nome, label, fmt(v), fonte if v is not None else "Sem dado"])
        rows.append(
            [
                nome,
                "(=) Resultado " + nome.lower(),
                fmt(c.diferenca(*dados)),
                fonte if None not in dados else "Incompleto",
            ]
        )
    return (
        "Memória dos resultados sem RPPS",
        ["Resultado", "Componente", "Valor (R$)", "Origem"],
        rows,
        "Primário acima da linha. Nominal abaixo da linha. O Anexo 14 pode trazer o resultado sem as parcelas.",
    )


def rcl(d, ano, mes):
    a = f.anexo(d, 3)
    vals = []
    for i in reversed(range(12)):
        y, m = divmod(ano * 12 + mes - 1 - i, 12)
        vals.append(
            (
                f"{m+1:02d}/{y}",
                f.cel(a, "RREO3ReceitaCorrenteLiquida", f"<MR-{i}>" if i else "<MR>"),
            )
        )
    total = c.soma(*(v for _, v in vals))
    oficial = f.cel(a, "RREO3ReceitaCorrenteLiquida", "TOTAL .*")
    nota = "Soma das receitas correntes líquidas mensais do Anexo 3. Para pessoal, use a RCL ajustada do RGF."
    if total is None:
        nota += " Série incompleta. O total declarado é apresentado separadamente."
    elif oficial is not None and f.calc(total, oficial):
        nota += " Divergência com a soma mensal. Conferir o Anexo 3."
    rows = [
        [vals[i][0], fmt(vals[i][1]), vals[i + 6][0], fmt(vals[i + 6][1])]
        for i in range(6)
    ]
    rows.append(["Soma dos 12 meses", fmt(total), "Total declarado", fmt(oficial)])
    return (
        "Receita corrente líquida • 12 meses",
        ["Mês", "RCL mensal", "Competência", "RCL do mês"],
        rows,
        nota,
    )


def filtrar(p, k):
    if p.get("inicio", 1) != 1:
        return None
    df = p.get("quadros", {}).get(k)
    if df is None:
        return None
    if p.get("orgao"):
        df = df[df["Órgão"].eq(p["orgao"])]
    if p.get("filtro_fonte"):
        campo, cod = p["filtro_fonte"]
        df = df[df[campo].eq(cod)]
    return df if len(df) else None


def soma_cent(df, col):
    if not df.empty and col in df and df[col].notna().all():
        return int(df[col].sum()) / 100


def por_grupo(p, k, etapas):
    tabela = filtrar(p, k)
    receita = k == "rec"
    campo = "Fonte de recurso"
    nomes = orc.CAMPOS[k]
    if tabela is not None:
        tab = tabela.copy()
        fonte = tab.get(campo, pd.Series("", index=tab.index))
        codigo = tab["Código"]
        origem = "Planilha acumulada"
    else:
        tab = tcesp.movimentos(p, "receitas" if receita else "despesas").copy()
        fonte = fr.codigos(tab, fr.CAMPOS[campo])
        if p.get("filtro_fonte"):
            filtro, valor = p["filtro_fonte"]
            selecionada = fr.codigos(tab, fr.CAMPOS[filtro])
            tab = tab.loc[selecionada.eq(valor)].copy()
            fonte = fr.codigos(tab, fr.CAMPOS[campo])
        # O elemento isolado (ex. 30) não identifica a categoria econômica.
        codigo = pd.Series("", index=tab.index, dtype=str)
        campos = (["natureza_receita","cd_natureza_receita","ds_alinea"] if receita
                  else ["natureza_despesa","cd_natureza_despesa","ds_categoria_economica","ds_elemento_despesa"])
        for chave in campos:
            if chave not in tab:
                continue
            raw = tab[chave].fillna("").astype(str).str.strip()
            cod = raw.str.extract(r"^(\d[\d.]*)", expand=False).fillna("").str.replace(".","",regex=False)
            if chave in ("ds_elemento_despesa","ds_alinea"):
                cod = cod.where(cod.str.len() >= (6 if not receita else 8),"")
            if chave=="ds_categoria_economica":
                cod = cod.mask(raw.str.contains(r"(?i)\bcorrentes?\b"),"3").mask(raw.str.contains(r"(?i)\bcapital\b"),"4")
            codigo = codigo.where(codigo.ne(""),cod)
        origem = f"Movimentos recebidos de {tab.competencia.nunique() if len(tab) else 0} de {p['fim']-p.get('inicio',1)+1} meses"
        if not receita and len(tab):
            tab = etapas(tab)
            if tab.etapa.isna().any():
                origem += " • eventos sem classificação excluídos"
    if not len(tab):
        return [], []
    # Não substituir uma classificação local por estimativa nacional.
    local = fonte
    local = local.fillna("").astype(str).str.strip().str.zfill(2).where(
        local.fillna("").astype(str).str.strip().str.fullmatch(r"[0-9]{1,2}"), ""
    )
    if local.eq("").all() and not p.get("filtro_fonte"):
        stn = tab.get("Fonte STN") if tabela is not None else fr.codigos(tab, "fonte_stn")
        if stn is not None:
            grupos = stn.map(fr.codigo_msc).str[:4].map(fr.MAPA_ESTIMADO)
            if grupos.notna().any():
                local = ("Est. " + grupos).fillna("Sem mapa")
                origem += " • agrupamento estimado pela STN, conferir no Audesp"
    tab["_fonte"] = local.replace("", "Sem fonte identificada")
    tab["_cat"] = (
        codigo.fillna("")
        .astype(str)
        .str.strip()
        .str[0]
        .map(
            {"1": "Correntes", "2": "De capital", "7": "Correntes", "8": "De capital"}
            if receita
            else {"3": "Correntes", "4": "De capital"}
        )
        .fillna("Outras ou sem código")
    )

    def linha(rotulo, df):
        if tabela is not None:
            valores = [
                soma_cent(df, nomes[i])
                for i in ([0, 1, 3] if receita else [0, 1, 3, 4, 5])
            ]
        elif receita:
            valores = [None, None, soma_cent(df, "centavos")]
        else:
            valores = [None, None] + [
                soma_cent(df[df.etapa.eq(x)], "valor")
                for x in ("Empenhada", "Liquidada", "Paga")
            ]
        return [rotulo, *map(fmt, valores)]

    def grupo(col):
        return [linha(str(n), g) for n, g in tab.groupby(col)] + [
            linha("Total recebido", tab)
        ]

    cols = ["Inicial", "Atualizada"] + (
        ["Arrecadada"] if receita else ["Empenhada", "Liquidada", "Paga"]
    )
    nome = "Receitas" if receita else "Despesas"
    nota = (
        origem
        + ". Traço indica valor ausente. Para complementar, importe o modelo de conferência com as fontes e os códigos de natureza."
    )
    return (nome + " por fonte", [campo, *cols], grupo("_fonte"), nota), (
        nome + " por categoria",
        ["Categoria", *cols],
        grupo("_cat"),
        nota,
    )


def emendas(p):
    df = filtrar(p, "emendas")
    rows = []
    if df is not None:
        for (id_, autor, fonte, stn), g in df.groupby(
            ["Emenda", "Autor", "Fonte de recurso", "Fonte STN"], dropna=False
        ):
            rows.append(
                [
                    str(id_),
                    str(autor),
                    fonte or stn,
                    *[fmt(soma_cent(g, x)) for x in orc.EMENDA],
                ]
            )
        rows.append(["Total", "", "", *[fmt(soma_cent(df, x)) for x in orc.EMENDA]])
    return (
        "Emendas impositivas",
        ["Emenda", "Autor", "Fonte", "Empenhado", "Liquidado", "Pago"],
        rows or [["Pendente"] + ["—"] * 5],
        (
            "Movimentos por autor e fonte. Confira o processo e o beneficiário no relatório detalhado."
            if rows
            else "Use o modelo de conferência, aba Emendas, com um ID por movimento desde janeiro. Sem registro não há apuração."
        ),
    )


def creditos(v):
    rows = []
    for tipo, origem, fonte, mont in v.get("atos", []):
        rows.append([tipo, origem, fonte, fmt(mont)])
    if rows:
        rows.append(
            ["Total dos atos", "", "", fmt(c.soma(*(a[-1] for a in v["atos"])))]
        )
    return (
        "Créditos adicionais e demais alterações",
        ["Tipo", "Origem", "Fonte", "Valor"],
        rows or [["Pendente", "—", "—", "—"]],
        (
            "Atos conferidos. Só a parcela sujeita à autorização geral consome o limite da LOA."
            if v.get("confirmado") == 1 and rows
            else "Relação incompleta. Importe os atos e confira a lei autorizadora e o recurso disponível."
        ),
    )


def receita_projetada(linhas, fim, taxa, historico=None):
    rows = []
    for nome, valor in linhas:
        if historico is not None:
            if nome != "Total":
                continue
            futuro = ap.projetar(valor, historico[1], historico[0], fim)
        else:
            futuro = valor if fim == 12 else None
        adicional = f.calc(futuro, valor)
        rows.append([nome, fmt(valor), str(12 - fim), fmt(adicional), fmt(futuro)])
    nota = (
        (
            "Acumulado + mesmos meses do ano anterior corrigidos em "
            + fmt(historico[0])
            + "%."
            if historico
            else "Projeção pendente. Faltam os mesmos meses do ano anterior."
        )
        if fim < 12
        else "Exercício encerrado. Valores realizados."
    )
    return (
        "Receita até 31/12",
        ["Categoria", "Arrecadada", "Meses restantes", "A arrecadar", "Total anual"],
        rows,
        nota,
    )


def sintese(paginas):
    resumo = []
    controles = []
    avisos = []
    for pagina in paginas:
        for t, cols, rows, nota in pagina:
            if (
                t.startswith(
                    (
                        "Divergências entre MSC e RREO",
                        "Resultados da Execução",
                        "Resultados fiscais",
                        "Excesso ou frustração de receita",
                        "Projeções para",
                        "Encerramento em",
                        "Saldos do recorte",
                        "Pessoal do Legislativo",
                        "Limites e aplicações",
                        "Município • resultados fiscais",
                        "Referência fiscal",
                    )
                )
                or cols[0] == "Execução"
            ):
                resumo.append((t, cols, rows, nota))
            elif t.startswith("Câmara •"):
                controles.extend(
                    [
                        [
                            r[0]
                            .replace("LOA × teto de —", "LOA e teto anual")
                            .replace("Folha • —", "Folha da Câmara"),
                            r[2],
                            r[1],
                            r[-1],
                        ]
                        for r in rows
                    ]
                )
                if "Após o dia" in nota or "insuficiente" in nota:
                    avisos.append(nota)
            elif t.startswith("Suplementação"):
                controles.append(["Suplementação", rows[0][2], rows[0][1], rows[0][-1]])
            elif t.startswith("Créditos adicionais"):
                controles.append(
                    [
                        "Alterações registradas",
                        rows[-1][-1],
                        "—",
                        "Conferir" if "incompleta" in nota else "Conferidas",
                    ]
                )
            elif t.startswith("Emendas impositivas"):
                controles.append(
                    [
                        "Emendas • pago / empenhado",
                        rows[-1][-1],
                        rows[-1][-3],
                        "Pendente" if rows[-1][0] == "Pendente" else "Informado",
                    ]
                )
            elif t.startswith("Execução • movimentos"):
                for r in rows:
                    if r[-1] not in ("—", "0,00"):
                        avisos.append(
                            f"{r[0]} • diferença TCE-SP menos RREO de R$ {r[-1]}."
                        )
                if "parcial" in nota:
                    avisos.append("TCE-SP com meses pendentes.")
    resumo.sort(key=lambda q: q[0].startswith("Limites e aplicações"))
    if controles or avisos:
        resumo.append(
            (
                "Controles e pendências",
                ["Controle", "Apurado", "Referência", "Situação"],
                controles or [["Conferência", "—", "—", "Revisar"]],
                " ".join(avisos)
                or "Confira as fontes e os atos no relatório completo.",
            )
        )
    return resumo or paginas[0]


def aplicacoes(limites, saldos, ano):
    rows = []
    for nome, base, uso, referencia, indice, status in limites[2]:
        eq = "—"
        if "—" not in (base, uso, indice):
            eq = f"{uso} ÷ {base} × 100"
        elif indice != "—":
            eq = "Percentual declarado"
        rows.append([nome, eq, indice, referencia, status])
    if ano >= 2026:
        dados = ap.calcular(saldos, ano).get("ETI • Fundeb")
        if dados:
            base, uso, _, piso = dados
            meta = round(base * piso / 100, 2) if base is not None else None
            perc = c.percentual(uso, meta)
            rows.append(
                [
                    "ETI • execução da meta",
                    f"{fmt(uso)} ÷ {fmt(meta)} × 100" if perc is not None else "—",
                    fmt(perc) + "%" if perc is not None else "—",
                    "100% da meta",
                    (
                        "Pendente"
                        if perc is None
                        else "Meta atingida" if perc >= 100 else "A completar"
                    ),
                ]
            )
    return (
        "Memória dos percentuais",
        ["Indicador", "Cálculo", "Apurado", "Referência", "Situação"],
        rows,
        "ETI compara despesa elegível com o Fundeb e, separadamente, com o valor da meta. Pessoal usa 12 meses e a RCL ajustada do Poder. Confira as competências do RGF.",
    )


def metodologia():
    return (
        "Como os indicadores são calculados",
        ["Análise", "Método"],
        [
            [
                "Receita",
                "Realizado menos meta acumulada. No ano, projeção menos previsão atualizada.",
            ],
            [
                "Projeção",
                "Só a receita futura recebe correção. IPCA abaixo de 1,5% usa 1,5%, acima de 4,5% usa 4,5%, demais casos usam 3%.",
            ],
            [
                "Receita projetada",
                "Acumulado + receita dos meses em aberto do ano anterior corrigida. Sem histórico, a projeção fica pendente.",
            ],
            [
                "Cenários de despesa",
                "Some aos empenhos o saldo integral da dotação ou a média mensal empenhada multiplicada pelos meses restantes.",
            ],
            [
                "Despesa",
                "Dotação atualizada menos empenhos. A liquidar = empenhos menos liquidações. A pagar = liquidações menos pagamentos.",
            ],
            [
                "Orçamento",
                "Receita arrecadada menos empenhos e, em separado, menos liquidações. O fluxo de caixa usa pagamentos.",
            ],
            [
                "Primário e nominal",
                "Primário exclui RPPS e inclui RP pagos. Nominal abaixo da linha = DCL inicial menos final.",
            ],
            [
                "Pessoal",
                "Despesa total de pessoal em 12 meses sobre a RCL ajustada para pessoal no mesmo período.",
            ],
            [
                "Ensino e saúde",
                "Despesas elegíveis líquidas sobre impostos e transferências da respectiva base, após ajustes.",
            ],
            [
                "Fundeb",
                "Aplicação sobre receitas do fundo com rendimentos. A remuneração considera a base sem VAAR.",
            ],
            [
                "ETI",
                "Despesa elegível sobre Fundeb e sobre o valor correspondente à meta de 4% em 2026.",
            ],
            [
                "Créditos",
                "Autorização da LOA menos créditos que consomem o limite. As demais alterações ficam separadas.",
            ],
            [
                "Emendas",
                "Somam-se os movimentos de cada emenda por fonte sem somar empenhos, liquidações e pagamentos entre si.",
            ],
            [
                "Restos a pagar",
                "Inscritos menos pagamentos e cancelamentos. A conciliação aponta diferenças no saldo informado.",
            ],
        ],
        "Indicadores de acompanhamento. O traço representa informação indisponível, sem substituição por zero.",
    )
