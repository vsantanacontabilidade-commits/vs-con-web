import unittest
import pandas as pd
import analises as an
import gerencial as g
import orcamento as orc


class Analises(unittest.TestCase):
    def test_projecao(self):
        self.assertEqual(
            [an.taxa_ipca(x) for x in [None, 1, 1.5, 4.5, 5]], [3, 1.5, 3, 3, 4.5]
        )
        self.assertEqual(an.anual(1000, 10, 3), 1206)
        self.assertEqual(an.anual(1000, 12, 3), 1000)
        self.assertIsNone(an.anual(None, 5, 3))
        q = an.diferencas(1000, 1200, 1206, 10, 1050)
        self.assertEqual([r[-1] for r in q[2]], ["Frustração", "Excesso"])

    def test_fontes(self):
        des = pd.DataFrame(
            [
                dict(zip(orc.DESPESA, [10000, 11000, 0, 8000, 7000, 6000]))
                | {
                    "Órgão": org,
                    "Código": "3390",
                    "Fonte de recurso": fonte,
                    "Fonte STN": "",
                }
                for org, fonte in [("A", "01"), ("A", "02"), ("B", "01")]
            ]
        )
        p = dict(
            quadros={"des": des}, orgao="A", filtro_fonte=("Fonte de recurso", "01")
        )
        fonte, cat = an.por_grupo(p, "des", g.classificar)
        self.assertEqual(
            fonte[2][0], ["01", "100,00", "110,00", "80,00", "70,00", "60,00"]
        )
        self.assertEqual(cat[2][0][0], "Correntes")

    def test_rcl(self):
        d = pd.DataFrame(
            [
                [
                    "RREO-Anexo 03",
                    "RREO3ReceitaCorrenteLiquida",
                    f"<MR-{i}>" if i else "<MR>",
                    10,
                ]
                for i in range(12)
            ],
            columns=["anexo", "cod_conta", "coluna", "valor"],
        )
        q = an.rcl(d, 2026, 10)
        self.assertEqual(q[2][0][0], "11/2025")
        self.assertEqual(q[2][-1][1], "120,00")
        self.assertEqual(an.rcl(d.iloc[1:], 2026, 10)[2][-1][1], "—")

    def test_eti(self):
        dados = {
            "Fundeb principal sem VAAR": 100,
            "VAAR com rendimentos": 0,
            "Rendimentos sem VAAR": 0,
            "ETI elegível": 2,
        }
        q = g.quadros(pd.DataFrame(), pd.DataFrame(), 1, None, dados, 2026)
        rows = an.aplicacoes(q[1][0], dados, 2026)[2]
        self.assertEqual(rows[-1][2], "50,00%")
        self.assertEqual(next(x[2] for x in rows if x[0] == "ETI • Fundeb"), "2,00%")

    def test_sem_dados(self):
        self.assertEqual(an.emendas({})[2][0][0], "Pendente")
        self.assertEqual(an.memoria_fiscal(pd.DataFrame(), {})[2][4][2], "—")
