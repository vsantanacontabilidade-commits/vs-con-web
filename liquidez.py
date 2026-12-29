"""Liquidez gerencial. Todos os fluxos usam o mesmo ente, fonte e data-base."""
from decimal import Decimal as D, ROUND_HALF_UP
from resumo_vs import fmt, valor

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

def calcular(mes, dados, escopo="Prefeitura"):
    if not 1<=mes<=12:
        raise ValueError("Mês inválido.")
    disp,proc,nproc,aj,dot,e,l,p,rec,rep,inc=[cent(dados.get(k)) for k in CAMPOS]
    avisos=[]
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
        avisos.append("Traço indica apuração prejudicada. Complete ou confira os saldos.")
    return dict(dot=dot, emp=e, novos=novos, media=media, disp=disp, rp=rp,
                pagar=pagar, liquidar=liquidar, ajuste=aj, atual=atual, rec=rec,
                rep=rep, inc=inc, integral=finais[0], ritmo=finais[1], avisos=avisos)


def montar(p,paginas,entradas):
    qs=[q for pg in paginas for q in pg]
    def linhas(prefixo):
        return next((q[2] for q in qs if q[0].startswith(prefixo)),[])
    saida=[]
    for escopo,fonte,dados in entradas:
        d=dict(dados)
        def preencher(k,v):
            if d.get(k) is None:
                d[k]=valor(v)
        if escopo=="Prefeitura":
            rs=linhas(f"Despesas por fonte • {p['ano']} • Prefeitura")
            selecionadas=[r for r in rs if (str(r[0]).strip() in ("01","91") if fonte else r[0].startswith("Total"))]
            if (fonte and sorted(r[0] for r in selecionadas)==["01","91"]) or (not fonte and len(selecionadas)==1):
                for k,coluna in zip(("dot","emp","liq","pago"),zip(*(r[1:5] for r in selecionadas))):
                    valores=[valor(x) for x in coluna]
                    if d.get(k) is None and None not in valores:
                        d[k]=sum(valores)
            if not fonte and "rp" not in d:
                for r in linhas("Restos a pagar do Executivo"):
                    if r[0] in ("Processados","Não processados"):
                        preencher("proc" if r[0]=="Processados" else "nproc",r[-1])
        elif not fonte:
            for r in linhas("Despesas por natureza • "+str(p["ano"])):
                if r[0].startswith("Total") and len(r)==6:
                    for k,x in zip(("dot","emp","liq","pago"),r[2:]):
                        preencher(k,x)
            for r in linhas("Projeções para"):
                if r[0]=="Projeção da receita":
                    preencher("rec",r[3])
        saida.append(calcular(p["fim"],d,escopo))
    return resumir(*saida,entradas[0][0],p["fim"])


def resumir(geral, tesouro, escopo, mes):
    """Dois recortes não aditivos. O Tesouro agrupa 01 e 91."""
    campos=["Composição","Todas as fontes","Tesouro • 01 + 91"]

    def linha(nome, chave):
        return [nome,fmt(geral[chave]),fmt(tesouro[chave])]

    des=[linha("Dotação atualizada","dot"),
         linha("Empenhado até o período","emp"),
         linha("Saldo integral a empenhar","novos"),
         linha("Novos empenhos pela média","media")]
    atual=[linha("(+) Disponibilidade financeira final","disp"),
           linha("(-) Restos a pagar em aberto","rp"),
           linha("(-) Liquidados a pagar","pagar"),
           linha("(-) Empenhados a liquidar","liquidar"),
           linha("(+/−) Ajuste extraorçamentário","ajuste"),
           linha("(=) Liquidez do período","atual")]
    proj=[linha("(+) Liquidez do período","atual"),
          linha("(+) Receitas dos meses restantes","rec"),
          linha("(-) Repasses a realizar à Câmara","rep"),
          linha("(-) Novos empenhos • saldo integral","novos"),
          linha("(=) Liquidez projetada • saldo integral","integral"),
          linha("(-) Novos empenhos • média dos empenhos","media"),
          linha("(=) Liquidez projetada • média dos empenhos","ritmo")]
    esc=" • "+escopo
    nota=f"Saldo integral = dotação menos empenhos. Média = empenhado ÷ {mes} × {12-mes}. "
    if mes==12:
        nota="Exercício encerrado. Não há meses a projetar."
    elif escopo=="Prefeitura":
        nota+="Repasses excluídos da dotação para dedução em separado (geral / Tesouro) — "+fmt(geral["inc"])+" / "+fmt(tesouro["inc"])+"."
    notas=list(dict.fromkeys(geral["avisos"]+tesouro["avisos"]))
    if geral["ajuste"] and geral["ajuste"]==tesouro["ajuste"]:
        notas.append("Confirmar a atribuição integral do ajuste ao Tesouro.")
    nota_final=" ".join(notas+["O Tesouro já integra o total. Os métodos são alternativos."])
    return [("Projeção da despesa"+esc,campos,des,nota),
            ("Liquidez do período"+esc,campos,atual,
             "Liquidados a pagar = liquidados menos pagos. A liquidar = empenhados menos liquidados."),
            ("Liquidez projetada até 31/12"+esc,campos,proj,nota_final)]
