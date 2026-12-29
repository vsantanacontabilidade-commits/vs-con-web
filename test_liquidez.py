import unittest
from decimal import Decimal as D
from liquidez import calcular, montar
from parecer_vs import descrever_alertas

class Liquidez(unittest.TestCase):
    def setUp(self):
        self.base=dict(disp=150,proc=5,nproc=10,ajuste=-4,dot=200,emp=100,
                       liq=70,pago=50,rec=40,rep=12,inc=0)

    def test_valores(self):
        x=calcular(10,self.base)
        self.assertEqual((x["atual"],x["integral"],x["ritmo"]),(81,9,89))
        self.assertEqual(calcular(10,dict(self.base,ajuste=4))["atual"],89)

    def test_duodecimos(self):
        for v in (0,6,12):
            x=calcular(10,dict(self.base,dot=200+v,inc=v))
            self.assertEqual((x["integral"],x["ritmo"]),(9,89))
        self.assertEqual(calcular(10,self.base,"Consolidado")["integral"],21)
        self.assertIsNone(calcular(10,dict(self.base,inc=13))["integral"])

    def test_ausencia(self):
        for k in ("disp","proc","nproc","ajuste","liq","emp","pago","rec","rep","inc"):
            self.assertIsNone(calcular(10,dict(self.base,**{k:None}))["ritmo"])
        self.assertIsNone(calcular(10,dict(self.base,pago=71))["atual"])
        self.assertEqual(calcular(10,dict(self.base,proc=None,nproc=None,rp=15))["atual"],81)

    def test_fim(self):
        self.assertEqual(calcular(12,self.base)["integral"],81)
        self.assertEqual(calcular(12,self.base)["ritmo"],81)
        self.assertEqual(calcular(11,self.base)["media"],D("9.09"))

    def test_tesouro(self):
        rs=[["01","175.736.521,30","145.313.904,10","125.614.721,58","122.320.703,37"],
            ["91","2.321.364,70","1.776.932,28","1.061.801,19","1.053.094,74"],
            ["Total informado","300.407.617,41","224.099.634,31","191.000.517,42","186.892.091,95"]]
        caixas=[("Prefeitura","",dict(disp=47663623.33,proc=74182.86,nproc=5999985.78,
               ajuste=-4154506.09,rec=47428653.51,rep=717000,inc=0)),
               ("Prefeitura","01 + 91",dict(disp=21765245.57,rp=1295689.25,
               ajuste=-4154506.09,rec=30432476.19,rep=717000,inc=0))]
        def resumir():
            return montar(dict(ano=2026,fim=10),[[("Despesas por fonte • 2026 • Prefeitura",[],rs,"")]],caixas)
        des,atual,proj,integral=resumir()
        self.assertEqual(des[2][0][-1],"178.057.886,00")
        self.assertEqual(atual[2][-1][1:],["227.406,24","-7.401.988,04"])
        self.assertEqual(proj[2][-1][1:],["2.119.132,89","-7.104.679,13"])
        self.assertEqual(integral[2][-1][1:],["-29.368.923,35","-8.653.561,47"])
        rs.pop(1)
        self.assertEqual(resumir()[1][2][-1][-1],"—")

    def test_alertas(self):
        linhas=[[mes,"Prefeitura","123","V","A verificar","SDG"] for mes in ("02/26","06/26")]
        linhas.append(["10/26","Prefeitura","123","I","Resolvido","Baixa"])
        r=descrever_alertas(linhas)
        self.assertEqual(len(r),1)
        self.assertIn("programas",r[0])
        self.assertIn("02/26, 06/26",r[0])

    def test_apresentacao(self):
        from gerencial import titulo_exibicao
        from liquidez import resumir
        self.assertEqual(titulo_exibicao("Despesas por fonte • 2025 • Prefeitura"), "Despesa por fonte - 2025")
        self.assertEqual(titulo_exibicao("Movimentos mensais • despesas"),"Movimentos mensais")
        v=calcular(10,self.base)
        qs=resumir(v,v,"Prefeitura",10)
        self.assertEqual(len(qs),4)
        self.assertTrue(all("•" not in q[0] for q in qs))
        v=calcular(12,self.base)
        self.assertEqual(len(resumir(v,v,"Prefeitura",12)),2)
