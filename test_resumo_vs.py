import unittest
from resumo_vs import valor, media, fmt, fontes, organizar


class TestResumo(unittest.TestCase):
    def test_media(self):
        self.assertEqual(fmt(media(valor("207.211.590,71"),10)), "248.653.908,85")
        self.assertEqual(fmt(media(valor("100,00"),12)), "100,00")
        self.assertIsNone(media(valor("—"),10))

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
