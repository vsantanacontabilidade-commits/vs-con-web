"""Projeção sazonal e memória de cálculo da execução."""

import pandas as pd
import streamlit as st
import fiscal as f
import analises as an
import apuracao as ap
import consultoria
import orcamento
import base_fiscal as db
from analises import fmt


def anteriores(p):
    ano, fim = p["ano"], p["fim"]

    def ler(mes):
        chave = f"comparativo_{p['ibge']}_{ano}_{mes}"
        if chave not in st.session_state:
            try:
                st.session_state[chave] = f.consultar_oficial(
                    p["ibge"], ano - 1, mes // 2
                )
            except Exception:
                st.session_state[chave] = pd.DataFrame()
        return st.session_state[chave]

    return ler(fim), ler(12)


def faltantes(p):
    if p["fim"] == 12:
        return dict.fromkeys(consultoria.IND, 0)
    ant = p.get("anterior") or {}
    if not ant.get("partes"):
        return {}
    return consultoria.movimentos(
        dict(p, ano=p["ano"] - 1, inicio=p["fim"] + 1, fim=12, tcesp=ant)
    )


def historico_municipal(p, ant, dez):
    """Não subtrai saldos de fontes diferentes nem extrapola meses faltantes."""
    fim=p["fim"]
    a,z=[f.conta(f.anexo(x,1))[0] for x in (ant,dez)]
    base=f.calc(z,a)
    if fim==12:
        return a,z,0
    if base is None:
        base=faltantes(p).get("Receita arrecadada")
    if base is None and not p.get("orgao") and not p.get("filtro_fonte"):
        import matriz
        ano=p["ano"]-1
        chave=f"hist_msc_{p['ibge']}_{ano}_{fim}"
        if chave not in st.session_state:
            st.session_state[chave]=matriz.atualizar(p["ibge"],ano,12,[fim])
        prev=dict(p,ano=ano,matriz=st.session_state[chave])
        def acumulado(m):
            df=matriz.recorte(prev,m)
            if df is not None:
                return an.soma_cent(df[df.grupo.eq("rec")],"execucao")
        parcial,anual=acumulado(fim),acumulado(12)
        base=f.calc(anual,parcial)
        if a is None:
            a=parcial
        if z is None:
            z=anual
    if a is None or z is None:
        anterior=p.get("anterior") or {}
        if anterior.get("partes"):
            ate=consultoria.movimentos(dict(p,ano=p["ano"]-1,inicio=1,tcesp=anterior)).get("Receita arrecadada")
            if a is None:
                a=ate
            if z is None:
                z=ap.soma(ate,faltantes(p).get("Receita arrecadada"))
    return a,z,base


def parametros(p, ant, dez):
    fim = p["fim"]
    if fim == 12:
        return None
    chave = str((p["ibge"], p["ano"], fim))
    _,_,base=historico_municipal(p,ant,dez)
    st.caption(
        f"Arrecadação de {fim+1:02d} a 12/{p['ano']-1}. O sistema corrige somente esses meses. Confira a base antes de alterá-la."
    )
    valor = st.number_input(
        "Arrecadação dos meses equivalentes (R$)",
        value=base,
        format="%.2f",
        key=f"historico_{chave}_{base}",
    )
    if valor is None:
        st.caption(
            "Sem histórico completo de receita. Informe os meses equivalentes para projetar a receita."
        )
        return None
    return (p["taxa_cenario"], valor)


def cenarios_despesa(mes, dotacao, empenhado, receita):
    from decimal import Decimal, ROUND_HALF_UP

    if not 1 <= mes <= 12:
        raise ValueError("Mês inválido")

    if mes == 12:
        saldo = media = 0.0
    else:
        saldo = f.calc(dotacao, empenhado)
        if saldo is not None and saldo < 0:
            saldo = None  # Não projetar novos empenhos negativos.
        media = None if empenhado is None else float(
            (Decimal(str(empenhado)) * (12 - mes) / mes).quantize(
                Decimal(".01"), rounding=ROUND_HALF_UP
            )
        )
    saida = []
    for nome, novos in [("Uso integral da dotação", saldo), ("Média mensal dos empenhos", media)]:
        anual = ap.soma(empenhado, novos)
        saida.append((nome, novos, anual, f.calc(receita, anual)))
    return saida


def metodologia_despesa(mes):
    decorridos = "1 mês executado" if mes == 1 else f"{mes} meses executados"
    restantes = "1 mês em aberto" if mes == 11 else f"{12-mes} meses em aberto"
    return (
        "Uso integral da dotação • Subtraia os empenhos acumulados da dotação atualizada. Todo o saldo será empenhado neste cenário.\n"
        f"Média mensal dos empenhos • Divida os empenhos acumulados por {decorridos} e multiplique por {restantes}."
    )


def projecoes(
    mes, dotacao, empenhado, receita, realizada, previsao, taxa, historico, ano
):
    def situacao(v, positivo, negativo):
        if v is None:
            return "Pendente"
        return positivo if v > 0 else negativo if v < 0 else "Equilíbrio"

    aberto = mes < 12
    linhas, notas = [], []
    receitas = []
    if realizada is None and aberto:
        futuro=ap.projetar(0,historico,taxa,mes)
        linhas.append(["Projeção da receita","—","—",fmt(futuro),"Falta arrecadação acumulada"])
        notas.append("Falta a arrecadação acumulada do exercício.")
    if realizada is not None:
        if aberto:
            anual = ap.projetar(realizada, historico, taxa, mes)
            receitas = [("Projeção da receita", anual)]
            if anual is None:
                notas.append("Histórico incompleto. Informe a receita dos meses restantes do ano anterior.")
            else:
                meses = ap.MESES[mes:]
                periodo = meses[0] if len(meses)==1 else meses[0]+(" e " if len(meses)==2 else " a ")+meses[-1]
                notas.append(f"{periodo.capitalize()} de {ano-1 if ano else 'ano anterior'} • R$ {fmt(historico)} corrigidos em {fmt(taxa)}%.")
        else:
            receitas = [("Arrecadação", realizada)]
        for nome, anual in receitas:
            delta = f.calc(anual, previsao)
            leitura = situacao(delta, "Excesso", "Frustração")
            linhas.append([nome, fmt(anual), fmt(realizada), fmt(f.calc(anual, realizada)), leitura])
            if delta is not None:
                notas.append(f"{nome.split(' • ')[0]} • {leitura} de R$ {fmt(abs(delta))} frente à previsão.")
        if previsao is None:
            notas.append("Sem previsão para comparar com a arrecadação.")
        else:
            notas.append(f"Previsão de R$ {fmt(previsao)}.")
    if empenhado is not None:
        despesas = cenarios_despesa(mes, dotacao, empenhado, receita)
        if aberto:
            notas.append(metodologia_despesa(mes))
            if dotacao is not None and empenhado > dotacao:
                notas.append("Empenhos superiores à dotação. Confira o saldo.")
        else:
            despesas = despesas[:1]
        for metodo, novos, total, _ in despesas:
            nome = metodo if aberto else "Empenhos"
            delta = f.calc(total, dotacao)
            leitura = "Na dotação" if delta == 0 else situacao(delta, "Acima da dotação", "Abaixo da dotação")
            linhas.append([nome, fmt(total), fmt(empenhado), fmt(novos), leitura])
        if dotacao is not None:
            notas.append(f"Dotação atualizada de R$ {fmt(dotacao)}.")
        else:
            notas.append("Sem dotação atualizada na seleção.")
        atual = f.calc(realizada, empenhado)
        for r, (_, anual) in enumerate(receitas, 1):
            for d, (_, novos, total, _) in enumerate(despesas, 1):
                saldo = f.calc(anual, total)
                nome = ("Resultado • uso integral da dotação" if d == 1 else "Resultado • média dos empenhos") if aberto else "Resultado"
                linhas.append([nome, fmt(saldo), fmt(atual), fmt(f.calc(saldo, atual)),
                               situacao(saldo, "Superávit", "Déficit")])
    if empenhado is None and aberto:
        notas.append("Faltam os empenhos acumulados para projetar as despesas.")
        for nome in ("Uso integral da dotação","Média mensal dos empenhos"):
            linhas.append([nome,"—","—","—","Faltam empenhos"])
    if not linhas:
        linhas.append(["Execução incompleta", "—", "—", "—", "Pendente"])
    return (
        "Projeções para 31/12" if aberto else "Encerramento em 31/12",
        ["Indicador", "Até 31/12", "Acumulado", "Meses em aberto", "Leitura"],
        linhas,
        " ".join(notas),
    )


def quadro(p, atual, ant, dez, cenario, saldos):
    ano, m, taxa = p["ano"], p["fim"], p["taxa_cenario"]
    a, b, c = [f.anexo(x, 1) for x in (ant, dez, atual)]

    def prev(df):
        return f.cel(df, "TotalReceitas", "PREVISÃO ATUALIZADA.*")

    def rec(df):
        return f.conta(df)[0]

    r = rec(c)
    if r is None:
        r = saldos.get("Total - Arrecadada")
    pre = prev(c)
    if pre is None:
        pre = saldos.get("Total - Atualizada")
    ate_anterior,ano_anterior,base=historico_municipal(p,ant,dez)
    geral = ap.projetar(r, cenario[1], taxa, m) if cenario else ap.projetar(r, None, taxa, m)
    tes = dict(p, filtro_fonte=("Fonte de recurso", "01"))
    tabela = an.filtrar(tes, "rec")
    orc = an.soma_cent(tabela, orcamento.RECEITA[1]) if tabela is not None else None
    t = an.soma_cent(tabela, orcamento.RECEITA[3]) if tabela is not None else None
    if t is None:
        t = consultoria.movimentos(tes).get("Receita arrecadada")
    resto = faltantes(tes).get("Receita arrecadada")
    sazonal = resto is not None
    total = ap.projetar(t, resto, taxa, m) if sazonal else ap.projetar(t, None, taxa, m)
    import tcesp

    antes = None
    partes = {k:v for k,v in consultoria.anterior(p)["tcesp"]["partes"].items() if k[1]=="receitas"}
    if set(partes)=={(i,"receitas") for i in range(1,m+1)}:
        antes = consultoria.movimentos(
            dict(tes, ano=ano - 1, tcesp=tcesp.montar(partes, {}, m))
        ).get("Receita arrecadada")
    anual = ap.soma(antes, resto)
    orc_ant, orc_atual = p.get("orcamentos_tesouro", (None, None))
    if orc_atual is not None:
        orc = orc_atual
    linhas = []

    def linha(label, x, y):
        linhas.append([label, fmt(x), fmt(y)])

    linha(f"Previsão atualizada • {ano-1}", prev(b), orc_ant)
    linha(f"Arrecadado até {m:02d}/{ano-1}", ate_anterior, antes)
    if m < 12:
        linha(f"Arrecadado de {m+1:02d} a 12/{ano-1}", base, resto)
    if m < 12 and cenario:
        mensais = []
        for i in range(m + 1, 13):
            anterior = p.get("anterior") or {}
            if (i, "receitas") not in anterior.get("partes", {}):
                break
            v = consultoria.movimentos(
                dict(p, ano=ano - 1, inicio=i, fim=i, tcesp=anterior)
            ).get("Receita arrecadada")
            if v is None:
                break
            mensais.append((i, v))
        if len(mensais) == 12 - m and ap.soma(*[v for _, v in mensais]) == cenario[1]:
            for i, v in mensais:
                linha(
                    f"  {ap.MESES[i-1].capitalize()}/{ano-1} • TCE-SP",
                    v,
                    consultoria.movimentos(
                        dict(tes, ano=ano - 1, inicio=i, fim=i, tcesp=p["anterior"])
                    ).get("Receita arrecadada"),
                )
    linha(f"Realizado em {ano-1}", ano_anterior, anual)
    linha(
        f"Excesso (+) ou frustração (-) • {ano-1}",
        f.calc(ano_anterior, prev(b)),
        f.calc(anual, orc_ant),
    )
    linha(f"Previsão atualizada • {ano}", pre, orc)
    linha(f"Arrecadado até {m:02d}/{ano}", r, t)
    if m < 12:
        futuro=ap.projetar(0,cenario[1],taxa,m) if cenario else None
        linha(f"Projeção de {m+1:02d} a 12/{ano}", futuro, ap.projetar(0,resto,taxa,m))
    linha("Total até 31/12", geral, total)
    linha("Excesso (+) ou frustração (-)", f.calc(geral, pre), f.calc(total, orc))
    nota = (
        "Exercício encerrado."
        if m == 12
        else f"Correção de {fmt(taxa)}% somente nos meses restantes do exercício anterior."
        + (" Sem histórico geral completo." if not cenario else "")
        + (" Sem histórico completo da Fonte 01." if not sazonal else "")
    )
    if r is None:
        nota+=" Falta arrecadação acumulada do exercício."
    if t is None:
        nota+=" Falta arrecadação acumulada da fonte 01."
    if orc is None:
        nota+=" Falta previsão atualizada da fonte 01 para calcular seu desvio."
    if orc_ant is not None or orc_atual is not None:
        nota += " Previsão da Fonte 01 complementada pelo usuário."
    if cenario and cenario[1] != base:
        nota += f" Base utilizada para os meses futuros • R$ {fmt(cenario[1])}."
    nota += (
        " Geral pelo RREO, TCE-SP, MSC ou base complementar. Fonte 01 pelos movimentos do TCE-SP ou planilha de conferência. Sem rateio do orçamento municipal. "
        + db.aviso(ant, dez)
    )
    return (
        (
            "Orçamento e arrecadação • comparação anual",
            ["Receita", "Geral", "Fonte 01 • Tesouro"],
            linhas,
            nota,
        ),
        geral,
        total,
    )


def caixa(p, prefeitura=False):
    from liquidez import CAMPOS
    prefixo=f"liq_{p['ibge']}_{p['ano']}_{p['fim']}_"
    prefixo+=str(p.get("orgao",""))
    escopo="Prefeitura" if prefeitura else st.radio("Abrangência do caixa",["Consolidado","Prefeitura"],horizontal=True,key=prefixo+"abrangencia")
    st.caption("Use valores acumulados desde janeiro. Ajuste com sinal negativo para obrigações e positivo para créditos. Exclua valores já contabilizados. No consolidado, elimine transferências internas.")
    st.caption("Em branco, usamos os estágios identificados no balancete da Prefeitura e os RP gerais do Executivo ou, no consolidado geral, a despesa por natureza e a projeção municipal. Para a Prefeitura, informe a receita futura do próprio órgão.")
    entradas=[]
    anterior=None
    if escopo=="Prefeitura" and not p.get("filtro_fonte") and p.get("inicio",1)==1 and p["fim"]<12:
        from liquidez import recuperar_pdf
        arquivo=st.file_uploader("Recuperar saldos do gerencial anterior da Prefeitura", type=["pdf"], key=prefixo+"_pdf_caixa")
        if arquivo:
            try:
                anterior=recuperar_pdf(arquivo.getvalue(),p)
                st.caption("Saldos do PDF usados apenas para completar campos ausentes na consulta.")
            except Exception:
                st.warning("PDF não aplicado. Confira o município, o período e os dois cenários da Prefeitura.")
    fontes=[""," • 01 + 91"]
    st.caption("Some as fontes 01 e 91 no Tesouro. Não some o Tesouro ao geral. Informe somente o repasse financiado pelas duas fontes e a receita líquida das deduções.")
    for fonte in fontes:
        st.markdown("**"+escopo+(fonte or " • Todas as fontes")+"**")
        chave=prefixo+escopo+fonte
        dados={"_anterior": anterior[len(entradas)]} if anterior else {}
        cols=st.columns(2)
        total_rp=st.checkbox("Informar saldo conjunto de RP processados e não processados"+fonte,key=chave+"total_rp")
        if total_rp:
            dados["rp"]=st.number_input("Saldo conjunto de RP"+fonte,value=None,format="%.2f",key=chave+"rp")
        for i,(k,label) in enumerate(CAMPOS.items()):
            if total_rp and k in ("proc","nproc"):
                continue
            if k in ("rep","inc") and escopo=="Consolidado" or k in ("rep","inc","rec") and p["fim"]==12:
                continue
            if k=="inc" and not st.checkbox("O saldo inclui repasses à Câmara",value=bool(anterior and anterior[len(entradas)]["inc"]),key=chave+"inclui"):
                dados[k]=0
                continue
            dados[k]=cols[i%2].number_input(label+fonte,value=None,format="%.2f",key=chave+k)
        entradas.append((escopo,fonte,dados))
    return entradas
