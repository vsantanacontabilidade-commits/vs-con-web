"""Quadro gerencial a partir da planilha de resultados com fórmulas já calculadas."""

import math
import unicodedata
from io import BytesIO
from zipfile import ZipFile

from openpyxl import load_workbook
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from impressao import numero
from marca import LOGO
from tcesp import MESES


def normalizar(t):
    return (
        unicodedata.normalize("NFKD", str(t))
        .encode("ascii", "ignore")
        .decode()
        .strip()
        .lower()
    )


def extrair(data, municipio, ano, mes):
    with ZipFile(BytesIO(data)) as z:
        if sum(u.file_size for u in z.infolist()) > 50000000:
            raise ValueError("Planilha muito grande após descompactação.")
    w = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
    try:
        abas = [
            s
            for s in w
            if normalizar(s.title).removesuffix(" pm") == normalizar(municipio)
        ]
        if len(abas) != 1:
            raise ValueError("Confira se a aba corresponde ao município selecionado.")
        linhas = list(
            abas[0].iter_rows(
                max_row=min(abas[0].max_row or 1500, 1500), max_col=13, values_only=True
            )
        )
        candidatos = [
            i
            for i, r in enumerate(linhas)
            if normalizar(r[1]) == normalizar(MESES[mes - 1])
            and i + 32 < len(linhas)
            and str(ano) in str(linhas[i + 5][5])
            and normalizar(MESES[mes - 1]) in normalizar(linhas[i + 5][5])
        ]
        if len(candidatos) != 1:
            raise ValueError(
                "Quadro mensal não localizado. Confira exercício, mês e cabeçalho da planilha."
            )
        i = candidatos[0]
        d = {
            f"{chr(65 + j)}{n}": v
            for n, row in enumerate(linhas[i : i + 33], 38)
            for j, v in enumerate(row)
        }
    finally:
        w.close()
    if (
        "liquidez projetada" not in normalizar(d["F53"])
        or "antes dos repasses" not in normalizar(d["B61"])
        or d["G40"] != 12 - mes
    ):
        raise ValueError(
            "Use o leiaute de resultados com quatro cenários e projeção antes dos repasses."
        )
    for cols, rows in [
        ("CD", [40, 44, 45, 46, 47, 49, 51, 52, 53, 54, 56, 59, 60, 61, 64, 65, 66]),
        ("GHIJ", range(44, 54)),
        ("G", [59, 60, 61, 64, 65]),
        ("LM", range(46, 51)),
    ]:
        for col in cols:
            for n in rows:
                v = d[col + str(n)]
                if type(v) not in (int, float) or not math.isfinite(v):
                    raise ValueError(
                        "Há valores sem cálculo. Recalcule e salve o arquivo no Excel."
                    )
    for col in "GHIJ":
        v = lambda n: d[col + str(n)]
        if (
            abs(v(44) - sum(v(n) for n in range(45, 49)) - v(49)) > 0.02
            or abs(v(49) + v(50) - v(51) - v(52) - v(53)) > 0.02
        ):
            raise ValueError("Confira os saldos de liquidez e recalcule o arquivo.")
    return d


def gerar(data, municipio, ano, mes):
    d = extrair(data, municipio, ano, mes)
    buf = BytesIO()
    w, h = landscape(A3)
    c = Canvas(buf, pagesize=(w, h))
    c.setTitle(f"Resultados de {municipio} • {mes:02d}/{ano}")
    c.setAuthor("VS Santana Contabilidade")
    navy = "#143451"

    def rect(x, y, a, b, cor, borda=False):
        c.setFillColor(HexColor(cor))
        c.setStrokeColor(HexColor("#A0B6C8"))
        c.setLineWidth(0.45)
        c.rect(x, h - y - b, a, b, fill=1, stroke=int(borda))

    def txt(x, y, s, width, size=10, bold=False, align="left", color=navy):
        s = " ".join(str(s or "").replace("−", "-").split())
        font = "Helvetica-Bold" if bold else "Helvetica"
        size = min(size, width * size / max(1, stringWidth(s, font, size)))
        c.setFillColor(HexColor(color))
        c.setFont(font, size)
        {
            "left": c.drawString,
            "center": c.drawCentredString,
            "right": c.drawRightString,
        }[align](x, h - y, s)

    def faixa(x, y, a, t):
        rect(x, y, a, 22, "#8EAADB")
        txt(x + 7, y + 15, t, a - 14, 11, True)

    def linha(x, y, widths, vals, modo="", percent=False):
        for j, (a, v) in enumerate(zip(widths, vals)):
            cor = {"tit": "#E3EDF7", "total": "#B4C6E7", "final": "#D9E8F2"}.get(
                modo, "#FFFFFF"
            )
            rect(x, y, a, 20, cor, True)
            num = isinstance(v, (float, int))
            if num:
                valor = numero(v * 100 if percent else v) + ("%" if percent else "")
            else:
                valor = v
            centro = modo == "tit" and j
            txt(
                x + a / 2 if centro else x + a - 5 if num else x + 5,
                y + 13.7,
                valor,
                a - 10,
                10 if not centro else 9.3,
                bool(modo),
                "center" if centro else "right" if num else "left",
                "#982D27" if num and v < 0 else navy,
            )
            x += a

    rect(0, 0, w, 6, navy)
    c.drawImage(str(LOGO), 30, h - 68, 81, 49, preserveAspectRatio=True)
    txt(130, 33, "Execução orçamentária e projeção financeira", 710, 21, True)
    txt(130, 55, municipio + " • SP    /    Valores em reais", 710, 12)
    txt(
        w - 29,
        31,
        MESES[mes - 1].capitalize() + " de " + str(ano),
        310,
        16,
        True,
        "right",
    )
    txt(w - 29, 53, "VS CON    /    RELATÓRIO GERENCIAL", 310, 10, True, "right")
    rect(28, 78, w - 56, 27, "#FFF3BA")
    txt(37, 96, "Inflação do período analisado", 200, 11, True)
    txt(228, 96, numero(d["C40"] * 100) + "%", 88, 12, True)
    txt(331, 96, "Taxa aplicada à projeção", 174, 11, True)
    txt(497, 96, numero(d["D40"] * 100) + "%", 70, 12, True)
    txt(682, 96, f"Horizonte da projeção     {int(d['G40'])} meses", 415, 11, True)
    a = [260, 100, 100]
    b = [257, 94, 94, 94, 94]
    x = w - 28 - sum(b)
    faixa(28, 117, sum(a), d["B41"])
    faixa(x, 117, sum(b), "Apuração do resultado financeiro")
    linha(28, 139, a, ["Orçamento e arrecadação", "Geral", "Fonte 01"], "tit")
    linha(
        x,
        139,
        b,
        [d["F43"], "I – Geral", "II – Geral", "III – Tesouro", "IV – Tesouro"],
        "tit",
    )
    for j, n in enumerate([44, 45, 46, 47, 49, 51, 52, 53, 54, 56]):
        linha(
            28,
            159 + 20 * j,
            a,
            [d[l + str(n)] for l in "BCD"],
            "total" if n in (49, 56) else "final" if n in (47, 54) else "",
        )
    for n in range(44, 54):
        linha(
            x,
            159 + 20 * (n - 44),
            b,
            [d[l + str(n)] for l in "FGHIJ"],
            "total" if n in (49, 53) else "",
        )
    for y, n in [(373, 58), (485, 63)]:
        faixa(28, y, sum(a), d[f"B{n}"])
        faixa(x, y, sum(b), d[f"F{n}"])
        linha(28, y + 22, a, ["Composição", "Geral", "Fonte 01"], "tit")
        linha(x, y + 22, [257, 124, 252], ["Indicador", "Valor", "Observação"], "tit")
        for j in range(1, 4):
            i = n + j
            linha(
                28,
                y + 22 + j * 20,
                a,
                [d[l + str(i)] for l in "BCD"],
                "total" if j == 3 else "",
            )
            if i == 66:
                linha(x, y + 22 + j * 20, [633], [d["F66"]], "final")
            else:
                linha(
                    x,
                    y + 22 + j * 20,
                    [257, 124, 252],
                    [d[l + str(i)] for l in "FGI"],
                    "final" if i in (60, 65) else "",
                )
    faixa(28, 601, sum(a), "Base da despesa")
    linha(28, 623, a, ["Execução até " + MESES[mes - 1], "Geral", "FR 01 + 91"], "tit")
    for j, i in enumerate(range(46, 51)):
        linha(
            28,
            643 + j * 20,
            a,
            [d[l + str(i)] for l in "KLM"],
            "final" if i == 50 else "",
            i == 50,
        )
    faixa(x, 601, sum(b), "Critérios de projeção e abrangência")
    from reportlab.lib.utils import simpleSplit

    y = 642
    for i in [68, 69, 70]:
        s = str(d[f"B{i}"] or "").replace("D40", numero(d["D40"] * 100) + "%")
        for parte in simpleSplit(s, "Helvetica", 11, 615):
            txt(x + 6, y, parte, 618, 11)
            y += 14
        y += 7
    rect(28, 767, w - 56, 1, "#8EAADB")
    txt(
        28,
        789,
        "Fonte dos valores e dos cenários  •  Planilha de resultados de "
        + municipio
        + "  /  "
        + f"{mes:02d}/{ano}",
        800,
        10,
    )
    txt(
        28,
        807,
        "Os valores projetados dependem das hipóteses de arrecadação e de empenho. Os totais usam os valores antes do arredondamento.",
        850,
        10,
    )
    txt(w - 28, 800, "VS Santana Contabilidade     •     1", 250, 10, True, "right")
    c.save()
    return buf.getvalue()
