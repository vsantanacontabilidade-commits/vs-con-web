"""Controles documentais. Competências e valores não informados ficam em aberto."""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from zipfile import ZipFile
import openpyxl as xl
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.worksheet.datavalidation import DataValidation
import streamlit as st
import pandas as pd
import conferencia as c
import tcesp

PARAM = [
    (
        "base",
        "Receita-base do art. 29-A do exercício anterior",
        "Receita tributária e transferências constitucionais elegíveis, já conferidas.",
    ),
    (
        "pop",
        "População de referência",
        "Informe o número de habitantes usado para o limite.",
    ),
    (
        "loa",
        "Dotação anual da Câmara para repasse",
        "Informe o valor anual conforme a LOA e alterações aplicáveis.",
    ),
    (
        "receita",
        "Receita da Câmara para a folha",
        "Base acumulada do art. 29-A, § 1º. Confira as deduções.",
    ),
    ("folha", "Folha acumulada da Câmara", "Inclua os subsídios dos vereadores."),
    (
        "orc",
        "Base da autorização geral de suplementação",
        "Valor de referência definido pela legislação local.",
    ),
    (
        "taxa",
        "Percentual de suplementação autorizado",
        "Em pontos percentuais. Para dez por cento digite 10.",
    ),
    (
        "confirmado",
        "Registro de créditos completo até o mês?",
        "1 se todos os atos foram conferidos. Caso contrário deixe em branco.",
    ),
    (
        "sim",
        "Nova suplementação a simular",
        "Valor que consumiria a autorização geral da LOA.",
    ),
    (
        "recurso",
        "Recurso disponível para a simulação",
        "Disponibilidade comprovada, líquida de comprometimentos da mesma fonte.",
    ),
    (
        "extra",
        "Créditos extraordinários a deduzir",
        "Para excesso de arrecadação, art. 43, § 4º. Zero somente se conferido.",
    ),
    (
        "usado",
        "Excesso já comprometido",
        "Créditos já financiados pelo excesso sobre a previsão inicial. Evite duplicidade.",
    ),
]
TIPOS = [
    "Suplementar LOA",
    "Suplementar específica",
    "Exceção LOA",
    "Especial",
    "Extraordinário",
    "Transposição",
    "Remanejamento",
    "Transferência",
]
ORIGENS = [
    "Anulação",
    "Superávit financeiro",
    "Excesso de arrecadação",
    "Operação de crédito",
    "Outra",
]
COLS = [
    "Data",
    "Ato",
    "Item",
    "Autorização e artigo",
    "Tipo",
    "Origem",
    "Fonte",
    "Valor",
]
MESES = [
    "Mês",
    "Devido conforme LOA",
    "Repassado bruto",
    "Data de conclusão",
    "Devolvido",
]


def modelo(nome, ano, mes):
    wb = xl.Workbook()
    ws = wb.active
    ws.title = "Parâmetros"
    ws.append(
        [
            "Município",
            nome,
            "Valores acumulados em reais. Preencha somente as células azuis com dados conferidos.",
        ]
    )
    ws.append(["Exercício", ano, "Datas no formato dia/mês/ano. Não insira fórmulas."])
    ws.append(
        [
            "Mês final",
            mes,
            "Campos vazios indicam ausência de informação. Zero exige confirmação.",
        ]
    )
    ws.append(["Indicador", "Valor", "Orientação"])
    for _, rotulo, dica in PARAM:
        ws.append([rotulo, None, dica])
    rep = wb.create_sheet("Duodécimos")
    rep.append(MESES)
    for m in range(1, mes + 1):
        rep.append([m])
    atos = wb.create_sheet("Alterações")
    atos.append(COLS)
    for letra, op in [("E", TIPOS), ("F", ORIGENS)]:
        val = DataValidation(
            type="list", formula1='"' + ",".join(op) + '"', allow_blank=True
        )
        val.showErrorMessage = True
        atos.add_data_validation(val)
        val.add(letra + "2:" + letra + "1001")
    for aba, larguras, topo, fim in [
        (ws, [51, 27, 86], 4, 4 + len(PARAM)),
        (rep, [14, 26, 24, 24, 22], 1, mes + 1),
        (atos, [17, 23, 13, 37, 30, 28, 17, 23], 1, 101),
    ]:
        aba.freeze_panes = f"B{topo+1}"
        aba.sheet_view.showGridLines = False
        for i, width in enumerate(larguras, 1):
            aba.column_dimensions[xl.utils.get_column_letter(i)].width = width
        for row in aba.iter_rows(max_row=fim, max_col=len(larguras)):
            aba.row_dimensions[row[0].row].height = 32
            for cel in row:
                j = cel.column
                azul = cel.row > topo and (
                    aba is atos or aba is rep and j > 1 or aba is ws and j == 2
                )
                cel.font = Font(
                    name="Calibri",
                    size=11,
                    bold=cel.row == topo,
                    color=(
                        "FFFFFF" if cel.row == topo else "00559C" if azul else "153855"
                    ),
                )
                cel.fill = PatternFill(
                    "solid",
                    fgColor=(
                        "123A58" if cel.row == topo else "DDF2FF" if azul else "F4F8FA"
                    ),
                )
                cel.alignment = Alignment(vertical="center", wrap_text=True)
                if azul:
                    cel.number_format = (
                        "dd/mm/yyyy"
                        if (aba is rep and j == 4 or aba is atos and j == 1)
                        else "@" if aba is atos and j != 8 else "#,##0.00"
                    )
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def valor(x):
    if x is None:
        return None
    v = tcesp.centavos(x)
    if v < 0:
        raise ValueError
    return v / 100


def ler(data, nome, ano, mes):
    with ZipFile(BytesIO(data)) as z:
        if sum(i.file_size for i in z.infolist()) > 12000000:
            raise ValueError
    wb = xl.load_workbook(BytesIO(data), read_only=True, keep_links=False)

    def linhas(aba):
        ws = wb[aba]
        if ws.max_row > 3000 or ws.max_column > 12:
            raise ValueError
        rows = list(ws.values)
        if any(str(x).startswith("=") for row in rows for x in row):
            raise ValueError
        return rows

    par = linhas("Parâmetros")
    rep = linhas("Duodécimos")
    atos = linhas("Alterações")
    if (
        [x[1] for x in par[:3]] != [nome, ano, mes]
        or [x[0] for x in par[4:]] != [x[1] for x in PARAM]
        or list(rep[0]) != MESES
        or list(atos[0]) != COLS
    ):
        raise ValueError
    v = {k: valor(row[1]) for (k, _, _), row in zip(PARAM, par[4:])}
    if (
        v["confirmado"] not in (None, 0, 1)
        or v["pop"] is not None
        and (v["pop"] <= 0 or not v["pop"].is_integer())
    ):
        raise ValueError
    if [r[0] for r in rep[1:]] != list(range(1, mes + 1)):
        raise ValueError
    v["repasses"] = []
    for m, d, p, dt, dev in rep[1:]:
        if dt is not None and (not isinstance(dt, date) or p is None):
            raise ValueError
        v["repasses"].append((m, valor(d), valor(p), dt, valor(dev)))
    v["atos"] = []
    vistos = set()
    for row in atos[1:]:
        if all(x is None for x in row):
            continue
        dt, ato, item, lei, tipo, origem, fonte, mont = row
        chave = (str(ato).strip().casefold(), str(item).strip().casefold())
        if (
            any(x is None or not str(x).strip() for x in row)
            or not isinstance(dt, date)
            or dt.year != ano
            or dt.month > mes
            or tipo not in TIPOS
            or origem not in ORIGENS
            or chave in vistos
            or not valor(mont)
        ):
            raise ValueError
        vistos.add(chave)
        v["atos"].append((tipo, origem, str(fonte), valor(mont)))
    wb.close()
    return v


def faixa(n):
    if not n:
        return None
    return next(
        t
        for maximo, t in [
            (100000, 7),
            (300000, 6),
            (500000, 5),
            (3000000, 4.5),
            (8000000, 4),
            (float("inf"), 3.5),
        ]
        if n <= maximo
    )


def dinheiro(v):
    return "—" if v is None else c.numero(v)


def pct(v):
    return "—" if v is None else dinheiro(v) + "%"


def proporcao(base, taxa):
    if base is not None and taxa is not None:
        return float(
            (Decimal(str(base)) * Decimal(str(taxa)) / 100).quantize(
                Decimal(".01"), rounding=ROUND_HALF_UP
            )
        )


def camara(v, ano, mes):
    taxa = faixa(v.get("pop"))
    teto = proporcao(v.get("base"), taxa)
    rep = v.get("repasses") or [(i, None, None, None, None) for i in range(1, mes + 1)]

    def soma(i):
        return c.soma(*(r[i] for r in rep))

    devido, pago, devolvido = map(soma, [1, 2, 4])
    atrasos = [
        str(m)
        for m, _, _, dt, _ in rep
        if dt and dt.toordinal() > date(ano, m, 20).toordinal()
    ]
    faltas = [
        str(m) for m, d, p, dt, _ in rep if d is not None and p is not None and p < d
    ]

    def linha(t, a, b, teto=False):
        delta = c.diferenca(b, a)
        status = (
            "Pendente"
            if delta is None
            else (
                ("Acima do teto" if delta > 0 else "Dentro do teto")
                if teto
                else ("A menor" if delta < 0 else "A maior" if delta > 0 else "Confere")
            )
        )
        return [t, dinheiro(a), dinheiro(b), dinheiro(delta), status]

    rows = [
        linha("LOA × teto de " + pct(taxa), teto, v.get("loa"), True),
        linha("Duodécimo do mês", rep[-1][1], rep[-1][2]),
        linha("Repasse acumulado", devido, pago),
        linha(
            "Folha • " + pct(c.percentual(v.get("folha"), v.get("receita"))),
            proporcao(v.get("receita"), 70),
            v.get("folha"),
            True,
        ),
    ]
    nota = (
        "CF, arts. 29-A e 168. Base anterior R$ "
        + dinheiro(v.get("base"))
        + ". Folha até 70% da receita da Câmara. "
    )
    if v.get("loa") is not None:
        nota += "LOA ÷ 12 de R$ " + dinheiro(v["loa"] / 12) + " como referência. "
    if atrasos:
        nota += "Após o dia 20 nos meses " + ", ".join(atrasos) + ". "
    elif all(r[3] for r in rep):
        nota += "Datas até o dia 20. "
    else:
        nota += "Faltam datas de repasse. "
    if faltas:
        nota += "Repasse insuficiente nos meses " + ", ".join(faltas) + ". "
    if devolvido is not None:
        nota += "Devoluções R$ " + dinheiro(devolvido) + ". "
    if (
        mes == 12
        and devido is not None
        and v.get("loa") is not None
        and devido != v["loa"]
    ):
        nota += "Concilie o total devido com a LOA. "
    if teto is not None and pago is not None and pago > teto:
        nota += "Repasses acima do teto anual. "
    if any(x[-1] == "Pendente" for x in rows):
        nota += "Complemente a LOA, a base anterior e os registros mensais da Câmara."
    return (
        "Câmara • duodécimos e folha",
        ["Controle", "Referência", "Apurado", "Diferença", "Situação"],
        rows,
        nota,
    )


def suplementacao(v, sim=None):
    limite = proporcao(v.get("orc"), v.get("taxa"))
    atos = v.get("atos", [])
    usado = (
        round(sum(x[-1] for x in atos if x[0] == TIPOS[0]), 2)
        if v.get("confirmado") == 1
        else None
    )
    sim = v.get("sim") if sim is None else sim

    def linha(nome, x):
        saldo = c.diferenca(limite, x)
        indice = c.percentual(x, limite)
        situacao = (
            "Pendente"
            if saldo is None
            else (
                "Extrapolado"
                if saldo < 0
                else (
                    "Esgotado"
                    if saldo == 0
                    else (
                        "Acima de 90%"
                        if indice > 90
                        else "Atenção" if indice > 80 else "Disponível"
                    )
                )
            )
        )
        return [
            nome,
            dinheiro(limite),
            dinheiro(x),
            pct(indice),
            dinheiro(saldo),
            situacao,
        ]

    rows = [linha("Atual", usado)]
    if sim is not None:
        rows.append(linha("Com a simulação", c.soma(usado, sim)))
    nota = (
        "Autorização de "
        + pct(v.get("taxa"))
        + " sobre R$ "
        + dinheiro(v.get("orc"))
        + ". "
    )
    if limite is None or usado is None:
        nota += "Informe a base, o limite da LOA e confirme a relação completa dos decretos. "
    else:
        outros = round(sum(x[-1] for x in atos if x[0] != TIPOS[0]), 2)
        nota += (
            "Outros atos R$ "
            + dinheiro(outros)
            + ". Alertas internos acima de 80% e 90%. "
        )
        if c.soma(usado, sim or 0) > limite:
            nota += "Rever autorização legislativa antes da abertura. "
    if sim is not None:
        recurso = v.get("recurso")
        nota += (
            "Confira a disponibilidade da fonte."
            if recurso is None
            else (
                "Recurso informado insuficiente."
                if recurso < sim
                else "Recurso informado cobre a simulação."
            )
        )
    return (
        "Suplementação • autorização geral da LOA",
        ["Cenário", "Limite", "Computado", "Consumo", "Saldo", "Situação"],
        rows,
        nota,
    )


def entrada(nome, ano, mes):
    chave = f"controle_{nome}_{ano}_{mes}"
    with st.popover("Importar controles e simular créditos"):
        st.write(
            "Complete os dados que não constam dos movimentos do TCE-SP. Use a LOA, a LDO, os atos de alteração e os registros de transferências financeiras."
        )
        st.download_button(
            "Baixar modelo de controles",
            modelo(nome, ano, mes),
            f"Controles_{ano}_{mes:02}.xlsx",
            on_click="ignore",
            key=chave + "modelo",
        )
        st.caption(
            "Cada ato deve ter um item por fonte e valor. Indique a lei e o artigo que justificam a classificação. Divida atos mistos sem repetir valores. Os campos azuis aceitam valores, sem fórmulas."
        )
        arq = st.file_uploader(
            "Controles preenchidos", type=["xlsx"], key=chave, max_upload_size=3
        )
        v = {}
        if arq:
            try:
                v = ler(arq.getvalue(), nome, ano, mes)
            except Exception:
                st.error(
                    "Arquivo recusado. Verifique município, período, tipos, datas e duplicidade de ato e item. Use o modelo sem fórmulas."
                )
                return None
            st.caption(f"{len(v['atos'])} itens de alterações registrados.")
            if v["atos"]:
                df = pd.DataFrame(
                    v["atos"], columns=["Tipo", "Origem", "Fonte", "Valor"]
                )
                st.dataframe(
                    df.groupby(["Tipo", "Origem", "Fonte"], as_index=False).Valor.sum(),
                    hide_index=True,
                )
        if st.toggle("Simular suplementação", key=chave + "sim"):
            for k, label in [
                ("orc", "Base da LOA (R$)"),
                ("taxa", "Autorização (%)"),
                ("sim", "Nova suplementação (R$)"),
                ("recurso", "Recurso disponível (R$)"),
            ]:
                v[k] = st.number_input(
                    label, value=v.get(k), min_value=0.0, key=chave + k + str(v.get(k))
                )
            if v.get("confirmado") != 1:
                ja = st.number_input(
                    "Suplementações computáveis já conferidas (R$)",
                    min_value=0.0,
                    value=None,
                    key=chave + "ja",
                )
                if ja is not None:
                    v.update(confirmado=1, atos=[(TIPOS[0], "Informado", "", ja)])
            _, cols, rows, nota = suplementacao(v)
            st.table(pd.DataFrame(rows, columns=cols), hide_index=True)
            st.write(nota)
    return v


def confronto(p, totais, mensais, validos, oficiais):
    nomes = ["Receita arrecadada", "Empenhada", "Liquidada", "Paga"]
    linhas = []
    for nome, of in zip(nomes, oficiais):
        tc = totais.get(nome)
        dif = c.diferenca(tc, of) if nome in validos else None
        linhas.append(
            [
                nome,
                dinheiro(mensais.get(nome)),
                dinheiro(tc),
                dinheiro(of),
                dinheiro(dif),
            ]
        )
    cobertura = [
        p["tcesp"][t].get("competencia", pd.Series(dtype=str)).nunique()
        for t in tcesp.TIPOS
    ]
    nota = f"Até {p['fim']:02d}/{p['ano']} • Receita em {cobertura[0]} de {p['fim']} meses e despesa em {cobertura[1]} de {p['fim']}. "
    if any(n not in validos for n in nomes):
        nota += (
            "Série parcial ou indisponível. Não extrapolar os movimentos incompletos. "
        )
    if any(r[-1] not in ("—", "0,00") for r in linhas):
        nota += (
            "Concilie diferenças por órgão, estornos e operações intraorçamentárias. "
        )
    if (
        not p["tcesp"]["despesas"].empty
        and "ds_fonte_recurso" not in p["tcesp"]["despesas"]
    ):
        nota += "Falta fonte na despesa. Para isolá-la, importe a classificação."
    return (
        "Execução • movimentos do TCE-SP e RREO",
        ["Indicador", "Mês TCE-SP", "Soma recebida", "RREO acumulado", "Diferença"],
        linhas,
        nota,
    )


def excesso(v, prevista, projetada):
    tendencia = c.diferenca(projetada, prevista)
    livre = c.diferenca(tendencia, v.get("extra"), v.get("usado"))
    nota = "Lei 4.320/64, art. 43. Tendência sobre a previsão inicial. Conferir vínculos por fonte e créditos já abertos antes de usar eventual excesso."
    if tendencia is not None:
        nota += (
            " Excesso projetado."
            if tendencia > 0
            else (
                " Frustração projetada."
                if tendencia < 0
                else " Projeção igual à previsão."
            )
        )
    if livre is None:
        nota += " Faltam dados para confirmar o saldo."
    return (
        "Excesso ou frustração • estimativa anual",
        [
            "Previsão inicial",
            "Estimativa",
            "Diferença",
            "Extraordinários",
            "Comprometido",
            "Saldo estimado",
        ],
        [
            [
                dinheiro(x)
                for x in (
                    prevista,
                    projetada,
                    tendencia,
                    v.get("extra"),
                    v.get("usado"),
                    livre,
                )
            ]
        ],
        nota,
    )
