"""Cenário auxiliar. Nunca altera os valores realizados nem soma vinculações."""
from decimal import Decimal as D, ROUND_HALF_UP, ROUND_CEILING
from statistics import median
from resumo_vs import valor,fmt
import re,unicodedata

TITULO="Projeção sazonal até 31/12"
NOMES={"Saúde":"Saúde • ASPS","Ensino":"Ensino • MDE","Fundeb 70%":"Fundeb • remuneração","Fundeb 90%":"Fundeb • execução","ETI":"ETI • Fundeb"}
CENT=D(".01")

def moeda(x):
    return x.quantize(CENT,ROUND_HALF_UP)

def estimar(atual,hist,previsto=None):
    if atual is None or atual<0:
        return None
    if previsto is not None:
        return moeda(atual+previsto) if previsto>=0 else None
    fatores=[(fim-ate)/ate for ate,fim in hist if ate is not None and fim is not None and fim>=ate>0]
    return moeda(atual*(1+median(fatores))) if fatores and atual>0 else None

def oficial(df):
    """O denominador aproximado só é usado na simulação se solicitado."""
    import fiscal
    import pandas as pd
    achados={}
    indices={}
    def norm(s):
        return unicodedata.normalize("NFKD",str(s)).encode("ascii","ignore").decode().upper()
    if df is None or df.empty:
        return {}
    for _,r in fiscal.anexo(df,14).iterrows():
        if not norm(r.coluna).startswith(("VALOR APURADO","% APLICADO")) or pd.isna(r.valor):
            continue
        nome=norm(r.conta)
        if "FUNDEB" in nome and "REMUNERACAO" in nome and "70%" in nome:
            k="Fundeb 70%"
        elif "MANUTENCAO E DESENVOLVIMENTO DO ENSINO" in nome and "IMPOSTOS" in nome:
            k="Ensino"
        elif "ACOES E SERVICOS PUBLICOS DE SAUDE" in nome:
            k="Saúde"
        else:
            continue
        destino=indices if norm(r.coluna).startswith("%") else achados
        destino.setdefault(k,set()).add(D(str(r.valor)))
    resultado={k:next(iter(v)) for k,v in achados.items() if len(v)==1}
    for k,x in list(resultado.items()):
        pc=indices.get(k,set())
        if len(pc)==1 and min(pc)>0 and x>0:
            resultado["base "+k]=moeda(x*100/min(pc))
    return resultado

def historico(p,ano,mes):
    import fiscal
    if mes%2:
        return {}
    try:
        df=fiscal.consultar_oficial(p["ibge"],ano,mes//2)
        if df is None or df.empty or not (df.cod_ibge.astype(str).eq(str(p["ibge"])) & df.exercicio.eq(ano) & df.periodo.eq(mes//2)).all():
            return {}
        return oficial(df)
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Histórico RREO indisponível IBGE=%s ano=%s mês=%s",p.get("ibge"),ano,mes)
        return {}

def serie_orgao(p,ano,mes):
    import base_fiscal as db
    import tcesp
    anterior=(p.get("anterior") or {}) if ano==p["ano"]-1 else {}
    partes=dict(db.carregar_lote(str(p["ibge"]),ano,1,12,db.TIPOS))
    partes.update(anterior.get("partes",{}))
    partes={(m,t):df for (m,t),df in partes.items()
            if not df.empty and "competencia" in df and
            df.competencia.fillna("").eq(f"{m:02d}/{ano}").all()}
    if not partes and not anterior:
        return {},{}
    dados=tcesp.montar(partes,{},12) if partes else anterior
    q=dict(p,anterior=dados)
    return movimentos(q,ano,mes),movimentos(q,ano,12)

def movimentos(p,ano,mes):
    import consultoria
    x=p.get("tcesp" if ano==p["ano"] else "anterior") or {}
    if not x:
        return {}
    dados=consultoria.movimentos(dict(p,ano=ano,inicio=1,fim=mes,tcesp=x))
    return {k:D(str(v)) for k,v in dados.items() if v is not None}

def linha(nome,piso,base,uso,receita,gasto,dotacao):
    pct=fmt(gasto*100/receita)+"%" if gasto is not None and receita and receita>0 else "—"
    falta=None
    if piso and receita and receita>0 and gasto is not None:
        falta=max(D(0),(receita*piso/100).quantize(CENT,ROUND_CEILING)-gasto)
    status="Sem projeção"
    if gasto is not None:
        if piso:
            status="Falta base" if falta is None else "Risco" if falta else "Piso projetado"
        elif receita is not None:
            status="Saldo negativo" if receita<gasto else "Saldo não negativo"
        else:
            status="Sem ingressos"
        if dotacao is not None and gasto+(falta or 0)>dotacao:
            status="Rever dotação"
    if uso is None:
        status="Falta execução"
    return [nome,fmt(receita),fmt(uso),fmt(gasto),pct,fmt(falta),status]

def quadro(p,quadros):
    import streamlit as st
    import pandas as pd
    import tcesp
    if p.get("inicio")!=1 or p["fim"]==12:
        return
    ano,m=p["ano"],p["fim"]
    org=p.get("orgao")
    perfil=tcesp.categoria(org) if org else "Consolidado"
    fiscal=perfil in ("Prefeitura","Consolidado") and not p.get("filtro_fonte")
    chave=str((p["ibge"],ano,m,org,p.get("filtro_fonte")))
    atuais={}
    pisos={}
    bloqueados=set()
    indicativos=set()
    if fiscal:
        limites={r[0]:r for t,c,rs,n in quadros if t.startswith("Limites e aplicações") for r in rs if len(r)==6}
        for k,n in NOMES.items():
            if k=="ETI" and ano<2026:
                continue
            r=limites.get(n)
            if r and "diverg" in r[5].lower():
                bloqueados.add(k)
            if r and r[5]=="Estimativa MSC":
                indicativos.add(k)
                if k=="Ensino":
                    bloqueados.add(k)
            atuais[k]=(valor(r[1]),valor(r[2])) if r else (None,None)
            pisos[k]=D({"Saúde":15,"Ensino":25,"Fundeb 70%":70,"Fundeb 90%":90,"ETI":4 if ano==2026 else 8}[k])
    else:
        from gerencial import recortar
        v,_,ok,_=recortar(p)
        def acumulado(k):
            return D(str(v[k])) if k in ok and v.get(k) is not None else None
        nome="Legislativo" if perfil=="Câmara" else "Execução própria"
        atuais[nome]=(None if perfil=="Câmara" else acumulado("Receita arrecadada"),acumulado("Empenhada"))
    if perfil=="Câmara" and not p.get("filtro_fonte"):
        reps=next((rs for t,_,rs,_ in quadros if t.startswith("Duodécimos • Câmara")),[])
        if reps and reps[-1][0]=="Acumulado" and len(reps)==m+1 and all(r[-1]!="Divergência" for r in reps):
            atuais[nome]=(valor(reps[-1][4]),atuais[nome][1])
    linhas=[]
    lineares=[]
    estimadas={}
    with st.expander("Sazonalidade e memória de cálculo"):
        st.caption("A projeção usa a mediana do crescimento entre o acumulado no mesmo mês e o encerramento de até três exercícios anteriores. Receitas e despesas são estimadas separadamente. O crescimento já ajusta a escala atual. Não há segunda correção pela inflação.")
        aproximar=False
        if fiscal:
            aproximar=st.checkbox("Estimar bases ausentes a partir dos valores e percentuais publicados",value=True,key="saz_estim"+chave)
            st.caption("A reconstrução é aproximada por causa do arredondamento dos percentuais. Não substitui os balancetes.")
            st.caption("Referência municipal. Use bases legais e despesas elegíveis acumuladas. Não some os pisos. Para ETI, confirme a aplicabilidade da regra e as matrículas elegíveis. Não use séries anteriores a 2026.")
        else:
            st.caption("Mesmo órgão e fonte. O quadro usa empenhos líquidos. Para a Câmara, informe duodécimos recebidos e a receber. Nos institutos, separe fluxos previdenciários por fonte. A estimativa não mede o equilíbrio atuarial.")
        st.caption("Preencha somente lacunas ou ajustes conferidos. Em valores futuros, informe apenas os meses restantes, incluindo folha, 13º e férias quando cabíveis. A previsão informada substitui a estimativa histórica.")
        @st.cache_data(ttl=180, max_entries=256, show_spinner=False)
        def serie_anterior(ibge,y,mm):
            return historico({"ibge":ibge},y,mm)
        if fiscal and not m%2:
            corrente=historico(p,ano,m)
            for k,(base,uso) in list(atuais.items()):
                if uso is None and k in corrente and k not in bloqueados:
                    atuais[k]=(base,corrente[k])
                if aproximar and k not in bloqueados and base is None and "base "+k in corrente and atuais[k][1]==corrente.get(k):
                    atuais[k]=(corrente["base "+k],atuais[k][1])
        hist=[]
        for y in range(ano-1,max(ano-4,2021),-1):
            if fiscal and not m%2:
                a,z=serie_anterior(p["ibge"],y,m),serie_anterior(p["ibge"],y,12)
            else:
                a,z=({}, {}) if fiscal else serie_orgao(p,y,m)
            for k in atuais:
                if k=="ETI" and y<2026:
                    continue
                receita="Receita arrecadada"
                uso=k if fiscal else "Empenhada"
                valores=[None,None] if fiscal or perfil=="Câmara" else [a.get(receita),z.get(receita)]
                if aproximar:
                    valores=[a.get("base "+k),z.get("base "+k)]
                hist.append([k,str(y),*valores,a.get(uso),z.get(uso)])
        def editar(dados,colunas,id):
            df=pd.DataFrame(dados,columns=colunas)
            for col in colunas[2:]:
                df[col]=pd.to_numeric(df[col],errors="coerce").astype(float)
            ed=st.data_editor(df,hide_index=True,disabled=colunas[:2],key=id+chave,column_config={col:st.column_config.NumberColumn(min_value=0.0,format="%.2f") for col in colunas[2:]})
            return [[*r[:2],*[None if pd.isna(x) else moeda(D(str(x))) for x in r[2:]]] for r in ed.values.tolist()]
        b="Base" if fiscal else "Ingressos"
        st.write("Histórico comparável em reais")
        hist=editar(hist,["Indicador","Ano",b+" até o corte",b+" anual","Aplicado até o corte","Aplicado anual"],"saz_hist")
        st.write("Exercício atual em reais")
        if fiscal:
            if m%2:
                st.caption("Mês fora do fechamento bimestral. Informe o histórico mensal do mesmo corte.")
            st.caption("Na ETI, sem série comparável, use os ingressos futuros do Fundeb e o custo das novas matrículas elegíveis. No Fundeb 70%, confira a folha futura, encargos, férias e 13º.")
        if perfil=="Câmara":
            st.caption("A despesa futura de pessoal já deve integrar os empenhos futuros. Confira eventuais devoluções e informe os repasses líquidos.")
        manual=[]
        for k,(base,uso) in atuais.items():
            if aproximar and not m%2 and uso and k not in bloqueados and k not in ("ETI","Fundeb 90%"):
                r=limites.get(NOMES[k])
                if r and isinstance(r,list) and r[1]=="—" and valor(r[2])==uso and valor(r[4]) and valor(r[4])>0:
                    base=moeda(uso*100/valor(r[4]))
                    estimadas[k]=base
            dot=None if fiscal else v.get("Dotação atualizada")
            manual.append([k,fmt(pisos[k])+"%" if fiscal else "—",base,uso,None,None,dot])
        manual=editar(manual,["Indicador","Piso",b+" acumulada" if fiscal else "Ingressos acumulados","Aplicado","Receita futura","Despesa futura","Dotação anual"],"saz_atual")
        for k,_,base,uso,rf,df,dot in manual:
            pares=[r for r in hist if r[0]==k]
            receita=estimar(base,[(r[2],r[3]) for r in pares],rf)
            gasto=estimar(uso,[(r[4],r[5]) for r in pares],df)
            if fiscal and k not in bloqueados and 1 <= m < 12:
                if receita is None and rf is None and base is not None and base>0:
                    receita=moeda(base*12/m)
                    lineares.append(k+" (base)")
                if gasto is None and df is None and uso is not None and uso>=0:
                    gasto=moeda(uso*12/m)
                    lineares.append(k+" (despesa)")
            row=linha(k,pisos.get(k),base,uso,receita,gasto,dot)
            if (k in estimadas or any(v.startswith(k+" (") for v in lineares)) and row[-1]=="Piso projetado":
                row[-1]="Estimativa"
            if k in indicativos and row[-1] in ("Piso projetado","Risco","Estimativa"):
                row[-1]="Estimativa MSC"
            if k in bloqueados:
                row=[k,"—","—","—","—","—","Conciliar bases"]
            if fiscal:
                row[0]=k if k in ("Fundeb 70%","Fundeb 90%") else k+" ("+str(pisos[k])+"%)"
            linhas.append(row)
            def origem(i,prev):
                if prev is not None:return "previsão informada"
                return ", ".join(r[1] for r in pares if None not in r[i:i+2] and r[i+1]>=r[i]>0) or "sem série"
            st.caption(k+" — receitas em "+origem(2,rf)+" e despesas em "+origem(4,df)+".")
    if fiscal:
        for k,estimativa in estimadas.items():
            # Só para exibição. O prefixo impede tratar a estimativa como saldo declarado.
            limites[NOMES[k]][1]="Est. "+fmt(estimativa)
        metodo = " Média mensal até o corte × 12 para " + ", ".join(lineares) + "." if lineares else ""
        return TITULO,["Aplicação","Base anual","Aplicado","Até 31/12","Índice","Falta adicional","Situação"],linhas,"Pisos municipais. Diferença após a despesa prevista. Sem soma entre aplicações. Estimativa sujeita à conferência de elegibilidade e dotação."+(" Simulação com bases aproximadas." if estimadas or (aproximar and any(r[2] is not None for r in hist)) else "")+metodo
    r=linhas[0]
    saldo=valor(r[1])-valor(r[3]) if None not in (valor(r[1]),valor(r[3])) else None
    return TITULO,["Recorte","Ingressos anuais","Empenhado","Até 31/12","Dotação","Saldo estimado","Situação"],[[r[0],*r[1:4],fmt(dot),fmt(saldo),r[-1]]],"Ingressos menos empenhos projetados. Indicador gerencial, sem atribuição dos pisos municipais ao órgão."

def mensagens(q):
    if not q:return []
    out=[]
    for r in q[2]:
        if q[1][0]=="Aplicação" and valor(r[5]):
            out.append(f"Para {r[0]}, a simulação indica necessidade adicional de R$ {r[5]}. Confira as despesas elegíveis e a cobertura orçamentária.")
        if r[-1]=="Rever dotação":
            out.append(f"A dotação informada para {r[0]} pode ser insuficiente. Revise o saldo antes de assumir compromissos.")
        if q[1][0]=="Recorte" and valor(r[5]) is not None and valor(r[5])<0:
            out.append("Os empenhos projetados superam os ingressos estimados em R$ "+fmt(-valor(r[5]))+". Revise o cronograma financeiro.")
    pend=[r[0] for r in q[2] if r[-1] in ("Sem projeção","Falta execução","Sem ingressos","Falta base","Conciliar bases")]
    if pend:out.append("Faltam dados comparáveis ou conciliados para concluir a projeção sazonal de "+", ".join(pend)+".")
    return out


def parecer(linhas,q):
    from parecer_vs import PERGUNTAS
    avisos=[s for s in mensagens(q) if not any(s in r[1] for r in linhas)]
    if not avisos:
        return
    linhas[:]=[r for r in linhas if r[1] not in ("Sem ocorrência desfavorável nos testes concluídos.","Não foram identificados riscos nos itens com dados suficientes para análise.")]
    tema=PERGUNTAS[1] if any(r[0] in PERGUNTAS for r in linhas) else "A conferir"
    i=next((i for i,r in enumerate(linhas) if r[0] in ("Recomendações",PERGUNTAS[2],"Emissão")),len(linhas))
    linhas[i:i]=[[tema,s] for s in avisos]
