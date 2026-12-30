"""Versão para conferência das tabelas do MDF mantidas em planilha.py."""

from io import BytesIO

from openpyxl import load_workbook
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from impressao import numero, periodo
from marca import LOGO

# Linha inicial, última linha do cabeçalho e última linha da seção.
SECOES = {
    1: [(10, 12, 91), (92, 95, 120), (126, 128, 192), (193, 195, 205)],
    3: [(10, 12, 47)],
    6: [
        (10, 14, 58),
        (59, 63, 88),
        (89, 90, 100),
        (101, 105, 115),
        (116, 117, 119),
        (120, 122, 132),
        (133, 134, 138),
    ],
    7: [(10, 15, 22)],
    8: [
        (10, 13, 35),
        (36, 38, 58),
        (59, 59, 65),
        (66, 68, 85),
        (86, 88, 98),
        (99, 100, 105),
        (106, 107, 108),
        (109, 110, 113),
        (114, 116, 126),
        (127, 129, 135),
        (136, 137, 145),
        (146, 147, 149),
        (150, 152, 158),
        (159, 161, 174),
        (175, 177, 187),
        (188, 190, 200),
        (201, 202, 209),
    ],
    12: [
        (10, 13, 27),
        (28, 29, 52),
        (53, 54, 65),
        (66, 68, 73),
        (74, 77, 87),
        (88, 90, 95),
        (96, 99, 108),
        (109, 110, 133),
        (134, 135, 143),
    ],
    0: [(11, 17, 36), (37, 37, 47)],
}


def gerar(arquivo, p, k, poder):
    wb = load_workbook(BytesIO(arquivo), data_only=True)
    s = wb.worksheets[0]
    n = 0 if k == "pessoal" else int(s.title.split()[1])
    ncols = {0: 15, 1: 12, 3: 15, 6: 8, 7: 13, 8: 11, 12: 15}[n]
    buf = BytesIO()
    w, h = landscape(A3)
    pdf = Canvas(buf, pagesize=(w, h))
    titulo = s["A6" if n == 0 else "A5"].value
    pdf.setTitle(titulo)
    pdf.setAuthor("VS Santana Contabilidade")
    azul = "#143451"

    def texto(x, y, t, tam=10, fonte="Helvetica", align="left"):
        pdf.setFillColor(HexColor(azul))
        pdf.setFont(fonte, tam)
        {
            "left": pdf.drawString,
            "right": pdf.drawRightString,
            "center": pdf.drawCentredString,
        }[align](x, h - y, t)

    def pagina():
        pdf.drawImage(str(LOGO), 27, h - 66, 77, 45, preserveAspectRatio=True)
        texto(
            w / 2,
            24,
            p["mun_nome"] + " - SP" + ("  -  " + s["A4"].value if n == 0 else ""),
            11,
            "Helvetica-Bold",
            "center",
        )
        texto(w / 2, 40, s["A5" if n == 0 else "A4"].value, 10, "Helvetica", "center")
        texto(w / 2, 59, titulo, 13, "Helvetica-Bold", "center")
        texto(
            w / 2,
            75,
            "ORÇAMENTOS FISCAL E DA SEGURIDADE SOCIAL   /   " + periodo(p, k),
            10,
            "Helvetica",
            "center",
        )
        texto(26, 91, s["A10" if n == 0 else "A9"].value.strip(), 9)
        texto(w - 26, 91, "MDF 15   -   R$ e %", 9, "Helvetica-Bold", "right")
        fonte = "Valores informados" if n in (8, 12) else "Siconfi / STN"
        texto(
            26,
            h - 21,
            fonte
            + "    -    Cópia para conferência. Campos em branco indicam ausência de dado ou de correspondência no modelo.",
            9,
        )
        texto(
            w - 26,
            h - 21,
            f"VS Santana Contabilidade    /    {pdf.getPageNumber()}",
            9,
            "Helvetica-Bold",
            "right",
        )
        return 99

    area = w - 52
    primeira = {0: 267, 3: 263, 7: 226, 12: 164, 1: 322, 8: 356, 6: 411}[n]
    larg = [primeira] + [(area - primeira) / (ncols - 1)] * (ncols - 1)
    merges = {
        (r.min_row, r.min_col): (r.max_row, r.max_col) for r in s.merged_cells.ranges
    }

    def bloco(inicio, fim, header):
        alturas = {i: 15 for i in range(inicio, fim + 1)}
        items = []
        for i in range(inicio, fim + 1):
            for j in range(1, ncols + 1):
                cel = s.cell(i, j)
                if type(cel).__name__ == "MergedCell":
                    continue
                a, b = merges.get((i, j), (i, j))
                a = min(a, fim)
                b = min(b, ncols)
                v = cel.value
                num = isinstance(v, (int, float))
                t = numero(v) if num else " ".join(str(v or "").split())
                t = t.replace("<Exercício Anterior>", str(p["ano"] - 1)).replace(
                    "<Exercício>", str(p["ano"])
                )
                largura = sum(larg[j - 1 : b])
                font = "Helvetica-Bold" if header or cel.font.bold else "Helvetica"
                size = 8.7 if header else 9.1
                if num:
                    size = min(size, (largura - 6) / stringWidth(t, font, 1))
                linhas = [t] if num else simpleSplit(t, font, size, largura - 7)
                if a == i:
                    alturas[i] = max(alturas[i], len(linhas) * (size + 1) + 5)
                items.append(
                    (i, j, a, b, linhas, largura, font, size, num, cel.fill.patternType)
                )
        for i, j, a, b, linhas, largura, font, size, num, fill in items:
            alturas[a] += max(
                0,
                len(linhas) * (size + 1) + 5 - sum(alturas[z] for z in range(i, a + 1)),
            )

        def desenhar(y):
            for i, j, a, b, linhas, largura, font, size, num, fill in items:
                x = 26 + sum(larg[: j - 1])
                top = y + sum(alturas[z] for z in range(inicio, i))
                alt = sum(alturas[z] for z in range(i, a + 1))
                pdf.setLineWidth(0.35)
                pdf.setStrokeColor(HexColor("#738597"))
                pdf.setFillColor(
                    HexColor(
                        "#DCE6EF"
                        if header
                        else "#E6EBF0"
                        if fill == "solid"
                        else "#FFFFFF"
                    )
                )
                pdf.rect(x, h - top - alt, largura, alt, stroke=1, fill=1)
                align = "right" if num else "center" if header or j > 1 else "left"
                for l, line in enumerate(linhas):
                    texto(
                        x
                        + (
                            {"right": largura - 3, "center": largura / 2, "left": 4}[
                                align
                            ]
                        ),
                        top
                        + (alt - len(linhas) * (size + 1)) / 2
                        + size
                        + l * (size + 1),
                        line,
                        size,
                        font,
                        align,
                    )
            return y + sum(alturas.values())

        return sum(alturas.values()), desenhar

    y = pagina()
    for inicio, cab, fim in SECOES[n]:
        tam, head = bloco(inicio, cab, True)
        linhas = []
        i = cab + 1
        while i <= fim:
            a = max([i] + [v[0] for key, v in merges.items() if key[0] == i])
            a = min(a, fim)
            if any(
                s.cell(z, j).value is not None
                for z in range(i, a + 1)
                for j in range(1, ncols + 1)
            ):
                linhas.append(bloco(i, a, False))
            i = a + 1
        if y + tam + sum(x[0] for x in linhas[:2]) > h - 36:
            pdf.showPage()
            y = pagina()
        y = head(y)
        for altura, draw in linhas:
            if y + altura > h - 36:
                pdf.showPage()
                y = head(pagina())
            y = draw(y)
        y += 7
    if "Conferir" in wb:
        pdf.showPage()
        y = pagina()
        for i, row in enumerate(wb["Conferir"].values):
            if y > h - 58:
                pdf.showPage()
                y = pagina()
            if y == 99:
                texto(
                    26,
                    y + 16,
                    "Conferência - dados sem correspondência única no anexo",
                    11,
                    "Helvetica-Bold",
                )
                y += 36
            for x, v, lim in zip([26, 605, 1040], row, [570, 420, 112]):
                t = numero(v) if isinstance(v, (float, int)) else str(v)
                texto(x, y, t, min(9, lim / max(1, stringWidth(t, "Helvetica", 1))))
            y += 15
    pdf.save()
    return buf.getvalue()
