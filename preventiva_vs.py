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
                    if len(r)<5:
                        anotar(t,"Estágios","Linha de despesa incompleta.","Incompleta")
                        continue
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


def painel(p,qs,tc=None):
    from auditoria_camara import conferir_quadros
    import streamlit as st
    itens=conferir(qs,p["ano"])
    itens.extend(conferir_quadros(p, qs))
    acompanhamento(p,qs,tc,itens)
    with st.expander("Conferências e origem dos dados"):
        st.caption(f"{p['mun_nome']} - {p.get('orgao') or 'Município consolidado'} - {' '.join(p.get('filtro_fonte') or ['Todas as fontes'])} - {p['inicio']:02d} a {p['fim']:02d}/{p['ano']}. A conferência aritmética não valida a classificação contábil.")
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


def diagnostico(p,qs,tc=None,itens=()):
    """Somente sinais documentados. Não estima a decisão do Tribunal."""
    from decimal import Decimal as D, ROUND_CEILING
    import re
    out=[]
    def registrar(tema,leitura,acao):
        out.append({"Tema":tema.replace(" • "," — "),"Leitura":leitura,"Providência":acao})
    def moeda(v):
        return "R$ "+fmt(v)
    def linhas(prefixo):
        return next((q[2] for q in qs if q[0].startswith(prefixo)),[])
    geral=not p.get("orgao") and not p.get("filtro_fonte")
    perfil=p.get("perfil")
    if p.get("orgao") and not perfil:
        from tcesp import categoria
        perfil=categoria(p["orgao"])
    anual=p["fim"]==12
    if geral or perfil in ("Câmara","Prefeitura"):
        limites=linhas("Limites e aplicações") or linhas("Pessoal do Legislativo")
        for r in limites:
            if len(r)!=6:
                continue
            nome,base,usado,ref,_,sit=r
            pessoal=nome.startswith("Pessoal")
            if not geral:
                if perfil=="Câmara" and "Legislativo" not in nome:
                    continue
                if perfil=="Prefeitura" and pessoal and "Executivo" not in nome:
                    continue
            if not pessoal and not nome.startswith(("Saúde","Ensino","Fundeb","ETI")):
                continue
            if sit=="Estimativa MSC":
                registrar(nome,"Estimativa MSC","Conciliar com o demonstrativo antes de avaliar o piso.")
                continue
            b,u=valor(base),valor(usado)
            taxa=re.search(r"(\d+(?:,\d+)?)\s*%",ref)
            if not taxa or b is None or b<=0 or u is None or u<0 or any(z in sit.lower() for z in ("prejudicada","diverg","sem apuração")):
                registrar(nome,"Base insuficiente","Conferir a base e as despesas elegíveis no órgão.")
                continue
            teto=b*valor(taxa[1])/100
            if pessoal:
                msg="Acima do máximo" if u>teto else "Acima do prudencial" if u>teto*D(".95") else "Acima da faixa de alerta" if u>teto*D(".9") else "Até a faixa de alerta"
                registrar(nome,msg+". Diferença até o prudencial de "+moeda(teto*D(".95")-u)+".",
                    "Simular o custo anual com encargos e revisar as restrições legais antes de contratar ou reajustar.")
            else:
                falta=max(D(0),teto.quantize(D(".01"),rounding=ROUND_CEILING)-u)
                registrar(nome,("Diferença para o piso na base apurada de "+moeda(falta) if falta else "Piso alcançado na base apurada"),
                   "Verificar despesas elegíveis e deduções." if anual else "Atualizar a base até dezembro e planejar a aplicação restante.")
    if geral or perfil=="Prefeitura":
        fiscais=linhas("Resultados fiscais") or linhas("Município • resultados fiscais")
        for r in fiscais:
            if len(r)<3:continue
            real,meta=map(valor,r[1:3])
            leitura="Sem comparação" if None in (real,meta) else "Diferença para a meta anual de "+moeda(real-meta)
            registrar(r[0],leitura,"Conferir o fechamento com a LDO." if anual else "Reavaliar a trajetória bimestral. Se houver risco às metas, avaliar limitação de empenho e movimentação financeira conforme a LDO e o art. 9º da LRF.")
    proj=linhas("Projeções para")
    dados={r[0]:valor(r[1]) for r in proj if len(r)>=2}
    rec=dados.get("Projeção da receita")
    base=linhas("Base da projeção da despesa")
    if rec is not None and not anual and len(base)>=2 and min(len(x) for x in base[:2])>1 and (geral or perfil!="Câmara"):
        dot,emp=valor(base[0][1]),valor(base[1][1])
        if None not in (dot,emp) and p["inicio"]==1 and not (geral and any("abrange a Prefeitura" in q[3] for q in qs if q[0].startswith("Base da projeção"))):
            folga=min(dot-emp,rec-emp)
            registrar("Novos empenhos",("Margem orçamentária estimada de " if folga>=0 else "Insuficiência estimada de ")+moeda(abs(folga)),
                "Confirmar o caixa por fonte, as vinculações e as obrigações futuras antes de assumir despesas.")
    for nome,total in dados.items():
        if nome.startswith(("Uso integral","Média mensal")) and None not in (rec,total):
            registrar(nome,"Resultado projetado de "+moeda(rec-total),"Revisar o cronograma de gastos." if rec<total else "Acompanhar a arrecadação e os compromissos.")
    for t,cols,rows,_ in qs:
        if t.startswith("Liquidez") and rows:
            for col,txt in zip(cols[1:],rows[-1][1:]):
                x=valor(txt)
                registrar(t+" — "+col,"Sem saldo confirmado" if x is None else moeda(x),
                    "Conferir extratos, restos e compromissos por fonte." if x is None else "Reprogramar desembolsos e revisar cobertura." if x<0 else "Preservar as destinações vinculadas.")
    if geral and p.get("inicio")==1:
        desvios=[rec-v for k,v in dados.items() if k.startswith(("Uso integral","Média mensal")) and None not in (rec,v)]
        if desvios and min(desvios)<0:
            registrar("Risco de encerramento","Déficit nos dois cenários" if len(desvios)==2 and max(desvios)<0 else "Há cenário deficitário",
                "Avaliar despesas discricionárias, metas fiscais e caixa vinculado antes de novos empenhos.")
        if not anual and len(desvios)<2:
            registrar("Risco de encerramento","Projeção incompleta","Conferir dotação, empenhos e arrecadação dos meses equivalentes do exercício anterior.")
    if tc:
        pend=[r for r in tc[2] if len(r)==6 and r[4] in ("Pendente","A verificar")]
        for periodo,org,proc,inc,sit,doc in pend:
            registrar("Alerta "+periodo+" — "+org,sit+" — "+proc+" — "+inc,"Documentar a providência e a baixa. "+str(doc))
    for i in itens:
        if i["Situação"]=="Conferir":
            registrar(i["Quadro"],i["Verificação"]+" — "+i["Resultado"],"Conciliar os lançamentos e documentar a divergência.")
    return out


def acompanhamento(p,qs,tc,itens):
    import streamlit as st
    import pandas as pd
    with st.expander("Análise preventiva e recomendações anteriores"):
        st.caption("Triagem de riscos para as contas anuais. A posição parcial não antecipa o julgamento. Limites de pessoal e pisos abrangem o Poder ou município, mesmo na consulta por fonte. A margem orçamentária não autoriza novos gastos.")
        dados=diagnostico(p,qs,tc,itens)
        if dados:
            st.dataframe(dados,hide_index=True,use_container_width=True)
        else:
            st.info("Dados insuficientes para avaliar riscos neste recorte.")
        if tc:
            st.caption(tc[3])
            hist=pd.DataFrame([r for r in tc[2] if len(r)==6 and r[0]!="—"],columns=tc[1])
            if not hist.empty:
                st.dataframe(pd.crosstab(hist.iloc[:,0],hist.iloc[:,4]),use_container_width=True)
        chave=str((p["ibge"],p["ano"],p.get("inicio",1),p["fim"],p.get("orgao"),p.get("filtro_fonte")))
        st.write("Impacto de contratação ou reajuste")
        poderes=[r for t,_,rs,_ in qs if t.startswith(("Limites e aplicações","Pessoal do Legislativo")) for r in rs if len(r)==6 and r[0] in ("Pessoal • Executivo","Pessoal • Legislativo") and valor(r[1]) and valor(r[2]) is not None]
        import tcesp
        if p.get("orgao"):
            perfil=tcesp.categoria(p["orgao"])
            poderes=[r for r in poderes if {"Câmara":"Pessoal • Legislativo","Prefeitura":"Pessoal • Executivo"}.get(perfil)==r[0]]
        if poderes:
            from decimal import Decimal
            poder=st.selectbox("Poder de referência",list(dict.fromkeys(r[0] for r in poderes)),key="poder_sim"+chave)
            r=next(r for r in poderes if r[0]==poder)
            custo=st.number_input("Acréscimo em 12 meses, incluindo encargos e reflexos (R$)",min_value=0.0,value=None,key="impacto"+chave+poder)
            if custo is not None and valor(r[1])>0:
                percentual=(valor(r[2])+Decimal(str(custo)))*100/valor(r[1])
                st.write("Despesa simulada de "+fmt(percentual)+"% da RCL ajustada, mantida a base atual. Referência do quadro — "+r[3]+".")
        else:
            st.caption("A simulação exige a despesa e a RCL ajustada do Poder no RGF.")
        st.write("Disponibilidade por fonte de recurso")
        st.caption("Informe saldos de encerramento na mesma data. Use uma linha por fonte local, sem duplicar obrigações. O ajuste é negativo para obrigações e positivo para créditos. Informe zero somente quando confirmado.")
        cols=["Fonte","Caixa","Restos em aberto","Liquidados a pagar","A liquidar","Ajuste"]
        valores=st.data_editor(pd.DataFrame({k:pd.Series(dtype="string" if k=="Fonte" else "float64") for k in cols}),num_rows="dynamic",hide_index=True,key="saldos"+chave)
        if not valores.empty:
            cod=valores["Fonte"].fillna("").str.strip().str.zfill(2)
            filtro=p.get("filtro_fonte")
            if valores.isna().any().any() or not valores["Fonte"].str.strip().str.fullmatch("[0-9]{1,2}").all() or cod.duplicated().any() or (valores[cols[2:5]]<0).any().any() or (filtro and (filtro[0]!="Fonte de recurso" or not cod.eq(str(filtro[1]).zfill(2)).all())):
                st.warning("Confira os códigos locais, a fonte selecionada, os saldos ausentes e as duplicidades.")
            else:
                for codigo,vs in zip(cod,valores[cols[1:]].values):
                    from liquidez import cent
                    caixa,rp,liq,emp,aj=map(cent,vs)
                    livre=caixa-rp-liq-emp+aj
                    st.write("Fonte "+codigo+" — "+("insuficiência de " if livre<0 else "liquidez de ")+"R$ "+fmt(abs(livre)))
        st.write("Recomendações de exercícios anteriores")
        st.caption("Registre as pendências e baixe o controle para continuar em outra sessão.")
        import json
        campos=["Exercício","Processo","Recomendação","Responsável","Prazo","Situação","Evidência"]
        base=[]
        arq=st.file_uploader("Retomar controle salvo",type=["json"],key="retomar"+chave)
        if arq:
            try:
                obj=json.loads(arq.getvalue())
                if obj["recorte"]!=chave or not isinstance(obj["linhas"],list):raise ValueError
                base=obj["linhas"]
                if any(not isinstance(r,dict) or set(r)!=set(campos) or any(v is not None and not isinstance(v,str) for v in r.values()) for r in base):raise ValueError
            except (ValueError,TypeError,KeyError):
                st.warning("Confira o município, órgão, fonte, ano e formato do controle.")
                return
        tab=st.data_editor(pd.DataFrame(base,columns=campos,dtype="string"),num_rows="dynamic",hide_index=True,key="recomendar"+chave+str(getattr(arq,"file_id","")),
            column_config={"Situação":st.column_config.SelectboxColumn(options=["Pendente","Em andamento","Resolvida"])})
        linhas=json.loads(tab.to_json(orient="records"))
        if linhas:
            abertas=sum(r["Situação"]!="Resolvida" or not (r["Evidência"] or "").strip() for r in linhas)
            st.caption(f"{abertas} de {len(linhas)} recomendações em aberto ou sem evidência de baixa.")
            st.download_button("Baixar controle de recomendações",json.dumps(dict(recorte=chave,linhas=linhas),ensure_ascii=False).encode(),"Recomendacoes_VS.json","application/json",key="baixar"+chave)
