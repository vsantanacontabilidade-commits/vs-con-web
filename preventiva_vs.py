"""Conferências sobre os próprios quadros do recorte, sem modificar seus totais."""

from resumo_vs import valor, fmt, saldo

def margem(anual, gastos, realizado=None, resultado=None):
    media = next((r for r in gastos if r[0]=="Média mensal dos empenhos"), None)
    if anual is None or not media or realizado is None or resultado is None:
        return None
    total, empenho, novos = map(valor, media[1:4])
    if None in (total, empenho, novos) or novos<0 or total != empenho+novos:
        return None
    if realizado-empenho != resultado:
        return None
    return anual-empenho, novos, total-anual


def conferir(qs, ano):
    itens=[]
    def anotar(quadro, teste, detalhe, situacao="Conferir"):
        itens.append({"Quadro":quadro,"Verificação":teste,"Resultado":detalhe,"Situação":situacao})

    restos={}
    for t,c,rs,n in qs:
        if not rs:
            continue
        if t.startswith("Restos a pagar por fonte • ") and len(c)==6:
            for r in rs:
                if len(r)!=6 or r[0].startswith(("Total","Sem abertura")):
                    continue
                proc,np,canc,pago,restante=map(valor,r[1:])
                if None not in (proc,np,canc,pago,restante):
                    dif=proc+np-canc-pago-restante
                    anotar(t,r[0],"Inscrições − cancelamentos − pagamentos − saldo = R$ "+fmt(dif),"Conferir" if dif or restante<0 else "Confere")
                    if not dif and restante>=0:
                        restos[t.split(" • ")[-1],r[0]]=restante
        if t.startswith(("Despesas por natureza","Receitas por natureza","Despesas por fonte •",
                         "Impostos e transferências","Movimentos mensais •","Restos a pagar")):
            if rs[-1][0].startswith("Total") and len(rs)>1:
                for i,col in enumerate(c[1:],1):
                    if any(w in col.lower() for w in ("execução","%","situação","proporção")):
                        continue
                    vs=[valor(r[i]) if len(r)>i else None for r in rs]
                    if None in vs:
                        anotar(t,col,"Faltam valores para somar as linhas.","Incompleta")
                        continue
                    dif=vs[-1]-sum(vs[:-1])
                    anotar(t,col,"Total menos soma das linhas = R$ "+fmt(dif),"Conferir" if dif else "Confere")
            if t.startswith("Receitas por natureza") and len(c)==5:
                for r in rs:
                    if len(r)<4 or r[0].startswith("Total"):
                        continue
                    prev,real=map(valor,r[2:4])
                    if None not in (prev,real) and real>prev>=0:
                        anotar(t,r[0],"Arrecadação acima da previsão anual em R$ "+fmt(real-prev)+". Verificar se há ingresso não recorrente.")
            if t.startswith(("Despesas por natureza","Despesas por fonte •")) and len(c)>=5:
                for r in rs:
                    dot,emp,liq,pago=map(valor,r[-4:])
                    if None in (dot,emp,liq,pago):
                        continue
                    if emp>dot or liq>emp or pago>liq:
                        anotar(t,r[0],"Rever dotação, empenhos, liquidações e pagamentos, inclusive estornos.")
                    elif dot>0 and emp==dot:
                        anotar(t,r[0],"Dotação integralmente empenhada.")
            if t.startswith("Restos a pagar do Executivo") and len(c)==5:
                for r in rs:
                    a,b,d,e=map(valor,r[1:5])
                    if None not in (a,b,d,e):
                        dif=a-b-d-e
                        anotar(t,r[0],"Inscritos − pagos − cancelados − saldo = R$ "+fmt(dif),"Conferir" if dif else "Confere")
        if t.startswith("Projeções para"):
            receita=next((r for r in rs if r[0]=="Projeção da receita"),None)
            media=next((r for r in rs if r[0]=="Média mensal dos empenhos"),None)
            if receita and media and None not in (valor(receita[1]),valor(media[2])):
                dif=valor(receita[1])-valor(media[2])
                anotar(t,"Margem orçamentária",f"Receita projetada {receita[1]} − empenhos {media[2]} = R$ {fmt(dif)}. Conferir caixa e dotação por fonte.","Cálculo")
        if t.startswith("Limites e aplicações"):
            for r in rs:
                if len(r)<6:
                    continue
                b,u,pct=map(valor,(r[1],r[2],r[4]))
                if b is None or b<=0 or u is None or pct is None:
                    anotar(t,r[0],"Sem base, numerador ou percentual para recalcular.","Incompleta")
                else:
                    calc=u*100/b
                    anotar(t,r[0],f"{r[2]} ÷ {r[1]} × 100 = {fmt(calc)}%","Confere" if fmt(calc)==fmt(pct) else "Conferir")
        if t=="Comparativo entre exercícios":
            taxas={r[0]:valor(r[4]) for r in rs if len(r)>4}
            des,rec=taxas.get("Empenhada"),taxas.get("Receita arrecadada")
            if None not in (des,rec) and des>rec:
                anotar(t,"Ritmo da execução",f"A variação dos empenhos supera a da arrecadação em {fmt(des-rec)} pontos percentuais.")
        if t.startswith(("Projeção financeira","Liquidez projetada")):
            for r in rs:
                if r[0].startswith(("Margem antes de novos empenhos","(=) Liquidez projetada")):
                    for col,v in zip(c[1:],r[1:]):
                        x=valor(v)
                        if x is None:
                            anotar(t,col+(" • "+r[0].split(" • ")[-1] if " • " in r[0] else ""),"Faltam dados de caixa ou compromissos.","Incompleta")
                        elif x<0:
                            anotar(t,col+(" • "+r[0].split(" • ")[-1] if " • " in r[0] else ""),"Insuficiência financeira projetada de R$ "+fmt(-x)+".")
    for (exercicio,fonte),v in restos.items():
        anterior=restos.get((str(ano-1),fonte))
        if exercicio==str(ano) and anterior is not None:
            anotar("Restos a pagar por fonte",fonte,"Variação do saldo ante o mesmo período anterior = R$ "+fmt(v-anterior),"Conferir" if v>anterior else "Comparativo")
    for k in ("Receitas","Despesas"):
        mov=next((r[-1] for t,c,r,n in qs if t.startswith("Movimentos mensais • "+k.lower()) and r and r[-1][0].startswith("Total")),None)
        nat=next((r[-1] for t,c,r,n in qs if t.startswith(k+" por natureza") and r and r[-1][0].startswith("Total")),None)
        if not mov or not nat:
            continue
        for rotulo,i,j in ([("Arrecadação",1,3)] if k=="Receitas" else [("Empenho",1,3),("Liquidação",2,4),("Pagamento",3,5)]):
            if len(mov)<=i or len(nat)<=j:
                continue
            dif=saldo(valor(nat[j]),valor(mov[i]))
            if dif is not None:
                anotar(k,rotulo,"Por natureza menos movimentos mensais = R$ "+fmt(dif),"Conferir" if dif else "Confere")
    return itens


def orientar_recorte(texto,itens):
    """Acrescenta providências só para os quadros presentes no recorte."""
    linhas=texto[2]
    pos=next((i for i,r in enumerate(linhas) if r[0]=="Emissão"),len(linhas))
    acoes=[]
    for item in itens:
        if item["Situação"]!="Conferir":
            continue
        t,k,v=(item[chave] for chave in ("Quadro","Verificação","Resultado"))
        if t.startswith("Comparativo"):
            acoes.append(v+" Rever o ritmo das contratações frente aos recursos previstos.")
        elif t.startswith(("Projeção financeira","Liquidez projetada")):
            acoes.append(k+" — "+v+" Revisar o cronograma de desembolsos.")
        elif t=="Restos a pagar por fonte":
            acoes.append("Fonte "+k+" — "+v+". Conferir o caixa destinado aos restos a pagar.")
        elif t in ("Receitas","Despesas"):
            acoes.append(k+" — "+v+". Conciliar os lançamentos do recorte.")
    linhas[pos:pos]=[["Recomendações",v] for v in dict.fromkeys(acoes)]


def painel(p,qs):
    import streamlit as st
    itens=conferir(qs,p["ano"])
    with st.expander("Conferências e origem dos dados"):
        st.caption(f"{p['mun_nome']} • {p.get('orgao') or 'Município consolidado'} • {' '.join(p.get('filtro_fonte') or ['Todas as fontes'])} • {p['inicio']:02d} a {p['fim']:02d}/{p['ano']}. A conferência aritmética não valida a classificação contábil.")
        if itens:
            st.dataframe(sorted(itens,key=lambda x:x["Situação"]=="Confere"),hide_index=True,use_container_width=True)
        memoria=[]
        for t,c,rs,n in qs:
            for r in rs:
                if not r:
                    continue
                dados=" | ".join(str(a)+" "+str(b) for a,b in zip(c[1:],r[1:]))
                memoria.append({"Quadro":t,"Indicador":str(r[0]),"Valores e cálculo":dados,
                                "Origem ou nota do quadro":n or "Origem não identificada separadamente",
                                "Documento TCE-SP":" ".join(p.get("links_aplicacoes",{}).get(r[0],[])) if t.startswith("Limites e aplicações") else ""})
        if memoria:
            st.dataframe(memoria,hide_index=True,use_container_width=True)
