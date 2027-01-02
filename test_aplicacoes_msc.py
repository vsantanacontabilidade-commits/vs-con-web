from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

import pandas as pd
import aplicacoes_msc as am
import matriz
import tce_aplicacoes as tce
import verificacao


def registro(fonte, co, valor, fun="12", nat="31901100", sub="361",
             conta="622130400", poder="10131", mes=10):
    return dict(cod_ibge=3502903, exercicio=2026, mes_referencia=mes, classe_conta=6,
                tipo_matriz="MSCC", tipo_valor="ending_balance", conta_contabil=conta,
                valor=valor, natureza_conta="C", fonte_recursos=fonte, funcao=fun,
                subfuncao=sub, natureza_despesa=nat, natureza_receita=nat,
                poder_orgao=poder, complemento_fonte=co)


def recorte(*rows, mes=10):
    df=matriz.extrair(rows,"3502903",2026,mes,6)
    return dict(ano=2026, inicio=1, fim=mes, ibge="3502903",mun_nome="Araçoiaba da Serra",
                matriz={(mes,"msc6"):df})


class AplicacoesMSC(TestCase):
    def test_co_misto_e_vaar(self):
        p=recorte(registro("1540","1072",25),registro("1543","1070",2),
                  registro("1540","1071",4,nat="33903000"),registro("1540",None,9,sub="368"),
                  registro("2540","1070",100),registro("1540",None,100,nat="17515001",conta="621200000"),
                  registro("1543",None,10,nat="17155201",conta="621200000"),
                  registro("1540",None,500,nat="17115111",conta="621300000"))
        r=am.estimativas(p)
        self.assertEqual(r[tce.FOLHA],(100,25))
        self.assertEqual(r[tce.ETI],(110,29))
        self.assertEqual(r[tce.FUNDO],(110,40))

    def test_subfuncao_e_natureza_insuficientes(self):
        r=am.estimativas(recorte(registro("1540",None,10,sub="368")))
        self.assertIsNone(r[tce.ETI][1])
        self.assertIsNone(r[tce.FOLHA][1])
        self.assertIsNone(r[tce.FUNDO][0])

    def test_impostos_e_zero_explicito(self):
        r=am.estimativas(recorte(registro("1500","1002",0,"10"),registro("1600","1002",40,"10"),
                    registro("1500","1001",7),registro("1550","1001",20),registro("1500",None,80,"10")))
        self.assertEqual(r[tce.SAUDE],(None,0))
        self.assertEqual(r[tce.ENSINO],(None,7))

    def test_isolamento(self):
        p=recorte(registro("1540","1070",25),registro("1540","1070",50,poder="20231"))
        self.assertEqual(am.estimativas(dict(p,orgao="Prefeitura Municipal de Araçoiaba da Serra"))[tce.FOLHA][1],25)
        for filtro in (dict(ibge="3510302"),dict(ano=2025),dict(fim=9),dict(orgao="Câmara Municipal de Araçoiaba da Serra"),dict(filtro_fonte=("Fonte STN","1500"))):
            self.assertEqual(am.estimativas(dict(p,**filtro)),{})

    def test_estagio_e_sinal(self):
        for mes, esperado in ((10,Decimal("8.25")),(12,Decimal("38.25"))):
            p=recorte(registro("1540","1070",30,conta="622130100",mes=mes),
                      registro("1540","1070",10,mes=mes),
                      dict(registro("1540","1070",1.75,mes=mes),natureza_conta="D"),mes=mes)
            self.assertEqual(am.estimativas(p)[tce.FUNDO][1],esperado)

    def test_relatorio_prioriza_publicado(self):
        p=recorte(registro("1540","1072",30),registro("1540",None,100,nat="17515001",conta="621200000"))
        rows=[[tce.FOLHA,"—","80,00","Mín. 70,00%","80,00%","Atende no período"],
              [tce.FUNDO,"—","—","Mín. 90,00%","—","Sem apuração"]]
        paginas=[[("Limites e aplicações",list(range(6)),rows,"")]]
        with patch.object(tce,"consultar",return_value={}):
            tce.aplicar(p,paginas)
        q=paginas[0][0]
        self.assertEqual(q[2][0],rows[0])
        self.assertEqual(q[2][1][4:],["30,00%","Estimativa MSC"])
        self.assertIn("Potencial Cliente",q[3])
        with self.assertRaises(ValueError):
            verificacao.calcular(q[2][1],None,None,confirmar=True)

    def test_cache_antigo(self):
        p=recorte(registro("1540","1070",25))
        p["matriz"][10,"msc6"].drop(columns="co",inplace=True)
        self.assertEqual(am.estimativas(p),{})
