"""Quadros municipais das tabelas 8.3 e 12.2 do MDF 15, STN, setembro de 2026."""

import io
import json
import math
import zipfile
from pathlib import Path

import openpyxl as xl
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill

from marca import marcar_planilha

LINHAS = json.loads(Path(__file__).with_name("linhas.json").read_text(encoding="utf8"))
REC = "Previsão atualizada|Realizadas até o bimestre"
DES = "Dotação atualizada|Empenhadas|Liquidadas|Pagas|RPNP inscritos"
IND = "Exigido|Aplicado|Após deduções|% aplicado"
SAU = "Dotação inicial|Dotação atualizada|Empenhadas|% emp.|Liquidadas|% liq.|Pagas|% pag.|RPNP"
IMP = "Previsão inicial|Previsão atualizada|Realizadas|% realizado"
LIM = "Inicial|Empenhadas|Liquidadas|Pagas|Final"
GRUPOS = {
    8: [
        (11, 14, 33, "BG", REC),
        (36, 39, 57, "BG", REC),
        (59, 60, 64, "B", "Valor"),
        (66, 69, 84, "BDFHJ", DES),
        (
            86,
            89,
            98,
            "BDFHJK",
            "Empenhadas|Liquidadas|Pagas|RPNP|RPNP sem caixa|Excede receita",
        ),
        (99, 102, 103, "BEHJ", IND),
        (99, 104, 104, "BEHJ", IND),
        (99, 105, 105, "BEHJ", IND),
        (
            106,
            108,
            108,
            "BDFHJ",
            "Máximo|Não aplicado|Ajustado|Excedente|% não aplicado",
        ),
        (
            109,
            111,
            111,
            "BDFHJK",
            "Permitido anterior|Não aplicado anterior|Até 1º quadr.|Após 1º quadr.|Não aplicado|Permitido não aplicado",
        ),
        (114, 117, 124, "BDFHJ", DES),
        (127, 130, 134, "BDFHJ", DES),
        (136, 138, 144, "I", "Valor"),
        (146, 148, 148, "DHJ", "Exigido|Aplicado|% aplicado"),
        (
            150,
            153,
            156,
            "BDFHJ",
            "Saldo inicial|Liquidados|Pagos|Cancelados|Saldo final",
        ),
        (159, 162, 174, "BG", REC),
        (175, 178, 187, "BDFHJ", DES),
        (188, 191, 200, "BDFHJ", DES),
        (201, 203, 209, "BG", "Fundeb|Salário-educação"),
    ],
    12: [
        (10, 14, 27, "GIKN", IMP),
        (28, 30, 52, "GHIJKLMNO", SAU),
        (53, 55, 64, "JLN", "Empenhadas|Liquidadas|Pagas"),
        (66, 69, 72, "IKLMN", LIM),
        (
            76,
            78,
            82,
            "BDEFGHIJLN",
            "Mínimo|Aplicado|Excedente|RP|Sem caixa|No limite|Pagos|A pagar|Cancelados|Diferença",
        ),
        (74, 84, 86, "N", "Valor"),
        (88, 91, 94, "IKLMN", LIM),
        (96, 100, 106, "GIKN", IMP),
        (109, 111, 133, "GHIJKLMNO", SAU),
        (134, 136, 143, "GHIJKLMNO", SAU),
    ],
}


def grupos(a):
    rot = LINHAS[str(a)]
    for h, i, j, cols, n in GRUPOS[a]:
        yield (
            rot[str(h)],
            {k: rot[str(k)] for k in range(i, j + 1) if str(k) in rot},
            cols,
            n.split("|"),
        )


def modelo(a, contexto):
    w = xl.Workbook()
    s = w.active
    s.title = f"Anexo {a}"
    s["A1"] = "VS Con • RREO • " + contexto
    s["A2"] = (
        "Informe apenas valores publicados. Percentuais em pontos (ex. 4,25). Vazio = indisponível."
    )
    s.column_dimensions["A"].width = 76
    s.freeze_panes = "B4"
    for titulo, linhas, cols, nomes in grupos(a):
        h = min(linhas) - 1
        if h in (103, 104):
            h = 101
        for c, label in zip("A" + cols, [titulo] + nomes) if h != 101 else []:
            cell = s[f"{c}{h}"]
            cell.value = label
            cell.fill = PatternFill("solid", fgColor="153553")
            cell.font = Font(color="FFFFFF", bold=True)
            cell.alignment = Alignment(wrap_text=True, vertical="center")
            if c != "A":
                s.column_dimensions[c].width = 19
        s.row_dimensions[h].height = 62
        for i, label in linhas.items():
            s[f"A{i}"] = label
            s[f"A{i}"].alignment = Alignment(wrap_text=True)
            s.row_dimensions[i].height = 46
            for c in cols:
                cell = s[f"{c}{i}"]
                cell.number_format = "#,##0.00"
                cell.fill = PatternFill("solid", fgColor="E2F2FA")
    b = io.BytesIO()
    marcar_planilha(s, "A3")
    w.save(b)
    return b.getvalue()


def importar(data, a, contexto):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(x.file_size for x in z.infolist()) > 12000000:
            raise ValueError()
    s = xl.load_workbook(io.BytesIO(data), keep_links=False)[f"Anexo {a}"]
    base = "VS Con • RREO • " + contexto
    aceitos = {base}
    # Os arquivos anteriores incluíam a frequência do RGF mesmo nos anexos do RREO.
    if contexto[-5:] in {f" / B{n}" for n in range(1, 7)}:
        b = int(contexto[-1])
        aceitos.update([f"{base} / Q{b // 2}", f"{base} / S{b // 3}"])
    if s["A1"].value not in aceitos:
        raise ValueError()
    valores = {}
    for _, linhas, cols, _ in grupos(a):
        for i, label in linhas.items():
            if s[f"A{i}"].value != label:
                raise ValueError()
            for c in cols:
                cell = s[f"{c}{i}"]
                v = cell.value
                if v is None:
                    continue
                if (
                    type(v) not in (int, float)
                    or not math.isfinite(v)
                    or "%" in cell.number_format
                ):
                    raise ValueError()
                valores[cell.coordinate] = v
    if not valores:
        raise ValueError()
    return valores


def indicadores(a, valores, bim):
    v = valores.copy()
    if a == 8:
        base = v.get("G39")
        aplicado = v.get("B96" if bim == 6 else "D96")
        if base is not None:
            v.setdefault("B103", round(base * 0.04, 2))
        if aplicado is not None:
            v.setdefault("E103", aplicado)
            if "J96" in v:
                v.setdefault("H103", round(aplicado - v["J96"], 2))
        if base and "H103" in v:
            v.setdefault("J103", round(100 * v["H103"] / base, 2))
    return v


def quadros(tipo, valores, bim):
    a = 12 if tipo == "saude" else 8
    v = indicadores(a, valores, bim)
    saida = []
    for titulo, linhas, cols, nomes in grupos(a):
        rows = []
        for i, label in linhas.items():
            if tipo == "eti" and i not in (39, 96, 103):
                continue
            if tipo == "fundeb" and not (39 <= i <= 111 or i >= 203):
                continue
            vals = [v.get(f"{c}{i}") for c in cols]
            if any(x is not None for x in vals):
                rows.append([label, *vals])
        if rows:
            saida.append(
                (titulo, pd.DataFrame(rows, columns=["Especificação", *nomes]))
            )
    return saida
