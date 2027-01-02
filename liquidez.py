"""Liquidez gerencial. Todos os fluxos usam o mesmo ente, fonte e data-base."""
from decimal import Decimal as D, ROUND_HALF_UP
from resumo_vs import fmt, valor
import msc_liquidez as msc

CAMPOS = {
    "disp":"Disponibilidade final bruta", "proc":"RP processados em aberto",
    "nproc":"RP não processados em aberto", "ajuste":"Ajuste extraorçamentário com sinal",
    "dot":"Dotação atualizada", "emp":"Empenhado acumulado",
    "liq":"Liquidado acumulado", "pago":"Pago no exercício, sem RP",
    "rec":"Receita dos meses restantes", "rep":"Repasses futuros à Câmara",
    "inc":"Parcela desses repasses já na dotação"
}

def cent(x):
    return D(str(x)).quantize(D(".01"), rounding=ROUND_HALF_UP) if x is not None else None

def saldo(base,*menos):
    if base is not None and None not in menos:
        return base-sum(menos)

def calcular(mes, dados, escopo="Prefeitura", *, parcial=False):
    if not 1<=mes<=12:
        raise ValueError("Mês inválido.")
    if isinstance(dados.get("ajuste"), str) and not dados["ajuste"].strip():
        dados = dict(dados, ajuste=None)
    disp,proc,nproc,aj,dot,e,l,p,rec,rep,inc=[cent(dados.get(k)) for k in CAMPOS]
    avisos=[]
    if aj is None or aj == 0:
        aj=D("0.00")
        avisos.append("Ajuste extraorçamentário em R$ 0,00. " + (
            "Valor presumido por falta de informação." if dados.get("ajuste") is None
            else "Zero informado."))
    if escopo=="Consolidado":
        rep=inc=D(0)
        avisos.append("Repasses internos eliminados no consolidado.")
    if mes==12:
        rec=rep=inc=D(0)
    rp=proc+nproc if None not in (proc,nproc) else None
    if proc is None and nproc is None:
        rp=cent(dados.get("rp"))
    pagar,liquidar=saldo(l,p),saldo(e,l)
    atual=saldo(disp,rp,pagar,liquidar,-aj if aj is not None else None)
    if parcial and atual is None and any(x is not None for x in (disp,rp,pagar,liquidar)):
        atual=(disp or D(0))-(rp or D(0))-(pagar or D(0))-(liquidar or D(0))+aj
        avisos.extend([msc.ALERTA,"Liquidez parcial do Tesouro. Linhas sem saldo foram excluídas da soma."])
    if any(x is not None and x<0 for x in (rp,proc,nproc,pagar,liquidar,e,l,p)):
        atual=None
        avisos.append("Conferir RP e ordem dos estágios da despesa.")
    bruto=saldo(dot,e)
    novos=saldo(bruto,inc)
    media=cent(e*(12-mes)/mes) if e is not None else None
    if mes==12:
        novos=media=D(0)
    elif any(x is not None and x<0 for x in (rep,inc,novos)) or (None not in (rep,inc) and inc>rep):
        novos=media=None
        avisos.append("Rever a dotação e a parcela de repasses incluída.")
    elif inc is None:
        novos=media=None
    elif media is not None and novos is not None and media>novos:
        avisos.append("A média excede a dotação disponível.")
    finais=[saldo(atual,-rec if rec is not None else None,x,rep) for x in (novos,media)]
    if None in finais:
        necessarios=["disp","rp","liq","pago","emp","ajuste"]
        if mes<12:
            necessarios.extend(["rec","dot","rep","inc"])
        valores=dict(disp=disp,rp=rp,liq=l,pago=p,emp=e,ajuste=aj,rec=rec,dot=dot,rep=rep,inc=inc)
        nomes=dict(CAMPOS,rp="saldo de restos a pagar")
        if escopo=="Câmara":
            nomes["rec"]="duodécimos líquidos a receber"
        faltam=[nomes[k].lower() for k in necessarios if valores[k] is None]
        if faltam:
            avisos.append("Faltam dados de "+", ".join(faltam)+".")
    return dict(dot=dot, emp=e, novos=novos, media=media, disp=disp, rp=rp,
                pagar=pagar, liquidar=liquidar, ajuste=aj, atual=atual, rec=rec,
                rep=rep, inc=inc, integral=finais[0], ritmo=finais[1], avisos=avisos)


def entrada_orgao(p,perfil):
    import streamlit as st
    filtro=p.get("filtro_fonte")
    chave=str(("saldo_entidade",p["ibge"],p["ano"],p["fim"],p.get("orgao"),filtro))
    dados={}
    colunas=st.columns(2)
    for i,(k,label) in enumerate(CAMPOS.items()):
        if k in ("rep","inc") and perfil!="Prefeitura":
            dados[k]=0
            continue
        if k in ("rec","rep","inc") and p["fim"]==12:
            continue
        if k=="rec":
            label="Duodécimos líquidos a receber" if perfil=="Câmara" else "Ingressos líquidos previstos até dezembro"
        dados[k]=colunas[i%2].number_input(label,value=None,format="%.2f",key=chave+k)
    st.caption("Informe somente os saldos do órgão e da fonte selecionados. Use zero quando confirmado.")
    return [(perfil,"",dados)]


def completar_orgao(p,d,fonte,linhas):
    from gerencial import recortar
    v,_,completos,_=recortar(p)
    if not fonte:
        if d.get("dot") is None:
            d["dot"]=v.get("Dotação atualizada")
        for k,n in (("emp","Empenhada"),("liq","Liquidada"),("pago","Paga")):
            if d.get(k) is None and n in completos:
                d[k]=v.get(n)
    if not fonte and "Receita arrecadada" in completos and d.get("rec") is None:
        for r in linhas((p.get("orgao") or "Todos os órgãos")+" • "):
            if len(r)==5 and r[0]=="Receita arrecadada":
                d["rec"]=saldo(valor(r[4]),valor(r[3]))
    return completos

def completar_rp(p,d,fonte,linhas):
    rp=linhas(f"Restos a pagar por fonte • {p['ano']}")
    if all(d.get(k) is None for k in ("proc","nproc","rp")):
        codigos=("01","91") if fonte else ("Total informado",)
        if fonte and any(sum(r[0] == k for r in rp) != 1 for k in codigos):
            return
        saldos=[valor(r[-1]) for r in rp if r[0] in codigos or
                (not fonte and r[0] == "Total")]
        if len(saldos)==len(codigos) and None not in saldos:
            d["rp"]=sum(saldos)
        elif not fonte and (not rp or rp[0][0]=="Sem abertura"):
            d["rp"]=msc.saldo_anexo7(p)


def tesouro(p,d):
    """Exige códigos locais e a mesma abrangência dos dois exercícios."""
    import tcesp
    import fontes_recurso as fr
    if p.get("filtro_fonte"):
        return
    if any(d.get(k) is None for k in ("dot","emp","liq","pago")):
        por_fonte=[]
        for codigo in fr.TESOURO_LOCAL:
            v,cobertura=msc.execucao_local(p,codigo)
            por_fonte.append((v,cobertura))
        for k,n in (("dot","Dotação atualizada"),("emp","Empenhada"),("liq","Liquidada"),("pago","Paga")):
            if d.get(k) is None and all(v.get(n) is not None and (k=="dot" or n in ok) for v,ok in por_fonte):
                d[k]=sum(cent(v[n]) for v,_ in por_fonte)
    if d.get("rec") is not None or p["fim"]==12 or p.get("taxa_cenario") is None:
        return
    prev=dict(p,ano=p["ano"]-1,inicio=p["fim"]+1,fim=12,tcesp=p.get("anterior") or {})
    df=tcesp.movimentos(prev,"receitas")
    if df.empty:
        return
    local=fr.codigos(df,fr.CAMPOS["Fonte de recurso"])
    stn=fr.codigos(df,fr.CAMPOS["Fonte STN"])
    if (local.eq("") & stn.eq("")).any():
        return
    grupo=df.loc[fr.filtro_tesouro(df.assign(local=local,stn=stn),"local","stn")]
    if grupo.competencia.nunique()==12-p["fim"] and grupo.centavos.notna().all():
        base=D(int(grupo.centavos.sum()))/100
        d["rec"]=cent(base*(1+D(str(p["taxa_cenario"]))/100))


def status_auditoria(resultado, notas):
    """A classificação se refere somente à coluna de liquidez do período."""
    if resultado["atual"] is None:
        return "BLOQUEADO"
    if (any(msc.ALERTA in n or "diverge" in n or "sem conversão" in n for n in notas)
            or any("presumido" in n for n in resultado["avisos"])):
        return "ALERTA_DIVERGENCIA"
    return "APROVADO"


def montar(p,paginas,entradas):
    qs=[q for pg in paginas for q in pg]
    def linhas(prefixo):
        return next((q[2] for q in qs if q[0].startswith(prefixo)),[])
    saida=[]
    foto=None
    nacional=False
    p=dict(p, _execucao_local={})  # restrito a esta montagem e a este órgão
    for escopo,fonte,dados in entradas:
        d=dict(dados)
        def preencher(k,v):
            if d.get(k) is None:
                d[k]=valor(v)
        if p.get("inicio",1)!=1:
            saida.append(calcular(p["fim"],d,escopo))
            continue
        if p.get("orgao") or p.get("filtro_fonte"):
            completos=completar_orgao(p,d,fonte,linhas)
            completar_rp(p,d,fonte,linhas)
        if escopo=="Prefeitura":
            rs=linhas(f"Despesas por fonte • {p['ano']} • Prefeitura")
            if not rs and p.get("orgao") and not p.get("filtro_fonte"):
                import tcesp
                if tcesp.categoria(p["orgao"])=="Prefeitura" and {"Empenhada","Liquidada","Paga"}.issubset(completos):
                    rs=linhas(f"Despesas por fonte • {p['ano']}")
            selecionadas=[r for r in rs if (str(r[0]).strip() in ("01","91") if fonte else r[0].startswith("Total"))]
            if (fonte and sorted(r[0] for r in selecionadas)==["01","91"]) or (not fonte and len(selecionadas)==1):
                for k,coluna in zip(("dot","emp","liq","pago"),zip(*(r[1:5] for r in selecionadas))):
                    valores=[valor(x) for x in coluna]
                    if d.get(k) is None and None not in valores:
                        d[k]=sum(valores)
            if not fonte and d.get("rp") is None and not p.get("orgao") and not p.get("filtro_fonte"):
                # Usar somente o quadro do Executivo da própria competência.
                total_exec = next((valor(r[-1]) for r in linhas("Restos a pagar do Executivo")
                                   if r[0] == "Total"), None)
                if total_exec is not None and d.get("proc") is None and d.get("nproc") is None:
                    d["rp"] = total_exec
                for r in linhas("Restos a pagar do Executivo"):
                    if d.get("rp") is None and r[0] in ("Processados","Não processados"):
                        preencher("proc" if r[0]=="Processados" else "nproc",r[-1])
        elif not fonte and escopo=="Consolidado" and not p.get("filtro_fonte"):
            for r in linhas("Despesas por natureza • "+str(p["ano"])):
                if r[0].startswith("Total") and len(r)==6:
                    for k,x in zip(("dot","emp","liq","pago"),r[2:]):
                        preencher(k,x)
            for r in linhas("Projeções para"):
                if r[0]=="Projeção da receita":
                    preencher("rec",r[3])
        if escopo=="Consolidado" and not p.get("filtro_fonte"):
            completar_rp(p,d,fonte,linhas)
        falha_local=False
        if fonte and (escopo=="Consolidado" or p.get("orgao")):
            try:
                tesouro(p,d)
            except Exception:
                msc.LOG.exception("Histórico Tesouro IBGE=%s ano=%s",p.get("ibge"),p["ano"])
                falha_local=True
        if not fonte and escopo=="Consolidado" and not p.get("filtro_fonte"):
            for r in linhas("Orçamento e arrecadação • comparação anual"):
                if r[0].startswith("Projeção de "):
                    preencher("rec",r[1])
        notas=[]
        if msc.aplicavel(p,escopo):
            try:
                if foto is None:
                    foto=msc.carregar(p)
                notas,stn=msc.completar(p,escopo,fonte,d,dados,foto)
                nacional=nacional or stn
            except Exception:
                msc.LOG.exception("Liquidez IBGE=%s ano=%s mês=%s",p["ibge"],p["ano"],p["fim"])
                notas=[msc.ALERTA]
        if falha_local:
            notas.append(msc.ALERTA)
        if (p["fim"]<12 and not d.get("_mes_msc") and d.get("rec") is None
                and d.get("arrecadada") is not None and not p.get("filtro_fonte")
                and escopo in ("Prefeitura","Consolidado")):
            d["rec"]=cent(d["arrecadada"]*(12-p["fim"])/p["fim"])
            notas.append(("Tesouro" if fonte else "Geral")+" • Receita restante estimada pela média mensal da MSC.")
        # Dados da consulta e valores explícitos precedem o histórico.
        anterior=None if fonte and nacional else d.get("_anterior")
        if anterior:
            for k,v in anterior.items():
                if k=="rp" and (d.get("proc") is not None or d.get("nproc") is not None):
                    continue
                if d.get(k) is None:
                    d[k]=v
        if (escopo=="Prefeitura" and not fonte and not p.get("filtro_fonte")
                and d.get("rep") is None and p["fim"]<12 and foto and foto[1]==p["fim"]
                and foto[0] is not None):
            # Não descontar a despesa da Câmara novamente no orçamento da Prefeitura.
            controle=linhas("Câmara • duodécimos e folha")
            loa=next((valor(str(r[2]).replace("R$", "").strip()) for r in controle
                      if len(r)>=3 and r[0].startswith("LOA × teto")),None)
            repasses=linhas("Duodécimos • Câmara Municipal")
            recebido=next((valor(r[4]) for r in repasses if len(r)>=5 and r[0]=="Acumulado"),None)
            if (loa is not None and recebido is not None and loa>=recebido>=0
                    and not any(r[-1]=="Divergência" for r in repasses)):
                d["rep"]=loa-recebido
                notas.append("Repasse projetado pela LOA informada menos o acumulado da Câmara.")
            elif loa is None and recebido is not None and recebido>0:
                try:
                    anual=msc.referencia_camara(foto[0])
                    meses={f"{m:02d}/{p['ano']}" for m in range(1,p["fim"]+1)}
                    pagos=[valor(r[4]) for r in repasses if len(r)==6 and r[0] in meses
                           and r[-1] in ("MSC","Documento","Conferido","Validada no cliente")]
                    if (anual and len(pagos)==len(meses) and None not in pagos
                            and sum(pagos)==recebido and anual*p["fim"]==recebido*12):
                        d["rep"]=anual-recebido
                        notas.append("Repasse estimado pela média mensal, conciliada com a dotação legislativa.")
                except Exception:
                    msc.LOG.exception("Projeção de repasse IBGE=%s ano=%s mês=%s",p["ibge"],p["ano"],p["fim"])
                    notas.append(msc.ALERTA)
        resultado=calcular(p["fim"],d,escopo,parcial=bool(fonte and nacional))
        if (fonte and nacional and not d.get("_mes_msc") and p["fim"]<12
                and escopo=="Prefeitura" and d.get("rep") is None and not d.get("inc")):
            # Mantém o traço na linha do repasse e identifica as duas projeções parciais.
            for chave,despesa in (("ritmo","media"),("integral","novos")):
                if None not in (resultado["atual"],resultado["rec"],resultado[despesa]):
                    resultado[chave]=resultado["atual"]+resultado["rec"]-resultado[despesa]
            resultado["sem_repasse"]=True
            notas.extend([msc.ALERTA,"Projeção parcial do Tesouro sem dedução dos repasses à Câmara não identificados por fonte."])
        if fonte and nacional and any(resultado[k] is None for k in ("disp","rp","pagar","liquidar")):
            resultado["parcial"]=True
            msc.LOG.warning("Tesouro parcial IBGE=%s ano=%s corte=%s",p.get("ibge"),p["ano"],p["fim"])
        if foto:
            status=status_auditoria(resultado,notas)
            msc.LOG.info("Liquidez %s IBGE=%s ano=%s mês=%s órgão=%s fonte=%s",
                         status,p["ibge"],p["ano"],p["fim"],escopo,fonte or p.get("filtro_fonte"))
            if status=="BLOQUEADO":
                notas.append(msc.ALERTA)
        resultado["avisos"][:0]=notas
        if d.get("_mes_msc") is not None:
            resultado["referencia"] = f"{d['_mes_msc']:02d}/{p['ano']}"
            for chave in ("integral","ritmo","novos","media","rec","rep"):
                resultado[chave]=None
        if len(entradas)>1:
            prefixo=("Tesouro estimado" if nacional else "Tesouro 01 + 91") if fonte else "Todas as fontes"
            resultado["avisos"]=[prefixo+" — "+a if a.startswith("Faltam") else a for a in resultado["avisos"]]
        if anterior:
            resultado["avisos"].insert(0,"Complemento do PDF anterior da Prefeitura. Confira os saldos.")
        saida.append(resultado)
    if len(saida)==1:
        perfil=entradas[0][0]
        rotulo="Fonte "+str(p["filtro_fonte"][1]) if p.get("filtro_fonte") else "Todas as fontes"
        return resumir(saida[0],None,perfil,p["fim"],rotulo)
    quadros=resumir(*saida,entradas[0][0],p["fim"])
    if nacional:
        titulo,campos,linhas_base,_=quadros[0]
        quadros[0]=(titulo,campos,linhas_base,"Tesouro estimado (01 + 91) já incluído no total.")
        campos[2]="Tesouro estimado (01 + 91)"
        if saida[1].get("parcial"):
            campos[2]="Tesouro parcial (01 + 91)"
        if saida[1].get("referencia"):
            campos[2]+=" • "+saida[1]["referencia"]
    return quadros


def resumir(geral, tesouro, escopo, mes, rotulo=None):
    """Dois recortes não aditivos. O Tesouro agrupa 01 e 91."""
    unico=tesouro is None
    campos=["Composição",rotulo] if unico else ["Composição","Todas as fontes","Tesouro • 01 + 91"]

    for indice, coluna in enumerate((geral,tesouro), start=1):
        if coluna and coluna.get("referencia"):
            campos[indice] += " • " + coluna["referencia"]

    def linha(nome, chave):
        return [nome,fmt(geral[chave])] + ([] if unico else [fmt(tesouro[chave])])

    des=[linha("Dotação atualizada","dot"),
         linha("Empenhado até o período","emp")]
    atual=[linha("(+) Disponibilidade financeira final","disp"),
           linha("(-) Restos a pagar em aberto","rp"),
           linha("(-) Liquidados a pagar","pagar"),
           linha("(-) Empenhados a liquidar","liquidar"),
           linha("(+/−) Ajuste extraorçamentário","ajuste"),
           linha("(=) Liquidez do período","atual")]
    comum=[linha("(+) Liquidez do período","atual"),
           linha("(+) Receitas dos meses restantes","rec"),
           linha("(-) Repasses a realizar à Câmara","rep")]
    if escopo=="Consolidado":
        comum.pop()
    if unico:
        if escopo not in ("Prefeitura","Consolidado"):
            comum.pop()
        comum[1][0]="(+) Duodécimos líquidos a receber" if escopo=="Câmara" else "(+) Ingressos previstos até dezembro"
    notas=list(dict.fromkeys(geral["avisos"]+([] if unico else tesouro["avisos"])))
    if not unico and geral["ajuste"] and geral["ajuste"]==tesouro["ajuste"]:
        notas.append("Confirmar a parcela do ajuste extraorçamentário atribuída ao Tesouro.")
    base="A apuração abrange a Prefeitura." if escopo=="Prefeitura" else "Apuração consolidada."
    quadros=[("Base da projeção da despesa",campos,des,("Saldos do recorte selecionado." if unico else base+" O Tesouro já integra o total.")),
             ("Liquidez do período",campos,atual," ".join(notas))]
    if mes==12:
        return quadros
    integral="Dotação atualizada menos empenhos acumulados."
    if escopo=="Prefeitura" and not unico:
        if geral["inc"] or tesouro["inc"]:
            integral+=" Repasses excluídos do saldo para dedução única (geral / Tesouro) — "+fmt(geral["inc"])+" / "+fmt(tesouro["inc"])+"."
        elif geral["inc"]==tesouro["inc"]==0:
            integral+=" O saldo informado exclui os repasses à Câmara."
    for metodo,despesa,resultado,nota in [
        ("média dos empenhos","media","ritmo",f"Empenhos acumulados ÷ {mes} × {12-mes}."),
        ("saldo integral da dotação","novos","integral",integral)]:
        if tesouro and tesouro.get("sem_repasse"):
            nota+=" Tesouro parcial, antes dos repasses à Câmara."
        linhas=comum+[linha("(-) Novos empenhos",despesa),linha("(=) Liquidez projetada",resultado)]
        quadros.append(("Liquidez projetada até 31/12 - "+metodo,campos,linhas,nota))
    return quadros


def recuperar_pdf(data, p):
    """Recupera somente uma apuração da Prefeitura, com conferência dos dois cenários."""
    import re
    import pypdfium2 as pdf
    from resumo_vs import MESES
    with pdf.PdfDocument(data) as doc:
        if not 1 <= len(doc) <= 30:
            raise ValueError
        textos = [pg.get_textpage().get_text_bounded().casefold() for pg in doc]
    municipio = p['mun_nome'].strip().casefold().removesuffix(' - sp')
    cab = textos[0].splitlines()
    if f'município {municipio} - sp' not in cab or p.get('inicio',1)!=1 or p.get('filtro_fonte'):
        raise ValueError
    if f"período analisado janeiro a {MESES[p['fim']-1]} de {p['ano']}" not in cab:
        raise ValueError
    inicio, = [j for j,t in enumerate(textos) if 'base da projeção da despesa' in t]
    partes = [textos[inicio]]
    for pagina in textos[inicio+1:]:
        if partes[-1].count('(=) liquidez projetada')>=2 or 'resultado financeiro' not in pagina.splitlines()[:5]:
            break
        if not any(t in pagina for t in ('liquidez do período','liquidez projetada até 31/12')):
            break
        partes.append(pagina)
    texto = "\n".join(partes)
    if texto.count('(=) liquidez projetada')!=2:
        raise ValueError("Faltam os dois cenários completos da Prefeitura.")
    if 'prefeitura' not in texto or not any(rotulo in texto for rotulo in (
        'todas as fontes tesouro • 01 + 91', 'todas as fontes tesouro (01 + 91)')):
        raise ValueError
    linhas=texto.splitlines()
    def par(label, i=0):
        candidatas=[l for l in linhas if l.startswith(label+' ')]
        if len(candidatas)<=i:
            raise ValueError("Linha financeira ausente no PDF.")
        linha=candidatas[i]
        a,b=linha[len(label):].split()
        if not all(re.fullmatch(r'-?[0-9.]+,[0-9]{2}', x) for x in (a,b)):
            raise ValueError
        return valor(a),valor(b)
    dados={k:par(label) for k,label in [
        ('dot','dotação atualizada'),('emp','empenhado até o período'),
        ('disp','(+) disponibilidade financeira final'),('rp','(-) restos a pagar em aberto'),
        ('ajuste','(+/−) ajuste extraorçamentário'),('rec','(+) receitas dos meses restantes'),
        ('rep','(-) repasses a realizar à câmara')]}
    saida=[]
    for i in range(2):
        d={k:v[i] for k,v in dados.items()}
        d['liq']=d['emp']-par('(-) empenhados a liquidar')[i]
        d['pago']=d['liq']-par('(-) liquidados a pagar')[i]
        d['inc']=d['dot']-d['emp']-par('(-) novos empenhos',1)[i]
        calc=calcular(p['fim'],d)
        if (calc['atual'],calc['ritmo'],calc['integral'],calc['media']) != (
            par('(=) liquidez do período')[i],par('(=) liquidez projetada')[i],
            par('(=) liquidez projetada',1)[i],par('(-) novos empenhos')[i]):
            raise ValueError
        saida.append(d)
    return saida


class MotorApuracaoVSCon:
    """Adaptador para quadros acumulados de um único ente e órgão já selecionados.

    Sem natureza, o valor é o saldo líquido na natureza normal da conta.
    As projeções deste adaptador consideram só a despesa futura.
    """
    def __init__(self, df_msc, df_orcamento):
        self.msc = df_msc
        self.orcamento = df_orcamento

    @staticmethod
    def _normalizar_fontes(df, ano, corte):
        import pandas as pd
        import fontes_recurso as fr
        d = df.copy()
        datas = d["competencia"].astype(str).str.strip()
        datas = datas.str.replace(r"^(\d{1,2})/(\d{4})$", r"\2-\1-01", regex=True)
        datas = datas.str.replace(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", r"\3-\2-\1", regex=True)
        datas = pd.to_datetime(datas, format="mixed", dayfirst=False, errors="coerce")
        if datas.isna().any():
            raise ValueError("Competência inválida")
        d = d.assign(mes=datas.dt.month).loc[(datas.dt.year == ano) & (datas.dt.month <= corte)].copy()
        def grupo(v):
            local = fr.codigo(v, "ds_fonte_recurso")
            nacional = fr.fonte_msc({"fr":v})
            if local:
                return "local", fr.tesouro(local)
            if nacional:
                return "stn", fr.tesouro(nacional)
            return "", False
        fontes = d["fonte_recurso"].map(grupo)
        return d.assign(sistema=fontes.str[0], tesouro=fontes.str[1])

    def gerar_quadro_liquidez(self, ano, mes_corte):
        import pandas as pd
        geral, grupo = "Todas as fontes", "Tesouro estimado (1500 + 2500 + 1501 + 2501)"
        colunas = [geral, grupo]
        resultado = {}
        try:
            if not 1 <= mes_corte <= 12:
                raise ValueError("Corte inválido")
            mov, orc = (self._normalizar_fontes(df,ano,mes_corte) for df in (self.msc,self.orcamento))
            if "tipo_valor" in mov:
                mov = mov.loc[mov.tipo_valor.eq("ending_balance")]
            for campo in ("ibge","cod_ibge","codigo_ibge","poder_orgao","orgao"):
                if campo in mov or campo in orc:
                    ids = pd.concat([df[campo] for df in (mov,orc)]).astype("string").str.strip()
                    if ids.isna().any() or ids.eq("").any() or ids.nunique()!=1:
                        raise ValueError("Entes ou órgãos incompatíveis")
            mov = mov.copy()
            mov["conta"] = mov.conta_contabil.astype(str).str.replace(".","",regex=False)
            meses_caixa = set(mov.loc[mov.conta.str.startswith("111"),"mes"])
            meses_rp = set(mov.loc[mov.conta.str.startswith(("6311","6312","6313","6321")),"mes"])
            mes = max(meses_caixa & meses_rp & set(orc.mes))
            mov,orc = (df.loc[df.mes.eq(mes)].copy() for df in (mov,orc))
            sistemas = set(mov.sistema) | set(orc.sistema)
            if sistemas == {"local"}:
                colunas[1] = "Tesouro (01 + 91)"
            if not mov.conta.str.fullmatch("[0-9]{4,9}").all():
                raise ValueError("Conta inválida")
            def moeda(x):
                n = cent(x)
                if n is None or not n.is_finite():
                    raise ValueError("Saldo inválido")
                return n
            for filtro,nome in enumerate(colunas):
                if filtro and ("" in sistemas or any(df.sistema.nunique()>1 for df in (mov,orc))):
                    raise ValueError("Classificações de fonte divergentes ou ausentes")
                a,b = (df.loc[df.tesouro] if filtro else df for df in (mov,orc))
                def somar(prefixos, natureza):
                    linhas = a.loc[a.conta.str.startswith(prefixos)]
                    if linhas.empty:
                        return None
                    total = D(0)
                    for r in linhas.itertuples():
                        sinal = getattr(r,"natureza",getattr(r,"natureza_conta",natureza))
                        if sinal not in ("D","C"):
                            raise ValueError("Natureza inválida")
                        total += moeda(r.valor) * (1 if sinal==natureza else -1)
                    return total
                d = {k:sum(map(moeda,b[c])) if not b.empty else None for k,c in
                     zip(("dot","emp","liq","pago"),("dotacao_atualizada","empenhado","liquidado","pago"))}
                d.update(disp=somar("111","D"),rp=somar(("6311","6312","6313","6321"),"C"),
                         rec=0,rep=0,inc=0)
                r = calcular(mes,d)
                status = "OK"
                if mes != mes_corte or r["atual"] is None or d["dot"] is None:
                    status = msc.ALERTA + f" Base {mes:02d}/{ano}."
                    msc.LOG.warning("%s %s",nome,status)
                resultado[nome] = dict(dotacao_atualizada=r["dot"],empenhado_periodo=r["emp"],
                    disponibilidade_financeira=r["disp"],restos_a_pagar_aberto=r["rp"],
                    liquidados_a_pagar=r["pagar"],empenhados_a_liquidar=r["liquidar"],
                    liquidez_do_periodo=r["atual"],competencia_usada=f"{mes:02d}/{ano}",
                    novos_empenhos_media=r["media"] if mes==mes_corte else None,
                    liquidez_projetada_media=r["ritmo"] if mes==mes_corte else None,
                    liquidez_projetada_saldo_dotacao=r["integral"] if mes==mes_corte else None,
                    status_diagnostico=status,avisos=" ".join(r["avisos"]))
        except Exception:
            msc.LOG.exception("Falha na apuração de quadros acumulados ano=%s corte=%s",ano,mes_corte)
        campos = ("dotacao_atualizada","empenhado_periodo","disponibilidade_financeira",
                  "restos_a_pagar_aberto","liquidados_a_pagar","empenhados_a_liquidar",
                  "liquidez_do_periodo","competencia_usada","novos_empenhos_media",
                  "liquidez_projetada_media","liquidez_projetada_saldo_dotacao","status_diagnostico","avisos")
        return pd.DataFrame({k:resultado.get(k,dict(status_diagnostico=msc.ALERTA))
                             for k in colunas},index=campos)
