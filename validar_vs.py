"""Validação em lote do VS Con. Executar com python validar_vs.py --help.
Arquivos de trabalho ficam fora do banco do aplicativo. Ausência de dados é
registrada separadamente de falha na emissão e de divergência com a fonte.
"""
import argparse
import csv
import gzip
import json
import re
import sys
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import pandas as pd
import pypdfium2 as pdfium
import fiscal as f
import gerencial as g
import impressao
import orcamento
import tcesp
from municipios import MUNICIPIOS

def exigir(condicao, motivo):
    if not condicao:
        raise ValueError(motivo)

from threading import Lock
_trava_pdf = Lock()

def ler_pdf(dados):
    with _trava_pdf:
        return _extrair_texto(dados)

def _extrair_texto(dados):
    from contextlib import closing
    with pdfium.PdfDocument(dados) as pdf:
        textos=[]
        for i in range(len(pdf)):
            with closing(pdf[i]) as pg, closing(pg.get_textpage()) as txt:
                textos.append(txt.get_text_bounded())
    exigir(textos and all(x.strip() for x in textos),"Página sem texto")
    return " ".join(" ".join(textos).split())

def br(v):
    return format(Decimal(str(v)),",.2f").translate(str.maketrans(",.",".,"))

def salvar(saida, nome, dados, manter):
    texto=ler_pdf(dados)
    if manter:
        (saida/nome).write_bytes(dados)
    return texto

def orgao(args):
    cidade,org,ano,linhas,saida,manter=args
    cod=MUNICIPIOS[cidade]["ibge"]
    perfil="Consolidado" if org=="Consolidado" else tcesp.categoria(org)
    base=dict(ibge=cod,municipio=cidade,orgao=org,perfil=perfil,ano=ano)
    registro=[]
    for mes,dados in linhas:
        row=dict(base,mes=mes,pdf=0,conferidos=0,ausentes="",erro="")
        registro.append(row)
        try:
            quadros={}
            esperados={}
            for k,col,rotulo in (("rec","r","Receita arrecadada"),("des","d","Empenhada")):
                if k=="rec" and perfil=="Câmara":
                    continue
                v=dados[col]
                if v is None:
                    row["ausentes"]+=rotulo+" "
                    continue
                exigir(isinstance(v,int),"Valor deve estar em centavos")
                tabela={x:None for x in orcamento.CAMPOS[k]}
                tabela[orcamento.CAMPOS[k][3]]=v
                tabela["Órgão"]=org
                quadros[k]=pd.DataFrame([tabela])
                esperados[rotulo]=Decimal(v)/100
                row[col]=br(esperados[rotulo])
            if not esperados:
                continue
            p=dict(ano=ano,mun_nome=cidade,ibge=cod,inicio=1,fim=mes,quadros=quadros,
                   orgao=org if perfil!="Consolidado" else None,tcesp={})
            pags=g.analise_recorte(p)
            exigir(pags,"Sem quadro gerencial")
            exibido={r[0]:r[3] for r in pags[0][0][2]}
            blob=g.pdf(cidade,ano,(mes+1)//2,pags,recorte=p)
            txt=salvar(saida,f"{cod}_{ano}_{mes:02}_{dados['id']}.pdf",blob,manter)
            exigir(cidade in txt and " ".join(org.split()) in txt and str(ano) in txt,"Identificação no PDF")
            for chave,v in esperados.items():
                exigir(exibido.get(chave)==br(v) and br(v) in txt,"Acumulado "+chave)
                row["conferidos"]+=1
            for k in ("Liquidada","Paga"):
                exigir(exibido[k]=="—","Estágio ausente preenchido sem base")
            if "Empenhada" in esperados:
                previsto=(esperados["Empenhada"]*12/mes).quantize(Decimal(".01"),rounding=ROUND_HALF_UP)
                exigir(next(r[4] for r in pags[0][0][2] if r[0]=="Empenhada")==br(previsto),"Média dos empenhos")
            row["pdf"]=1
        except Exception as e:
            row["erro"]=type(e).__name__+" "+str(e)[:180]
    return registro

def historico(arq,saida,manter):
    # Formato do arquivo VS_Con_Precisao_Sazonal_2025 ou CSV com valores em centavos.
    grupos=defaultdict(dict)
    if arq.suffix==".html":
        exigir("2025" in arq.name,"Formato histórico limitado à base de 2025")
        texto=arq.read_text(encoding="utf8").split("const dados=",1)[1]
        itens=json.JSONDecoder().raw_decode(texto)[0]
        for x in itens:
            exigir(x["p"]=="Câmara" or "r" in x,"Série da receita não identificada")
            grp=grupos[x["c"],x["o"],2025]
            exigir(x["m"] not in grp,"Órgão e período duplicados")
            grp[x["m"]]={k:x.get(k,[None])[0] for k in "rd"}
            fechamento={k:x.get(k,[None,None])[1] for k in "rd"}
            exigir(grp.setdefault(12,fechamento)==fechamento,"Fechamentos diferentes")
    else:
        with arq.open(encoding="utf-8-sig") as ar:
            for x in csv.DictReader(ar,delimiter=";"):
                grp=grupos[x["municipio"],x["orgao"],int(x["ano"])]
                m=int(x["mes"])
                exigir(1<=m<=12 and m not in grp,"Competência inválida ou duplicada")
                grp[m]={k:int(x[k]) if x[k] else None for k in "rd"}
    exigir(bool(grupos),"Histórico vazio")
    for ano in {a for _,_,a in grupos}:
        exigir({c for c,_,a in grupos if a==ano}==set(MUNICIPIOS),f"Cadastro de municípios incompleto em {ano}")
    for i,((c,o,a),valores) in enumerate(sorted(grupos.items())):
        yield c,o,a,[(m,dict(v,id=i)) for m,v in sorted(valores.items())],saida,manter

def executar(funcao,casos,saida,nome,campos,workers,estrito=False):
    with (saida/nome).open("w",encoding="utf-8-sig",newline="") as ar, ProcessPoolExecutor(max_workers=workers) as pool:
        csvout=csv.DictWriter(ar,fieldnames=campos,delimiter=";")
        csvout.writeheader()
        n=erros=pendencias=0
        for registros in pool.map(funcao,casos,chunksize=3):
            for row in registros:
                csvout.writerow(row)
                n+=1
                erros+=bool(row["erro"])
                if (row.get("ausentes") or row.get("divergencias") or
                        row.get("pedido") and row.get("mes")!=row["pedido"]):
                    pendencias+=1
            ar.flush()
    exigir(n>0,"Nenhum caso executado")
    print(nome,n,"linhas",erros,"erros",pendencias,"casos com lacunas, corte anterior ou divergências",flush=True)
    return erros+(pendencias if estrito else 0)

CAMPOS=[
    ("TotalReceitas","PREVISÃO INICIAL","prevista"),
    ("TotalReceitas","PREVISÃO ATUALIZADA","prev_atual"),
    ("TotalReceitas","ATÉ O BIMESTRE","arrecadada"),
    ("TotalDespesas","DOTAÇÃO INICIAL","fixada"),
    ("TotalDespesas","DOTAÇÃO ATUALIZADA","dot_atual"),
    ("TotalDespesas","DESPESAS EMPENHADAS ATÉ O BIMESTRE","empenhada"),
    ("TotalDespesas","DESPESAS LIQUIDADAS ATÉ O BIMESTRE","liquidada"),
    ("TotalDespesas","DESPESAS PAGAS ATÉ O BIMESTRE","paga"),
]
TEMAS="rec des orc resumo pri nom prec pdes fin pfin rcl rp educ saude fundeb eti rreo".split()
COLUNAS="ibge municipio ano pedido mes gerencial detalhados conferidos indicadores ausentes divergencias erro".split()+[x[2] for x in CAMPOS]

def ler_base(cod,ano,bim,pasta,online):
    path=pasta/(cod+".gz")
    if path.exists():
        with gzip.open(path,"rt",encoding="utf8") as ar:
            resposta=json.load(ar)
        exigir(resposta.get("hasMore") is False and resposta.get("offset",0)==0,"Resposta parcial")
        registros=resposta["items"]
        b=registros[0]["periodo"]
        exigir(1<=b<=bim,"Competência fora do corte")
        return registros,b
    if online:
        for b in range(bim,0,-1):
            dados=f._obter(cod,ano,b)
            if not dados.empty:
                registros=dados.to_dict("records")
                with gzip.open(path.with_suffix(".tmp"),"wt",encoding="utf8") as ar:
                    json.dump(dict(items=registros,hasMore=False),ar,allow_nan=False)
                path.with_suffix(".tmp").replace(path)
                return registros,b
    return [],None

def municipio(args):
    nome,ano,bim,pasta,saida,manter,online=args
    cod=MUNICIPIOS[nome]["ibge"]
    r=dict(ibge=cod,municipio=nome,ano=ano,pedido=bim*2,gerencial=0,detalhados=0,
           conferidos=0,indicadores=0,ausentes="",divergencias="",erro="")
    etapa="leitura"
    try:
        itens,b=ler_base(cod,ano,bim,pasta,online)
        if not itens:
            r["ausentes"]="Sem base disponível"
            return [r]
        d=f.entidade_municipal(pd.DataFrame(itens),cod,ano,b,"","B")
        if d.empty:
            r["ausentes"]="Sem declaração municipal identificada"
            return [r]
        r["mes"]=b*2
        orig=[x for x in itens if x["instituicao"]==d.instituicao.iloc[0]]
        exigir(all(str(x["cod_ibge"])==cod and x["exercicio"]==ano and x["periodo"]==b for x in orig),"Identidade")
        for campo in ("cod_conta","conta","coluna","anexo"):
            d[campo]=d[campo].fillna("").map(lambda x:" ".join(str(x).split()))
        d["valor"]=pd.to_numeric(d.valor,errors="raise")
        etapa="gerencial"
        quadros=g.quadros(d,pd.DataFrame(),b,None,ano=ano)
        pdf=g.pdf(nome,ano,b,quadros)
        prefixo=f"{cod}_{ano}_{b*2:02}"
        txt=salvar(saida,prefixo+"_gerencial.pdf",pdf,manter)
        exigir(nome in txt and str(ano) in txt,"Identificação")
        r["gerencial"]=1
        q=quadros[0]
        totais=q[0][2][-1][1:4]+q[1][2][-1][1:]
        for (conta,col,campo),impresso in zip(CAMPOS,totais,strict=True):
            valores={x["valor"] for x in orig if x["anexo"]=="RREO-Anexo 01" and x["cod_conta"]==conta
                     and x["coluna"].upper().startswith(col) and x["valor"] is not None}
            if len(valores)!=1:
                r["ausentes"]+=campo+" "
                continue
            esperado=br(valores.pop())
            r[campo]=esperado
            exigir(esperado==impresso and esperado in txt,"Total incorreto "+campo)
            r["conferidos"]+=1
        for item in q[:2]:
            if "Valores divergentes" in item[3]:
                r["divergencias"]+=item[3].split("Valores divergentes")[-1]
        limites=quadros[1][0][2]
        for i,(nome_ind,termo) in enumerate([("Ensino","MANUTENÇÃO E DESENVOLVIMENTO DO ENSINO"),
                                               ("Fundeb70","REMUNERAÇÃO"),("Saúde","SERVIÇOS PÚBLICOS DE SAÚDE")]):
            v={x["valor"] for x in orig if x["anexo"]=="RREO-Anexo 14" and termo in x["conta"].upper()
               and x["coluna"].upper()=="% APLICADO ATÉ O BIMESTRE" and x["valor"] is not None}
            if len(v)==1:
                valor=br(v.pop())+"%"
                exigir(limites[i][4]==valor and valor in txt,"Indicador "+nome_ind)
                r["indicadores"]+=1
            else:
                r["ausentes"]+=nome_ind+" "
        p=dict(ibge=cod,mun_nome=nome,ano=ano,bimestre=b,inicio=1,fim=b*2,df_rreo=d,orgao=None)
        for tema in TEMAS:
            etapa=tema
            try:
                rel=f.relatorio(p,tema)
                if not rel[2]:
                    r["ausentes"]+=tema+" "
                    continue
                pdf=impressao.imprimir(p,tema,rel)
                texto=salvar(saida,prefixo+"_"+tema+".pdf",pdf,manter)
                exigir(cod in texto and str(ano) in texto,"Identificação")
                if tema in ("rec","des"):
                    for _,_,campo in (CAMPOS[:3] if tema=="rec" else CAMPOS[3:]):
                        exigir(campo not in r or r[campo] in texto,"Ausência do total "+campo)
                r["detalhados"]+=1
            except Exception as e:
                r["erro"]+=tema+" "+type(e).__name__+" "+str(e)[:100]+" / "
    except Exception as e:
        r["erro"]+=etapa+" "+type(e).__name__+" "+str(e)[:180]
    return [r]


def validar_filtros(args):
    """Casos artificiais segregados, sem levar os valores de teste ao relatório real."""
    cidade,nomes,ano=args
    import analises
    receitas=[]
    despesas=[]
    for j,org in enumerate(nomes,1):
        for i,fonte in enumerate(("01","02","05","91"),1):
            unidade=j*100+i
            for mes in (1,2):
                base=dict(orgao=org,ds_fonte_recurso=fonte,competencia=f"{mes:02}/{ano}")
                if tcesp.categoria(org)!="Câmara":
                    receitas.append(dict(base,centavos=unidade*150))
                for ev,valor in [("Empenho",101),("Anulação de empenho",1),
                                 ("Liquidação",81),("Estorno de liquidação",-1),
                                 ("Pago",61),("Estorno de pagamento",1)]:
                    despesas.append(dict(base,evento=ev,centavos=unidade*valor))
    p=dict(ano=ano,mun_nome=cidade,ibge=MUNICIPIOS[cidade]["ibge"],inicio=1,fim=2,
           tcesp=dict(receitas=pd.DataFrame(receitas),despesas=pd.DataFrame(despesas)))
    resultado=[]
    fontes=["01","02","05","91"]
    for j,org in enumerate([None,*nomes]):
        r=dict(municipio=cidade,ibge=p["ibge"],orgao=org or "Consolidado",ano=ano,casos=0,erro="")
        resultado.append(r)
        try:
            for fonte in [None,*fontes]:
                caso=dict(p,orgao=org)
                if fonte:
                    caso["filtro_fonte"]=("Fonte de recurso",fonte)
                valores=g.recortar(caso)[0]
                indices=[j] if j else range(1,len(nomes)+1)
                numeros=[fontes.index(fonte)+1] if fonte else range(1,5)
                esperado=sum(idx*100+v for idx in indices for v in numeros)
                arrec=sum(idx*100+v for idx in indices for v in numeros
                          if tcesp.categoria(nomes[idx-1])!="Câmara")
                for campo,taxa in (("Empenhada",100),("Liquidada",80),("Paga",60)):
                    exigir(valores.get(campo)==esperado*taxa*2/100,campo)
                exigir(valores.get("Receita arrecadada")== (arrec*3 if arrec else None),"Receita")
                grupo=analises.por_grupo(caso,"des",g.classificar)[0]
                exigir(set(x[0] for x in grupo[2][:-1])==({fonte} if fonte else set(fontes)),"Fonte")
                exigir(grupo[2][-1][-1]==br(esperado*120/100),"Total por fonte")
                r["casos"]+=1
        except Exception as e:
            r["erro"]=type(e).__name__+" "+str(e)[:140]
    return resultado


def cenarios_de_teste(arquivo):
    cidades=defaultdict(set)
    with arquivo.open(encoding="utf-8-sig") as fcsv:
        for r in csv.DictReader(fcsv,delimiter=";"):
            if r["orgao"]!="Consolidado":
                cidades[r["municipio"]].add(r["orgao"])
    exigir(set(cidades)==set(MUNICIPIOS),"Relação de municípios incompleta")
    for nome in sorted(cidades):
        for ano in (2025,2026):
            yield nome,sorted(cidades[nome]),ano



def validar_rgf(args):
    nome,ano,mes,poder,pasta,saida,manter,online=args
    cod=MUNICIPIOS[nome]["ibge"]
    r=dict(ibge=cod,municipio=nome,ano=ano,pedido=mes,poder=poder,pdfs=0,erro="",ausentes="")
    try:
        periodos=sorted([(i,t,freq) for freq,t in (("Q",4),("S",6))
                         for i in range(1,mes//t+1)],key=lambda a:a[0]*a[1],reverse=True)
        for per,t,freq in periodos:
            path=pasta/f"{cod}_{ano}_{poder}_{freq}{per}.gz"
            if path.exists():
                with gzip.open(path,"rt",encoding="utf8") as arquivo:
                    j=json.load(arquivo)
                exigir(j.get("hasMore") is False and j.get("offset",0)==0,"RGF parcial")
                df=f.entidade_municipal(pd.DataFrame(j["items"]),cod,ano,per,poder,freq)
            elif online:
                df=f._obter(cod,ano,per,poder,freq)
                if not df.empty:
                    with gzip.open(path.with_suffix(".tmp"),"wt",encoding="utf8") as ar:
                        json.dump(dict(items=df.to_dict("records"),hasMore=False),ar,allow_nan=False)
                    path.with_suffix(".tmp").replace(path)
            else:
                continue
            a=f.anexo(df,1)
            if a.empty:
                continue
            r.update(mes=t*per,periodicidade=freq,orgao=df.instituicao.iloc[0])
            p=dict(ibge=cod,mun_nome=nome,ano=ano,bimestre=t*per//2,periodo=per,
                   freq=freq,inicio=1,fim=t*per,df_rreo=pd.DataFrame())
            p["df_rgf_"+poder.lower()]=df
            for k in ("pessoal","rgf"):
                rel=f.relatorio(p,k,poder)
                exigir(rel[2],k+" sem blocos")
                texto=salvar(saida,path.stem+"_"+k+".pdf",impressao.imprimir(p,k,rel),manter)
                exigir(cod in texto and str(ano) in texto,"Identificação do RGF")
                for conta,chave in [("DespesaComPessoalTotal","pessoal"),("ReceitaCorrenteLiquidaAjustada","rcl")]:
                    valores=a.loc[(a.cod_conta==conta)&(a.coluna=="Valor"),"valor"].dropna().unique()
                    if len(valores)==1:
                        r[chave]=br(valores[0])
                        exigir(r[chave] in texto,k+" "+chave)
                    elif k=="pessoal":
                        r["ausentes"]+=chave+" "
                r["pdfs"]+=1
            return [r]
        r["ausentes"]="Sem Anexo 1 disponível"
    except Exception as e:
        r["erro"]=type(e).__name__+" "+str(e)[:180]
    return [r]


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--saida",type=Path,required=True)
    cli.add_argument("--historico",type=Path,help="CSV município e órgão com cabeçalho municipio;orgao;ano;mes;r;d (acumulados em centavos) ou histórico sazonal 2025")
    cli.add_argument("--base",type=Path,help="Pasta exclusiva do ano e bimestre com JSON Siconfi em IBGE.gz")
    cli.add_argument("--ano",type=int)
    cli.add_argument("--bimestre",type=int,choices=range(1,7))
    cli.add_argument("--buscar",action="store_true",help="Consultar Siconfi para arquivos inexistentes, recuando até o primeiro bimestre com dados")
    cli.add_argument("--guardar-pdf",action="store_true")
    cli.add_argument("--processos",type=int,choices=range(1,9),default=2)
    cli.add_argument("--testar-filtros",type=Path,help="Testes sintéticos com o cadastro do arquivo orgaos.csv")
    cli.add_argument("--rgf",action="store_true",help="Testar pessoal e RGF nos dois Poderes até o bimestre informado")
    cli.add_argument("--estrito",action="store_true",help="Sinalizar também lacunas, períodos anteriores e divergências no código de saída")
    a=cli.parse_args()
    a.saida.mkdir(parents=True,exist_ok=True)
    if a.testar_filtros:
        erros=executar(validar_filtros,cenarios_de_teste(a.testar_filtros),a.saida,"filtros.csv",
                       "ibge municipio orgao ano casos erro".split(),a.processos)
    elif a.historico:
        erros=executar(orgao,historico(a.historico,a.saida,a.guardar_pdf),a.saida,"orgaos.csv",
                       "ibge municipio orgao perfil ano mes pdf conferidos r d ausentes erro".split(),a.processos,a.estrito)
    else:
        if not (a.base and a.ano and a.bimestre):
            cli.error("Indique --historico ou --base, --ano e --bimestre")
        a.base.mkdir(parents=True,exist_ok=True)
        if a.rgf:
            casos=[(n,a.ano,a.bimestre*2,p,a.base,a.saida,a.guardar_pdf,a.buscar)
                   for n in MUNICIPIOS for p in ("E","L")]
            return int(bool(executar(validar_rgf,casos,a.saida,f"rgf_{a.ano}.csv",
                "ibge municipio ano pedido poder mes periodicidade orgao pessoal rcl pdfs ausentes erro".split(),
                1 if a.buscar else a.processos,a.estrito)))
        casos=[(n,a.ano,a.bimestre,a.base,a.saida,a.guardar_pdf,a.buscar) for n in MUNICIPIOS]
        erros=executar(municipio,casos,a.saida,f"municipios_{a.ano}.csv",COLUNAS,1 if a.buscar else a.processos,a.estrito)
    return int(bool(erros))

if __name__=="__main__":
    sys.exit(main())
