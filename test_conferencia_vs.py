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
        self.assertEqual(g.periodo_disponivel(p),1)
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


from unittest.mock import patch, Mock
import fiscal, dados_abertos as ab, sazonal_vs as saz, tcesp, base_fiscal

class Buscas(unittest.TestCase):
    def test_json_duplo(self):
        data=b'\xef\xbb\xbf{"receitas":[{"a":1}],"despesas":[{"a":2}]}'
        self.assertEqual(ab.converter_arquivo(data,"despesas"),b"a\n2\n")
        with self.assertRaises(ValueError):
            ab.converter_arquivo(data,"rcl")

    def test_arquivos_com_sobreposicao(self):
        resp=Mock(status_code=200,headers={})
        resp.iter_content.return_value=[b"ok"]
        def base(meses):
            return tcesp.montar({(m,"receitas"):pd.DataFrame({"v":[v]}) for m,v in meses},
                                {(m,"receitas"):"ok" for m,v in meses},12)
        with patch.object(ab.requests,"get",return_value=unittest.mock.MagicMock(
                __enter__=Mock(return_value=resp))),patch.object(ab,"links_movimentos",return_value=["a","b"]),patch.object(
                ab,"ler_base",side_effect=[base([(1,1)]),base([(1,9),(2,2)])]):
            x=ab.arquivo_municipal.__wrapped__("adolfo","Adolfo",2025,"receitas")
            self.assertEqual(x["receitas"].v.tolist(),[1,2])

    def test_transitorio_e_paginacao(self):
        r=Mock(status_code=200,headers={})
        r.json.return_value={"items":[],"offset":0}
        with patch.object(fiscal.requests,"get",side_effect=[Mock(status_code=503,headers={}),r]),patch.object(fiscal.time,"sleep"):
            self.assertTrue(fiscal._demonstrativo_oficial("1",2026,5,"","B").empty)
        r.json.return_value["offset"]=100
        with patch.object(fiscal.requests,"get",return_value=r),patch.object(fiscal.time,"sleep"):
            with self.assertRaises(ValueError):
                fiscal._demonstrativo_oficial("1",2026,5,"","B")

    def test_corte_respeita_escopo(self):
        p=dict(ibge="1",ano=2026,fim=12,tcesp={})
        df=pd.DataFrame([dict(cod_ibge="1",exercicio=2026,periodo=5,periodicidade="B")])
        with patch.object(fiscal,"consultar_oficial",return_value=df) as busca,patch.object(
                fiscal,"anexo",return_value=df),patch.object(fiscal,"conta",return_value=[0,2,1]),patch.object(fiscal,"liquidada",return_value=1):
            for k in [dict(orgao="Câmara"),dict(filtro_fonte=("fonte","01")),dict(inicio=2),dict(quadros={"x":1})]:
                self.assertIsNone(g.recuperar_corte(dict(p,**k)))
            busca.assert_not_called()
            self.assertEqual(g.recuperar_corte(p)[0],10)
            self.assertIsNone(g.recuperar_corte(dict(p,ibge="2")))
            self.assertIsNone(g.recuperar_corte(dict(p,ano=2025)))

    def test_sazonal_mesmo_orgao(self):
        dados={(i,"receitas"):pd.DataFrame(dict(competencia=[f"{i:02}/2024"]*2,
               orgao=["A","B"],centavos=[100,900])) for i in range(1,13)}
        with patch.object(base_fiscal,"carregar_lote",return_value=dados):
            a,z=saz.serie_orgao(dict(ibge="1",ano=2026,orgao="A"),2024,10)
            self.assertEqual((sum(a.values()),sum(z.values())),(10,12))
            dados.pop((11,"receitas"))
            self.assertFalse(saz.serie_orgao(dict(ibge="1",ano=2026,orgao="A"),2024,10)[1])

    def test_extrato_nao_acusa_omissao(self):
        p=dict(ano=2025,ibge="1",fim=12)
        item=dict(periodicidade="M",periodo=11,entregavel="MSC Agregada",instituicao="Prefeitura Municipal de A")
        with patch.object(g,"extrato_entregas",return_value=[item]):
            texto=g.situacao_envio(p,10)
            self.assertIn("consta registro de MSC da Prefeitura em 11/2025",texto)
            self.assertIn("não foi localizado registro de MSC da Prefeitura em 12/2025",texto)
            self.assertNotIn("não enviado",texto)
        with patch.object(g,"extrato_entregas",side_effect=g.requests.Timeout):
            self.assertIn("Não foi possível confirmar",g.situacao_envio(p,10))

    def test_inicio_ausente(self):
        p=Conferencia().base(range(2,10))
        self.assertTrue(g.sem_execucao(p))
        p=Conferencia().base(range(1,10))
        p["tcesp"]["receitas"]=pd.DataFrame()
        self.assertTrue(g.sem_execucao(p))
        self.assertFalse(g.sem_execucao(dict(p,orgao="Câmara")))

    def test_melhor_corte(self):
        p=Conferencia().base(range(1,9))
        p.update(ibge="1",fim=11)
        df=pd.DataFrame([dict(cod_ibge="1",exercicio=2026,periodo=5,periodicidade="B")])
        with patch.object(fiscal,"consultar_oficial",return_value=df),patch.object(
                fiscal,"anexo",return_value=df),patch.object(fiscal,"conta",return_value=[0,2,1]),patch.object(fiscal,"liquidada",return_value=1):
            self.assertEqual(g.recuperar_corte(p)[0],10)
            self.assertIsNone(g.recuperar_corte(dict(p,orgao="Prefeitura")))
            self.assertIsNone(g.recuperar_corte(dict(p,fim=9)))
            self.assertIsNone(g.recuperar_corte(dict(p,ibge="2")))
            self.assertIsNone(g.recuperar_corte(dict(p,fim=12,df_rreo=df,quadros={"a":1})))

    def test_extrato_vazio_ou_outro_ente(self):
        response=Mock()
        for itens in [[],[dict(cod_ibge=2,exercicio=2025)]]:
            response.json.return_value=dict(items=itens,hasMore=False,offset=0,count=len(itens))
            with patch.object(g.requests,"get",return_value=response),self.assertRaises(ValueError):
                g.extrato_entregas.__wrapped__("1",2025)


if __name__=="__main__":
    unittest.main()
