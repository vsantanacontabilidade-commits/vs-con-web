"""Cópias de conferência dos anexos do MDF 15. Somente células identificadas."""

import io
import re
import unicodedata
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook
from openpyxl.cell.cell import MergedCell

from complementos import grupos, indicadores
from fiscal import anexo
from impressao import mes, periodo
from marca import marcar_planilha


def chave(s):
    return re.sub(
        "[^a-z0-9]",
        "",
        unicodedata.normalize("NFKD", str(s).strip().lstrip("=").split("=")[0].lower()),
    )


def linha(s, x, idx):
    code = x.cod_conta
    if idx == 1:
        if "MetaDeResultadoPrimario" in code:
            return 91
        if "MetaDeResultadoNominal" in code:
            return 118
        if code == "TransferenciasDaLCn611989":
            return 31
    if idx == 4:
        if code == "DespesaComPessoalNaoComputada":
            return 27
        if code == "ReceitaCorrenteLiquidaAjustada":
            return 43
    candidatas = [
        i
        for i in range(1, s.max_row + 1)
        if s[f"A{i}"].value and chave(s[f"A{i}"].value) == chave(x.conta)
    ]
    if idx == 0:
        intra = code.endswith("Intra") or code in (
            "ReceitasIntraOrcamentarias",
            "DespesasIntraOrcamentarias",
        )
        candidatas = [i for i in candidatas if (i >= 129) == intra]
        if len(candidatas) > 1 and "Transferencias" in code:
            if "Capital" in code:
                return max(candidatas)
            if "Correntes" in code:
                return min(candidatas)
        if (
            code in ("OperacoesDeCreditoInternas", "OperacoesDeCreditoExternas")
            and candidatas
        ):
            return min(candidatas)
    if len(candidatas) == 1:
        return candidatas[0]


def coluna(idx, c):
    c = c.upper()
    if idx == 0:
        mapa = {
            "PREVISÃO INICIAL": "B",
            "PREVISÃO ATUALIZADA": "D",
            "NO BIMESTRE": "F",
            "% (B/A)": "H",
            "ATÉ O BIMESTRE": "I",
            "% (C/A)": "K",
            "SALDO (A": "L",
            "DOTAÇÃO INICIAL": "B",
            "DOTAÇÃO ATUALIZADA": "C",
            "DESPESAS EMPENHADAS NO": "D",
            "DESPESAS EMPENHADAS ATÉ": "E",
            "SALDO (G": "F",
            "DESPESAS LIQUIDADAS NO": "G",
            "DESPESAS LIQUIDADAS ATÉ": "H",
            "SALDO (I": "I",
            "DESPESAS PAGAS": "J",
            "INSCRITAS EM RESTOS": "K",
        }
    elif idx == 1:
        mapa = {
            "PREVISÃO": "B",
            "RECEITAS REALIZADAS": "C",
            "DOTAÇÃO": "B",
            "DESPESAS EMPENHADAS": "C",
            "DESPESAS LIQUIDADAS": "D",
            "DESPESAS PAGAS": "E",
            "RESTOS A PAGAR PROCESSADOS": "F",
            "LIQUIDADOS": "G",
            "PAGOS": "H",
            "VALOR": "B",
            "EM 31": "B",
            "ATÉ O BIMESTRE": "F",
        }
    else:
        mapa = {
            "VALOR": "F",
            "% SOBRE": "M",
            "TOTAL": "N",
            "INSCRITAS": "O",
            "<MR>": "M",
            **{f"<MR-{i}>": chr(77 - i) for i in range(1, 12)},
        }
    return next((v for k, v in mapa.items() if c.startswith(k)), None)


def preencher(s, addr, v):
    cell = s[addr]
    if isinstance(cell, MergedCell):
        return False
    cell.value = float(v) if pd.notna(v) else None
    cell.number_format = "#,##0.00;[Red](#,##0.00);0.00"
    return True


def arquivo(p, k, poder):
    idx = {
        "rec": 0,
        "des": 0,
        "orc": 0,
        "pri": 1,
        "nom": 1,
        "educ": 2,
        "eti": 2,
        "fundeb": 2,
        "saude": 3,
        "pessoal": 4,
    }.get(k)
    if idx is None or p["ano"] != 2026:
        return
    rgf = idx == 4
    n = [1, 6, 8, 12, 1][idx]
    if idx in [2, 3] and not p.get("anexos", {}).get(n):
        return
    w = load_workbook(
        Path(__file__).parent / "modelos" / ("IV.xlsx" if rgf else "III.xlsx")
    )
    s = w.worksheets[0 if rgf else idx]
    for tab in list(w):
        if tab != s:
            w.remove(tab)
    w.active = 0
    s.sheet_view.tabSelected = True
    s["A3"] = p["mun_nome"] + " - SP"
    if rgf:
        s["A4"] = "Poder Executivo" if poder == "E" else "Poder Legislativo"
        for j in range(12):
            s.cell(14, j + 2).value = mes(f"<MR-{11 - j}>", p, k)
    s["A8" if rgf else "A7"] = periodo(p, k)
    marcar_planilha(s, "A2")
    s.print_area = ["A2:L205", "A2:H140", "A2:K221", "A2:O147", "A2:O50"][idx]
    s.print_title_rows = "2:8" if rgf else "2:7"
    s[f"A{[121, 139, 210, 144, 48][idx]}"] = (
        "FONTE: "
        + ("Valores informados pelo usuário" if idx in [2, 3] else "Siconfi / STN")
        + " • VS Con • Cópia para conferência. Campos vazios sem correspondência ou sem dados."
    )
    if idx in [2, 3]:
        valores = indicadores(n, p["anexos"][n], p["bimestre"])
        for _, rows, cols, _ in grupos(n):
            for i in rows:
                for c in cols:
                    real = {"B": "C", "E": "F"}.get(c, c) if i == 104 and n == 8 else c
                    preencher(s, f"{real}{i}", valores.get(f"{c}{i}"))
    else:
        df = anexo(p["df_rgf_" + poder.lower()] if rgf else p["df_rreo"], n)
        mapa = {}
        pendentes = []
        for code, group in df.groupby("cod_conta", sort=False):
            i = linha(s, group.iloc[0], idx)
            for x in group.itertuples():
                c = coluna(idx, x.coluna)
                if not c or not i or pd.isna(x.valor):
                    pendentes.append(x)
                    continue
                mapa.setdefault(f"{c}{i}", []).append(x)
        for addr, items in mapa.items():
            if len(items) != 1 or not preencher(s, addr, items[0].valor):
                pendentes.extend(items)
        if pendentes:
            tab = w.create_sheet("Conferir")
            tab.append(["Conta não transposta", "Coluna", "Valor"])
            for x in pendentes:
                tab.append([x.conta, x.coluna, x.valor])
                for cell in tab[tab.max_row][:2]:
                    cell.data_type = "s"
            tab.column_dimensions["A"].width = 70
            tab.column_dimensions["B"].width = 44
            tab.column_dimensions["C"].width = 20
    if idx == 1:
        for row in s.rows:
            for cell in row:
                if isinstance(cell.value, str):
                    cell.value = (
                        cell.value.replace("<Exercício Anterior>", "2025")
                        .replace("<Exercício>", "2026")
                        .replace("<Bimestre>", periodo(p, k))
                    )
    buf = io.BytesIO()
    w.save(buf)
    return buf.getvalue()
