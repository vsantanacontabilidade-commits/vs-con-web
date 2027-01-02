"""Comparações nominais e orientação gerencial, sem emissão de atestado legal."""

import pandas as pd
import streamlit as st
import base_fiscal as db
import fiscal as f
import tcesp
import fontes_recurso as fr
import apuracao
from analises import fmt
from conferencia import percentual

IND = ("Receita arrecadada", "Empenhada", "Liquidada", "Paga")


def declaracao(d):
    a = f.anexo(d, 1)
    rec, emp, pago = f.conta(a)
    valores = dict(zip(IND, [rec, emp, f.liquidada(a), pago]))
    valores["RCL em 12 meses"] = f.cel(
        f.anexo(d, 3), "RREO3ReceitaCorrenteLiquida", "TOTAL .*"
    )
    prim, nom = apuracao.resultados(d)
    valores.update({"Primário sem RPPS": prim, "Nominal sem RPPS": nom})
    return valores


def movimentos(p):
    from gerencial import classificar

    valores = {}
    meses = set(tcesp.intervalo(p))
    for tipo in tcesp.TIPOS:
        df = tcesp.movimentos(p, tipo)
        if df.empty:
            continue
        if p.get("filtro_fonte"):
            campo, cod = p["filtro_fonte"]
            codigos = fr.codigos(df, fr.CAMPOS[campo])
            if codigos.eq("").any():
                continue
            df = df[codigos.eq(cod)]
        if df.competencia.nunique() != len(meses):
            continue
        if tipo == "receitas":
            valores[IND[0]] = int(df.centavos.sum()) / 100
        else:
            df = classificar(df)
            if df.etapa.isna().any():
                continue
            for etapa, grupo in df.groupby("etapa"):
                valores[etapa] = int(grupo.valor.sum()) / 100
    return valores


def comparar(ano, atual, anterior, nota, camara=False):
    linhas = []
    for nome in [
        *IND,
        "Resultado por empenhos",
        "Resultado por liquidações",
        "RCL em 12 meses",
        "Primário sem RPPS",
        "Nominal sem RPPS",
    ]:
        if camara and nome not in IND[1:]:
            continue

        def obter(base):
            if nome.startswith("Resultado"):
                return f.calc(
                    base.get(IND[0]),
                    base.get(IND[1] if nome.endswith("empenhos") else IND[2]),
                )
            return base.get(nome)

        a, b = obter(anterior), obter(atual)
        if a is None and b is None:
            continue
        delta = f.calc(b, a)
        taxa = percentual(delta, a)
        linhas.append(
            [
                nome,
                fmt(a),
                fmt(b),
                fmt(delta),
                fmt(taxa) + "%" if taxa is not None else "—",
            ]
        )
    if not linhas:
        linhas = [["Sem série comparável"] + ["—"] * 4]
    return (
        "Comparativo entre exercícios",
        ["Indicador", str(ano - 1), str(ano), "Variação (R$)", "Variação (%)"],
        linhas,
        nota
        + " Variação nominal sobre o exercício anterior. Percentual omitido se a base for nula, negativa ou ausente.",
    )


def anterior(p, atualizar=False):
    ano = p["ano"] - 1
    partes = db.carregar_lote(p["ibge"], ano, p["inicio"], p["fim"], db.TIPOS)
    partes.update({k:v for k,v in (p.get("anterior") or {}).get("partes",{}).items()
                   if p["inicio"] <= k[0] <= p["fim"] and k[1] in db.TIPOS
                   and not v.empty and "competencia" in v
                   and v.competencia.eq(f"{k[0]:02d}/{ano}").all()})
    if atualizar:
        slug = db.CIDADES[p["ibge"]][1]

        def registrar(y, chave, df, msg):
            if df is not None:
                db.salvar(p["ibge"], y, chave[0], chave[1], df)

        base = tcesp.consultar(
            slug,
            ano,
            p["fim"],
            dict(partes=partes, status={}),
            primeiro=p["inicio"],
            progresso=registrar,
        )
    else:
        base = tcesp.montar(partes, {}, p["fim"])
    return {**p, "ano": ano, "tcesp": base, "quadros": {}}


def comparativo(p, d=None):
    ano, fim = p["ano"], p["fim"]
    if d is not None:
        chave = f"comparativo_{p['ibge']}_{ano}_{fim}"
        if chave not in st.session_state:
            try:
                st.session_state[chave] = f.consultar_oficial(
                    p["ibge"], ano - 1, fim // 2
                )
            except Exception:
                st.session_state[chave] = pd.DataFrame()
        ant = st.session_state[chave]
        if ant.empty and st.button("Tentar novamente o RREO anterior"):
            del st.session_state[chave]
            st.rerun()
        nota = f"RREO de janeiro a {fim:02d} nos dois exercícios. " + db.aviso(d, ant)
        if ant.empty:
            nota += "Declaração anterior indisponível."
        return comparar(ano, declaracao(d), declaracao(ant), nota)
    a = anterior(p)
    if "busca_portal" not in st.session_state and len(a["tcesp"]["partes"]) < 2 * (fim - p["inicio"] + 1):
        if st.button(f"Buscar meses pendentes de {ano-1} no TCE-SP"):
            with st.spinner("Consultando o mesmo intervalo do ano anterior…"):
                a = anterior(p, True)
    camara = tcesp.categoria(p.get("orgao") or "") == "Câmara"
    nota = f"Movimentos mensais de {p['inicio']:02d} a {fim:02d}, com o mesmo órgão e fonte. Sem ratear planilhas anuais. Meses sem registros impedem o cálculo da série."
    return comparar(ano, movimentos(p), movimentos(a), nota, camara)


def avaliar(paginas, comparativo, periodo):
    riscos = []
    achados = []
    lacunas = []

    def alerta(ordem, assunto, motivo, acao):
        riscos.append((ordem, [assunto, motivo, acao]))

    for pagina in paginas:
        for titulo, cols, linhas, nota in pagina:
            if titulo.startswith(("Limites e aplicações", "Pessoal do Legislativo")):
                for nome, base, uso, ref, indice, status in linhas:
                    if indice == "—" or status in ("Análise prejudicada","Estimativa MSC"):
                        lacunas.append(nome)
                    elif status.startswith("Divergência"):
                        alerta(
                            1,
                            nome,
                            indice + " • valores divergentes",
                            "Conciliar rubricas e demonstrativo publicado.",
                        )
                    elif status == "Abaixo do mínimo":
                        alerta(
                            1,
                            nome,
                            indice + " / " + ref,
                            "Conferir despesas elegíveis e planejar a aplicação restante.",
                        )
                    elif status.startswith(("Alerta", "Prudencial", "Acima do máximo")):
                        alerta(
                            0 if status.startswith(("Acima", "Prudencial")) else 1,
                            nome,
                            indice + " • " + status,
                            (
                                "Revisar a folha e a RCL ajustada do Poder."
                                if nome.startswith("Pessoal")
                                else "Revisar o saldo e novas contratações."
                            ),
                        )
                if "RGF" in nota:
                    ref = next((x.strip() for x in nota.split(".") if "RGF" in x), "")
                    if ref:
                        achados.append(["Referência fiscal", ref])
            elif titulo.startswith(("Resultados da Execução", "Saldos do recorte")):
                for r in linhas:
                    if r[0].startswith("Receita arrecadada - despesa"):
                        etapa = r[0].split()[-1]
                        if r[2] == "—":
                            lacunas.append("Saldo por despesa " + etapa)
                        else:
                            achados.append(
                                [
                                    "Despesa " + etapa,
                                    f"Receita menos despesa {etapa} = R$ {r[2]}.",
                                ]
                            )
                            if r[3] == "Déficit":
                                alerta(
                                    1,
                                    "Despesa " + etapa,
                                    "Saldo de R$ " + r[2],
                                    "Rever o cronograma de desembolso e a receita esperada.",
                                )
                    elif (
                        r[0] in ("A liquidar", "Liquidado a pagar")
                        and r[3] == "Conferir"
                    ):
                        alerta(
                            1,
                            r[0],
                            "Saldo de R$ " + r[2],
                            "Conferir estornos e a classificação dos eventos.",
                        )
            elif titulo.startswith(("Projeções para", "Encerramento em")):
                for r in linhas:
                    if r[0].startswith("Resultado") and r[1] != "—":
                        achados.append(
                            [
                                (
                                    "Cenário • " + r[0].split(" • ")[-1]
                                    if "Projeções" in titulo
                                    else "Fechamento"
                                ),
                                f"Receita menos empenhos em 31/12 = R$ {r[1]}.",
                            ]
                        )
                        if r[-1] == "Déficit":
                            alerta(
                                1,
                                r[0],
                                r[-1] + " de R$ " + r[1].lstrip("-"),
                                "Simular medidas de ajuste antes de novos compromissos.",
                            )
            elif titulo == "Excesso ou frustração de receita":
                for r in linhas:
                    if r[-1] == "Frustração":
                        alerta(
                            1,
                            r[0],
                            f"Receita abaixo da previsão em R$ {r[3].lstrip('-')}",
                            "Reavaliar a programação financeira.",
                        )
            elif titulo == "Divergências entre MSC e RREO":
                for indicador, msc, rreo, delta in linhas:
                    if indicador.endswith("reserva do RPPS"):
                        achados.append(["Referência fiscal", "Diferença de dotação de R$ " + delta + " coincide com a reserva do RPPS. Conferir a abrangência."])
                        continue
                    if indicador.startswith("Parcela •"):
                        continue
                    alerta(1, indicador, "MSC menos RREO = R$ " + delta,
                           "Conferir as versões dos demonstrativos e conciliar os lançamentos.")
            elif titulo.startswith("Execução • movimentos"):
                for r in linhas:
                    if r[-1] not in ("—", "0,00"):
                        alerta(
                            1,
                            r[0],
                            "TCE-SP menos RREO = R$ " + r[-1],
                            "Conciliar órgãos, estornos e operações intraorçamentárias.",
                        )
                if "parcial" in nota:
                    lacunas.append("Série mensal do TCE-SP")
            elif titulo.startswith(
                ("Resultados fiscais", "Município • resultados fiscais")
            ):
                for r in linhas:
                    if r[-1] == "Abaixo da meta":
                        alerta(
                            2,
                            r[0],
                            "Distância da meta anual de R$ " + r[3].lstrip("-"),
                            "Revisar a trajetória até o encerramento.",
                        )
            elif titulo.startswith("Duodécimos •"):
                for r in linhas:
                    if r[-1].startswith("Divergência"):
                        alerta(
                            1,
                            "Repasse " + r[0],
                            "Documento diferente da MSC",
                            "Conciliar o repasse com o extrato da Câmara.",
                        )
                    if r[-1] == "Pendente":
                        lacunas.append("Repasses à Câmara")
            elif titulo.startswith(("Suplementação", "Câmara •")):
                for r in linhas:
                    if r[-1] == "Pendente":
                        lacunas.append(
                            "Suplementação"
                            if titulo.startswith("Suplementação")
                            else "Câmara"
                        )
                    elif r[-1].startswith(
                        (
                            "A menor",
                            "A maior",
                            "Acima",
                            "Extrapolado",
                            "Esgotado",
                            "Atenção",
                        )
                    ):
                        alerta(
                            1,
                            r[0],
                            r[-1],
                            "Conferir autorização, repasse e saldo disponível.",
                        )
            elif (
                titulo.startswith(("Emendas impositivas", "Créditos adicionais"))
                and linhas[0][0] == "Pendente"
            ):
                lacunas.append(titulo.split(" e demais")[0])
            elif cols[0] == "Execução":
                for r in linhas:
                    if r[0] in ("Empenhada", "Liquidada", "Paga") and r[3] != "—":
                        achados.append(
                            [
                                r[0],
                                "Movimentos identificados no recorte de R$ "
                                + r[3]
                                + ".",
                            ]
                        )
            if (
                "consulta anterior" in nota.lower()
                or "histórico do TCE-SP" in nota
                or "Usando dados oficiais salvos" in nota
            ):
                lacunas.append("Atualização das fontes")
    taxas = {r[0]: r[4] for r in comparativo[2] if r[4] != "—"}
    if all(k in taxas for k in IND[:2]):
        receita, empenhos = (
            float(taxas[k].rstrip("%").replace(".", "").replace(",", "."))
            for k in IND[:2]
        )
        if empenhos > max(0, receita):
            alerta(
                1,
                "Ritmo dos empenhos",
                f"Empenhos {taxas[IND[1]]} e receita {taxas[IND[0]]}",
                "Rever novos empenhos frente à evolução da receita.",
            )
    for r in comparativo[2]:
        if r[0] == "Receita arrecadada" and r[3].startswith("-"):
            alerta(
                2,
                "Arrecadação",
                "Queda nominal de R$ " + r[3][1:],
                "Verificar receitas extraordinárias e sazonalidade.",
            )
        if r[0] in IND and r[3] != "—":
            achados.append(
                [
                    "Comparativo • " + r[0],
                    f"Variação nominal de R$ {r[3]} sobre o mesmo período anterior.",
                ]
            )
    if not any(r[3] != "—" for r in comparativo[2]):
        lacunas.append("Comparação entre exercícios")
    riscos.sort(key=lambda item: item[0])
    linhas = [r for _, r in riscos]
    pendencias = list(dict.fromkeys(lacunas))
    if pendencias:
        linhas.append(
            [
                "Dados incompletos",
                f"{len(pendencias)} itens a conferir",
                "Complementar as bases antes da conclusão.",
            ]
        )
    orientacao = (
        "Priorizar " + riscos[0][1][0].lower() + ". " + riscos[0][1][2]
        if riscos
        else (
            "Conferir as bases ausentes antes de concluir."
            if pendencias
            else "Manter o acompanhamento das metas e dos limites."
        )
    )
    nota = "Indicadores preventivos. Metas anuais e dados parciais exigem conferência no encerramento."
    if pendencias:
        nota += " Pendências • " + ", ".join(pendencias) + "."
    alertas = (
        "Alertas preventivos",
        ["Assunto", "Evidência", "Providência"],
        linhas
        or [
            [
                "Acompanhamento",
                "Sem alerta nos testes aplicáveis",
                "Revisar o próximo período.",
            ]
        ],
        nota,
    )
    parecer = (
        "Minuta para revisão do contador",
        ["Tema", "Análise"],
        [["Escopo", periodo], *achados, ["Recomendação", orientacao]],
        "Análise automática sujeita à validação contábil. Os limites municipais permanecem consolidados. As conclusões dependem da cobertura e dos documentos disponíveis.",
    )
    return alertas, parecer


def incluir(p, paginas, titulos, d=None, caixas=None):
    comp = comparativo(p, d)
    periodo = f"{p['mun_nome']} • {p['inicio']:02d} a {p['fim']:02d}/{p['ano']}"
    if p.get("orgao"):
        periodo += " • " + p["orgao"]
    if p.get("filtro_fonte"):
        periodo += " • " + " ".join(p["filtro_fonte"])
    import verificacao, tce_aplicacoes
    tce_aplicacoes.aplicar(p,paginas)
    conferidos = verificacao.preparar(p,paginas)
    alertas, parecer = avaliar(paginas, comp, periodo)
    import parecer_vs
    tc = parecer_vs.painel(p)
    import roteiro_vs
    roteiro_vs.aplicar(p,paginas,titulos,d)
    conferidos.update(verificacao.montar(p,paginas,titulos))
    if caixas:
        import liquidez
        pos=titulos.index("Restos a pagar")+1 if "Restos a pagar" in titulos else len(titulos)
        paginas.insert(pos,liquidez.montar(p,paginas,caixas))
        titulos.insert(pos,"Resultado financeiro")
    import sazonal_vs
    sazonal=sazonal_vs.quadro(p,[q for pg in paginas for q in pg])
    if sazonal:
        alvo=next((pg for pg in paginas if any(q[0].startswith("Limites e aplicações") for q in pg)),None)
        if alvo is None:
            alvo=next((pg for pg in paginas if any(q[0].startswith("Projeções para") for q in pg)),paginas[0])
        pos=next((i+1 for i,q in enumerate(alvo) if q[0].startswith("Limites e aplicações")),len(alvo))
        alvo.insert(pos,sazonal)
    texto = parecer_vs.minuta(p, paginas, alertas, parecer, tc)
    verificacao.finalizar(paginas,conferidos,texto)
    import preventiva_vs, resumo_vs
    quadros=[q for pg in paginas for q in pg]+[comp]
    preventiva_vs.painel(p,quadros,tc)
    if p["inicio"]==1 and not p.get("orgao") and not p.get("filtro_fonte"):
        blocos=dict(zip(titulos,paginas))
        blocos["Minuta"]=[texto,comp]
        resumo=resumo_vs.organizar(blocos,p["ano"],p["fim"],"Minuta")
        if resumo is not blocos:
            texto=resumo["Minuta"][0]
    else:
        preventiva_vs.orientar_recorte(texto,preventiva_vs.conferir(quadros,p["ano"]))
    if sazonal:
        sazonal_vs.parecer(texto[2],sazonal)
    paginas.append([texto, alertas, tc, comp])
    titulos.append("Parecer técnico • minuta")
