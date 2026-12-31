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


class QualidadeFiscal(unittest.TestCase):
    def base(self):
        return pd.DataFrame([dict(cod_ibge=3557105,exercicio=2026,periodo=5,
            periodicidade="B",instituicao=nome,valor=v) for nome,v in [
            ("Consórcio de Turismo",355043.10),("Prefeitura Municipal de Votuporanga - SP",593093748.16)]])

    def test_prefeitura_e_consorcio(self):
        df=self.base()
        args=("3557105",2026,5,"","B")
        self.assertEqual(fiscal.entidade_municipal(df,*args).valor.tolist(),[593093748.16])
        self.assertTrue(fiscal.entidade_municipal(df.iloc[:1],*args).empty)
        with self.assertRaises(ValueError):
            fiscal.entidade_municipal(df,"3500204",*args[1:])
        df.loc[0,"instituicao"]="Prefeitura de outro município"
        with self.assertRaises(ValueError):
            fiscal.entidade_municipal(df,*args)

    def test_poder_legislativo(self):
        df=self.base().assign(periodicidade="Q",periodo=2,co_poder="L")
        df.loc[0,"instituicao"]="Câmara de Vereadores de Votuporanga - SP"
        self.assertEqual(len(fiscal.entidade_municipal(df,3557105,2026,2,"L","Q")),1)
        with self.assertRaises(ValueError):
            fiscal.entidade_municipal(df,3557105,2026,2,"E","Q")

    def test_cache_e_reconsulta(self):
        args=("3557105",2026,5,"","B")
        fiscal.consultar.clear(*args)
        self.addCleanup(fiscal.consultar.clear,*args)
        df=self.base()
        reserva=df.copy()
        reserva.attrs["reserva"]=True
        with patch.object(base_fiscal,"consulta",side_effect=[pd.DataFrame(),reserva,df,df,df]) as fonte:
            self.assertTrue(fiscal.consultar(*args).empty)
            self.assertTrue(fiscal.consultar(*args).attrs["reserva"])
            d=fiscal.consultar_oficial(*args)
            self.assertEqual(len(d),1)
            d["valor"]=0
            self.assertEqual(fiscal.consultar(*args).valor.iloc[0],593093748.16)
            self.assertEqual(fonte.call_count,3)
            fiscal.consultar.clear(*args)
            fiscal.consultar(*args)
            self.assertEqual(fonte.call_count,4)
            fiscal.consultar_oficial(*args,forcar=True)
            self.assertEqual(fonte.call_count,5)

    def test_parcial_preserva_importacao(self):
        import coleta
        p=dict(ibge="teste",ano=2026,fim=10,mun_nome="Teste")
        base=pd.DataFrame({"centavos":[100]})
        partes={(m,t):base for m in (8,9) for t in tcesp.TIPOS}
        status={k:"Oficial" for k in partes}
        status[9,"receitas"]="Importado XML"
        antigo=dict(p,consultado=True,tcesp=tcesp.montar(partes,status,10))
        with patch.object(coleta,"Busca") as busca,patch.object(coleta,"interromper"),patch.object(coleta.st,"session_state",{}):
            coleta.iniciar("teste",p,antigo)
            self.assertEqual(set(busca.call_args.args[2]["tcesp"]),{(9,"despesas"),(8,"receitas")})
            self.assertIn((9,"receitas"),p["tcesp"]["partes"])
            self.assertEqual(len(antigo["tcesp"]["partes"]),4)



class Balanco(unittest.TestCase):
    def test_importacao_e_recorte(self):
        import dados_abertos as da, orcamento as orc
        csv = """municipio;ano;mes;orgao;evento;vl_despesa;cd_fonte_recurso;ds_fonte_recurso;fonte_stn
Adolfo;2026;1;Instituto;Empenho;100,00;1;Tesouro;1.500
Adolfo;2026;1;Instituto;Liquidação;90,00;01;01 - Tesouro;1.500
Adolfo;2026;1;Instituto;Pagamento;80,00;01;Tesouro;1.500
Adolfo;2026;1;Prefeitura;Empenho;20,00;01;Tesouro;1.500
Adolfo;2026;1;Instituto;Empenho;30,00;02;Estado;1.501"""
        p=dict(ano=2026, inicio=1, fim=1, mun_nome="Adolfo", tcesp={}, orgao="Instituto",
               filtro_fonte=("Fonte STN","1.500"))
        p["tcesp"]=da.ler_base(csv.encode(),"despesas",p)
        self.assertEqual(g.an.por_grupo(p,"des",g.classificar)[0][2][0],["01","—","—","100,00","90,00","80,00"])
        tab=pd.DataFrame([[11000,12000,0,10000,None,None]],columns=orc.CAMPOS["des"])
        tab["Órgão"]="Instituto"
        tab["Fonte STN"]="1.500"
        p["quadros"]={"des":tab}
        v=g.recortar(p)[0]
        self.assertEqual((v["Dotação fixada"],v["Liquidada"],v["Paga"]),(110,90,80))
        p["fim"]=2
        self.assertIsNone(g.recortar(p)[0]["Paga"])
        p["fim"]=1
        tab.loc[0,orc.CAMPOS["des"][3]]=9900
        self.assertIsNone(g.recortar(p)[0]["Paga"])

    def test_recomposicao(self):
        a=pd.DataFrame(dict(cod_conta=["X"]*4,coluna=["DOTAÇÃO ATUALIZADA (e)",
            "SALDO (g) = (e-f)","SALDO (i) = (e-h)","DESPESAS PAGAS ATÉ O BIMESTRE (j)"],
            valor=[100,20,30,50]))
        self.assertEqual(g.conferir_natureza(a,"X"),([None,100,80,70,50],"recuperado"))
        self.assertEqual(g.conferir_natureza(pd.concat([a,a]),"X")[1],"conflito")
        a.loc[3,"valor"]=90
        self.assertIsNone(g.conferir_natureza(a,"X")[0][2])

    def test_fixada(self):
        df=pd.DataFrame(dict(grupo=["des","rec"],inicial=[123,99],ibge=["1","1"]))
        p=dict(inicio=1,fim=10,ibge="1",matriz={(10,"msc5"):df})
        k=g.ap.DESPESAS[0]
        self.assertEqual(g.complementar_saldos(p,{})[k],1.23)
        self.assertEqual(g.complementar_saldos(p,{k:0})[k],0)
        for campo in (dict(ibge="2"),dict(orgao="Instituto"),dict(filtro_fonte=("Fonte de recurso","01"))):
            self.assertEqual(g.complementar_saldos(dict(p,**campo),{}),{})



class Evidencias(unittest.TestCase):
    def test_comunicado(self):
        import parecer_vs as a
        t=("COMUNICADO SDG Nº 075/2025 SISTEMA AUDESP – 5º BIMESTRE 2025 "
           "ALERTA AOS PREFEITOS 1 6083/989/24 Adolfo NOME DO PREFEITO I,V"
           "2 6399/989/24 Araçoiaba da Serra OUTRO PREFEITO V")
        self.assertEqual(a.linhas_oficiais(t,2025,10)["3500204","Prefeitura"],("6083/989/24",["I","V"]))
        self.assertFalse(a.linhas_oficiais(t,2026,10))
        self.assertFalse(a.linhas_oficiais(t,2025,8))

    def test_indice_por_orgao(self):
        import parecer_vs as a
        p=dict(ano=2025,ibge="3500204",inicio=10,fim=10,mun_nome="Adolfo")
        self.assertEqual(len(a.localizar(p,{})),2)
        self.assertFalse(a.localizar(dict(p,orgao="Câmara Municipal de Adolfo"),{}))
        self.assertFalse(a.localizar(dict(p,ano=2024),{}))
        self.assertFalse(a.localizar(dict(p,mun_nome="Aparecida"),{}))
        self.assertFalse(a.localizar(p,{10:{("999","Prefeitura"):("1",["V"])}}))
        self.assertEqual(a.indice_sdg()[2026,4]["3510302","Prefeitura"][1],["II"])

    def test_ensino(self):
        import tce_aplicacoes as a
        p=dict(fim=10,anexos={8:{"G29":200,"I144":60}})
        self.assertEqual(a.complemento(p,a.ENSINO),(200,60))
        t="Prefeitura Municipal de Adolfo Outubro de 2026\nMDE aplicado 28,17%"
        self.assertEqual(a.extrair(t,"Adolfo",2026,10)[a.ENSINO],{D("28.17")})
        self.assertFalse(a.extrair(t,"Adolfo",2025,10))
        self.assertFalse(a.extrair(t.replace("aplicado","mínimo"),"Adolfo",2026,10))

    def test_anexos_divergentes(self):
        df=pd.DataFrame([["RREO-Anexo 01","TotalDespesas","DOTAÇÃO INICIAL (d)",120,"Dotação"],
                         ["RREO-Anexo 14","DotacaoInicialDemonstrativoSimplificadoBalancoOrcamentario",
                          "Até o Bimestre",125,"Dotação"]],columns=["anexo","cod_conta","coluna","valor","conta"])
        q=g.quadros(df,pd.DataFrame(),5,None,ano=2026)[0][1]
        self.assertEqual(q[2][-1][1],"120,00")
        self.assertIn("125,00",q[3])


if __name__=="__main__":
    unittest.main()
