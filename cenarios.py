"""Projeções até 31 de dezembro, conforme as premissas do quadro Resultados."""

import hashlib

import pandas as pd
import requests
import streamlit as st

import fiscal
import fontes_recurso as fr
import msc_liquidez as msc
import resultados
from conferencia import numero

TEMAS = {"prec", "pdes", "pfin"}
CAMPOS = [
    "Previsão anual de receita",
    "Arrecadado até o mês",
    "Arrecadado nos meses restantes do ano anterior",
    "Dotação atualizada",
    "Empenhado",
    "Liquidado",
    "Pago",
    "Fator histórico de novos empenhos (%)",
    "Disponibilidade financeira",
    "Restos a pagar",
    "Obrigações extraorçamentárias",
    "Repasses pendentes à Câmara",
]


def calcular(v, m, taxa):
    orcado, rec, restante, dot, emp, liq, pago, fator, caixa, rp, extra, repasse = v
    if not 1 <= m <= 12:
        raise ValueError("Mês inválido")

    def diferenca(a, b):
        return a - b if a is not None and b is not None else None

    saldo = diferenca(dot, emp)
    if saldo is not None and saldo < 0:
        raise ValueError("Empenhos acima da dotação. Confira os dados.")
    if (pago is not None and liq is not None and pago > liq) or (
        liq is not None and emp is not None and liq > emp
    ):
        raise ValueError("Confira empenhos, liquidações e pagamentos do exercício.")
    futuro = (
        0 if m == 12 else restante * (1 + taxa / 100) if restante is not None else None
    )
    historico = (
        0
        if m == 12
        else saldo * fator / 100
        if saldo is not None and fator is not None
        else None
    )
    disponivel = (
        caixa - rp - (liq - pago) - (emp - liq) - extra
        if None not in (caixa, rp, liq, pago, emp, extra)
        else None
    )
    saida = []
    for receita, nova in [
        (futuro, historico),
        (0 if m == 12 else diferenca(orcado, rec), 0 if m == 12 else saldo),
    ]:
        total = rec + receita if None not in (rec, receita) else None
        gasto = emp + nova if None not in (emp, nova) else None
        liquidez = (
            disponivel + receita - nova - repasse
            if None not in (disponivel, receita, nova, repasse)
            else None
        )
        saida.append(
            [
                orcado,
                rec,
                receita,
                total,
                diferenca(total, orcado),
                dot,
                emp,
                saldo,
                nova,
                gasto,
                liq * 12 / m if liq is not None else None,
                diferenca(total, gasto),
                disponivel,
                repasse,
                liquidez,
            ]
        )
    return saida


def planilha(d):
    return [
        [
            d[c + "51"],
            d[c + "52"],
            d[c + "46"],
            *[d[l + str(i)] for i in range(46, 50)],
            d[l + "50"] * 100,
            *[d[g + str(i)] for i in (44, 45, 48, 52)],
        ]
        for c, l, g in [("C", "L", "G"), ("D", "M", "I")]
    ]


def importados(p, tesouro=False):
    import orcamento

    v = [None] * 12
    for k in ("rec", "des"):
        df = p.get("quadros", {}).get(k)
        if df is None:
            continue
        if p.get("orgao"):
            df = df[df["Órgão"] == p["orgao"]]
        if tesouro:
            df = df.loc[fr.filtro_tesouro(df)]
        if df.empty:
            continue
        totais = [int(df[c].sum()) / 100 if df[c].notna().all() else None for c in orcamento.CAMPOS[k]]
        if k == "rec":
            v[0], v[1] = totais[0], totais[3]
        else:
            v[3:7] = [totais[1], *totais[3:]]
    return v


def tesouro_msc(p):
    v = [None] * 12
    if p.get("filtro_fonte"):
        return v
    try:
        import tcesp
        escopo = tcesp.categoria(p["orgao"]) if p.get("orgao") else "Consolidado"
        if not msc.aplicavel(p, escopo):
            return v
        df, mes, aviso = msc.carregar(p)
        if df is None or mes != p["fim"]:
            return v
        msc.validar(df, str(p["ibge"]), p["ano"], mes)
        saldos = msc.recortar(df,p,escopo,True)
        for idx, chave in ((1,"arrecadada"),(3,"dot"),(4,"emp"),(5,"liq"),(6,"pago"),(8,"disp"),(9,"rp")):
            if chave in saldos:
                v[idx] = float(saldos[chave])
        if aviso:
            st.caption(aviso)
    except Exception:
        msc.LOG.exception("Cenários Tesouro IBGE=%s ano=%s mês=%s",p.get("ibge"),p.get("ano"),p.get("fim"))
        st.caption(msc.ALERTA)
    return v


def oficiais(p):
    v = [None] * 12
    if p.get("filtro_fonte") or p["inicio"] != 1:
        return v
    if p["fim"] % 2 == 0 and not p.get("orgao"):
        a = fiscal.anexo(p["df_rreo"], 1)
        v[0] = fiscal.cel(a, "TotalReceitas", "PREVISÃO INICIAL.*")
        v[1], v[4], v[6] = fiscal.conta(a)
        v[3] = fiscal.cel(a, "TotalDespesas", "DOTAÇÃO ATUALIZADA.*")
        v[5] = fiscal.liquidada(a)
    for idx, base, meses in [
        (1, p["tcesp"], range(1, p["fim"] + 1)),
        (2, p.get("anterior", {}), range(p["fim"] + 1, 13)),
    ]:
        partes = base.get("partes", {})
        if v[idx] is None and all((i, "receitas") in partes for i in meses):
            valores = []
            for i in meses:
                df = partes[i, "receitas"]
                if p.get("orgao"):
                    df = df[df.orgao.str.strip().eq(p["orgao"])]
                if df.empty:
                    break
                valores.append(int(df.centavos.sum()))
            if len(valores) == len(meses):
                v[idx] = sum(valores) / 100
    return v


def historico(p):
    if p["fim"] == 12:
        return 0.0, 0.0
    anterior, final = [
        fiscal.anexo(fiscal.consultar(p["ibge"], p["ano"] - 1, b, "", "B"), 1)
        for b in (p["fim"] // 2, 6)
    ]
    rec, emp, _ = fiscal.conta(anterior)
    total, fechado, _ = fiscal.conta(final)
    dot = fiscal.cel(anterior, "TotalDespesas", "DOTAÇÃO ATUALIZADA.*")
    return (
        total - rec if None not in (total, rec) else None,
        100 * (fechado - emp) / (dot - emp)
        if None not in (dot, emp, fechado) and dot > emp
        else None,
    )


def preparar(p):
    m = p["fim"]
    if p["inicio"] != 1:
        st.info("Para projetar o encerramento, escolha janeiro como mês inicial.")
        return None
    chave = f"{p['ibge']}_{p['ano']}_{m}_{p.get('orgao', '')}"
    with st.expander("Projeções até 31/12 • premissas e cenários", expanded=False):
        st.caption(
            "I e III usam a arrecadação dos meses restantes do ano anterior corrigida pela taxa indicada. O fator histórico corresponde aos novos empenhos do mesmo período divididos pelo saldo de dotação na data de corte. II e IV consideram a previsão anual e o empenho integral do saldo. Tesouro usa 01 + 91 ou estimativa STN 1500, 2500, 1501 e 2501. Valores ausentes permanecem em branco."
        )
        valores = [oficiais(p), [None] * 12]
        origem = "Saldos disponíveis e premissas informadas"
        if p.get("quadros") and st.checkbox(
            "Usar os saldos da planilha da Lei 4.320/64",
            value=bool(p.get("orgao")),
            key="base_" + chave,
        ):
            try:
                valores = [importados(p), importados(p, True)]
            except Exception:
                msc.LOG.exception("Planilha de cenários IBGE=%s",p["ibge"])
                origem = msc.ALERTA
                st.caption(origem)
        else:
            valores[1] = tesouro_msc(p)
            if any(x is not None for x in valores[1]):
                origem += " • Tesouro estimado pela MSC. " + msc.ALERTA
        taxa = 0.0
        if (not p.get("orgao") or p.get("perfil") == "Prefeitura") and not p.get(
            "filtro_fonte"
        ):
            arq = st.file_uploader(
                "Carregar premissas da planilha Resultados",
                type="xlsx",
                key="cen_" + chave,
                max_upload_size=10,
            )
            if (
                arq
                and p.get("orgao")
                and not st.checkbox(
                    "Confirmo que a planilha corresponde à Prefeitura selecionada",
                    key="conf_" + chave,
                )
            ):
                return None
            if arq:
                try:
                    d = resultados.extrair(arq.getvalue(), p["mun_nome"], p["ano"], m)
                    valores = planilha(d)
                    taxa = d["D40"] * 100
                    origem = "Planilha Resultados e premissas da simulação"
                except Exception:
                    st.error(
                        "Confira o município, o mês e as fórmulas salvas na planilha Resultados."
                    )
                    return None
            elif not m % 2 and m < 12 and not p.get("orgao"):
                if p.get("historico_projecao") is not None:
                    st.session_state["hist_" + chave] = p["historico_projecao"]
                if st.button(
                    "Buscar histórico do exercício anterior no Siconfi",
                    key="busca_" + chave,
                ):
                    try:
                        st.session_state["hist_" + chave] = historico(p)
                    except (requests.RequestException, ValueError, KeyError, TypeError):
                        st.warning("Histórico indisponível. Informe os valores abaixo.")
                if "hist_" + chave in st.session_state:
                    receita, fator = st.session_state["hist_" + chave]
                    if receita is not None:
                        valores[0][2] = receita
                    valores[0][7] = fator
                    if receita is None or fator is None:
                        st.warning("O histórico do Siconfi está incompleto.")
        else:
            st.caption(
                "Informe exclusivamente valores do órgão escolhido. Não se usam totais municipais na projeção isolada."
            )
        prefixo = hashlib.sha256(repr((chave, valores, taxa)).encode()).hexdigest()[:20]
        taxa = st.number_input(
            "Correção da receita histórica (%)",
            value=float(taxa),
            min_value=-100.0,
            key=prefixo + "taxa",
        )
        campos = []
        for i, col in enumerate(st.columns(2)):
            col.markdown("**Geral**" if not i else "**Tesouro • 01 e 91**")
            campos.append(
                [
                    col.number_input(
                        label,
                        value=None if v is None else float(v),
                        format="%.6f" if j == 7 else "%.2f",
                        key=f"{prefixo}_{i}_{j}",
                    )
                    for j, (label, v) in enumerate(zip(CAMPOS, valores[i]))
                ]
            )
        try:
            calculos = [c for dados in campos for c in calcular(dados, m, taxa)]
        except ValueError as e:
            st.error(str(e))
            return None
    if m < 12 and any(v[0] is not None and v[2] is None for v in campos):
        st.warning(
            "Falta a arrecadação dos meses equivalentes do ano anterior. A previsão orçamentária sozinha não demonstra excesso ou frustração."
        )
    if m < 12 and any(v[7] is not None and not 0 <= v[7] <= 100 for v in campos):
        st.warning(
            "Fator histórico fora de 0% a 100%. Confira alterações de dotação e anulações antes de adotar o cenário."
        )
    return calculos, taxa, origem, campos


def relatorio(p, k):
    if p.get("filtro_fonte"):
        import gerencial
        import fechamento
        import analises
        titulo = "Simulação • " + (p.get("orgao") or "Consolidado") + " • " + " ".join(p["filtro_fonte"])
        if k == "pfin":
            return titulo, "A liquidez exige saldos financeiros da mesma fonte.", []
        valores, _, completos, aviso = gerencial.recortar(p)
        chave = "Receita arrecadada" if k == "prec" else "Empenhada"
        if chave not in completos or p["inicio"] != 1:
            return titulo, aviso, []
        mes = p["fim"]
        taxa = p["taxa_cenario"]
        rec = valores[chave] if k == "prec" else None
        emp = valores[chave] if k == "pdes" else None
        hist = fechamento.faltantes(p).get(chave) if rec is not None and mes < 12 else None
        anual = (fechamento.ap.projetar(rec, hist, taxa, mes) if hist is not None
                 else rec if mes == 12 else None)
        nome, cols, rows, nota = fechamento.projecoes(
            mes, valores.get("Dotação atualizada") if emp is not None else None, emp,
            anual, rec, valores.get("Previsão atualizada"), taxa, hist, p["ano"])
        return titulo, nota + " " + aviso, [(nome, pd.DataFrame(rows, columns=cols))]

    calculos, taxa, origem, campos = p["simulacao"]
    labels = [
        "Previsão de receita",
        "Arrecadado até o mês",
        "Receita a realizar",
        "Receita projetada até 31/12",
        "Excesso (+) ou frustração (−)",
        "Dotação atualizada",
        "Empenhado até o mês",
        "Saldo de dotação",
        "Novos empenhos projetados",
        "Empenhos até 31/12",
        "Liquidação pela média mensal",
        "Saldo antes dos repasses",
        "Liquidez atual",
        "Repasses pendentes",
        "Liquidez projetada em 31/12",
    ]
    indices = (
        range(5) if k == "prec" else range(5, 11) if k == "pdes" else range(len(labels))
    )
    tabela = pd.DataFrame(
        [[labels[i], *[v[i] for v in calculos]] for i in indices],
        columns=[
            "Especificação",
            "I • Geral",
            "II • Geral",
            "III • Tesouro",
            "IV • Tesouro",
        ],
    )
    nota = f"{origem}. I e III • histórico com correção de {numero(taxa)}%. II e IV • previsão anual e uso integral do saldo. Tesouro • 01 + 91 ou estimativa STN 1500, 2500, 1501 e 2501. Traço indica premissa ausente."
    for i, n in [(0, "Geral"), (2, "Tesouro")]:
        v = calculos[i][4]
        if v is not None and k != "pdes":
            nota += (
                f" {n} • "
                + ("excesso" if v > 0 else "frustração" if v < 0 else "equilíbrio")
                + f" de R$ {numero(abs(v))}."
            )
    if k == "pfin" and not any(v[14] is not None for v in calculos):
        nota += " Liquidez não apurada. Confira caixa, restos a pagar, obrigações e repasses."
    blocos = []
    if any(
        any(
            v[i] is not None
            for i in (
                [3] if k == "prec" else [9, 10] if k == "pdes" else [3, 9, 10, 14]
            )
        )
        for v in calculos
    ):
        blocos = [(f"Encerramento em 31/12/{p['ano']}", tabela)]
        if k == "pfin":
            blocos.append(
                (
                    "Premissas",
                    pd.DataFrame(
                        [
                            [nome, campos[0][i], campos[1][i]]
                            for i, nome in enumerate(CAMPOS)
                        ],
                        columns=["Especificação", "Geral", "Tesouro"],
                    ),
                )
            )
    if k in ("prec", "pdes") and p["fim"] < 12:
        import fechamento
        import analises
        for dados, nome in zip(campos, ("Geral", "Tesouro")):
            prev, rec, hist, dot, emp = dados[:5]
            if (rec if k == "prec" else emp) is None:
                continue
            if k == "prec":
                dot = emp = None
            else:
                rec = hist = None
            anual = (fechamento.ap.projetar(rec, hist, taxa, p["fim"]) if hist is not None
                     else None)
            _, cols, rows, _ = fechamento.projecoes(
                p["fim"], dot, emp, anual, rec, prev, taxa, hist, p["ano"])
            blocos.append(("Projeções por método • " + nome, pd.DataFrame(rows, columns=cols)))
        nota += " A receita usa os meses equivalentes do ano anterior corrigidos pela inflação. A despesa considera o saldo integral da dotação ou a média mensal dos empenhos multiplicada pelos meses restantes."
    return "Simulação gerencial - " + (p.get("orgao") or "Município"), nota, blocos
