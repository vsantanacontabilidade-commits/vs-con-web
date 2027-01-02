import unittest
from unittest.mock import patch

import pandas as pd
import streamlit as st

import gerencial
import orcamento
import roteiro_vs
import sazonal_vs
import tce_aplicacoes as tce


def limites(nome, valores, saldos=None):
    dados = pd.DataFrame([
        dict(anexo="RREO-Anexo 14", cod_conta="indicador", conta=nome,
             coluna=k, valor=v) for k,v in valores.items()
    ])
    return gerencial.quadros(dados, pd.DataFrame(), 5, None, saldos, 2026)[1][0]


class RelatorioFontes(unittest.TestCase):
    def test_base_local_preservada(self):
        q=limites("FUNDEB REMUNERAÇÃO", {"Valor Apurado":80, "% Aplicado":80},
                  {"Fundeb principal sem VAAR":90, "Rendimentos sem VAAR":10})
        self.assertEqual(q[2][1][1:3],["100,00","80,00"])

    def test_conflito(self):
        q=limites("FUNDEB REMUNERAÇÃO", {"Valor Apurado":80, "% Aplicado":75},
                  {"Fundeb principal sem VAAR":90, "Rendimentos sem VAAR":10})
        self.assertIn("Divergência",q[2][1][-1])

    def test_zero_e_ausencia(self):
        q=limites("ASPS", {"Base de cálculo":100,"Valor Apurado":0})
        self.assertEqual(q[2][2][4],"0,00%")
        self.assertEqual(q[2][3][4],"—")

    def test_falha_externa(self):
        q=limites("ASPS", {"Valor Apurado":"erro"})
        self.assertIn("DADO PARCIAL",q[3])
        self.assertEqual(q[2][2][2],"—")

    def test_percentual_isolado_nao_apaga_base(self):
        q=limites("ASPS", {"Base de cálculo":100})
        p=dict(inicio=1,ano=2026,fim=10,mun_nome="Teste",slug="teste")
        paginas=[[q]]
        with patch.object(tce,"consultar",return_value={tce.SAUDE:{16}}):
            tce.aplicar(p,paginas)
        self.assertEqual(paginas[0][0][2][2][1:3],["100,00","—"])

    def test_projecao_sem_historico(self):
        q=limites("EXECUÇÃO TOTAL DO FUNDEB", {"Base de cálculo":100,"Valor Apurado":80})
        p=dict(inicio=1,ano=2026,fim=10,ibge="3502903")
        with patch.object(sazonal_vs,"historico",return_value={}), patch.object(st,"data_editor",side_effect=lambda df,**kw:df), patch.object(st,"checkbox",return_value=False):
            proj=sazonal_vs.quadro(p,[q])
        linha=next(r for r in proj[2] if r[0]=="Fundeb 90%")
        self.assertEqual(linha[1:6],["120,00","80,00","96,00","80,00%","12,00"])
        self.assertIn("Média mensal",proj[3])

    def test_despesa_sem_fonte_local(self):
        dados=pd.DataFrame({"Código":["3"]*3,"Fonte STN":["1501","2500","1600"]})
        for col in orcamento.CAMPOS["des"]:
            dados[col]=[100,200,300]
        q=roteiro_vs.fonte(dict(ano=2026,quadros={"des":dados}),{})
        self.assertEqual([r[0] for r in q[2]],["Est. 01","Est. 05","Est. 91","Total recebido"])
        self.assertEqual(q[2][-1][-1],"6,00")

    def test_estimar_sem_substituir_base_conhecida(self):
        p=dict(inicio=1,ano=2026,fim=10,ibge="3502903")
        for dados,esperado in [({"Valor Apurado":25,"% Aplicado":25},"Est. 100,00"),
                               ({"Valor Apurado":25,"Base de cálculo":100},"100,00"),
                               ({"Valor Apurado":0,"% Aplicado":0},"—")]:
            q=limites("ASPS",dados)
            with patch.object(sazonal_vs,"historico",return_value={}), patch.object(st,"data_editor",side_effect=lambda df,**kw:df), patch.object(st,"checkbox",return_value=True):
                sazonal_vs.quadro(p,[q])
            self.assertEqual(q[2][2][1],esperado)
