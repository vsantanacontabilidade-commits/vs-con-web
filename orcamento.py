"""Complemento documental por classificação e por execução de emenda."""

import io
from zipfile import ZipFile

import openpyxl
import pandas as pd
import streamlit as st
from openpyxl.styles import Font, PatternFill

import fontes_recurso as fr
from conferencia import numero, percentual
from tcesp import centavos

CHAVES = [
    "Município",
    "Ano",
    "Mês",
    "Órgão",
    "Fonte de recurso",
    "Fonte STN",
    "Código",
    "Título",
]
RECEITA = [
    "Previsão inicial",
    "Previsão atualizada",
    "Arrecadado no mês",
    "Arrecadado acumulado",
]
DESPESA = [
    "Dotação fixada",
    "Dotação atualizada",
    "Créditos especiais e extraordinários",
    "Empenhado acumulado",
    "Liquidado acumulado",
    "Pago acumulado",
]
RASTRO = [
    "Emenda",
    "Autor",
    "Objeto",
    "Beneficiário",
    "CNPJ ou identificador público",
    "Conta específica ou justificativa",
    "Processo",
    "Empenho",
    "Liquidação",
    "Ordem de pagamento",
    "Data",
    "Documento ou link",
    "ID do movimento",
]
EMENDA = ["Empenhado", "Liquidado", "Pago"]
CAMPOS = {"rec": RECEITA, "des": DESPESA, "emendas": EMENDA}
NOMES = {"rec": "Receitas", "des": "Despesas", "emendas": "Emendas"}


def cabecalho(k):
    return CHAVES + (RASTRO if k == "emendas" else []) + CAMPOS[k]


def modelo(p):
    buf = io.BytesIO()
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for k, nome in NOMES.items():
        ws = wb.create_sheet(nome)
        ws.append(cabecalho(k))
        ws.append([p["mun_nome"], p["ano"], p["fim"]])
        ws.freeze_panes = "D2"
        for c in ws[1]:
            c.font = Font(color="FFFFFF", bold=True)
            c.fill = PatternFill("solid", fgColor="143354")
            ws.column_dimensions[c.column_letter].width = max(18, len(c.value) + 4)
            if c.value not in CAMPOS[k]:
                ws.column_dimensions[c.column_letter].number_format = "@"
    wb.save(buf)
    return buf.getvalue()


def ler(data, p):
    with ZipFile(io.BytesIO(data)) as z:
        if sum(i.file_size for i in z.infolist()) > 60_000_000:
            raise ValueError("Arquivo muito grande.")
    saida = {}
    with pd.ExcelFile(io.BytesIO(data), engine="openpyxl") as book:
        for k, nome in NOMES.items():
            if nome not in book.sheet_names:
                continue
            df = book.parse(nome, dtype=str, keep_default_na=False)
            if list(df) != cabecalho(k):
                raise ValueError("Confira os títulos da aba " + nome)
            df = df.apply(lambda s: s.str.strip())
            df = df[df.iloc[:, 3:].ne("").any(axis=1)].copy()
            if df.empty:
                continue
            if not (
                df["Município"].eq(p["mun_nome"])
                & df.Ano.eq(str(p["ano"]))
                & df["Mês"].eq(str(p["fim"]))
            ).all():
                raise ValueError("Município ou competência divergente em " + nome)
            if (
                df.drop(columns=["Fonte STN", "Fonte de recurso"]).eq("").any().any()
                or (df["Fonte STN"].eq("") & df["Fonte de recurso"].eq("")).any()
            ):
                raise ValueError(
                    "Preencha os campos obrigatórios e ao menos uma fonte em " + nome
                )
            pares = [
                fr.validar(a, b)
                for a, b in zip(df["Fonte de recurso"], df["Fonte STN"])
            ]
            df["Fonte de recurso"], df["Fonte STN"] = zip(*pares)
            if df.duplicated(
                ["ID do movimento"]
                if k == "emendas"
                else ["Órgão", "Fonte de recurso", "Fonte STN", "Código"]
            ).any():
                raise ValueError("Duplicidade de classificação ou movimento em " + nome)
            for c in CAMPOS[k]:
                df[c] = df[c].map(centavos)
            if (
                k == "des"
                and ((df[DESPESA[2]] > df[DESPESA[1]]) | (df[DESPESA[2]] < 0)).any()
            ):
                raise ValueError("Confira os créditos especiais e extraordinários.")
            saida[k] = df
    if not saida:
        raise ValueError("Não há linhas preenchidas.")
    return saida


def entrada(p):
    with st.expander("Lei 4.320/64 • Comparativos e rastreabilidade de emendas"):
        st.caption(
            "Use os saldos desde janeiro até o mês final. Em Receitas e Despesas, uma linha por órgão, código e fonte, sem subtotais. Em Emendas, uma linha por movimento, com ID único e apenas os valores movimentados, sem repetir saldos. Use zero somente para etapa sem movimento e indique a pendência nos documentos ainda não emitidos. Use identificadores públicos. A planilha fica na sessão."
        )
        st.download_button(
            "Baixar modelo de conferência",
            modelo(p),
            "VS_Conferencia.xlsx",
            on_click="ignore",
        )
        arq = st.file_uploader(
            "Importar quadros preenchidos",
            type="xlsx",
            key=f"orc_{p['ibge']}_{p['ano']}_{p['fim']}",
            max_upload_size=15,
        )
        if arq and st.button("Aplicar quadros"):
            try:
                p["quadros"] = ler(arq.getvalue(), p)
                st.success("Dados importados para conferência.")
            except Exception as exc:
                st.error(
                    str(exc)
                    if isinstance(exc, ValueError) and str(exc)
                    else "Confira o modelo e os campos numéricos."
                )
        if p.get("quadros") and st.button("Retirar quadros"):
            p.pop("quadros")


def relatorio(p, k):
    df = p.get("quadros", {}).get(k)
    titulo = (
        "Emendas impositivas • acompanhamento"
        if k == "emendas"
        else "Lei 4.320/64 • Anexo " + ("10" if k == "rec" else "11")
    )
    titulo += " - " + (p.get("orgao") or "Consolidado da planilha")
    nota = "Dados importados para conferência. "
    if df is None:
        return titulo, nota, []
    if p.get("orgao"):
        df = df[df["Órgão"] == p["orgao"]]
    if p.get("filtro_fonte"):
        campo, cod = p["filtro_fonte"]
        titulo += f" • {campo} {cod}"
        if df[campo].eq("").any():
            nota += "Consulta parcial. Há linhas sem a fonte selecionada. "
        df = df[df[campo] == cod]
    if df.empty:
        return titulo, nota, []
    campos = CAMPOS[k]
    linhas = []
    detalhes = []
    for _, r in df.iterrows():
        label = " • ".join(
            [
                r["Órgão"],
                r["Código"],
                r["Título"],
                fr.rotulo((r["Fonte de recurso"], r["Fonte STN"])),
            ]
        )
        if k == "emendas":
            label += " • " + " • ".join(f"{c} — {r[c]}" for c in RASTRO)
        linhas.append([label, *[int(r[c]) for c in campos]])
    linhas.append(
        ["TOTAL", *[sum(x[i] for x in linhas) for i in range(1, len(campos) + 1)]]
    )
    quadro = pd.DataFrame(linhas, columns=["Especificação", *campos])
    quadro[campos] = quadro[campos] / 100
    if k == "emendas":
        nota += "Concilie cada ID com os documentos de origem. A planilha não comprova a validade dos documentos."
        return titulo, nota, [("Execução das emendas por movimento", quadro)]
    for nome, a, b, c, d, *resto in linhas:
        if k == "rec":
            delta = d - a
            detalhes.append(
                [nome, a / 100, d / 100, max(0, delta) / 100, max(0, -delta) / 100]
            )
        else:
            detalhes.append(
                [nome, (b - c) / 100, c / 100, b / 100, d / 100, (b - d) / 100]
            )
    if k == "rec":
        cols = ["Orçada", "Arrecadada", "Para mais", "Para menos"]
        texto = "Comparativo da receita orçada com a arrecadada"
    else:
        cols = [
            "Créditos orçamentários e suplementares",
            "Especiais e extraordinários",
            "Total autorizado",
            "Realizada",
            "Diferenças",
        ]
        texto = "Comparativo da despesa autorizada com a realizada"
        if any(d > b or l > d or pg > l for _, a, b, c, d, l, pg in linhas[:-1]):
            nota += "Atenção a dotações excedidas ou etapas da despesa inconsistentes. "
    taxa = percentual(linhas[-1][4], linhas[-1][2])
    if taxa is not None:
        nota += f"Execução de {numero(taxa)}% do orçamento atualizado."
    return (
        titulo,
        nota,
        [
            (texto, pd.DataFrame(detalhes, columns=["Especificação", *cols])),
            ("Acompanhamento do exercício", quadro),
        ],
    )
