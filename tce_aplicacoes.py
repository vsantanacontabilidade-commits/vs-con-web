"""Leitura conservadora dos demonstrativos municipais publicados no AUDESP."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from html.parser import HTMLParser
from urllib.parse import urljoin
import re
import unicodedata
import requests
import streamlit as st
import tcesp
from municipios import MUNICIPIOS

SAUDE = "Saúde • ASPS"
FUNDO = "Fundeb • execução"
FOLHA = "Fundeb • remuneração"
ETI = "ETI • Fundeb"
PREJ = "Análise prejudicada"
PADROES = {
    SAUDE: r"\b(?:ASPS|ACOES E SERVICOS PUBLICOS DE SAUDE|APLICACAO (?:DOS RECURSOS PROPRIOS )?(?:EM|NA) SAUDE|DESPESA LIQUIDA DA SAUDE)\b",
    FUNDO: r"\b(?:APLICACAO TOTAL|EXECUCAO TOTAL|UTILIZACAO (?:TOTAL )?DOS RECURSOS|TOTAL APLICADO) (?:DOS RECURSOS )?(?:DO |NO )?FUNDEB\b",
    FOLHA: r"(?=.*\bFUNDEB\b)(?=.*\bREMUNERACAO\b)(?=.*\bPROFISSIONAIS\b)",
    ETI: r"(?=.*\bFUNDEB\b)(?=.*\b(?:TEMPO INTEGRAL|ETI)\b)",
}


def normal(s):
    return " ".join(unicodedata.normalize("NFKD",s).encode("ascii","ignore").decode().upper().split())


class Indice(HTMLParser):
    def __init__(self, nome, mes):
        super().__init__()
        self.alvo = normal("Prefeitura Municipal de "+nome)
        self.mes = normal(tcesp.MESES[mes-1])
        self.links = []
        self.campos = []

    def handle_starttag(self, tag, attrs):
        if tag=="tr":
            self.campos, self.link = [], ""
        elif tag=="td":
            self.campos.append("")
        elif tag=="a" and self.campos:
            self.link = urljoin("https://transparencia.tce.sp.gov.br",dict(attrs).get("href") or "")

    def handle_data(self,data):
        if self.campos:
            self.campos[-1]+=data

    def handle_endtag(self,tag):
        if tag=="tr" and self.campos:
            if ([normal(x) for x in self.campos[:2]]==[self.alvo,self.mes]
                and re.fullmatch(r"https://audesp\.tce\.sp\.gov\.br/(?:instrucoes|alertas)/\d+\.pdf",self.link)):
                self.links.append(self.link)
            self.campos=[]


def extrair(texto, nome, ano, mes):
    linhas=[normal(s) for s in texto.splitlines()]
    cab=" ".join(linhas[:40])
    periodo=normal(tcesp.MESES[mes-1])
    if not re.search(r"\b"+re.escape(normal(nome))+r"\b",cab):
        return {}
    if not re.search(rf"\b(?:{periodo}|{mes:02d})(?: DE |[ /.-]+){ano}\b|\b{ano}/{mes:02d}\b",cab):
        return {}
    encontrados={}
    for s in linhas:
        if re.search(r"\b(?:META|MINIMO|LIMITE|PREVISTO|PROJETADO|PROJECAO|FALTANTE)\b",s):
            continue
        percentuais=re.findall(r"(?<![\d.,-])(\d{1,3},\d{1,4})\s*%",s)
        if len(percentuais)!=1 or not re.search(r"\b(?:APLICAD[OA]|APURAD[OA]|REALIZAD[OA]|EXECUTAD[OA]|APLICACAO|UTILIZACAO|TOTAL APLICADO|DESPESA LIQUIDA)\b",s):
            continue
        chaves=[k for k,regex in PADROES.items() if re.search(regex,s)]
        if len(chaves)==1:
            encontrados.setdefault(chaves[0],set()).add(Decimal(percentuais[0].replace(",",".")))
    return encontrados


def baixar(url,limite):
    with requests.get(url,timeout=(3,7),stream=True,allow_redirects=False) as r:
        if r.status_code!=200:
            raise ValueError("Documento indisponível")
        buf=bytearray()
        for b in r.iter_content(65536):
            buf.extend(b)
            if len(buf)>limite:
                raise ValueError("Arquivo muito grande")
        return bytes(buf)


def documento(link,nome,ano,mes):
    import pypdfium2 as pdf
    from previa import _lock
    from contextlib import closing
    dados=baixar(link,12500000)
    if not dados.startswith(b"%PDF"):
        return {}
    partes=[]
    with _lock, pdf.PdfDocument(dados) as doc:
        for i in range(min(len(doc),80)):
            with closing(doc[i]) as pagina, closing(pagina.get_textpage()) as txt:
                partes.append(txt.get_text_bounded())
    return extrair("\n".join(partes),nome,ano,mes)


@st.cache_data(ttl=600,show_spinner=False)
def consultar(nome,slug,ano,mes):
    def serie(tipo):
        url=f"{tcesp.BASE}/municipio/{slug}/{ano}/relatorio-{tipo}"
        indice=Indice(nome,mes)
        try:
            indice.feed(baixar(url,1500000).decode("utf8"))
        except (requests.RequestException,ValueError):
            return []
        resultados=[]
        for link in list(dict.fromkeys(indice.links))[:3]:
            try:
                resultados.append((link,documento(link,nome,ano,mes)))
            except Exception:
                continue
        return resultados

    valores={"documentos":{}}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for grupo in pool.map(serie,("instrucao","alerta")):
            for link,dados in grupo:
                for k,v in dados.items():
                    valores.setdefault(k,set()).update(v)
                    valores["documentos"].setdefault(k,[]).append(link)
    return valores


def aplicar(p,paginas):
    p["links_aplicacoes"]={}
    if p.get("inicio")!=1 or (p.get("orgao") and tcesp.categoria(p["orgao"])!="Prefeitura") or p.get("filtro_fonte"):
        return
    nome=p["mun_nome"]
    slug=MUNICIPIOS.get(nome,{}).get("slug") or p.get("slug")
    for pg in paginas:
        for i,(titulo,cols,rows,nota) in enumerate(pg):
            if not titulo.startswith("Limites e aplicações") or len(cols)!=6:
                continue
            dados=consultar(nome,slug,p["ano"],p["fim"]) if slug else {}
            p["links_aplicacoes"]=dados.get("documentos",{})
            usados=[]
            pendentes=[]
            novas=[]
            for original in rows:
                r=list(original)
                novas.append(r)
                if r[0] not in PADROES:
                    continue
                opcoes=dados.get(r[0],set())
                if not opcoes:
                    if "Divergência" not in r[5]:
                        r[5]=PREJ
                    pendentes.append(r[0])
                    continue
                if len(opcoes)!=1:
                    r[5]="Divergência • conferir"
                    continue
                v=next(iter(opcoes))
                pct=f"{v:.2f}".replace(".",",")+"%"
                if r[4] not in ("—",pct) or "Divergência" in r[5]:
                    r[5]="Divergência • conferir"
                    usados.append(r[0]+" "+pct+" no TCE-SP")
                    continue
                if r[4]=="—":
                    r[1:3]=["—","—"]
                r[4]=pct
                piso=Decimal(r[3].split()[-1].rstrip("%").replace(",","."))
                r[5]="Atende no período" if v>=piso else "Abaixo do mínimo"
                usados.append(r[0]+" "+pct)
            if usados:
                nota+=" TCE-SP • "+", ".join(usados)+"."
            if pendentes:
                nota+=" Análise prejudicada • sem confirmação no TCE-SP. Valores de outras fontes são referências."
            pg[i]=(titulo,cols,novas,nota)
