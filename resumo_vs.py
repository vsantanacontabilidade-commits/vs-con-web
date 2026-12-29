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
    cen=[r for r in proj[2] if r[0].startswith("R1 ")]
    gastos=[r for r in proj[2] if r[0].startswith(("D1 ","D2 "))]
    compar=get("Excesso ou frustração")
    resultado=get("Resultados acumulados")
    linhas=[]
    def add(tema,frase):
        linhas.append([tema,frase])
    add("Assunto",f"Análise técnica de {MESES[mes-1]} de {ano} • acumulado de janeiro a {MESES[mes-1]}.")
    rec[0]=meses_receita(rec[0])
    if "brutas" in rec[1][3]:
        rec[1]=(*rec[1][:3],"Valores brutos antes das deduções do Fundeb.")
    prev=None
    t,c,rows,n=rec[2]
    if rows and len(c)==5 and rows[-1][0].startswith("Total"):
        prev=valor(rows[-1][2])
        real=valor(rows[-1][3])
        base=valor(compar[2][0][2]) if compar[2] else (prev*mes/12 if prev is not None else None)
        dif=saldo(real,base)
        nota="Meta informada" if compar[3].startswith("Meta acumulada") else "Previsão proporcional"
        if dif is not None:
            texto=f"{nota} de R$ {fmt(base)}. {leitura(dif)} de R$ {fmt(abs(dif))} no período."
            add("Execução e cenários",texto)
        else:
            texto="Sem base para comparar a arrecadação com a previsão do período."
        rec[2]=(t,c,rows,texto)
    if cen:
        r=cen[0]
        diferenca=saldo(valor(r[1]),prev)
        colunas=["Método","Arrecadado","A arrecadar","Até 31/12","Desvio da previsão"]
        desvio=leitura(diferenca)+(" "+fmt(abs(diferenca)) if diferenca is not None else "")
        base=proj[3].split(". ")[0].rstrip(".")+"."
        base += " R2 • Média mensal da receita não utilizada na projeção."
        rec.insert(1,("Projeção da receita",colunas,[[r[0],r[2],r[3],r[1],desvio]],base))
    saida["Receitas"]=rec
    t,c,rows,n=des[2]
    if rows and len(c)==6 and rows[-1][0].startswith("Total"):
        fix=valor(rows[-1][1])
        vals=list(map(valor,rows[-1][3:]))
        if fix and None not in vals:
            a,b,d=[fmt(v*100/fix) for v in vals]
            des[2]=(t,c,rows,f"Da despesa fixada, {a}% foram empenhados, {b}% liquidados e {d}% pagos.")
        if des[0][2]:
            dif=saldo(vals[-1],valor(des[0][2][-1][-1]))
            if dif:
                des[0]=(*des[0][:3],f"Conferir a diferença de R$ {fmt(abs(dif))} entre os pagamentos mensais e o total por natureza.")
    anual=valor(cen[0][1]) if cen else None
    if gastos:
        saldos=[saldo(anual,valor(r[1])) for r in gastos]
        des.insert(1,("Projeção da despesa",["Método","Empenhado","A empenhar","Até 31/12","Receita − despesa"],
                   [[r[0],r[2],r[3],r[1],fmt(x)] for r,x in zip(gastos,saldos)],
                   "Para estimar os novos empenhos, multiplique a dotação atualizada ÷ 12 ou a média dos empenhos pelos meses restantes."))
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
        ind.append(("Resultados acumulados",resultado[1],res,""))
        trechos=[f"{r[3]} de R$ {fmt(abs(valor(r[2])))} pela despesa {r[0].split()[-1]}" for r in res if valor(r[2]) is not None]
        if trechos:
            add("Execução e cenários",". ".join(trechos)+".")
    previstos=[]
    if cen and anual is None:
        add("Execução e cenários","Projeção pendente. Conferir os meses equivalentes do ano anterior.")
    elif cen:
        add("Execução e cenários",f"R1 • Histórico corrigido pela inflação • R$ {cen[0][3]} a arrecadar e R$ {cen[0][1]} até 31/12.")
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
        for r in fiscal[2]:
            if valor(r[3]) is not None:
                add("Metas e limites",f"{r[0]} • R$ {fmt(abs(valor(r[3])))} "+("abaixo da meta anual." if valor(r[3])<0 else "acima da meta anual." if valor(r[3])>0 else "de diferença para a meta anual."))
    elif rcl!="—":
        ind.append(("Receita corrente líquida",["Período","Valor"],[["Últimos 12 meses",rcl]],""))
    lim=get("Limites e aplicações")
    if lim[2]:
        ind.append(lim)
    pend=[]
    pessoal=[]
    for r in lim[2]:
        if not r[0].startswith(("Ensino","Fundeb","Saúde","Pessoal","Dívida")):
            continue
        if valor(r[4]) is None or "Diverg" in r[5]:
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
        linhas.extend(r for r in parecer[0][2] if r[0]=="Conferência local")
        if pend:
            add("A conferir","Confirmar os valores de "+", ".join(pend).replace(" • ", " – ")+".")
        primario=any(len(r)>3 and valor(r[3]) is not None and valor(r[3])<0 and "Primário" in r[0] for r in fiscal[2])
        deficit=any(r[3]=="Déficit" for r in res) or any(v is not None and v<0 for v in previstos)
        if primario and deficit:
            add("Recomendações","Rever os empenhos a liquidar, adequar novos gastos à arrecadação e comparar a projeção do primário com a meta da LDO.")
        elif primario:
            add("Recomendações","Comparar a projeção do resultado primário com a meta da LDO.")
        elif deficit:
            add("Recomendações","Revisar os empenhos a liquidar e ajustar novos compromissos à receita esperada até dezembro.")
        for r in lim[2]:
            if any(s in r[5] for s in ("Abaixo do mínimo","Acima do máximo","Prudencial","Alerta")):
                add("Recomendações",r[0]+" • revisar a base e definir medidas de ajuste.")
        linhas.extend(r for r in parecer[0][2] if r[0] in ("Emissão","Responsável"))
        saida[chave]=[(parecer[0][0],["Tema","Análise"],linhas,"")]
    return saida
