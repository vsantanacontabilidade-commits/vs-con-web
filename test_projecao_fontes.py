import unittest
import pandas as pd
import pypdfium2 as pdfium
import orcamento
import gerencial
import fechamento
import cenarios
import tcesp


class Projecoes(unittest.TestCase):
    def test_media(self):
        self.assertEqual(fechamento.receita_media(207211590.71, 10), (41442318.14, 248653908.85))
        self.assertEqual(fechamento.receita_media(10, 7), (7.14, 17.14))
        self.assertEqual(fechamento.receita_media(10, 12), (0, 10))
        self.assertEqual(fechamento.receita_media(None, 8), (None, None))
        self.assertEqual(fechamento.receita_media(0, 8), (0, 0))
        with self.assertRaises(ValueError):
            fechamento.receita_media(12, 0)

    def setUp(self):
        self.p = dict(ano=2026, inicio=1, fim=10, orgao="Prefeitura", taxa_cenario=4.5,
                      tcesp=tcesp.montar({}, {}, 10), filtro_fonte=("Fonte de recurso", "01"),
                      quadros={}, simulacao="fonte")
        for k, vals in [("rec", [300,310,15,200]), ("des",[240,300,0,150,100,90])]:
            self.p["quadros"][k] = pd.DataFrame([
                {"Órgão": org, "Fonte de recurso": cod, "Fonte STN": stn,
                 **dict(zip(orcamento.CAMPOS[k], [v*100*f for v in vals]))}
                for org, cod, stn, f in [("Prefeitura","01","1.500",1),
                                         ("Prefeitura","02","1.501",2),
                                         ("Outra","01","1.500",10)]])
        self.p["anterior"] = tcesp.montar({(m,"receitas"):pd.DataFrame([
            dict(competencia=f"{m}/2025",orgao="Prefeitura",centavos=1000*i,
                 ds_fonte_recurso=cod, fonte_stn=stn)
            for i,cod,stn in [(1,"01","1.500"),(2,"02","1.501")]])
            for m in [11,12]}, {}, 12)

    def quadro(self):
        return next(q for q in gerencial.analise_recorte(self.p)[0] if q[0].startswith("Projeções"))

    def test_pdf(self):
        q = self.quadro()
        self.assertEqual([r[1] for r in q[2]], ["220,90","240,00","200,00","180,00","20,90","40,90","40,00","60,00"])
        data = gerencial.pdf("Teste",2026,5,[[q]],recorte=self.p)
        with pdfium.PdfDocument(data) as pdf:
            txt = pdf[0].get_textpage().get_text_bounded()
            for v in ["Fonte de recurso 01","240,00","R2 - D2","60,00"]:
                self.assertIn(v, txt)

    def test_stn(self):
        self.p["filtro_fonte"]=("Fonte STN","1.501")
        self.assertEqual([r[1] for r in self.quadro()[2]][:4],["441,80","480,00","400,00","360,00"])
        for k, v in [("prec","480,00"),("pdes","360,00")]:
            titulo, _, blocos = cenarios.relatorio(self.p,k)
            self.assertIn("1.501",titulo)
            self.assertEqual(blocos[0][1].iloc[1,1],v)

    def test_so_receita(self):
        del self.p["quadros"]["des"]
        self.assertEqual(len(self.quadro()[2]),2)

    def test_so_despesa(self):
        del self.p["quadros"]["rec"]
        self.assertEqual(self.quadro()[2][1][1],"180,00")

    def test_sem_dotacao(self):
        self.p["quadros"]["des"]["Dotação atualizada"]=None
        self.assertEqual([r[1] for r in self.quadro()[2]][2:4],["—","180,00"])

    def test_impressao_detalhada(self):
        from impressao import imprimir
        self.p.update(ibge="3502903",mun_nome="Araçoiaba da Serra")
        for k,v in [("prec","240,00"),("pdes","180,00")]:
            data = imprimir(self.p,k,cenarios.relatorio(self.p,k))
            with pdfium.PdfDocument(data) as pdf:
                txt = pdf[0].get_textpage().get_text_bounded()
                self.assertIn(v,txt)
                self.assertIn("Fonte de recurso 01",txt)
