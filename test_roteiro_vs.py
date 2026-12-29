import unittest
from io import BytesIO
import pandas as pd
import openpyxl
import roteiro_vs as r
import gerencial as g
import parecer_vs as pv
from docx import Document


def base(ano=2026):
    return dict(
        ibge="3502903",
        ano=ano,
        inicio=1,
        fim=1,
        mun_nome="Teste",
        tcesp=dict(receitas=pd.DataFrame(), despesas=pd.DataFrame()),
    )


class ModeloVS(unittest.TestCase):
    def test_movimentos(self):
        m = [
            ["01", "1.234,56", "5,00", "4,00", "0,00"],
            ["02", "0,00", "—", "1,00", "0,00"],
        ]
        self.assertEqual(r.separar(m, "rec")[2][-1][1:], ["1.234,56"])
        self.assertEqual(r.separar(m, "des")[2][-1][1:], ["—", "5,00", "0,00"])

    def test_planilha(self):
        p = base()
        w = openpyxl.load_workbook(BytesIO(r.modelo(p)))
        for i, v in enumerate([60, 40, 10, 15], 8):
            w["Restos"].cell(2, i, v)
        data = BytesIO()
        w.save(data)
        x = r.ler(data.getvalue(), p)
        self.assertEqual(r.restos(2025, x["Restos", 2025])[2][-1][-1], "75,00")
        self.assertNotIn(("Restos", 2026), x)
        with self.assertRaises(ValueError):
            r.ler(data.getvalue(), dict(p, ibge="3500000"))

    def test_camara(self):
        p = dict(base(), orgao="CÂMARA MUNICIPAL")
        b = r.organizar(p, [], None, None, dict(p, ano=2025), {})
        self.assertEqual(list(b), ["Despesas", "Despesas por fonte", "Restos a pagar"])

    def test_fonte(self):
        p = base()
        p["tcesp"]["receitas"] = pd.DataFrame(
            [
                dict(
                    orgao=org,
                    competencia="01/2026",
                    ds_alinea="111",
                    centavos=v,
                    ds_fonte_recurso_codigo=fonte,
                )
                for org, fonte, v in [
                    ("PM", "01", 520),
                    ("PM", "02", 400),
                    ("OUTRO", "01", 300),
                ]
            ]
        )
        p.update(orgao="PM", filtro_fonte=("Fonte de recurso", "01"))
        self.assertEqual(r.tributos(p, {})[2][0][-1], "5,20")

    def test_ordem(self):
        p = base()
        b = r.organizar(
            p,
            [("Limites", [("Aplicações", ["Item"], [["Teste"]], "")])],
            pd.DataFrame(),
            pd.DataFrame(),
            base(2025),
            {},
        )
        self.assertEqual(
            list(b),
            ["Receitas", "Despesas", "Despesas por fonte", "Restos a pagar", "Limites"],
        )
        self.assertTrue(
            g.pdf("Teste", 2026, 1, list(b.values()), secoes=list(b)).startswith(
                b"%PDF"
            )
        )

    def test_word(self):
        t = pv.minuta(
            base(),
            [],
            ("", [], [], ""),
            ("", [], [["Escopo", "Teste"]], ""),
            ("", [], [], ""),
        )
        d = Document(BytesIO(pv.word("Teste", [t])))
        textos = [p.text for p in d.paragraphs]
        self.assertLess(
            textos.index("Como está a administração?"),
            textos.index("Onde estão os riscos?"),
        )
        self.assertLess(textos.index("Onde estão os riscos?"), textos.index("O que precisa ser feito?"))
        self.assertIn("in loco", " ".join(textos))
        self.assertEqual(textos[-1], "VS SANTANA CONTABILIDADE LTDA")
