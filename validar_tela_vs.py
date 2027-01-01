"""Percorre os filtros do Streamlit localmente, sem login nem acesso aos serviços externos."""
import argparse
import csv
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from streamlit.testing.v1 import AppTest

# Esta aplicação de teste não é importada por app.py. Somente a tela é testada aqui.
TESTE="""
import app as a
import streamlit as st
from unittest.mock import patch
st.session_state.ticket=('teste','teste',0)
with patch.object(a.auth,'inicializar',return_value=True),patch.object(a.auth,'sessao',return_value=dict(perfil='admin',nome='Teste')),patch.object(a.atualizacao,'iniciar'):
    a.main()
"""

def verificar(t):
    if t.exception or t.error:
        raise RuntimeError([x.message for x in t.exception]+[x.value for x in t.error])

def lote(entrada):
    import app
    inicio,passo=entrada
    t=AppTest.from_string(TESTE,default_timeout=20).run()
    verificar(t)
    def cidade():
        return next(x for x in t.selectbox if x.label=="Município")
    if len(app.MUNICIPIOS)!=644 or set(cidade().options)!=set(app.MUNICIPIOS):
        raise ValueError("Lista de municípios incompleta")
    rows=[]
    for nome in list(app.MUNICIPIOS)[inicio::passo]:
        for modo in ("Gerencial","Relatórios detalhados"):
            for grupo in app.ABRANGENCIAS:
                cidade().select(nome)
                t.radio(key="visao_oficial").set_value(modo)
                t.selectbox(key="ambito_exec").select(grupo).run()
                verificar(t)
                if (cidade().value,t.radio(key="visao_oficial").value,t.selectbox(key="ambito_exec").value)!=(nome,modo,grupo):
                    raise ValueError((nome,modo,grupo))
                rows.append((nome,modo,grupo,""))
                if (modo,grupo)!=("Gerencial","Consolidado"):
                    continue
                for m in range(1,13):
                    seletor=next(x for x in t.selectbox if x.label=="Acumulado até")
                    if len(seletor.options)!=12:
                        raise ValueError((nome,"Meses ausentes"))
                    seletor.select(m).run()
                    verificar(t)
                    if cidade().value!=nome or t.session_state.ate_mes!=m or app.MUNICIPIOS[nome]["ibge"] not in t.session_state.ctx:
                        raise ValueError((nome,m))
                    rows.append((nome,modo,grupo,m))
    return rows

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--processos",type=int,choices=range(1,9),default=2)
    p.add_argument("--saida",type=Path,required=True)
    args=p.parse_args()
    with ProcessPoolExecutor(max_workers=args.processos) as pool:
        registros=[r for parte in pool.map(lote,[(i,args.processos) for i in range(args.processos)]) for r in parte]
    if len(set(registros))!=len(registros):
        raise ValueError("Casos de teste repetidos")
    args.saida.mkdir(exist_ok=True,parents=True)
    with (args.saida/"tela.csv").open("w",encoding="utf-8-sig",newline="") as arq:
        w=csv.writer(arq,delimiter=";")
        w.writerow(["Município","Formato","Grupo","Mês"])
        w.writerows(sorted(registros,key=lambda r: r[:3]))
    print(len(registros),"combinações de tela validadas")
