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
    for nome, info in MUNICIPIOS.items():
        cod = info["ibge"]
        if cod not in INDICE:
            continue
        proc = INDICE[cod][0]
        # O número do processo e o município devem coincidir na mesma linha lógica.
        m = re.search(r"\b"+proc+r"/989/26\s+"+re.escape(normal(nome))+r"\s+([A-Z .'-]{3,90}?)\s+(I\s*,\s*V|V|I)(?=\s+\d|\s+ORDEM|$)", texto)
        if m:
            dados[cod] = m[2].replace(" ","").split(",")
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
        or cod not in INDICE or MUNICIPIOS.get(p["mun_nome"],{}).get("ibge") != cod):
        return {}
    proc, meses_i = INDICE[cod]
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
        origem = "PDF" if incisos else "índice conferido"
        for inciso in incisos or (["I","V"] if m in meses_i else ["V"]):
            registros[m,"Prefeitura",proc+"/989/26",inciso] = ("A verificar",f"SDG {SDG[m]}/26 • {origem}")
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
                elif titulo.startswith(("Resultados acumulados","Saldos do recorte")) and r[3]=="Superávit":
                    favor.append(f"{r[0]} = R$ {r[2]}.")
                elif titulo.startswith("Duodécimos •") and r[0]=="Acumulado" and r[4]!="—":
                    contexto.append(f"Repasses à Câmara no ano até {MESES[p['fim']-1]}, todas as fontes, R$ {r[4]}.")
                elif titulo.startswith("Projeções para") and r[0].startswith(("R1 ","R2 ","D1 ","D2 ")) and r[1]!="—":
                    contexto.append(f"{r[0]} até dezembro, R$ {r[1]}.")
                elif titulo.startswith("Projeções para") and r[0].startswith("Resultado") and r[-1]=="Superávit":
                    favor.append(f"{r[0]} • superávit projetado de R$ {r[1]}.")
                elif titulo.startswith("Resultados acumulados") and r[0].startswith("Receita arrecadada -") and r[2]!="—":
                    contexto.append(f"{r[0]} = R$ {r[2]}.")
            if cols[0]=="Execução":
                contexto.extend(f"{r[0]} no recorte, R$ {r[3]}." for r in rows if r[3]!="—")
                if "incomplet" in nota or "Sem projeção" in nota:
                    pend.append("Conferir a cobertura da execução antes de extrapolar os saldos.")
    for tema, frase in parecer[2]:
        if tema=="Referência fiscal" or tema.startswith("Comparativo •"):
            contexto.append(frase)
    for assunto,motivo,acao in alertas[2]:
        if assunto=="Acompanhamento":
            continue
        if assunto=="Dados incompletos":
            itens=alertas[3].split("Pendências • ")[-1].rstrip(".").split(", ")
            pend.extend(", ".join(itens[i:i+3])+"." for i in range(0,len(itens),3))
        else:
            contra.append(f"{assunto} • {motivo}.")
        acoes.append(acao)
    for mes,org,proc,inc,sit,doc in tc[2]:
        if sit=="Pendente":
            contra.append(f"{org} • {mes} • {proc}, inciso {inc}. Pendência informada em {doc}.")
            acoes.append("Documentar a providência e conferir a baixa no processo indicado.")
        elif sit=="A verificar":
            pend.append(f"{org} • {mes} • {proc}, inciso {inc}. Situação a verificar.")
            acoes.append("Conferir as manifestações e decisões do TCESP antes de concluir sobre os alertas.")
    if not any(r[4]=='Pendente' for r in tc[2]):
        pend.append("Cobertura parcial do TCESP. Conferir o histórico do órgão e as respostas ao Tribunal.")
    if not acoes:
        acoes.append("Revisar as metas na próxima competência e conferir a documentação do órgão.")
    linhas=[["Assunto",parecer[2][0][1]],["Base","Lei 4.320/1964, LC 101/2000 e CF/88. Dados disponíveis do TCESP, Siconfi e complementos do recorte."]]
    if p.get("orgao") or p.get("filtro_fonte"):
        linhas.append(["Abrangência","Limites e repasses são referências do ente ou Poder, sem rateio pela fonte."])
    for nome,lista in [("Execução e cenários",contexto),("Situações favoráveis",favor or ["Sem evidência suficiente para destacar situação favorável."]),("Situações desfavoráveis",contra or ["Sem ocorrência desfavorável nos testes concluídos."]),("A conferir",pend),("Recomendações",acoes)]:
        linhas.extend([nome,item] for item in dict.fromkeys(lista))
    linhas.extend([["Emissão",f"{p['mun_nome']}, {hoje.day} de {MESES[hoje.month-1]} de {hoje.year}."],["Responsável","VS SANTANA CONTABILIDADE LTDA"]])
    return "Minuta para revisão do contador • Parecer técnico",["Tema","Análise"],linhas,"Posição na data da consulta. As projeções não confirmam o resultado do exercício. Verificar os documentos e a cobertura dos alertas."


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
    normal_style.paragraph_format.space_after=Pt(5)
    sec.footer.paragraphs[0].text="VS Con    •    Minuta para revisão contábil"
    def par(texto,alinha=0,destaque=False):
        p=doc.add_paragraph()
        p.alignment=alinha
        p.paragraph_format.keep_together=True
        r=p.add_run(texto)
        if destaque:
            r.bold=True
            r.font.size=Pt(14 if alinha==1 else 12)
            p.paragraph_format.keep_with_next=True
    par("PARECER TÉCNICO",1,True)
    par(nome,1,True)
    anterior=None
    for tema,valor in quadros[0][2]:
        if tema=="Assunto":
            par("Assunto • Acompanhamento da execução orçamentária e fiscal")
            par(valor)
        elif tema=="Emissão":
            par(quadros[0][3])
            par(valor,2)
            doc.paragraphs[-1].paragraph_format.keep_with_next=True
        elif tema=="Responsável":
            par(valor,1)
        else:
            if tema!=anterior and tema!="Base":
                par(tema,0,True)
            par(valor)
        anterior=tema
    buf=io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
