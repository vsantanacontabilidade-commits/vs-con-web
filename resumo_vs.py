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
    lista=[" e ".join(nomes)+" R$ "+fmt(v) for v,nomes in grupos.items()]
    return "Pagamentos divergem em R$ "+fmt(max(grupos)-min(grupos))+".\n"+". ".join(lista)+"."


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
    texto=""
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
        grupo=blocos["Despesas por fonte"][-1:]+grupo
    if not rp[2]:
        grupo.extend(q for q in blocos.get("Restos a pagar",[]) if any(valor(r[-1]) is not None for r in q[2]))
    if grupo:
        saida["Despesas por fonte e restos a pagar"]=grupo
    if blocos.get("Resultado financeiro"):
        saida["Resultado financeiro"]=blocos["Resultado financeiro"]
    ind=[]
    res=[r for r in resultado[2] if "empenhada" in r[0] or "liquidada" in r[0]]
    if res:
        ind.append(distinguir(("Resultados da Execução",resultado[1],res,"")))
    orc=next((valor(r[2]) for r in res if "empenhada" in r[0]),None)
    ger=next((valor(r[2]) for r in res if "liquidada" in r[0]),None)
    cam=get("Câmara • duodécimos")
    rep=get("Duodécimos •")
    total=next((r[4] for r in rep[2] if r[0]=="Acumulado"),"—")
    status="conferir valores e datas"
    if "Após o dia 20" in cam[3] or "Repasse insuficiente" in cam[3] or "acima do teto anual" in cam[3]:
        status="indício de irregularidade. Conferir o cronograma e os comprovantes"
    elif "Datas até o dia 20" in cam[3] and rep[2] and len(rep[2])==mes+1 and all(valor(r[1]) is not None and valor(r[1])==valor(r[4]) and not r[5].startswith("Divergência") for r in rep[2][:-1]):
        status="valores e prazos regulares no período"
    fiscal=get("Resultados fiscais")
    rcl=next((r[2] for r in resultado[2] if "corrente líquida" in r[0].lower()),"—")
    if fiscal[2]:
        ind.append((*fiscal[:3],"Receita corrente líquida dos últimos 12 meses • "+("R$ "+rcl if rcl!="—" else "indisponível")+". Metas anuais da LDO."))
    elif rcl!="—":
        ind.append(("Receita corrente líquida",["Período","Valor"],[["Últimos 12 meses",rcl]],""))
    for prefixo in ("Município • resultados fiscais", "Referência bimestral de limites"):
        anterior=get(prefixo)
        if anterior[2]:
            ind.append(anterior)
    lim=get("Limites e aplicações")
    if lim[2]:
        ind.append(lim)
    sazonal=get("Projeção sazonal até 31/12")
    if sazonal[2]:
        ind.append(sazonal)
    if ind:
        saida["Resultados e limites"]=ind
    parecer=blocos.get(chave)
    if not parecer:
        return saida

    from preventiva_vs import margem, conferir as revisar
    testes=revisar(qs,ano)
    conclusao, favor, riscos, conferir, acoes = [], [], [], [], []
    for titulo,cols,rows,_ in blocos.get("Resultado financeiro",[]):
        if not titulo.startswith("Liquidez"):
            continue
        for col_idx,col in enumerate(cols[1:],1):
            if col=="Memória de cálculo":
                continue
            partes=[]
            for row in rows:
                if not row[0].startswith("(=)"):
                    continue
                v=valor(row[col_idx])
                if v is None:
                    partes=["não pôde ser apurada"]
                    break
                met=row[0].split(" • ")[-1]+" " if " • " in row[0] else ""
                partes.append(met+("indica insuficiência de " if v<0 else "apresenta saldo de ")+"R$ "+fmt(abs(v)))
            if partes:
                destino=conferir if v is None else riscos if any("insuficiência" in x for x in partes) else conclusao
                abrangencia="No Tesouro (01 e 91)" if "Tesouro" in col else "No conjunto das fontes"
                assunto=titulo.replace(" - média dos empenhos", " pela média dos empenhos").replace(" - saldo integral da dotação", " pelo saldo integral da dotação")
                destino.append(abrangencia+", a "+assunto[:1].lower()+assunto[1:]+" "+ " e ".join(partes)+".")
    if blocos.get("Resultado financeiro"):
        acoes.append("Conciliar o caixa e os compromissos por fonte. Reservar os repasses externos ao saldo de dotação antes de autorizar novos empenhos.")
    diferencas=[]
    inconsistentes=set()
    for item in testes:
        if item["Situação"]!="Conferir":
            continue
        titulo,teste,msg=item["Quadro"],item["Verificação"],item["Resultado"]
        if titulo.startswith("Despesas por natureza") and msg.startswith("Total menos"):
            diferencas.append(teste.lower()+" "+msg.split(" = ")[-1])
        elif titulo.startswith("Receitas por natureza") and "acima da previsão" in msg:
            conferir.append(f"Receita {teste.lower()} acima da previsão em "+msg.split("em ")[-1].split(". ")[0]+". Verificar a origem e a recorrência.")
        elif titulo.startswith("Limites e aplicações"):
            inconsistentes.add(teste)
        elif titulo=="Restos a pagar por fonte":
            riscos.append("Restos a pagar da fonte "+teste+" — "+msg+". Conferir cobertura de caixa.")
        elif titulo.startswith(("Projeção financeira","Comparativo entre exercícios")):
            riscos.append(teste+" — "+msg)
        elif titulo in ("Receitas","Despesas") and teste!="Pagamento":
            conferir.append(teste+" — "+msg)
    if diferencas:
        conferir.append("Dotações sem detalhamento por natureza — "+", ".join(diferencas)+". Conferir a composição.")
    if orc is not None:
        situacao="déficit" if orc<0 else "superávit" if orc>0 else "equilíbrio"
        frase=f"Até {MESES[mes-1]}, o Município registrou {situacao} orçamentário"
        frase+=(f" de R$ {fmt(abs(orc))}" if orc else "")+" pelo critério da despesa empenhada."
        if ger is not None and ger>=orc:
            frase+=f" Os empenhos a liquidar somam R$ {fmt(ger-orc)}."
            if ger>0:
                frase+=f" A arrecadação superou as liquidações em R$ {fmt(ger)}. Essa diferença não representa caixa livre."
            elif ger<0:
                frase+=f" Mesmo considerando apenas as liquidações, a receita ficou R$ {fmt(-ger)} abaixo da despesa."
        conclusao.append(frase)
    else:
        conclusao.append("Falta conferir a arrecadação e os empenhos para apurar o resultado orçamentário.")
    if orc is None and texto:
        conclusao.append(texto)
    if mes<12:
        m=margem(anual,gastos,valor(cen[0][2]) if cen else None,orc)
        if m:
            espaco,novos,ajuste=m
            if espaco>=0:
                conclusao.append(f"A receita projetada comporta R$ {fmt(espaco)} em novos empenhos até dezembro. Pelo ritmo atual, a estimativa é de R$ {fmt(novos)}.")
            else:
                conclusao.append(f"Mesmo sem novos empenhos, faltariam R$ {fmt(-espaco)} para cobrir os compromissos já assumidos.")
            if espaco<0:
                acoes.append("Finanças deve reavaliar os empenhos vigentes e a previsão de receita. Suspender novos gastos discricionários, isoladamente, não cobriria a diferença.")
            elif ajuste>0:
                acoes.append(f"Recomenda-se revisar R$ {fmt(ajuste)} em despesas previstas, preservar as obrigações legais e conferir o caixa por fonte.")
        cenarios={r[0]:saldo(anual,valor(r[1])) for r in gastos}
        media=cenarios.get("Média mensal dos empenhos")
        integral=cenarios.get("Uso integral da dotação")
        if media is not None and media<0 and integral is not None and integral<0:
            if not m:
                conclusao.insert(0,"A VS recomenda cautela com novos compromissos. Os dois cenários indicam déficit.")
            riscos.append(f"Déficit estimado em 31/12 de R$ {fmt(-media)} pelo ritmo dos empenhos ou R$ {fmt(-integral)} pelo uso integral da dotação.")
        else:
            for metodo,v in cenarios.items():
                if v is not None:
                    (riscos if v<0 else favor).append(f"{metodo} resulta em saldo projetado de R$ {fmt(v)} em 31/12.")
        if not cenarios or None in cenarios.values():
            conferir.append("Projeção incompleta. Verificar a série de receitas e a execução da despesa.")
        if (orc is not None and orc<0) or any(v is not None and v<0 for v in cenarios.values()):
            if not m or m[2]<=0:
                acoes.append("Finanças deve revisar os empenhos a liquidar e conferir o caixa e a receita esperada por fonte antes de autorizar novas despesas.")
    elif orc is not None and orc<0:
        acoes.append("No encerramento, a Contabilidade deve conciliar os empenhos, os restos a pagar e o caixa por fonte.")
    if get("Referência bimestral de limites")[2]:
        conferir.append("Os limites e resultados fiscais são referências do bimestre anterior. Conferir os saldos do mês antes de concluir.")
    for r in fiscal[2]:
        if valor(r[3]) is not None and any(k in r[0].lower() for k in ("primário","nominal")) and valor(r[3])<0:
            riscos.append(f"O resultado {r[0].split(' •')[0].lower()} ficou R$ {fmt(-valor(r[3]))} abaixo da meta anual."+(" A diferença parcial, por si só, não comprova descumprimento." if mes<12 else ""))
    faltou_repasse=""
    if total=="—" or "regulares" not in status:
        camara="Duodécimos. "+("Total indisponível. " if total=="—" else "")+status.capitalize()+"."
        if "irregularidade" in status:
            conferir.append(camara)
        else:
            faltou_repasse=camara
    faltas=[]
    for r in lim[2]:
        nome,est=r[0],r[5]
        if nome in inconsistentes:
            conferir.append(nome+" — percentual incompatível com a base e o valor computado. Recalcular antes de validar.")
        elif est in ("Análise prejudicada","Estimativa MSC"):
            faltas.append(nome.split(" •")[0])
        elif "Diverg" in est or valor(r[4]) is None:
            if nome.startswith(("Ensino","Saúde","Fundeb","ETI","Pessoal","Dívida")) or "Diverg" in est:
                conferir.append(nome+" requer conferência da base e do valor apurado.")
        elif est in ("Atende no período","Dentro do limite"):
            favor.append(nome.replace("Pessoal • ","Pessoal ").replace(" • MDE","").replace("Dívida consolidada líquida","DCL")+" "+r[4])
        elif any(s in est for s in ("Abaixo","Acima","Prudencial","Alerta")):
            riscos.append(f"{nome} atingiu {r[4]} ({est.lower()}).")
            acoes.append("Revisar o cálculo de "+nome+" e definir medidas de ajuste.")
    if faltas:
        temas=list(dict.fromkeys(faltas))
        lista=", ".join(temas[:-1])+" e "+temas[-1] if len(temas)>1 else temas[0]
        conferir.append("Análise prejudicada por falta de confirmação dos dados de "+lista+".")
        acoes.append("Conferir in loco com a Contabilidade do município as receitas vinculadas, os rendimentos e as despesas elegíveis de "+lista+". Registrar os documentos que fundamentam a validação.")
    if total!="—":
        conclusao.append(f"Os repasses à Câmara somaram R$ {total}.")
    if faltou_repasse:
        conferir.append("Não foi possível confirmar os valores devidos ou as datas dos duodécimos da Câmara.")
        acoes.append("Conferir valores e datas dos repasses à Câmara nos extratos e comprovantes do município.")
    divergencia=divergencia_pagamentos(des,ano)
    if divergencia:
        conferir.insert(0,divergencia.replace("\n"," "))
        acoes.append("A Contabilidade deve conciliar pagamentos e estornos por mês, órgão e fonte antes de validar o total.")
    acoes.append("Se a avaliação bimestral indicar risco de insuficiência de receita para a meta primária ou nominal, cada Poder deve limitar empenhos e movimentação financeira por ato próprio nos 30 dias seguintes, conforme a LDO e as exceções do art. 9º da LRF.")
    orig=parecer[0][2]
    for _,aviso in orig:
        if "Pendência informada em " in aviso or "Situação a verificar." in aviso:
            conferir.append(aviso)
    if any("Pendência informada em " in a or "Situação a verificar." in a for a in conferir):
        acoes.append("Conferir in loco o teor dos alertas, as respostas e as decisões. A publicação não comprova pendência atual.")
    conclusao.extend(r[1] for r in orig if r[0]=="Conferência local" or "validada no cliente" in r[1].lower())
    from parecer_vs import PERGUNTAS
    linhas=[]
    if sazonal[2]:
        from sazonal_vs import mensagens
        riscos.extend(mensagens(sazonal))
    if not riscos and not conferir:
        riscos.append("Não foram identificados riscos nos itens com dados suficientes para análise.")
    for tema,frases in [(PERGUNTAS[0],conclusao),(PERGUNTAS[0],favor),
                         (PERGUNTAS[1],riscos),(PERGUNTAS[1],conferir),(PERGUNTAS[2],acoes)]:
        if frases:
            if frases is favor:
                frases=[". ".join(favor)+"."] if any("projetado" in f for f in favor) else ["Dentro dos limites apurados — "+", ".join(favor)+"."]
            linhas.extend([tema,f] for f in frases)
    linhas.extend(r for r in orig if r[0] in ("Emissão","Responsável"))
    saida[chave]=[(parecer[0][0],["Tema","Análise"],linhas,"")]
    return saida
