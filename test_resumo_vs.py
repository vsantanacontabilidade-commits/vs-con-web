import unittest
from resumo_vs import meses_receita, fontes, organizar


class TestResumo(unittest.TestCase):
    def test_historico(self):
        from fechamento import projecoes
        q=projecoes(10,304209617.41,226597682.33,None,207211590.71,237177700,4.5,45386271.30,2026)
        self.assertEqual(q[2][0][1:4],["254.640.244,22","207.211.590,71","47.428.653,51"])
        self.assertIn("Novembro e dezembro de 2025",q[3])
        self.assertEqual([r[1] for r in q[2][3:]],["-49.569.373,19","-17.276.974,58"])
        self.assertNotIn("R2",str(q))
        self.assertEqual([r[0] for r in q[2][1:3]],["Uso integral da dotação","Média mensal dos empenhos"])
        self.assertNotRegex(str(q),r"\bD[12]\b")

        self.assertEqual(q[2][1][1:4],["304.209.617,41","226.597.682,33","77.611.935,08"])
        self.assertEqual(q[2][2][1:4],["271.917.218,80","226.597.682,33","45.319.536,47"])

    def test_saldo_e_media(self):
        from fechamento import cenarios_despesa
        for mes, dotacao, empenho, esperados in [
            (3,120,45,(75,135)), (11,100,100,(0,9.09)),
            (10,None,100,(None,20)), (10,90,100,(None,20)),
            (12,120,100,(0,0)), (1,120,None,(None,None))
        ]:
            self.assertEqual(tuple(r[1] for r in cenarios_despesa(mes,dotacao,empenho,None)),esperados)

    def test_ausencia_e_encerramento(self):
        from fechamento import projecoes
        for mes,hist,esperado in [(11,None,"—"),(11,0,"100,00"),(11,10,"110,30"),(12,None,"100,00")]:
            q=projecoes(mes,None,None,999,100,130,3,hist,2026)
            self.assertEqual(q[2][0][1],esperado)

    def test_acumulado(self):
        q=meses_receita(("Movimentos",["Mês","Valor"],[["01","10"],["02","20"],["03","—"],["Total","—"]],""))
        self.assertEqual(q[2][1][2],"30,00")
        self.assertEqual(q[2][0][-1],"—")

    def test_fontes(self):
        q = ("Fontes",list("ABCDE"),[[k]+[v]*4 for k,v in [
            ("01","9,00"),("06","2,00"),("07","1,00"),("Total","12,00")]],"")
        self.assertEqual(fontes(q)[2][1],["Outras"]+["3,00"]*4)
        q[2][2][1]="—"
        self.assertEqual(fontes(q)[2][1][1],"—")
        q[2][0][0]="1.500"
        self.assertEqual(fontes(q),q)

    def test_recorte(self):
        fonte={"Despesas":[]}
        self.assertIs(organizar(fonte,2026,10,"Parecer"),fonte)

    def test_resumo(self):
        mov=("Movimentos mensais",["Mês","Valor"],[["Total","0,00"]],"")
        vazio=("Detalhe",[],[],"")
        nat=("Receitas por natureza",list("ABCDE"),[["Total","120","120","110","—"]],"")
        lim=("Limites e aplicações",list("ABCDEFG"),[
            ["Saúde","—","—","15%","—","Sem apuração","—"],
            ["Pessoal • Executivo","100","52","54%","52%","Prudencial","Validada no cliente"]],"")
        par=("Minuta",[],[["Conferência local","Validada no cliente"],["Emissão","Data"],["Responsável","VS"]],"")
        fonte={"Receitas":[mov,vazio,nat],"Despesas":[mov,vazio,vazio],
               "Análise":[lim],"Parecer":[par]}
        out=organizar(fonte,2026,10,"Parecer")
        self.assertEqual(list(out)[-1],"Parecer")
        texto=str(out["Parecer"])
        for x in ("Excesso de R$ 10,00","Validada no cliente","prudencial","Saúde","Conferir valores e datas"):
            self.assertIn(x,texto)


class TestFonte01(unittest.TestCase):
    def test_fechamento(self):
        from decimal import Decimal as D
        from roteiro_vs import impostos_fonte01, TRIBUTOS
        p = dict(ano=2026, fim=10, taxa_cenario=4.5)
        def base(v):
            return {nome:[D(100),D(v)] for nome in TRIBUTOS.values()}
        docs={("Receitas",2025):base(50), ("Receitas",2026):base(70)}
        self.assertEqual(len(impostos_fonte01(p,docs)[1]),5)
        docs["Fechamento",2025]=base(80)
        q=impostos_fonte01(p,docs)
        self.assertEqual(q[2][0][-2:],["31,35","101,35"])
        self.assertEqual(q[2][-1][-2:],["188,10","608,10"])
        from roteiro_vs import projecao_fonte01
        self.assertEqual(q[3],"")
        self.assertEqual(projecao_fonte01(q)[2][0],["Projeção da Fonte 01","420,00","188,10","608,10","Excesso 8,10"])
        self.assertIsNone(projecao_fonte01(impostos_fonte01(dict(p,fim=12),docs)))
        p["fim"]=12
        self.assertEqual(len(impostos_fonte01(p,docs)[1]),5)
