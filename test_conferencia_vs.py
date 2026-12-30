"""Regressões de competência, fonte, liquidez e diagnóstico. Sem consultas externas."""
import unittest
from decimal import Decimal as D
import json
import pandas as pd
import gerencial as g
import liquidez as l
import fontes_recurso as fr
import preventiva_vs as prev
import capacidade_vs as cap
import tcesp


class Conferencia(unittest.TestCase):
    def base(self, meses):
        linhas = [dict(competencia=f"{m:02}/2026",orgao="Prefeitura",centavos=100,
                       evento="Empenhado",ds_fonte_recurso="01") for m in meses]
        return dict(ano=2026,inicio=1,fim=12,tcesp={k:pd.DataFrame(linhas) for k in tcesp.TIPOS})

    def test_cortes(self):
        for m in range(1,13):
            p=self.base(range(1,m+1))
            self.assertEqual(g.periodo_disponivel(p),m)
            v,_,_,_=g.recortar(dict(p,fim=m))
            self.assertEqual(v["Empenhada"],m)
            self.assertEqual(v["Receita arrecadada"],m)
        p=self.base([1,3])
        self.assertEqual(g.periodo_disponivel(p),12)
        self.assertNotIn("Empenhada",g.recortar(p)[2])

    def test_fonte_e_orgao(self):
        p=self.base(range(1,11))
        p.update(orgao="Prefeitura",filtro_fonte=("Fonte de recurso","01"))
        for k,df in p["tcesp"].items():
            p["tcesp"][k]=pd.concat([df,df.assign(orgao="Câmara"),df.assign(ds_fonte_recurso="91")],ignore_index=True)
        self.assertEqual(g.periodo_disponivel(p),10)
        self.assertEqual(g.recortar(dict(p,fim=10))[0]["Empenhada"],10)
        df=pd.DataFrame([dict(cd_fr="01",ds_fonte_recurso="02",fonte_recurso="05")])
        fr.normalizar(df)
        self.assertEqual(fr.codigos(df,"ds_fonte_recurso").iloc[0],"")
        self.assertEqual(fr.codigo(1.0,"ds_fonte_recurso"),"01")
        self.assertEqual(fr.codigo("1500","ds_fonte_recurso"),"")

    def test_movimento_sem_orgao(self):
        data=[dict(mes=1,orgao=None,vl_arrecadacao="9,00")]
        with self.assertRaises(ValueError):
            tcesp.decodificar(json.dumps(data).encode(),"receitas",2026,1)

    def test_diagnostico(self):
        qs=[("Movimentos mensais • receitas",["Mês","Receita"],[["01","1,00"],["Total","2,00"]],"")]
        itens=prev.conferir(qs,2026)
        a=prev.diagnostico(dict(inicio=1,fim=1),qs,None,itens)
        self.assertTrue(any("Total menos soma" in r["Leitura"] for r in a))

    def test_comparacao_por_fonte(self):
        q=("Despesas por fonte • 2026 • Prefeitura",["Fonte","Dotação","Empenho","Liquidação","Pagamento"],
           [["01","100,00","110,00","80,00","60,00"],["91","—","0,00","0,00","0,00"]],"")
        self.assertEqual(cap.conferir_fontes([q],2026),[("01",D(-10)),("91",None)])
        self.assertFalse(cap.conferir_fontes([q],2025))

    def test_liquidez_duas_paginas(self):
        p=dict(inicio=1,fim=10,ano=2026,mun_nome="Vargem Grande do Sul")
        v=l.calcular(10,dict(disp=1000,proc=50,nproc=50,ajuste=-50,dot=1400,emp=1000,liq=900,pago=800,rec=500,rep=40,inc=40))
        self.assertEqual((v["atual"],v["ritmo"],v["integral"]),(650,910,750))
        qs=l.resumir(v,v,"Prefeitura",10)
        data=g.pdf(p["mun_nome"],2026,5,[qs],recorte=p,secoes=["Resultado financeiro"])
        self.assertEqual(l.recuperar_pdf(data,p)[0]["inc"],40)
        with self.assertRaises(ValueError):
            l.recuperar_pdf(data,dict(p,mun_nome="Adolfo"))


if __name__=="__main__":
    unittest.main()
