import unittest
from decimal import Decimal as D
from unittest.mock import patch
from preventiva_vs import margem, conferir, orientar_recorte
from resumo_vs import organizar, valor
import tce_aplicacoes


class Preventiva(unittest.TestCase):
    def test_margem(self):
        gastos=[["Média mensal dos empenhos","271.917.218,80","226.597.682,33","45.319.536,47"]]
        args=(D("254640244.22"),gastos,D("207211590.71"))
        self.assertEqual(margem(*args,D("-19386091.62")),tuple(map(D,["28042561.89","45319536.47","17276974.58"])))
        self.assertIsNone(margem(*args,D("0")))
        self.assertIsNone(margem(None,gastos))
        self.assertIsNone(margem(args[0],[]))

    def test_paineis_municipais(self):
        # Totais consolidados exibidos nos painéis do TCESP. Sem presumir mês de corte.
        for cidade,rec,emp,dif in [
            ("Capela do Alto","124.343.214,90","124.796.449,87","-453.234,97"),
            ("Votorantim","634.402.746,01","685.094.597,52","-50.691.851,51")]:
            with self.subTest(cidade=cidade):
                mov=("Movimentos mensais",["Mês","Valor"],[["Total","—"]],"")
                vazio=("Detalhe",[],[],"")
                rs=("Resultados da Execução",list("abcd"),[["Receita arrecadada - despesa empenhada","",dif,"Déficit"]],"")
                fonte={"Receitas":[mov,vazio,vazio],"Despesas":[mov,vazio,vazio],"Execução":[rs],"Parecer":[vazio]}
                self.assertEqual(valor(rec)-valor(emp),valor(dif))
                out=str(organizar(fonte,2026,12,"Parecer")["Parecer"])
                self.assertIn("déficit orçamentário de R$ "+dif[1:],out)
                self.assertNotIn("novos empenhos",out)

    def test_orgaos(self):
        for org in ("Câmara Municipal","Autarquia Municipal","Instituto Municipal"):
            with self.subTest(org=org), patch.object(tce_aplicacoes,"consultar") as buscar:
                p=dict(orgao=org,inicio=1,ano=2026,fim=10,mun_nome="Araçoiaba da Serra")
                tce_aplicacoes.aplicar(p,[[("Limites e aplicações",list("abcdef"),[],"")]])
                buscar.assert_not_called()
                texto=("Minuta",[],[["Emissão","Hoje"]],"")
                orientar_recorte(texto,conferir([("Projeção financeira",["Item","Fonte 01"],[["Margem antes de novos empenhos","-10,00"]],"")],2026))
                self.assertIn("Fonte 01",str(texto))
                self.assertNotIn("Saúde",str(texto))
                self.assertEqual(texto[2][-1][0],"Emissão")

    def test_comparabilidade(self):
        q=("Comparativo entre exercícios",list("abcde"),[["Empenhada","","","","8%"],["Receita arrecadada","","","","2%"]],"")
        self.assertIn("6,00 pontos",str(conferir([q],2026)))
        self.assertEqual(conferir([(q[0],q[1],q[2][:1],"")],2026),[])

    def test_rp(self):
        qs=[("Restos a pagar por fonte • "+str(a),list("abcdef"),[["01",x,"0","0","0",x]],"") for a,x in [(2025,"20"),(2026,"30")]]
        self.assertIn("R$ 10,00",str(conferir(qs,2026)))
        qs[0][2][0][0]="05"
        self.assertNotIn("Variação",str(conferir(qs,2026)))

    def test_pendencias(self):
        q=("Despesas por natureza",["Categoria","Fixada","Atualizada","Emp.","Liq.","Paga"],[["Correntes","90","—","80","60","30"],["Total","100","100","80","60","30"]],"")
        dados=conferir([q],2026)
        self.assertIn("R$ 10,00",dados[0]["Resultado"])
        self.assertEqual(dados[1]["Situação"],"Incompleta")
        self.assertEqual(dados[2]["Situação"],"Confere")

    def test_percentual(self):
        q=("Limites e aplicações",list("abcdef"),[["Saúde","100","12","","15%","Atende no período"]],"")
        self.assertEqual(conferir([q],2026)[0]["Situação"],"Conferir")
