"""Parecer e ocorrências documentadas. A publicação não comprova pendência."""
from datetime import datetime
from zoneinfo import ZoneInfo
from contextlib import closing
import csv
import io
import re
import unicodedata

import streamlit as st
import requests
import tcesp
from municipios import MUNICIPIOS

# Recorte verificado dos quadros de incisos I e V dirigidos a prefeitos.
PDFS = dict(zip((2, 6, 8, 10), ["https://www.tce.sp.gov.br/sites/default/files/legislacao/COMUNICADO-SDG-26-2026-%20Alertas%201%20Bimestre_disponibilizado%20no%20dia%2001%20de%20junho%20de%202026.pdf","https://www.tce.sp.gov.br/sites/default/files/legislacao/Comunicado%20SDG%2042-2026%20-%20Alertas%203-BIM_disponibilizado%20no%20dia%2018%20de%20agosto%20de%202026.pdf","https://www.tce.sp.gov.br/sites/default/files/legislacao/Comunicado%20SDG%2055-2026%20-%20Alertas%20-%204%20Bim_disponibilizado%20no%20dia%2027%20de%20outubro%20de%202026.pdf","https://www.tce.sp.gov.br/sites/default/files/legislacao/Comunicado%20SDG%2063-2026%20-%20Alertas%20-%205%20Bim.pdf"]))
PDFS[4] = "https://www.tce.sp.gov.br/sites/default/files/legislacao/COMUNICADO-SDG-36-2026-%20Alertas%202%20Bimestre_disponibilizado%20no%20dia%2007%20de%20julho%20de%202026.pdf"
SDG = {2:26, 4:36, 6:42, 8:55, 10:63}
# Processo TC e meses com inciso I adicional ao V.
INDICE = {
    "3502903": ("3745", (2,)),
    "3507001": ("3679", (2,)),
    "3510302": ("3849", (2,6)),
    "3521002": ("3843", (2,6,8,10)),
    "3522307": ("3632", (2,8,10)),
    "3552205": ("3581", ()),
    "3554003": ("3613", (2,8,10)),
    "3557006": ("3629", (2,6,8,10)),
}
CAMPOS = ["IBGE","Ano","Mês","Órgão","Processo","Inciso","Situação","Documento"]
MESES = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()

def normal(s):
    return " ".join(unicodedata.normalize("NFKD",s).encode("ascii","ignore").decode().upper().split())

def linhas_oficiais(texto):
    texto = normal(texto)
    if "ALERTA AOS PREFEITOS" not in texto:
        return {}
    dados = {}
    # Preferir nomes longos para que nomes curtos, por exemplo,
    # não sejam associados a registros de outras cidades.
    codigos={normal(nome):info["ibge"] for nome,info in MUNICIPIOS.items()}
    nomes="|".join(map(re.escape,sorted(codigos,key=len,reverse=True)))
    padrao=r"\b(\d+)/989/26\s+("+nomes+r")\s+([A-Z .'-]{3,90}?)\s+(I\s*,\s*V|V|I)(?=\s+\d|\s+ORDEM|$)"
    for m in re.finditer(padrao,texto):
        cod=codigos[m[2]]
        if cod in INDICE and m[1]!=INDICE[cod][0]:
            continue
        dados[cod]=(m[1],m[4].replace(" ","").split(","))
    return dados

@st.cache_data(ttl=3600,show_spinner=False)
def buscar(mes):
    try:
        return baixar(mes)
    except Exception:
        return {}


def baixar(mes):
    import previa
    import pypdfium2
    with requests.get(PDFS[mes],timeout=(2,4),stream=True) as resposta:
        resposta.raise_for_status()
        buf = bytearray()
        for bloco in resposta.iter_content(65536):
            buf.extend(bloco)
            if len(buf)>6000000:
                raise ValueError("PDF maior que o previsto.")
    with previa._lock, pypdfium2.PdfDocument(bytes(buf)) as doc:
        textos=[]
        for i in range(min(len(doc),50)):
            with closing(doc[i]) as pagina:
                with closing(pagina.get_textpage()) as page:
                    textos.append(page.get_text_bounded())
    return linhas_oficiais(" ".join(textos))

def localizar(p,consulta=buscar):
    perfil = tcesp.categoria(p["orgao"]) if p.get("orgao") else "Consolidado"
    cod = str(p["ibge"])
    if (p["ano"]!=2026 or perfil not in ("Prefeitura","Consolidado")
        or MUNICIPIOS.get(p["mun_nome"],{}).get("ibge") != cod):
        return {}
    proc, meses_i = INDICE.get(cod,(None,()))
    registros={}
    for m in SDG:
        if not p["inicio"]<=m<=p["fim"]:
            continue
        if m==4:
            # O título do bloco RRO diverge do preâmbulo. Somente o RGF tem data inequívoca.
            if cod=="3510302":
                registros[m,"Prefeitura",proc+"/989/26","II"]=("A verificar","SDG 36/26 • pessoal 49,15%")
            continue
        incisos = None
        try:
            incisos = consulta(m).get(cod)
        except Exception:
            pass
        processo=proc
        if isinstance(incisos,tuple):
            processo,incisos=incisos
        if not processo:
            continue
        origem = "PDF" if incisos else "índice conferido"
        for inciso in incisos or (["I","V"] if m in meses_i else ["V"]):
            registros[m,"Prefeitura",processo+"/989/26",inciso] = ("A verificar",f"SDG {SDG[m]}/26 • {origem}")
    return registros

def conciliar(p, registros, arquivo):
    saida = dict(registros)
    org = p.get("orgao") or ""
    perfil = tcesp.categoria(org)
    linhas = csv.DictReader(io.StringIO(arquivo.decode("utf-8-sig")),delimiter=";")
    if linhas.fieldnames != CAMPOS:
        raise ValueError("Use o cabeçalho do modelo.")
    vistos=set()
    for linha in linhas:
        cod,ano,m,alvo,proc,inc,status,doc = [(linha.get(k) or "").strip() for k in CAMPOS]
        if cod!=str(p["ibge"]) or ano!=str(p["ano"]) or not p["inicio"]<=int(m)<=p["fim"]:
            continue
        if org and normal(alvo)!=normal(org) and not (perfil in ("Prefeitura","Câmara") and alvo==perfil):
            continue
        if tcesp.categoria(alvo) in ("Prefeitura","Câmara"):
            alvo=tcesp.categoria(alvo)
        chave=int(m),alvo,proc,inc
        if chave in saida and status != "A verificar" and doc == saida[chave][1]:
            raise ValueError("Substitua a referência de emissão pelo documento que comprova a situação.")
        if chave in vistos or not alvo or not proc or not inc or status not in ("Pendente","Resolvido","A verificar") or not doc:
            raise ValueError("Confira duplicidades, situação e documento de cada ocorrência.")
        vistos.add(chave)
        saida[chave]=(status,doc[:120])
    return {k:v for k,v in saida.items() if v[0]!="Resolvido"}

def painel(p):
    # Não bloquear a primeira exibição do relatório durante uma falha do portal.
    from concurrent.futures import ThreadPoolExecutor
    def obter(m):
        try:
            return buscar(m)
        except Exception:
            return {}
    meses = [m for m in SDG if m!=4 and p["inicio"]<=m<=p["fim"]]
    respostas = {}
    if p["ano"]==2026 and (not p.get("orgao") or tcesp.categoria(p["orgao"])=="Prefeitura"):
        with ThreadPoolExecutor(max_workers=2) as pool:
            respostas=dict(zip(meses,pool.map(obter,meses)))
    registros=localizar(p,respostas.get)
    chave=f"atce_{p['ibge']}_{p['ano']}_{p['inicio']}_{p['fim']}_{p.get('orgao','')}"
    with st.expander("TCESP • verificar alertas e informar baixas"):
        st.caption("Pesquisa parcial dos incisos I e V das Prefeituras. A publicação comprova a emissão. Confirme a situação com o processo e os documentos do órgão. O controle enviado vale nesta sessão.")
        if p["ano"]==2026 and p["inicio"]<=4<=p["fim"]:
            st.caption("SDG 36/26 • preâmbulo de 2026 e tabela do 2º bimestre com ano 2025. Bloco bimestral excluído até confirmação.")
        for m in SDG if p["ano"]==2026 else []:
            if not p["inicio"]<=m<=p["fim"]:
                continue
            st.markdown(f"[SDG {SDG[m]}/2026 • {MESES[m-1]}]({PDFS[m]})")
        st.caption("Para complementar qualquer órgão, informe uma linha por ocorrência, mês numérico, órgão como na consulta e situação Pendente, Resolvido ou A verificar. Indique o documento.")
        buf=io.StringIO()
        w=csv.writer(buf,delimiter=";")
        w.writerow(CAMPOS)
        for campos,valor in registros.items():
            w.writerow([p["ibge"],p["ano"],*campos,*valor])
        st.download_button("Modelo de controle de alertas",buf.getvalue().encode("utf-8-sig"),"TCESP_alertas.csv",key=chave+"_modelo",on_click="ignore")
        arq=st.file_uploader("Controle de alertas • CSV separado por ponto e vírgula",type="csv",key=chave,max_upload_size=1)
        if arq:
            try:
                registros=conciliar(p,registros,arq.getvalue())
            except (ValueError,csv.Error) as erro:
                st.error(f"Controle não aplicado. {erro}")
    linhas=[[f"{m:02d}/{p['ano']}",org,proc,inc,sit,doc] for (m,org,proc,inc),(sit,doc) in sorted(registros.items())]
    return ("TCESP • acompanhamento por órgão, todas as fontes",
            ["Período","Órgão","Processo","Inciso","Situação","Evidência"],
            linhas or [["—","—","—","—","Sem registro no recorte","Cobertura parcial"]],
            "Cobertura parcial. SDG 26, 42, 55 e 63/2026, incisos I e V das Prefeituras. SDG 36/26 apenas pessoal do 1º quadrimestre. Outras ocorrências e baixas dependem do controle documental. Ausência de registro não comprova regularidade.")

def minuta(p,paginas,alertas,parecer,tc):
    hoje=datetime.now(ZoneInfo("America/Sao_Paulo"))
    favor,contra,acoes,pend,contexto=[],[],[],[],[]
    for pagina in paginas:
        for titulo,cols,rows,nota in pagina:
            for r in rows:
                if titulo.startswith(("Limites e aplicações","Pessoal do Legislativo")) and r[-1] in ("Atende no período","Dentro do limite"):
                    favor.append(f"{r[0]} em {r[4]} ({r[3]}).")
                elif titulo.startswith(("Resultados da Execução","Saldos do recorte")) and r[3]=="Superávit":
                    favor.append(f"{r[0]} = R$ {r[2]}.")
                elif titulo.startswith("Duodécimos •") and r[0]=="Acumulado" and r[4]!="—":
                    contexto.append(f"Até {MESES[p['fim']-1]}, os repasses à Câmara somaram R$ {r[4]} em todas as fontes.")
                elif titulo.startswith("Projeções para") and r[0].startswith(("Projeção da receita","Uso integral da dotação","Média mensal dos empenhos")) and r[1]!="—":
                    contexto.append({"Uso integral da dotação":"Com o uso integral da dotação, a despesa chegaria a", "Média mensal dos empenhos":"Pela média dos empenhos, a despesa chegaria a", "Projeção da receita":"A receita projetada até dezembro é de"}.get(r[0],r[0]+" até dezembro,")+f" R$ {r[1]}.")
                elif titulo.startswith("Projeções para") and r[0].startswith("Resultado") and r[-1]=="Superávit":
                    favor.append(f"{r[0]} • superávit projetado de R$ {r[1]}.")
                elif titulo.startswith("Resultados da Execução") and r[0].startswith("Receita arrecadada -") and r[2]!="—":
                    if not r[2].startswith("-"):
                        contexto.append(f"{r[0]} = R$ {r[2]}.")
            if cols[0]=="Execução":
                verbos={"Empenhada":"empenhou","Liquidada":"liquidou","Paga":"pagou"}
                itens=[verbos[r[0]]+" R$ "+r[3] for r in rows if r[0] in verbos and r[3]!="—"]
                if itens:
                    contexto.append("O órgão "+(", ".join(itens[:-1])+" e " if len(itens)>1 else "")+itens[-1]+".")
                contexto.extend(f"{r[0]} no período, R$ {r[3]}." for r in rows if r[0] not in verbos and r[3]!="—")
                if "incomplet" in nota or "Sem projeção" in nota:
                    pend.append("Conferir a cobertura da execução antes de extrapolar os saldos.")
    for tema, frase in parecer[2]:
        if tema=="Referência fiscal" or tema.startswith("Comparativo •"):
            contexto.append((tema.split(" • ")[-1]+" • " if tema.startswith("Comparativo") else "")+frase.rstrip(".")+".")
    for assunto,motivo,acao in alertas[2]:
        if assunto=="Acompanhamento":
            continue
        if assunto=="Dados incompletos":
            itens=alertas[3].split("Pendências • ")[-1].rstrip(".").split(", ")
            pend.extend(", ".join(itens[i:i+3])+"." for i in range(0,len(itens),3))
        else:
            if "diverg" in motivo.lower() or "menos RREO" in motivo or "meta anual" in motivo:
                pend.append(f"{assunto} • {motivo}.")
            elif assunto=="Despesa empenhada" and motivo.startswith("Saldo de R$ -"):
                contra.append("A arrecadação ficou R$ "+motivo.split("-")[-1]+" abaixo dos empenhos.")
            else:
                contra.append(f"{assunto} • {motivo}.")
        acoes.append(acao)
    avisos=descrever_alertas(tc[2])
    pend.extend(avisos)
    if avisos:
        acoes.append("Conferir in loco os relatórios de alerta, as respostas e eventuais decisões do Tribunal.")
    if not any(r[4]=='Pendente' for r in tc[2]):
        pend.append("Cobertura parcial do TCESP. Conferir o histórico do órgão e as respostas ao Tribunal.")
    if pend:
        acoes.append("Conferir as pendências in loco com a equipe responsável e registrar os documentos que fundamentam a validação.")
    if not acoes:
        acoes.append("Revisar as metas na próxima competência e conferir a documentação do órgão.")
    periodo = MESES[p["fim"]-1].capitalize() + " de " + str(p["ano"])
    recorte = parecer[2][0][1]
    linhas=[["Assunto",periodo+" • "+recorte],
            ["Base","A análise da execução orçamentária e fiscal segue as disposições da Lei nº 4.320/1964, da Lei Complementar nº 101/2000 e da Constituição Federal. Foram considerados os dados disponíveis do TCE-SP, do Siconfi e dos documentos complementares."]]
    for pagina in paginas:
        for titulo,cols,rows,nota in pagina:
            if titulo.startswith("Restos a pagar por fonte") and rows[0][0]=="Sem abertura":
                pend.append(titulo+". Falta a discriminação dos saldos e movimentos.")
            if titulo.startswith("Impostos e transferências") and "—" in rows[-1]:
                pend.append(titulo+". Conferir rubricas sem previsão ou arrecadação identificada.")
            if titulo.startswith("Despesas por fonte •") and rows[0][0]=="Sem abertura":
                pend.append(titulo+". Falta a classificação da despesa.")
            if titulo.startswith("Resultados fiscais"):
                for r in rows:
                    if r[1]!="—":
                        contexto.append(f"{r[0]} de R$ {r[1]}"+(f", frente à meta anual de R$ {r[2]}." if r[2]!="—" else "."))
            if titulo.startswith("Despesas por exercício • Prefeitura") and len(rows)==2:
                from decimal import Decimal
                def valor(x):
                    return Decimal(x.replace(".","").replace(",","."))
                from conferencia import numero
                for i,etapa in [(2,"empenhos"),(3,"liquidações"),(4,"pagamentos")]:
                    dif=valor(rows[1][i])-valor(rows[0][i])
                    sentido="aumento" if dif>0 else "redução" if dif<0 else "variação"
                    contexto.append(f"Prefeitura • {sentido} de R$ {numero(abs(dif))} nos {etapa}." if i!=3 else f"Prefeitura • {sentido} de R$ {numero(abs(dif))} nas liquidações.")
            if titulo.startswith("Despesas por exercício") and "—" in rows[0]:
                pend.append("Despesa de "+rows[0][0]+" sem série completa para comparação.")
            if titulo.startswith("Resultados da Execução"):
                saldos={r[0].split()[-1]:r[2] for r in rows if r[0].startswith("Receita arrecadada -") and r[2]!="—"}
                if saldos.get("empenhada","").startswith("-") and "liquidada" in saldos and not saldos["liquidada"].startswith("-"):
                    contexto.insert(0,"A arrecadação cobre as despesas liquidadas. Os empenhos, porém, superam a receita em R$ "+saldos["empenhada"][1:]+". A diferença decorre de compromissos ainda não liquidados.")
                    acoes.insert(0,"Antes de contratar, revisar os empenhos a liquidar e conferir a receita prevista até dezembro.")
    cenarios=[x for x in contra if x.startswith("Resultado • R") and "Déficit de R$ " in x]
    if len(cenarios)==4:
        valores=sorted((x.split("R$ ")[-1].rstrip(".") for x in cenarios),key=lambda v:float(v.replace(".","").replace(",",".")))
        contra=[x for x in contra if x not in cenarios]
        contra.append(f"Os quatro cenários de encerramento apontam déficit entre R$ {valores[0]} e R$ {valores[-1]}.")
    if any("fonte" in x for x in pend):
        acoes.append("Conferir os balancetes por fonte e os saldos de restos a pagar antes de fechar a análise.")
    if p.get("orgao") or p.get("filtro_fonte"):
        linhas.append(["Abrangência","Limites e repasses são referências do ente ou Poder, sem rateio pela fonte."])
    for nome,lista in [("Execução e cenários",contexto),("Situações favoráveis",favor or ["Os dados disponíveis não permitem confirmar resultados favoráveis."]),("Situações desfavoráveis",contra or ["As verificações concluídas não apontaram riscos nos itens analisados."]),("A conferir",pend),("Recomendações",acoes)]:
        linhas.extend([nome,item] for item in dict.fromkeys(lista))
    linhas.extend([["Emissão",f"Araçoiaba da Serra, {hoje.day} de {MESES[hoje.month-1]} de {hoje.year}."],["Responsável","VS SANTANA CONTABILIDADE LTDA"]])
    return "Minuta para revisão do contador • Parecer técnico",["Tema","Análise"],linhas,""


PERGUNTAS = ("Como está a administração?", "Onde estão os riscos?", "O que precisa ser feito?")


def _redacao(linhas):
    """Formata somente os parágrafos do parecer, sem modificar os quadros."""
    def unir(itens):
        return ", ".join(itens[:-1])+" e "+itens[-1] if len(itens)>1 else itens[0]
    etapas={"Empenhada":"empenhos","Liquidada":"liquidações","Paga":"pagamentos"}
    variacoes=[]
    faltas={}
    saida=[]
    for tema,txt in linhas:
        if tema=="Assunto" and " • " in txt:
            partes=txt.split(" • ")
            if len(partes)>=3:
                periodo=partes[2]
                m=re.fullmatch(r"(\d\d) a (\d\d)/(\d{4})",periodo)
                if m and all(1<=int(x)<=12 for x in m.groups()[:2]):
                    a,b,y=m.groups()
                    periodo=(MESES[int(a)-1]+" a " if a!=b else "")+MESES[int(b)-1]+" de "+y
                local=partes[1]
                if len(partes)>3:
                    local=partes[3]
                    if partes[1].casefold() not in local.casefold():
                        local+=" ("+partes[1]+")"
                if local.casefold()==("Câmara Municipal de "+partes[1]).casefold():
                    local="a Câmara Municipal de "+partes[1]
                txt="Este parecer abrange "+local+", no período de "+periodo
                if len(partes)>4:
                    txt+=", "+", ".join(partes[4:])
                txt+="."
        m=re.fullmatch(r"(Empenhada|Liquidada|Paga) • Variação nominal de R\$ (-?[\d.,]+) sobre o mesmo período anterior\.",txt)
        if m:
            etapa,v=m.groups()
            if not variacoes:
                pos=len(saida)
            variacoes.append((etapa,v))
            continue
        m=re.fullmatch(r"(Despesas|Restos a pagar) por fonte • (\d{4})(?: • Prefeitura)?\. Falta a (?:classificação da despesa|discriminação dos saldos e movimentos)\.",txt)
        if m:
            faltas.setdefault(m[1]+(" da Prefeitura" if " • Prefeitura" in txt else ""),[]).append(m[2])
            continue
        if txt.startswith("Sem ocorrência desfavorável") or txt=="As verificações concluídas não apontaram riscos nos itens analisados.":
            if any(t=="A conferir" for t,_ in linhas):
                continue
        txt=txt.replace("Pessoal • Legislativo em ", "A despesa com pessoal do Legislativo atingiu ")
        txt=txt.replace("Pessoal • Executivo em ", "A despesa com pessoal do Executivo atingiu ")
        txt=txt.replace("Cobertura parcial do TCESP. Conferir o histórico do órgão e as respostas ao Tribunal.", "A consulta ao TCE-SP foi parcial. É preciso conferir o histórico do órgão e as respostas ao Tribunal.")
        txt=re.sub(r"\s*•\s*", ", ",txt).replace(".. ", ". ")
        saida.append([tema,txt])
    if variacoes:
        partes=[]
        for etapa,v in variacoes:
            verbo="caíram" if v.startswith("-") else "cresceram"
            artigo="as" if etapa=="Liquidada" else "os"
            acao="permaneceram estáveis" if v=="0,00" else verbo+" R$ "+v.lstrip("-")
            partes.append(artigo+" "+etapas[etapa]+" "+acao)
        saida.insert(pos,["Execução e cenários","Em relação ao mesmo período do ano anterior, "+unir(partes)+"."])
    if faltas:
        itens=[("as despesas" if k.startswith("Despesas") else "os saldos e movimentos de restos a pagar")+(" da Prefeitura" if "Prefeitura" in k else "")+" de "+unir(list(dict.fromkeys(anos))) for k,anos in faltas.items()]
        pos=next((i for i,(t,_) in enumerate(saida) if t in ("Recomendações","Emissão","Responsável")),len(saida))
        saida.insert(pos,["A conferir","Falta discriminar por fonte "+unir(itens)+"."])
    return saida


def paragrafos(linhas):
    """Reúne as frases do mesmo assunto sem alterar o conteúdo dos achados."""
    blocos=[]
    secoes = {}
    if any(t=="Execução e cenários" or t=="Situações favoráveis" for t,_ in linhas):
        secoes = {t:PERGUNTAS[0] for t in ("Assunto","Base","Abrangência","Execução e cenários","Situações favoráveis")}
        secoes.update({t:PERGUNTAS[1] for t in ("Situações desfavoráveis","A conferir")})
        secoes["Conferência local"]=PERGUNTAS[1]
        secoes["Recomendações"]=PERGUNTAS[2]
    for tema, valor in _redacao(linhas):
        tema=secoes.get(tema,tema)
        if (blocos and tema==blocos[-1][0] and tema in
            PERGUNTAS
            and len(blocos[-1][1])+len(valor)<330):
            blocos[-1][1]+=" "+valor
        else:
            blocos.append([tema,valor])
    return [[t.replace("•","-"),v.replace("•","-").replace("·","-")] for t,v in blocos]


def word(nome, quadros):
    """Versão editável na sequência do parecer fornecido pela VS."""
    from docx import Document
    from docx.shared import Pt, Cm
    doc = Document()
    sec=doc.sections[0]
    sec.page_width,sec.page_height=Cm(21),Cm(29.7)
    sec.top_margin=sec.bottom_margin=Cm(2)
    sec.left_margin=sec.right_margin=Cm(2.5)
    normal_style=doc.styles['Normal']
    normal_style.font.name="Times New Roman"
    normal_style.font.size=Pt(12)
    normal_style.paragraph_format.space_after=Pt(2)
    sec.footer.paragraphs[0].text="VS Con - Minuta para revisão contábil"
    def par(texto,alinha=3,destaque=False):
        p=doc.add_paragraph()
        p.alignment=alinha
        p.paragraph_format.keep_together=True
        if alinha==3:
            texto=texto.replace("R$ ","R$\u00a0")
            p.paragraph_format.line_spacing=1.15
            p.paragraph_format.space_after=Pt(4)
        r=p.add_run(texto)
        if destaque:
            r.bold=True
            r.font.size=Pt(14 if alinha==1 else 12)
            p.paragraph_format.keep_with_next=True
    par("PARECER TÉCNICO",1,True)
    par(nome,1,True)
    anterior=None
    for tema,valor in paragrafos(quadros[0][2]):
        if tema=="Assunto":
            par("Acompanhamento da execução orçamentária e fiscal",0,True)
            par(valor)
        elif tema=="Emissão":
            par(valor,0)
            doc.paragraphs[-1].paragraph_format.space_before=Pt(20)
            doc.paragraphs[-1].paragraph_format.space_after=Pt(0)
            doc.paragraphs[-1].paragraph_format.keep_with_next=True
        elif tema=="Responsável":
            par(valor,1)
            doc.paragraphs[-1].paragraph_format.space_before=Cm(3.5)
            doc.paragraphs[-1].runs[0].bold=True
        else:
            if tema=="Situações desfavoráveis" and len(quadros[0][2])>24 and tema!=anterior:
                doc.add_page_break()
            if tema!=anterior and tema!="Base":
                par(tema,0,True)
                doc.paragraphs[-1].paragraph_format.space_before=Pt(13)
            par(valor)
        anterior=tema
    buf=io.BytesIO()
    doc.save(buf)
    return buf.getvalue()

def descrever_alertas(linhas):
    motivos={
        "I":"risco de insuficiência de receita para as metas fiscais (art. 9º)",
        "II":"despesa com pessoal acima de 90% do limite aplicável",
        "III":"dívida, operações de crédito ou garantias acima de 90% do respectivo limite",
        "IV":"gastos com inativos e pensionistas acima do limite legal",
        "V":"risco aos custos ou resultados dos programas ou indícios de irregularidade na gestão orçamentária"
    }
    grupos={}
    for mes,org,proc,inc,sit,doc in linhas:
        if sit in ("Pendente","A verificar"):
            grupos.setdefault((org,proc,inc,sit,doc if sit=="Pendente" else ""),[]).append(mes)
    saida=[]
    for (org,proc,inc,sit,doc),meses in grupos.items():
        assunto=motivos.get(inc,"consultar o teor do apontamento")
        situacao="Pendência informada em "+doc+"." if doc else "Situação a verificar."
        saida.append(f"Alerta TCE-SP • {org}, processo {proc}, {', '.join(meses)}. Inciso {inc} do art. 59, § 1º, da LRF — {assunto}. {situacao}")
    return saida
