"""Avaliação consultiva. Não altera os demonstrativos de execução."""
from decimal import Decimal as D
from hashlib import sha256
import re
from resumo_vs import valor, fmt

TITULO = "Avaliação da capacidade de assumir novas obrigações"
AVISO = "A projeção não autoriza empenhos. A decisão exige dotação própria, fonte compatível e cobertura financeira nos vencimentos."
CAMPOS = [
    "Valor integral da nova obrigação",
    "Saldo livre da dotação específica, descontadas reservas e bloqueios",
    "Caixa conciliado da destinação na data da análise",
    "Obrigações ainda a pagar, inclusive restos, empenhos e retenções",
    "Compromissos ainda sem empenho e reservas necessárias aos pisos aplicáveis",
]
CONTROLES = [
    "A fonte e a destinação permitem esta despesa.",
    "Os saldos estão atualizados e conciliados com a Contabilidade e a Tesouraria.",
    "O cronograma cobre cada vencimento, inclusive parcelas de exercícios futuros.",
    "Foram conferidos metas fiscais, bloqueios, limites de pessoal e aplicações obrigatórias pertinentes.",
    "Foram avaliados os requisitos da LDO e, quando aplicáveis, os arts. 16, 17 e 42 da LRF.",
]

def ler(s):
    s = str(s).strip()
    if re.fullmatch(r"(?:[0-9]{1,15}|[0-9]{1,3}(?:\.[0-9]{3}){1,4})(?:,[0-9]{1,2})?", s):
        return valor(s)

def formulario(st, contexto):
    chave = "cap_" + sha256(repr(contexto).encode()).hexdigest()[:24]
    with st.expander("Conferir nova obrigação por dotação e fonte"):
        st.caption("Simulação local em reais. Use vírgula para centavos. Não repita compromissos nem inclua a proposta nos saldos anteriores. Informe zero apenas se confirmado.")
        ref = st.text_input("Fonte, destinação, ficha e referência do documento", key=chave+"ref", max_chars=95)
        dados = [ler(st.text_input(nome, key=chave+str(i))) for i,nome in enumerate(CAMPOS)]
        checks = [st.checkbox(nome, key=chave+"v"+str(i)) for i,nome in enumerate(CONTROLES)]
        if any(v is not None for v in dados) and (None in dados or not dados[0]):
            st.warning("Preencha os cinco valores em formato brasileiro e informe uma proposta maior que zero.")
    return " ".join(ref.split()), dados, checks

def avaliar(qs, mes, ficha, pendencias=(), *, simular=True, fontes=()):
    ref, dados, checks = ficha
    proposta, dot, caixa, venc, futuro = dados
    riscos, faltas, linhas = [], [], []
    def registrar(nome, x):
        linhas.append([nome, fmt(x)])
        if x is None:
            faltas.append(nome)
        elif x < 0:
            riscos.append(nome + " negativo em R$ " + fmt(-x))
    def unico(prefixo):
        blocos = [q for q in qs if q[0].startswith(prefixo)]
        return blocos[0] if len(blocos)==1 else None
    base = unico("Base da projeção da despesa")
    atual = unico("Liquidez do período")
    media = unico("Liquidez projetada até 31/12 - média")
    integral = unico("Liquidez projetada até 31/12 - saldo integral")
    if not atual or not atual[2] or len(atual[1])<2:
        faltas.append("liquidez atual")
    for i,col in enumerate((atual or base or (None,["Item","Recorte"]))[1][1:],1):
        def dado(q,j):
            if q and q[1][i:i+1]==[col] and len(q[2])>j and len(q[2][j])>i:
                return valor(q[2][j][i])
        a,b = dado(base,0),dado(base,1)
        if None in (a,b) or min(a,b)<0:
            faltas.append("dotação ou empenhos")
        elif b>a:
            riscos.append("empenhos acima da dotação em "+str(col))
        saldo = dado(atual,-1) if atual and atual[2] else None
        if saldo is not None:
            componentes = [dado(atual,j) for j in range(5)]
            if None in componentes or saldo != componentes[0]-sum(componentes[1:4])+componentes[4]:
                faltas.append("reconciliação da liquidez")
                saldo = None
        registrar("Saldo do período – "+str(col),saldo)
        if mes==12:
            continue
        if not media or not integral or not media[2] or not integral[2]:
            faltas.append("cenários de liquidez")
            continue
        resultados = [dado(q,-1) for q in (media,integral)]
        entradas = dado(media,1)
        gastos = dado(media,len(media[2])-2)
        if None in resultados+[entradas,gastos] or min(entradas,gastos)<0:
            faltas.append("projeções completas")
            continue
        completos = True
        for q in (media,integral):
            itens = [dado(q,j) for j in range(len(q[2]))]
            if (len(itens) not in (4,5) or None in itens or itens[:2]!=[saldo,entradas]
                    or itens[-1]!=saldo+entradas-sum(itens[2:-1]) or min(itens[2:-1])<0):
                completos = False
        if not completos or media[2][:-2]!=integral[2][:-2]:
            faltas.append("conciliação das projeções")
            continue
        if gastos > dado(integral,len(integral[2])-2):
            riscos.append("média de empenhos superior ao saldo disponível em "+str(col))
        if min(resultados)<0:
            riscos.append("cenário de liquidez deficitário em "+str(col))
        # Os repasses já estão deduzidos nos dois saldos.
        estresse = min(resultados[0]-gastos*D(".05"),resultados[1])-entradas*D(".05")
        registrar("Saldo sob estresse – "+str(col),estresse)
    for titulo,cols,rs,_ in qs:
        if titulo.startswith(("Limites e aplicações","Pessoal do Legislativo")):
            for r in rs:
                if len(r)!=6:
                    continue
                sit = r[-1].lower()
                if any(x in sit for x in ("prejudicada","sem apuração","diverg","sem base")):
                    faltas.append("bases fiscais")
                elif any(x in sit for x in ("acima do","abaixo do","exced","não atende","prudencial")):
                    riscos.append("alerta fiscal para "+r[0])
        if titulo.startswith("Projeção sazonal"):
            for r in rs:
                if r[-1] in ("Sem projeção","Falta execução","Sem ingressos","Falta base","Conciliar bases"):
                    faltas.append("histórico sazonal")
                elif r[-1] in ("Rever dotação","Saldo negativo","Risco"):
                    riscos.append("risco no cenário sazonal")
    if base and len(base[1])==2 and base[1][1].startswith("Fonte "):
        total, usado = (valor(r[1]) for r in base[2][:2]) if len(base[2])>=2 else (None,None)
        if None not in (total,usado,dot) and dot>total-usado:
            faltas.append("saldo da ficha superior ao saldo da fonte")
        if None not in (total,usado,proposta) and proposta>total-usado:
            riscos.append("proposta superior ao saldo orçamentário da fonte")
        if atual and atual[2] and caixa is not None:
            bruto = valor(atual[2][0][1])
            if bruto is not None and caixa>bruto:
                faltas.append("caixa informado superior ao da fonte no relatório")
    if pendencias:
        faltas.extend(pendencias[:3])
        if len(pendencias)>3:
            faltas.append("demais conferências do recorte")
    if simular and (not ref or not proposta or None in dados or len(checks)!=len(CONTROLES) or not all(checks)):
        faltas.append("conferência documental da obrigação")
    if ref or any(x is not None for x in dados):
        linhas.append(["Referência informada",ref or "Pendente"])
        linhas.append(["Valor da proposta",fmt(proposta)])
        registrar("Saldo da dotação após a proposta",dot-proposta if None not in (dot,proposta) else None)
        registrar("Saldo de caixa após compromissos e proposta",
                  caixa-venc-futuro-proposta if None not in (caixa,venc,futuro,proposta) else None)
    for codigo, saldo in fontes:
        if saldo is not None and saldo < 0:
            riscos.append("empenhos superiores à dotação na fonte "+codigo+" em R$ "+fmt(-saldo))
    if (not fontes or any(v is None for _,v in fontes)) and not (simular and base and len(base[1])==2 and base[1][1].startswith("Fonte ")):
        faltas.append("dotação e empenhos por fonte")
    status = ("Risco identificado" if riscos else "Capacidade não demonstrada" if faltas else "Conferência local informada")
    if not simular and not riscos:
        status = "Dados incompletos" if faltas else "Conferência geral realizada"
    linhas.append(["Conclusão preventiva",status])
    motivos = list(dict.fromkeys(riscos))
    if faltas:
        motivos.append("pendências de " + ", ".join(dict.fromkeys(faltas)))
    texto = status + (". Verificar " + " e ".join(motivos) if motivos else ". Submeter a documentação ao responsável pela decisão") + ". " + AVISO
    if not simular and not motivos:
        texto = "A conferência geral abrange os saldos informados. " + AVISO
    nota = ("Estresse ilustrativo antes da proposta. Redução de 5% nos ingressos restantes e pior saldo entre uso integral da dotação e média de novos empenhos acrescida de 5%. " if mes<12 else "")
    if simular:
        nota += "A simulação considera o caixa informado para a destinação. "
    nota += texto
    return (TITULO,["Verificação","Resultado"],linhas,nota),texto

def conferir_fontes(qs, ano):
    # Usar o quadro original antes do agrupamento de fontes no resumo.
    grupos = {}
    for titulo, colunas, linhas, _ in qs:
        if " • ".join(titulo.split(" • ")[:2]) != f"Despesas por fonte • {ano}" or len(colunas)!=5:
            continue
        for linha in linhas:
            if not linha or str(linha[0]).startswith("Total"):
                continue
            codigo = re.match(r"^(\d{2})(?!\d)", str(linha[0]).strip())
            if not codigo:
                grupos["Sem identificação"] = [None]
                continue
            dot, emp = map(valor,linha[1:3]) if len(linha)==5 else (None,None)
            grupos.setdefault(codigo[1],[]).append(None if None in (dot,emp) else dot-emp)
    return [(k,None if None in vals else sum(vals)) for k,vals in sorted(grupos.items())]


def integrar(st, exportar, opcoes, p, ano, mes, ibge, secao, selecao):
    import preventiva_vs
    from parecer_vs import PERGUNTAS
    qs = [q for nome,pg in opcoes.items() if nome!="Parecer técnico • minuta" for q in pg]
    pend = ["conciliação de "+i["Quadro"] for i in preventiva_vs.conferir(qs,ano) if i["Situação"]=="Conferir"]
    fontes = conferir_fontes(qs,ano)
    if any(q[0] == "Referência bimestral de limites" for q in qs):
        pend.append("atualização dos limites para o mês selecionado")
    if p.get("inicio",1)!=1:
        pend.append("período parcial")
    contexto=(ibge,ano,mes,p.get("inicio",1),p.get("orgao"),p.get("filtro_fonte"))
    simular = False
    if p.get("orgao") and p.get("filtro_fonte") and p["filtro_fonte"][0]=="Fonte de recurso":
        codigo=str(p["filtro_fonte"][1])
        fontes=[r for r in fontes if r[0]==codigo]
        if not fontes:
            for t,c,rs,_ in qs:
                if t=="Base da projeção da despesa" and c[1:]==["Fonte "+codigo] and len(rs)==2:
                    dot,emp=(valor(r[1]) for r in rs)
                    fontes=[(codigo,None if None in (dot,emp) else dot-emp)]
        simular = st.checkbox("Simular uma nova obrigação (opcional)",key="simular_"+str(contexto))
    if p.get("inicio",1)!=1:
        fontes=[]
    if fontes:
        with st.expander("Conferência automática por fonte"):
            st.table([{"Fonte":k,"Dotação menos empenhos (R$)":fmt(v)} for k,v in fontes])
            st.caption("Saldo orçamentário por fonte. A disponibilidade de caixa e o saldo livre da ficha exigem conferência própria.")
    ficha = formulario(st,(*contexto,qs)) if simular else ("",[None]*5,[])
    quadro, texto = avaliar(qs,mes,ficha,pend,simular=simular,fontes=fontes)
    if quadro[2][-1][1]=="Risco identificado" or simular:
        st.warning(texto.replace("Tesouro • 01 + 91","Tesouro (01 + 91)").replace(" • "," - "))
    elif p.get("inicio",1)!=1:
        st.caption("Para conferir o saldo da dotação, selecione o período desde janeiro.")
    elif not fontes or any(v is None for _,v in fontes):
        st.caption("Conferência por fonte incompleta. Faltam dotações ou empenhos identificados por fonte no período.")
    else:
        st.caption("Conferência por fonte realizada. O saldo orçamentário não autoriza novos empenhos.")
    if selecao in ("Relatório completo","Relatório resumido","Resultado financeiro"):
        exportar.setdefault("Resultado financeiro",[]).append(quadro)
    if secao in exportar:
        # Conservar o parecer na última posição mesmo quando não houver quadro de caixa.
        exportar[secao] = exportar.pop(secao)
        t,c,rs,n = exportar[secao][0]
        linhas = list(rs)
        pos = next((i for i,r in enumerate(linhas) if r[0] in ("Emissão","Responsável")),len(linhas))
        tema = "Recomendações" if any(r[0]=="Execução e cenários" for r in linhas) else PERGUNTAS[2]
        linhas.insert(pos,[tema,texto])
        exportar[secao]=[(t,c,linhas,n)]
