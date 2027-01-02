"""Ordem estável da apresentação VS. Não modifica a base usada nos cálculos."""

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
import re
import openpyxl
import pandas as pd
import streamlit as st
import analises as an
import fiscal as f
import matriz
import tcesp
import fontes_recurso as fr

TRIBUTOS = {
    "111": "Impostos próprios",
    "171151": "FPM",
    "171152": "ITR",
    "172150": "ICMS",
    "172151": "IPVA",
    "172152": "IPI • exportação",
}
DES = ["Dotação atualizada", "Empenho", "Liquidação", "Pagamento"]
RP = ["Processados", "Não processados", "Cancelados", "Pagos"]
ABAS = {
    "Receitas": ["Rubrica", "Previsão atualizada", "Arrecadada"],
    "Despesas": ["Fonte", *DES],
    "Restos": ["Fonte", *RP],
}


def identidade(p):
    return [
        str(p["ibge"]),
        str(p["inicio"]),
        str(p["fim"]),
        p.get("orgao") or "Consolidado",
        " ".join(p.get("filtro_fonte") or ["Todas"]),
    ]


def modelo(p):
    w = openpyxl.Workbook()
    w.remove(w.active)
    for nome, cols in ABAS.items():
        a = w.create_sheet(nome)
        a.append(["IBGE", "Início", "Fim", "Órgão", "Filtro", "Exercício", *cols])
        for y in (p["ano"] - 1, p["ano"]):
            for chave in (
                TRIBUTOS.values()
                if nome == "Receitas"
                else (
                    [p["filtro_fonte"][1]]
                    if p.get("filtro_fonte")
                    else ["01", "02", "05"]
                )
            ):
                a.append([*identidade(p), y, chave])
        for c in a[1]:
            c.font = openpyxl.styles.Font(bold=True, color="FFFFFF")
            c.fill = openpyxl.styles.PatternFill("solid", fgColor="112D49")
            a.column_dimensions[c.column_letter].width = max(
                len(str(c.value)) + 5, 22 if c.column != 4 else 42
            )
        a.freeze_panes = "H2"
        for row in a.iter_rows(min_row=2, min_col=8, max_col=a.max_column):
            for c in row:
                c.number_format = "#,##0.00"
                c.fill = openpyxl.styles.PatternFill("solid", fgColor="E7F2FA")
        a.sheet_view.showGridLines = True
    buf = BytesIO()
    w.save(buf)
    return buf.getvalue()


def ler(buf, p):
    out = defaultdict(dict)
    book = openpyxl.load_workbook(BytesIO(buf), read_only=True)
    for nome, cols in ABAS.items():
        rows = book[nome].values
        if list(next(rows)) != [
            "IBGE",
            "Início",
            "Fim",
            "Órgão",
            "Filtro",
            "Exercício",
            *cols,
        ]:
            raise ValueError
        for row in rows:
            if all(v is None for v in row[7:]):
                continue
            if list(map(str, row[:5])) != identidade(p) or row[5] not in (
                p["ano"],
                p["ano"] - 1,
            ):
                raise ValueError
            chave = str(row[6] or "").strip()
            if nome == "Receitas":
                if chave not in TRIBUTOS.values():
                    raise ValueError
            else:
                if not re.fullmatch(r"[0-9]{1,2}", chave):
                    raise ValueError
                chave = chave.zfill(2)
                if p.get("filtro_fonte") and chave != p["filtro_fonte"][1]:
                    raise ValueError
            grupo = out[nome, row[5]]
            if chave in grupo:
                raise ValueError
            valores = []
            for v in row[7:]:
                if v is None and nome != "Restos":
                    valores.append(None)
                    continue
                if not isinstance(v, (int, float)) or isinstance(v, bool):
                    raise ValueError
                valores.append(Decimal(str(v)).quantize(Decimal("0.01")))
            grupo[chave] = valores
    return out


def balancete(data, p):
    """Somente totais do leiaute municipal. Nunca soma rubricas-pai com filhas."""
    import pypdfium2 as pdf
    from previa import _lock
    from parecer_vs import MESES

    with _lock, pdf.PdfDocument(data) as arq:
        if len(arq) > 100:
            raise ValueError
        linhas = []
        for pg in arq:
            text = pg.get_textpage()
            linhas.extend(
                " ".join(x.split())
                for x in text.get_text_bounded().splitlines()
                if x.strip()
            )
            text.close()
            pg.close()
    if linhas[0].casefold() != (p["mun_nome"] + " - Prefeitura Municipal").casefold():
        raise ValueError
    if (
        p["inicio"] != 1
        or p.get("filtro_fonte")
        or (p.get("orgao") and tcesp.categoria(p["orgao"]) != "Prefeitura")
    ):
        raise ValueError
    y = int(linhas[2][-4:])
    fechamento = (
        linhas[1].casefold() == "balancete da receita por fonte de recursos"
        and y == p["ano"]-1 and p["fim"] < 12
        and linhas[2].casefold() == f"período de janeiro a dezembro de {y}"
    )
    if not fechamento and (
        y not in (p["ano"] - 1, p["ano"])
        or linhas[2].casefold() != f"período de janeiro a {MESES[p['fim']-1]} de {y}"
    ):
        raise ValueError

    def valores(s):
        return [
            Decimal(n.replace(".", "").replace(",", "."))
            for n in re.findall(r"-?[\d.]+,\d\d(?![%\d])", s)
        ]

    grupo = {}
    if linhas[1].casefold() == "balancete da receita por fonte de recursos":
        if (
            linhas[3]
            != "Filtros Aplicados: Fonte de Recurso: 01 Código de Aplicação: Todos"
        ):
            raise ValueError
        for codigo, rub in zip(
            (
                "1.1.1.0.00",
                "1.7.1.1.51",
                "1.7.1.1.52",
                "1.7.2.1.50",
                "1.7.2.1.51",
                "1.7.2.1.52",
            ),
            TRIBUTOS.values(),
        ):
            (linha,) = [s for s in linhas if s.startswith(codigo + ".0.0 ")]
            v = valores(linha)
            if len(v) != 6 or v[4] - v[1] != v[5]:
                raise ValueError
            grupo[rub] = [v[1], v[4]]
        return ("Fechamento" if fechamento else "Receitas", y), grupo
    if linhas[1].casefold() != "despesas no exercício por fonte de recurso":
        raise ValueError

    def desp(s):
        v = valores(s)
        if len(v) != 8 or v[0] - v[2] != v[-1]:
            raise ValueError
        return [v[0], v[2], v[3], v[4]]

    for i, s in enumerate(linhas):
        if re.match(r"^\d\d - ", s):
            if s[:2] in grupo:
                raise ValueError
            if not valores(s) and linhas[i + 1] == "ANTERIORES":
                s += " " + linhas[i + 2]
            grupo[s[:2]] = desp(s)
    (total,) = [s for s in linhas if s.startswith("Total Geral ")]
    if list(map(sum, zip(*grupo.values()))) != desp(total):
        raise ValueError
    return ("Despesas", y), dict(sorted(grupo.items()))


def municipais(p, arquivos):
    doc = {}
    for data in arquivos:
        chave, grupo = balancete(data, p)
        if chave in doc:
            raise ValueError
        doc[chave] = grupo
    if ("Fechamento",p["ano"]-1) in doc and ("Receitas",p["ano"]) not in doc:
        raise ValueError
    for tipo in ["Receitas", "Despesas"]:
        if sum(k[0] == tipo for k in doc) == 1:
            raise ValueError
        if (tipo, p["ano"]) in doc:
            doc[tipo, "prefeitura"] = True
    return doc


def entrada(p):
    with st.expander("Complementar por exercício e fonte"):
        st.write(
            "Use o mesmo recorte nos dois anos. Informe os valores em reais, sem totais. Nos restos, informe os saldos iniciais e os movimentos do período. Acrescente uma linha por fonte. Deixe ausências em branco e registre zero somente se confirmado."
        )
        st.download_button(
            "Baixar modelo por exercício",
            modelo(p),
            "Complemento_VS.xlsx",
            on_click="ignore",
        )
        up = st.file_uploader(
            "Impostos, despesas e restos a pagar",
            type=["xlsx"],
            key="exercicios" + str((identidade(p), p["ano"])),
        )
        docs = {}
        if (
            p["inicio"] == 1
            and not p.get("filtro_fonte")
            and (not p.get("orgao") or tcesp.categoria(p["orgao"]) == "Prefeitura")
        ):
            arquivos = st.file_uploader(
                "Balancetes da Prefeitura • período atual, anterior e fechamento",
                type=["pdf"],
                accept_multiple_files=True,
                key="pdf_vs" + str((identidade(p), p["ano"])),
                help="Envie o mesmo período dos dois anos por tipo. Para projetar a Fonte 01, inclua também o balancete da receita de dezembro do ano anterior.",
            )
            if arquivos:
                try:
                    docs = municipais(p, [x.getvalue() for x in arquivos])
                    st.caption(
                        "Quadros identificados como Prefeitura. Impostos brutos da Fonte 01 e despesas pelas fontes locais, conforme os pares recebidos."
                    )
                except Exception:
                    st.error(
                        "PDFs não aplicados. Confira município, mês, leiaute, totais e o par de exercícios por tipo."
                    )
        if up:
            try:
                complemento = ler(up.getvalue(), p)
                if set(complemento) & set(docs):
                    st.error(
                        "Quadro já fornecido em PDF. Remova a duplicidade para aplicar o Excel."
                    )
                    return docs
                docs.update(complemento)
            except Exception:
                st.error(
                    "Complemento não aplicado. Confira o recorte, o exercício, os valores numéricos e as fontes duplicadas. Preencha os quatro campos de cada linha de restos."
                )
    return docs


def tabela(titulo, cols, grupo, nota):
    dados = list(grupo.items())
    linhas = [[k, *map(an.fmt, v)] for k, v in dados]
    if linhas:
        linhas.append(
            [
                "Total informado",
                *[
                    an.fmt(sum(c)) if None not in c else "—"
                    for c in zip(*grupo.values())
                ],
            ]
        )
    else:
        linhas = [["Sem abertura", *(["—"] * (len(cols) - 1))]]
    return titulo, cols, linhas, nota


def tributos(p, doc):
    tab = an.filtrar(p, "rec")
    grupos = {}
    base = None
    origem = "Balancete"
    if tab is not None:
        cod = tab["Código"]
        campos = ["Previsão atualizada", "Arrecadado acumulado"]
    else:
        tab = tcesp.movimentos(p, "receitas")
        if p.get("filtro_fonte") and len(tab):
            campo, fonte = p["filtro_fonte"]
            tab = tab[fr.codigos(tab, fr.CAMPOS[campo]).eq(fonte)]
        base = matriz.recorte(p, p["fim"])
        origem = "TCE-SP" if not tab.empty else "sem série"
        if (
            base is not None
            and p["inicio"] == 1
            and base.grupo.eq("rec").any()
            and ("ds_alinea" not in tab or tab.competencia.nunique() < p["fim"])
        ):
            tab = base[base.grupo.eq("rec")].rename(
                columns={"natureza": "ds_alinea", "execucao": "centavos"}
            )
            origem = "MSC"
        if (
            origem == "TCE-SP"
            and len(tab)
            and tab.competencia.nunique() != len(tcesp.intervalo(p))
        ):
            origem += " • parcial"
        cod = tab.get("ds_alinea", pd.Series("", index=tab.index))
        campos = ["_sem_previsao", "centavos"]
    cod = cod.astype(str).str.replace(r"\D", "", regex=True)
    for prefixo, nome in TRIBUTOS.items():
        linha = tab[cod.str.startswith(prefixo)]
        valores = [an.soma_cent(linha, c) for c in campos]
        grupos[nome] = [Decimal(str(v)) if v is not None else None for v in valores]
        if base is not None and p["inicio"] == 1:
            mask = base.grupo.eq("rec") & base.natureza.astype(str).str.startswith(
                prefixo
            )
            if mask.any():
                grupos[nome][0] = Decimal(int(base.loc[mask, "atualizada"].sum())) / 100
                if "MSC" not in origem:
                    origem += " e MSC"
        if nome in doc:
            grupos[nome] = [
                a if a is not None else b for a, b in zip(doc[nome], grupos[nome])
            ]
    if "parcial" in origem:
        origem += " • apenas meses recebidos"
    if doc:
        origem = (
            "Complemento da VS"
            if origem == "sem série"
            else origem + " e complemento da VS"
        )
    return tabela(
        f"Impostos e transferências de impostos • {p['ano']}",
        ["Receita", "Previsão atualizada", "Arrecadada"],
        grupos,
        origem
        + ". Valores líquidos identificados. Traço indica dado ausente. Total apenas com todas as rubricas preenchidas.",
    )


def restos(y, doc):
    grupo = {k: [*v, v[0] + v[1] - v[2] - v[3]] for k, v in doc.items()}
    nota = (
        "Saldo inicial processado e não processado, menos cancelamentos e pagamentos. "
        + (
            "Conferir saldo negativo."
            if any(v[-1] < 0 for v in grupo.values())
            else (
                "Complemento por fonte."
                if grupo
                else "Falta a abertura por fonte. O total do órgão não foi rateado."
            )
        )
    )
    return tabela(
        f"Restos a pagar por fonte • {y}", ["Fonte", *RP, "Saldo"], grupo, nota
    )


def mensal(p):
    from gerencial import recortar

    linhas = []
    for m in tcesp.intervalo(p):
        dados = recortar(dict(p, inicio=m, fim=m, quadros={}))[0]
        extra = matriz.movimentos(p, m)
        linhas.append(
            [
                f"{m:02d}/{p['ano']}",
                *[
                    an.fmt(dados.get(k) if dados.get(k) is not None else extra.get(k))
                    for k in ("Receita arrecadada", "Empenhada", "Liquidada", "Paga")
                ],
            ]
        )
    return linhas


def separar(linhas, k):
    cols = (
        ["Mês", "Arrecadada"]
        if k == "rec"
        else ["Mês", "Empenhada", "Liquidada", "Paga"]
    )
    rows = [
        [r[0], *(r[1:2] if k == "rec" else r[2:5])]
        for r in linhas
        if not r[0].startswith("Total")
    ]

    def total(c):
        if "—" in c:
            return "—"
        return an.fmt(sum(Decimal(s.replace(".", "").replace(",", ".")) for s in c))

    if rows:
        rows.append(["Total do período", *[total(c) for c in list(zip(*rows))[1:]]])
    return (
        "Movimentos mensais • " + ("receitas" if k == "rec" else "despesas"),
        cols,
        rows,
        "TCE-SP e complemento da MSC quando disponível. Traço indica competência ausente. A soma exige todos os meses.",
    )


def resumo_des(p, df):
    from gerencial import recortar

    if df is not None:
        a = f.anexo(df, 1)
        _, emp, pago = f.conta(a)
        valores = [
            f.cel(a, "TotalDespesas", "DOTAÇÃO ATUALIZADA.*"),
            emp,
            f.liquidada(a),
            pago,
        ]
    else:
        dados, _, ok, _ = recortar(p)
        valores = [
            dados.get("Dotação atualizada"),
            *[dados.get(k) if k in ok or p["inicio"] > 1 else None for k in ("Empenhada","Liquidada","Paga")],
        ]
    if p["inicio"] == 1 and any(v is None for v in valores):
        base = matriz.recorte(p, p["fim"])
        if base is not None:
            desp = base[base.grupo.eq("des")]
            if not desp.empty:
                valores = [
                    v if v is not None else an.soma_cent(desp, c)
                    for v, c in zip(valores, matriz.COLS[1:])
                ]
    if p["inicio"]==1 and any(v is None for v in valores):
        dados,_,ok,_ = recortar(p)
        for i,k in enumerate(("Dotação atualizada","Empenhada","Liquidada","Paga")):
            if valores[i] is None and (i==0 or k in ok):
                valores[i]=dados.get(k)
    return [str(p["ano"]), *map(an.fmt, valores)]


def fonte(p, doc):
    from gerencial import classificar

    ano = p["ano"]
    if doc:
        return tabela(
            f"Despesas por fonte • {ano}",
            ["Fonte", *DES],
            doc,
            "Complemento da VS. O total abrange as fontes informadas.",
        )
    import msc_liquidez as msc
    try:
        q, _ = an.por_grupo(p, "des", classificar)
    except Exception:
        msc.LOG.exception("Despesa local IBGE=%s ano=%s mês=%s", p.get("ibge"), ano, p.get("fim"))
        q = None
    if not q or not q[2] or all(r[0] in ("Sem fonte identificada", "Sem abertura", "—", "") or r[0].startswith("Total") for r in q[2]):
        try:
            grupos = msc.despesas_estimadas(p)
            if grupos:
                return tabela(f"Despesas por fonte • {ano}", ["Fonte", *DES], grupos,
                              msc.ALERTA + " Estimativa pela MSC. Sem mapa inclui códigos sem correspondência. Conferir no Audesp.")
        except Exception:
            msc.LOG.exception("Despesa MSC IBGE=%s ano=%s mês=%s", p.get("ibge"), ano, p.get("fim"))
        return tabela(
            f"Despesas por fonte • {ano}",
            ["Fonte", *DES],
            {},
            msc.ALERTA + " Fonte não informada. Importe o balancete por fonte do exercício.",
        )
    return (
        f"Despesas por fonte • {ano}",
        [q[1][0], *DES],
        [[r[0], *r[2:]] for r in q[2]],
        q[3],
    )


def impostos_fonte01(p, doc):
    """Usa apenas rubricas brutas do mesmo órgão e da mesma fonte."""
    ano, mes = p["ano"], p["fim"]
    anterior = doc["Receitas",ano-1]
    atual = doc["Receitas",ano]
    fechado = doc.get(("Fechamento",ano-1))
    taxa = p.get("taxa_cenario")
    projetar = mes<12 and fechado is not None and taxa is not None
    from tcesp import MESES
    corte = MESES[mes-1][:3]
    campos = [f"Prevista {ano-1}", f"Até {corte}/{ano-1}", f"Prevista {ano}", f"Até {corte}/{ano}"]
    nota = "Valores brutos antes das deduções do Fundeb."
    valores = {}
    if projetar:
        fator = 1 + Decimal(str(taxa))/100
        campos += ["A arrecadar","Até 31/12"]
    for nome in TRIBUTOS.values():
        dados = [*anterior[nome],*atual[nome]]
        if projetar:
            base = fechado[nome][1] - anterior[nome][1]
            futuro = (base*fator).quantize(Decimal("0.01"),ROUND_HALF_UP)
            dados.extend([futuro,atual[nome][1]+futuro])
        valores[nome] = dados
    titulo = "Impostos e transferências • Prefeitura, Fonte 01"
    t,c,rows,_ = tabela(titulo,["Receita",*campos],valores,nota)
    if projetar:
        nota = ""
    elif mes<12:
        nota += f" Para projetar, informe a taxa e o balancete de dezembro de {ano-1} da Fonte 01."
    return t,c,rows,nota


def projecao_fonte01(quadro):
    """Lê a mesma linha de totais exibida no detalhamento por rubrica."""
    if len(quadro[1]) != 7:
        return None
    from resumo_vs import valor, fmt, leitura, saldo
    _, _, _, prevista, realizada, futura, anual = quadro[2][-1]
    delta = saldo(valor(anual), valor(prevista))
    desvio = leitura(delta)
    if delta is not None:
        desvio += " " + fmt(abs(delta))
    return (
        "Fonte 01 até 31/12",
        ["Indicador", "Arrecadado", "A arrecadar", "Até 31/12", "Desvio da previsão"],
        [["Projeção da Fonte 01", realizada, futura, anual, desvio]],
        "",
    )


def natureza_padrao(p,k,nat):
    """Completa lacunas apenas com dados do mesmo recorte e competência."""
    from resumo_vs import valor
    receita=k=="rec"
    cols=["Categoria","Prevista","Atualizada","Arrecadada","Execução"] if receita else ["Categoria","Fixada","Atualizada","Empenhada","Liquidada","Paga"]
    nomes=["Correntes","De capital"]
    linhas={r[0]:list(r) for r in nat[2]} if nat else {}
    nota=nat[3] if nat else "Aguardando balancete por natureza."
    total=next((x for x in linhas if x.startswith("Total")),"Total")
    if "Outras ou sem código" in linhas:
        nomes.append("Outras ou sem código")
    n=3 if receita else 5
    for nome in nomes+[total]:
        linhas.setdefault(nome,[nome]+["—"]*n)
    if p["inicio"]==1 and not p.get("filtro_fonte") and (not p.get("orgao") or tcesp.categoria(p["orgao"])=="Câmara"):
        for classe in (5,6):
            df=matriz.recorte(p,p["fim"],classe)
            if df is None:
                continue
            df=df[df.grupo.eq(k)]
            if df.empty:
                continue
            cat=df.natureza.astype(str).str[0].map({"1":"Correntes","7":"Correntes","2":"De capital","8":"De capital"} if receita else {"3":"Correntes","4":"De capital"})
            for i,col in enumerate(matriz.COLS[:n],1):
                if (i==1)!=(classe==5) or col not in df or df[col].isna().any():
                    continue
                declarado=valor(linhas[total][i])
                soma=Decimal(int(df[col].sum()))/100
                if declarado is not None and declarado!=soma:
                    continue
                if all(linhas[x][i]=="—" for x in nomes) and not df.loc[cat.isna(),col].ne(0).any():
                    for label,grupo in df.groupby(cat):
                        linhas[label][i]=an.fmt(Decimal(int(grupo[col].sum()))/100)
                    if "MSC" not in nota:
                        nota+=" Complemento da MSC."
                if linhas[total][i]=="—":
                    linhas[total][i]=an.fmt(Decimal(int(df[col].sum()))/100)
    if p["inicio"]==1 and not p.get("orgao") and not p.get("filtro_fonte") and "Outras ou sem código" not in nomes:
        from gerencial import recortar, classificar
        etapas=["Receita arrecadada"] if receita else ["Empenhada","Liquidada","Paga"]
        if any(all(linhas[x][i]=="—" for x in nomes) for i in range(3,n+1)):
            _,_,cobertura,_=recortar(p)
            base=an.por_grupo(p,k,classificar)[1]
            detalhe={r[0]:r for r in base[2]} if base else {}
            for i,etapa in enumerate(etapas,3):
                if etapa not in cobertura or not all(linhas[x][i]=="—" for x in nomes):
                    continue
                t=valor(detalhe["Total recebido"][i]) if detalhe else None
                if t is None or valor(linhas[total][i]) not in (None,t):
                    continue
                if "Outras ou sem código" in detalhe and "Outras ou sem código" not in nomes:
                    nomes.append("Outras ou sem código")
                    linhas["Outras ou sem código"]=["Outras ou sem código"]+["—"]*n
                for x in nomes:
                    if x in detalhe:
                        linhas[x][i]=detalhe[x][i]
                linhas[total][i]=an.fmt(t)
                if "Complemento da execução" not in nota:
                    nota+=" Complemento da execução pelo balancete ou pelos movimentos do TCE-SP."
    if receita:
        for r in linhas.values():
            a,b=valor(r[2]),valor(r[3])
            if len(r)==4:
                r.append("—")
            if r[4]=="—" and a and b is not None:
                r[4]=an.fmt(b*100/a)+"%"
    return ("",cols,[linhas[x] for x in nomes+[total]],nota)


def organizar(p, pares, d, ant, prev, doc):
    from gerencial import classificar

    ano = p["ano"]
    anos = [prev, p]
    camara = tcesp.categoria(p.get("orgao") or "") == "Câmara"
    qs = [q for _, pag in pares for q in pag]
    original = next((q for q in qs if q[0].startswith("Movimentos mensais")), None)
    linhas = original[2] if original else mensal(p)
    blocos = {}
    for k, nome in [("rec", "Receitas"), ("des", "Despesas")]:
        if camara and k == "rec":
            continue
        mov = separar(linhas, k)
        if original and k == "des":
            mov = (
                *mov[:3],
                mov[3]
                + " "
                + original[3]
                .split(" A RCL")[0]
                .split(" RCL")[0]
                .replace("Traço indica ausência de lançamento identificado. ", ""),
            )
        lista = [mov]
        if k == "rec" and (not p.get("orgao") or tcesp.categoria(p["orgao"])=="Prefeitura"):
            qts = [tributos(a, doc.get(("Receitas", a["ano"]), {})) for a in anos]
            lista.append(
                (
                    "Impostos e transferências por exercício",
                    [
                        "Receita",
                        *[
                            f"{a['ano']} • {col}"
                            for a in anos
                            for col in ("Previsão", "Arrecadada")
                        ],
                    ],
                    [[r[0], *r[1:], *s[1:]] for r, s in zip(qts[0][2], qts[1][2])],
                    " | ".join(
                        str(a["ano"]) + " • " + q[3].split(". Valores")[0]
                        for a, q in zip(anos, qts)
                    )
                    + ". Previsão atualizada e arrecadação líquida. Total do grupo somente com todas as rubricas.",
                )
            )

        elif k == "des":
            dados = [resumo_des(prev, ant), resumo_des(p, d)]
            lista.append(
                (
                    "Despesas por exercício",
                    ["Exercício", *DES],
                    dados,
                    (
                        "Mesmo período nos dois exercícios. RREO, MSC e movimentos completos do TCE-SP ou balancete, conforme disponibilidade."
                        if d is not None
                        else "Mesmo recorte nos dois anos. Balancete, TCE-SP ou MSC quando disponível."
                    ),
                )
            )
        nat = next(
            (
                q
                for q in qs
                if q[0] in (nome + " por natureza", nome + " por categoria")
            ),
            None,
        )
        if not nat:
            nat = an.por_grupo(p, k, classificar)[1]
        if not nat or any("—" in r for r in nat[2]) or len(nat[2])<3 or (k=="rec" and len(nat[1])==4):
            nat=natureza_padrao(p,k,nat)
        lista.append((f"{nome} por natureza • {ano}", *nat[1:]))
        blocos[nome] = lista
    blocos["Despesas por fonte"] = [
        fonte(a, doc.get(("Despesas", a["ano"]), {})) for a in anos
    ]
    blocos["Restos a pagar"] = [
        restos(a["ano"], doc.get(("Restos", a["ano"]), {})) for a in anos
    ] + [q for q in qs if q[0].startswith("Restos a pagar do Executivo")]
    if doc.get(("Receitas", "prefeitura")) and len(blocos.get("Receitas",[]))>=3:
        blocos["Receitas"][1] = impostos_fonte01(p,doc)
        projecao = projecao_fonte01(blocos["Receitas"][1])
        if projecao:
            blocos["Receitas"].insert(2, projecao)
    if doc.get(("Despesas", "prefeitura")):
        dados = []
        for i, a in enumerate(anos):
            q = blocos["Despesas por fonte"][i]
            dados.append([str(a["ano"]), *q[2][-1][1:]])
            blocos["Despesas por fonte"][i] = (
                q[0] + " • Prefeitura",
                *q[1:3],
                "Balancete municipal • classificação local, sem a Câmara. Total conferido com o demonstrativo.",
            )
        blocos["Despesas"][1] = (
            "Despesas por exercício • Prefeitura",
            ["Exercício", *DES],
            dados,
            "Balancetes da Prefeitura, sem a Câmara. Os movimentos e naturezas mantêm a abrangência da consulta.",
        )
    # A parte analítica só começa após a execução e os restos.
    prefixos = (
        "Movimentos mensais",
        "Receitas identificadas",
        "Receitas por natureza",
        "Despesas por natureza",
        "Receitas por categoria",
        "Despesas por categoria",
        "Despesas por fonte",
        "Restos a pagar do Executivo",
    )
    for titulo, pag in pares:
        itens = [q for q in pag if not q[0].startswith(prefixos)]
        if itens:
            chave = {
                "Resultados e restos a pagar": "Resultados orçamentários e fiscais",
                "Limites e execução": "Limites e aplicações",
                "Movimentos mensais e receitas identificadas": "Despesas por função",
            }.get(titulo, titulo)
            blocos.setdefault(chave, []).extend(itens)
    return blocos


def aplicar(p, paginas, titulos, d):
    import consultoria

    prev = consultoria.anterior(p)
    prev.pop("msc_mensal", None)
    prev["matriz"] = {}
    if (
        p["inicio"] == 1
        and (not p.get("orgao") or tcesp.categoria(p["orgao"]) == "Câmara")
        and (not p.get("filtro_fonte") or p["filtro_fonte"][0] == "Fonte STN")
    ):
        key = f"vs_fontes_{p['ibge']}_{prev['ano']}_{p['fim']}"
        if key not in st.session_state:
            st.session_state[key] = matriz.atualizar(
                p["ibge"], prev["ano"], p["fim"], []
            )
        prev["matriz"] = st.session_state[key]
    ant = (
        st.session_state.get(
            f"comparativo_{p['ibge']}_{p['ano']}_{p['fim']}", pd.DataFrame()
        )
        if d is not None
        else None
    )
    prev = matriz.selecao(prev)
    blocos = organizar(p, list(zip(titulos, paginas)), d, ant, prev, entrada(p))
    titulos[:] = list(blocos)
    paginas[:] = list(blocos.values())
