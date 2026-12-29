"""Quadros da síntese anual. Valores monetários em reais, sem imputar ausências."""
from decimal import Decimal as D, InvalidOperation, ROUND_HALF_UP
import re

MESES = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()


def valor(s):
    try:
        x = D(str(s).strip().replace("%", "").replace(".", "").replace(",", "."))
        return x if x.is_finite() else None
    except InvalidOperation:
        return None


def fmt(x):
    if x is None:
        return "—"
    return f"{x.quantize(D('.01'),ROUND_HALF_UP):,.2f}".translate(str.maketrans(",.",".,"))


def saldo(x, y):
    return None if None in (x,y) else x-y


def leitura(x):
    return "Pendente" if x is None else "Excesso" if x>0 else "Frustração" if x<0 else "Na previsão"


def fontes(q):
    t,c,rows,n=q
    if len(c)!=5 or not rows or not rows[-1][0].startswith("Total"):
        return q
    codigos=("01","02","05","91","92","95")
    if not all(re.match(r"^\d{2}(?:\D|$)",r[0]) for r in rows[:-1]):
        return q
    grupos={}
    for r in rows[:-1]:
        k=r[0][:2]
        grupos.setdefault(k if k in codigos else "Outras",[]).append(r[1:])
    dados=[]
    for k in (*codigos,"Outras"):
        if k in grupos:
            cols=[list(map(valor,col)) for col in zip(*grupos[k])]
            dados.append([k,*[fmt(sum(v)) if None not in v else "—" for v in cols]])
    return t,c,dados+[rows[-1]],"Outras reúne as demais fontes informadas." if "Outras" in grupos else ""


def meses_receita(q):
    titulo, cols, rows, nota = q
    if not rows or not rows[-1][0].startswith("Total") or len(cols)!=2:
        return q
    dados = []
    soma = D(0)
    for rotulo, s in rows[:-1]:
        x = valor(s)
        soma = None if x is None or soma is None else soma+x
        dados.append([rotulo,s,fmt(soma)])
    if len(dados)<2:
        return q
    n = (len(dados)+1)//2
    pares = [a+b for a,b in zip(dados[:n],dados[n:]+[["","",""]])]
    return (titulo,["Mês","No mês","Acumulado","Mês ","No mês ","Acumulado "],pares,"")


CREDITOS = (
    "Créditos suplementares e especiais • A projeção, por si só, não autoriza a abertura. Apure o excesso acumulado por fonte, considere a tendência "
    "do exercício e deduza os créditos extraordinários abertos. Exigem-se recursos disponíveis e não comprometidos, justificativa e autorização legal (Lei 4.320/64, arts. 42 e 43)."
)
LRF = (
    "Avaliar ao fim de cada bimestre se a receita comporta as metas de resultado primário e nominal. Se não comportar, "
    "promover a limitação de empenho e movimentação financeira por ato próprio nos 30 dias seguintes, conforme a LDO e as exceções do art. 9º da LRF."
)


def divergencia_pagamentos(despesas, ano):
    totais=[]
    for titulo,cols,rows,_ in despesas:
        if not rows or "Prefeitura" in titulo or len(cols)<4:
            continue
        if titulo.startswith("Movimentos mensais") and rows[-1][0].startswith("Total"):
            nome,linha="Movimentos mensais de despesas",rows[-1]
        elif titulo.startswith("Despesas por natureza") and rows[-1][0].startswith("Total"):
            nome,linha="Despesas por natureza",rows[-1]
        elif titulo.startswith("Despesas por exercício"):
            nome="Despesas por exercício"
            linha=next((r for r in rows if r[0]==str(ano)),None)
        else:
            continue
        if linha and valor(linha[-1]) is not None:
            totais.append((nome,valor(linha[-1])))
    grupos={}
    for nome,v in totais:
        grupos.setdefault(v,[]).append(nome)
    if len(grupos)<2:
        return ""
    lista=[" e ".join(nomes)+" • R$ "+fmt(v) for v,nomes in grupos.items()]
    return "Diferença de R$ "+fmt(max(grupos)-min(grupos))+" nos pagamentos.\n"+". ".join(lista)+"."


def distinguir(quadro):
    t,c,rows,n=quadro
    if t!="Resultados da Execução":
        return quadro
    nomes={"Receita arrecadada - despesa empenhada":"Orçamentário • receita − empenhos",
           "Receita arrecadada - despesa liquidada":"Gerencial • receita − liquidações"}
    return (t,c,[[nomes.get(r[0],r[0]),*r[1:]] for r in rows],
            "O resultado orçamentário considera a receita arrecadada e a despesa empenhada (Lei 4.320/64, art. 35). A comparação com a despesa liquidada é gerencial.")


def organizar(blocos,ano,mes,chave):
    qs=[q for pg in blocos.values() for q in pg]
    def get(prefixo):
        return next((q for q in qs if q[0].startswith(prefixo)),("",[],[],""))
    rec=list(blocos.get("Receitas",[]))
    des=list(blocos.get("Despesas",[]))
    if len(rec)<3 or len(des)<3 or not rec[0][0].startswith("Movimentos") or not des[0][0].startswith("Movimentos"):
        return blocos
    saida={}
    proj=get("Projeções para")
    cen=[r for r in proj[2] if r[0].startswith("Projeção da receita")]
    gastos=[r for r in proj[2] if r[0].startswith(("Uso integral da dotação","Média mensal dos empenhos"))]
    compar=get("Excesso ou frustração")
    resultado=get("Resultados da Execução")
    linhas=[]
    def add(tema,frase):
        linhas.append([tema,frase])
    add("Assunto",f"Análise técnica de {MESES[mes-1]} de {ano} • acumulado de janeiro a {MESES[mes-1]}.")
    rec[0]=meses_receita(rec[0])
    if "brutas" in rec[1][3] and len(rec[1][1]) == 5 and mes==12:
        rec[1]=(*rec[1][:3],"Valores brutos antes das deduções do Fundeb.")
    prev=None
    t,c,rows,n=rec[-1]
    if rows and len(c)==5 and rows[-1][0].startswith("Total"):
        prev=valor(rows[-1][2])
        real=valor(rows[-1][3])
        base=valor(compar[2][0][2]) if compar[2] else (prev*mes/12 if prev is not None else None)
        dif=saldo(real,base)
        nota="Meta informada" if compar[3].startswith("Meta acumulada") else "Previsão proporcional"
        if dif is not None:
            texto=f"{leitura(dif)} de R$ {fmt(abs(dif))} em relação à {nota.lower()} do período." if dif else "Arrecadação igual à previsão do período."
            add("Execução e cenários",texto)
        else:
            texto="Sem base para comparar a arrecadação com a previsão do período."
        rec[-1]=(t,c,rows,"" if dif is not None else texto)
    if cen:
        r=cen[0]
        diferenca=saldo(valor(r[1]),prev)
        colunas=["Indicador","Arrecadado","A arrecadar","Até 31/12","Desvio da previsão"]
        desvio=leitura(diferenca)+(" "+fmt(abs(diferenca)) if diferenca is not None else "")
        base=proj[3].split(". ")[0].rstrip(".")+".\n"+CREDITOS
        rec.insert(1,("Receita até 31/12",colunas,[[r[0],r[2],r[3],r[1],desvio]],base))
    else:
        rec[0]=(*rec[0][:3],CREDITOS)
    saida["Receitas"]=rec
    t,c,rows,n=des[2]
    if rows and len(c)==6 and rows[-1][0].startswith("Total"):
        fix=valor(rows[-1][1])
        vals=list(map(valor,rows[-1][3:]))
        if fix and None not in vals:
            a,b,d=[fmt(v*100/fix) for v in vals]
            des[2]=(t,c,rows,f"Da despesa fixada, {a}% foram empenhados, {b}% liquidados e {d}% pagos.")
    dotacao=rows[-1][2] if rows and len(c)==6 and rows[-1][0].startswith("Total") else "—"
    anual=valor(cen[0][1]) if cen else None
    if gastos:
        saldos=[saldo(anual,valor(r[1])) for r in gastos]
        from fechamento import metodologia_despesa
        nota=metodologia_despesa(mes)
        if valor(dotacao) is not None and valor(gastos[0][2]) is not None and valor(dotacao)<valor(gastos[0][2]):
            nota+=" Empenhos superiores à dotação. Confira o saldo."
        des.insert(1,("Projeção da despesa",["Método","Dotação atualizada","Empenhado","A empenhar","Até 31/12","Receita − despesa"],
                   [[r[0],dotacao,r[2],r[3],r[1],fmt(x)] for r,x in zip(gastos,saldos)],
                   nota.strip()))
    saida["Despesas"]=des
    grupo=[fontes(q) for q in blocos.get("Despesas por fonte",[]) if q[2] and q[2][0][0]!="Sem abertura"]
    rp=get("Restos a pagar do Executivo")
    if rp[2] and len(rp[2][-1])>=5:
        a,b,c,d=map(valor,rp[2][-1][1:5])
        msg=f"Pagos {fmt(100*b/a)}% das inscrições. " if a and b is not None else ""
        if None not in (a,b,c,d):
            msg += ("Saldo confere. " if a-b-c==d else f"Divergência de R$ {fmt(abs(a-b-c-d))} no saldo. ")
        grupo.append((*rp[:3],msg+"Conferir empenhos e caixa por fonte. O percentual pago não comprova regularidade."))
    if not any(q[0].startswith("Despesas por fonte") for q in grupo) and blocos.get("Despesas por fonte"):
        grupo=blocos["Despesas por fonte"][:1]+grupo
    if not rp[2]:
        grupo.extend(q for q in blocos.get("Restos a pagar",[]) if any(valor(r[-1]) is not None for r in q[2]))
    if grupo:
        saida["Despesas por fonte e restos a pagar"]=grupo
    ind=[]
    res=[r for r in resultado[2] if "empenhada" in r[0] or "liquidada" in r[0]]
    if res:
        ind.append(distinguir(("Resultados da Execução",resultado[1],res,"")))
        trechos=[("Orçamentário" if "empenhada" in r[0] else "Gerencial por liquidação")+f" • {r[3].lower()} de R$ {fmt(abs(valor(r[2])))}" for r in res if valor(r[2]) is not None]
        if trechos:
            add("Execução e cenários",". ".join(trechos)+".")
    previstos=[]
    if cen and anual is None:
        add("Execução e cenários","Projeção pendente. Conferir os meses equivalentes do ano anterior.")
    elif cen:
        add("Execução e cenários",f"Projeção da receita • R$ {cen[0][3]} a arrecadar e R$ {cen[0][1]} até 31/12.")
        for g in gastos:
            x=saldo(anual,valor(g[1]))
            previstos.append(x)
            if x is not None:
                leitura_saldo="déficit" if x<0 else "superávit" if x>0 else "equilíbrio"
                add("Execução e cenários",f"{g[0]} • {leitura_saldo} projetado de R$ {fmt(abs(x))}.")
    cam=get("Câmara • duodécimos")
    rep=get("Duodécimos •")
    total=next((r[4] for r in rep[2] if r[0]=="Acumulado"),"—")
    status="conferir valores e datas"
    if "Após o dia 20" in cam[3] or "Repasse insuficiente" in cam[3] or "acima do teto anual" in cam[3]:
        status="indício de irregularidade. Conferir o cronograma e os comprovantes"
    elif "Datas até o dia 20" in cam[3] and rep[2] and len(rep[2])==mes+1 and all(valor(r[1]) is not None and valor(r[1])==valor(r[4]) and r[5]!="Divergência" for r in rep[2][:-1]):
        status="valores e prazos regulares no período"
    add("Execução e cenários","Repasses à Câmara • "+("R$ "+total+". " if total!="—" else "total indisponível. ")+status.capitalize()+".")
    fiscal=get("Resultados fiscais")
    rcl=next((r[2] for r in resultado[2] if "corrente líquida" in r[0].lower()),"—")
    if fiscal[2]:
        ind.append((*fiscal[:3],"Receita corrente líquida dos últimos 12 meses • "+("R$ "+rcl if rcl!="—" else "indisponível")+". Metas anuais da LDO."))
        comparacoes=[]
        for r in fiscal[2]:
            if valor(r[3]) is not None:
                comparacoes.append(f"{r[0].split(' •')[0]} R$ {fmt(abs(valor(r[3])))} "+("abaixo" if valor(r[3])<0 else "acima" if valor(r[3])>0 else "de diferença"))
        if comparacoes:
            add("Metas e limites","Comparação parcial com a meta anual • "+", ".join(comparacoes)+".")
    elif rcl!="—":
        ind.append(("Receita corrente líquida",["Período","Valor"],[["Últimos 12 meses",rcl]],""))
    lim=get("Limites e aplicações")
    if lim[2]:
        ind.append(lim)
    pend=[]
    prejudicada=[]
    pessoal=[]
    for r in lim[2]:
        if not r[0].startswith(("Ensino","Fundeb","Saúde","Pessoal","Dívida","ETI")):
            continue
        if r[5]=="Análise prejudicada":
            prejudicada.append(r[0].split(" •")[0])
        elif valor(r[4]) is None or "Diverg" in r[5]:
            pend.append(r[0])
        elif r[0].startswith("Pessoal") and r[5]=="Dentro do limite":
            pessoal.append(r[0].split("•")[-1].strip()+" "+r[4])
        else:
            add("Metas e limites",f"{r[0]} • {r[4]} • {r[5].lower()} ({r[3]}).")
    if pessoal:
        add("Metas e limites","Pessoal dentro dos limites • "+", ".join(pessoal)+".")
    if ind:
        saida["Resultados e limites"]=ind
    parecer=blocos.get(chave)
    if parecer:
        linhas.extend(r for r in parecer[0][2] if r[0]=="Conferência local" or "validada no cliente" in r[1].lower())
        if pend:
            add("A conferir","Confirmar os valores de "+", ".join(pend).replace(" • ", " – ")+".")
        if prejudicada:
            add("Recomendações","Conferir as bases e despesas elegíveis nos demonstrativos do AUDESP antes de concluir sobre as aplicações.")
            add("A conferir","Análise prejudicada por falta de confirmação no TCE-SP • "+", ".join(dict.fromkeys(prejudicada))+".")
        divergencia=divergencia_pagamentos(des,ano)
        if divergencia:
            add("A conferir",divergencia)
            add("Recomendações","Conciliar pagamentos e estornos por mês, órgão e fonte antes de validar o total.")
        if any(r[3]=="Déficit" for r in res) or any(v is not None and v<0 for v in previstos):
            add("Recomendações","Rever os empenhos a liquidar e ajustar novos compromissos à receita esperada até dezembro.")
        add("Recomendações",LRF)
        for r in lim[2]:
            if any(s in r[5] for s in ("Abaixo do mínimo","Acima do máximo","Prudencial","Alerta")):
                add("Recomendações",r[0]+" • revisar a base e definir medidas de ajuste.")
        grupos={"Como está a administração?":[], "Onde estão os riscos?":[], "O que precisa ser feito?":[]}
        for tema,frase in linhas:
            if tema=="Assunto":
                continue
            destino=0
            if tema=="Recomendações":
                destino=2
            elif tema=="A conferir" or "projetado de" in frase or "Repasses à Câmara" in frase or "meta anual" in frase:
                destino=1
            grupos[list(grupos)[destino]].extend(frase.splitlines())
        linhas=[[k,v] for k,frases in grupos.items() for v in frases]
        linhas.extend(r for r in parecer[0][2] if r[0] in ("Emissão","Responsável"))
        saida[chave]=[(parecer[0][0],["Tema","Análise"],linhas,"")]
    return saida
