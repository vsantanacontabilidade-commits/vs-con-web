import io
import re
from datetime import datetime
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

import pandas as pd
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import (
    CondPageBreak,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    TableStyle,
)

from fiscal import REL
from marca import LOGO


def numero(x):
    if isinstance(x, str):
        return x
    return "—" if pd.isna(x) else f"{x:,.2f}".translate(str.maketrans(",.", ".,"))


def periodo(p, k):
    if (
        k in ("rec", "des", "emendas", "prec", "pdes", "pfin")
        and "inicio" in p
        and "local" not in p
    ):
        return f"Acumulado de {p['inicio']:02d}/{p['ano']} a {p['fim']:02d}/{p['ano']}"
    if "local" in p:
        if "inicio" in p["local"]:
            return f"Acumulado de {p['local']['inicio']:02d}/{p['ano']} a {p['local']['mes']:02d}/{p['ano']}"
        return f"Acumulado até {p['local']['mes']:02d}/{p['ano']}"
    if k in ("pessoal", "rgf"):
        return (
            f"{p['periodo']}º "
            + ("quadrimestre" if p["freq"] == "Q" else "semestre")
            + f" de {p['ano']}"
        )
    return f"{p['bimestre']}º bimestre de {p['ano']}"


def mes(c, p, k):
    m = re.fullmatch(r"<MR(?:-(\d+))?>", c)
    if not m:
        return c
    fim = (
        p["bimestre"] * 2
        if k not in ("pessoal", "rgf")
        else p["periodo"] * (4 if p["freq"] == "Q" else 6)
    )
    y, n = divmod(p["ano"] * 12 + fim - 1 - int(m[1] or 0), 12)
    return f"{n + 1:02d}/{y}"


def imprimir(p, k, rel):
    ref, nota, blocos = rel
    titulo_relatorio = (
        "Resumo da execução mensal" if k == "aud" and p.get("independente") else REL[k]
    )
    if not blocos:
        raise ValueError("Sem dados")
    buf = io.BytesIO()
    w, h = landscape(A4)
    doc = SimpleDocTemplate(
        buf,
        pagesize=(w, h),
        leftMargin=28,
        rightMargin=28,
        topMargin=105,
        bottomMargin=54,
        title=titulo_relatorio.replace("•","-").replace("·","-"),
        author="VS Santana Contabilidade",
    )
    azul = "#123353"
    verde = "#006959"
    stamp = datetime.now(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y às %H:%M")

    def moldura(c, d):
        c.setFillColor(HexColor(azul))
        c.rect(0, h - 9, w, 9, fill=1, stroke=0)
        c.setFont("Helvetica-Bold", 10)
        c.drawImage(
            str(LOGO), 34, h - 68, width=76, height=44, preserveAspectRatio=True
        )
        c.drawString(122, h - 28, "VS CON    /    GESTÃO FISCAL MUNICIPAL")
        c.drawRightString(
            w - 34, h - 28, p["mun_nome"] + " - SP   |   IBGE " + p["ibge"]
        )
        c.setFont("Helvetica-Bold", 17)
        c.drawString(
            122,
            h - 54,
            "Execução por órgão" if p.get("resumo_orgao") else titulo_relatorio.replace("•","-").replace("·","-"),
        )
        c.setFont("Helvetica", 10)
        c.drawRightString(w - 34, h - 53, periodo(p, k))
        cabecalho = ref.replace("•","-").replace("·","-")
        if p.get("orgao") and ref.startswith("TCE-SP"):
            cabecalho += " - " + p["orgao"]
        if "Consulta parcial" in nota:
            cabecalho += " - PARCIAL"
        c.setFont("Helvetica", min(10, 440 / stringWidth(cabecalho, "Helvetica", 1)))
        c.drawString(122, h - 73, cabecalho)
        c.setFont("Helvetica", 10)
        c.drawRightString(
            w - 34, h - 73, "Orçamentos fiscal e da seguridade social   |   R$ e %"
        )
        c.setStrokeColor(HexColor("#91AABA"))
        c.line(34, h - 86, w - 34, h - 86)
        c.line(34, 42, w - 34, 42)
        c.setFont("Helvetica", 8)
        fonte = "Dados informados" if "Complemento" in nota else "STN / Siconfi"
        if p.get("resumo_orgao"):
            fonte = "Movimentos do órgão - TCE-SP ou dados importados"
        if ref.startswith("Arquivo importado"):
            fonte = "Arquivo importado"
        if ref.startswith("Simulação"):
            fonte = "Premissas indicadas no quadro"
        if ref.startswith(("Lei 4.320", "Emendas impositivas")):
            fonte = "Planilha de conferência importada"
        if ref.startswith("TCE-SP"):
            fonte = "Portal da Transparência Municipal / TCE-SP" + (
                " e Siconfi" if "RREO" in ref else ""
            )
        if "local" in p:
            fonte = p["local"]["origem"] + (
                " e STN / Siconfi"
                if k == "aud" and len(blocos[0][1].columns) > 2
                else ""
            )
        fonte = fonte.replace("•","-").replace("·","-")
        c.drawString(
            34,
            26,
            f"Fonte: {fonte}   |   Relatório de consulta   |   Emitido em {stamp} (Brasília)",
        )
        c.drawRightString(w - 34, 26, f"VS Santana Contabilidade     -     {d.page}")

    def texto(s, size=9, bold=False, cor=azul, align=0):
        return Paragraph(
            escape(str(s).replace("•","-").replace("·","-").replace("−", "-").replace("≥", ">=")),
            ParagraphStyle(
                "t",
                fontName="Helvetica-Bold" if bold else "Helvetica",
                fontSize=size,
                leading=size + 2,
                textColor=HexColor(cor),
                alignment=align,
            ),
        )

    story = [texto(nota), Spacer(1, 8)]
    for nome, t in blocos:
        for start in range(1, len(t.columns), 6):
            z = t.iloc[:, [0, *range(start, min(start + 6, len(t.columns)))]]
            n = len(z.columns) - 1
            size = min(145, 540 / n)
            titulo = texto(
                nome + (f"  -  Parte {1 + start // 6}" if len(t.columns) > 7 else ""),
                10,
                True,
                verde,
            )
            tit_space = Spacer(1, 4)
            story.extend([CondPageBreak(128), Spacer(1, 9), titulo, tit_space])
            rows = [
                [
                    texto(mes(c, p, k), 8, True, "#FFFFFF", 2 if i else 0)
                    for i, c in enumerate(z)
                ]
            ]
            style = [
                ("BACKGROUND", (0, 0), (-1, 0), HexColor(azul)),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [HexColor("#FFFFFF"), HexColor("#F1F5F8")],
                ),
                ("LINEBELOW", (0, 0), (-1, -1), 0.3, HexColor("#CDD9E0")),
            ]
            for i, (label, *vals) in enumerate(z.itertuples(index=False, name=None), 1):
                strong = bool(
                    re.match(
                        "TOTAL|RESULTADO|SUBTOTAL|SALDO FINAL|DESPESA TOTAL",
                        label,
                        re.I,
                    )
                )
                if strong:
                    style.append(("BACKGROUND", (0, i), (-1, i), HexColor("#DCEEE9")))
                row = [texto(label, 8.5, strong)]
                for v in vals:
                    s = numero(v)
                    pt = min(9, (size - 14) / stringWidth(s, "Helvetica-Bold", 1))
                    row.append(texto(s, pt, strong, azul, 2))
                rows.append(row)
            story.append(
                LongTable(
                    rows,
                    colWidths=[w - 68 - n * size] + [size] * n,
                    repeatRows=1,
                    splitInRow=1,
                    style=TableStyle(style),
                )
            )
    doc.build(story, onFirstPage=moldura, onLaterPages=moldura)
    return buf.getvalue()
