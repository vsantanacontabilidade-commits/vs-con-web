import tempfile, os, unittest
from unittest.mock import patch
import pandas as pd
import repasses as rp, fechamento as fe, base_fiscal as db, analises as an
import test_gerencial


class TestFechamento(unittest.TestCase):
    def setUp(self):
        raiz = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(
            patch.dict(os.environ, VS_DB_PATH=raiz + "/db", DATABASE_URL="")
        )
        db.inicializar()
        self.row = dict(
            cod_ibge=3502903,
            exercicio=2026,
            mes_referencia=1,
            tipo_matriz="MSCC",
            tipo_valor="period_change",
            poder_orgao="20231",
            conta_contabil="451120200",
            valor=358500,
            natureza_conta="C",
        )

    def test_validacao(self):
        r = self.row
        df = rp.extrair(
            [r, dict(r, poder_orgao="10131"), dict(r, valor=20.52, natureza_conta="D")],
            "3502903",
            2026,
            1,
        )
        self.assertEqual(df.centavos.iloc[0], 35847948)
        with self.assertRaises(ValueError):
            rp.extrair([r], "3502903", 2026, 2)
        self.assertFalse(db.gravar("3502903", 2026, 2, rp.TIPO, df))
        with patch("repasses.obter", return_value=df):
            self.assertEqual(rp.carregar("3502903", 2026, 1)[0][1], 358479.48)
        with patch("repasses.obter", side_effect=ValueError):
            self.assertEqual(
                rp.carregar("3502903", 2026, 1, True), ({1: 358479.48}, [1])
            )

    def test_documento(self):
        doc = dict(repasses=[(1, 10, 10, None, None), (2, 10, None, None, None)])
        q = rp.quadros(doc, 2026, 2, {1: 20, 2: 10})
        self.assertEqual(q[0][2][0][-1], "Divergência")
        self.assertEqual(q[0][2][-1][4], "20,00")
        self.assertEqual(rp.quadros(doc, 2026, 2, {1: 10})[0][2][-1][4], "—")

    def test_projecao(self):
        obj = test_gerencial.Recorte()
        obj.setUp()
        p = dict(
            obj.p,
            ibge="3502903",
            taxa_cenario=an.taxa_ipca(4.63),
            orcamentos_tesouro=[None, 500],
        )
        q, geral, tes = fe.quadro(
            p,
            *[pd.DataFrame()] * 3,
            (4.5, 100, 0, 0),
            {"Total - Arrecadada": 207211590.71}
        )
        self.assertEqual(geral, 207211695.21)
        self.assertEqual(tes, 1240.5)
        self.assertEqual(q[2][-1][2], "740,50")
        self.assertEqual(
            fe.ap.projetar(207211590.71, 45386271.30, 4.5, 10), 254640244.22
        )

    def test_caixa(self):
        obj = test_gerencial.Recorte()
        obj.setUp()
        q = fe.financeiro(
            obj.p, pd.DataFrame(), {}, (1200, 400), [(1000, 10, 20, 50), [None] * 4]
        )
        self.assertEqual(q[2][8][1], "530,00")
        self.assertEqual(q[2][8][2], "—")

    def test_cenarios_outubro(self):
        self.assertEqual(fe.ap.projetar(1, 1, 4.5, 10), 2.05)
        dot, media = fe.cenarios_despesa(10, 304209617.41, 226597682.33, 254640244.22)
        self.assertEqual(dot[1:], (50701602.90, 277299285.23, -22659041.01))
        self.assertEqual(media[1:], (45319536.47, 271917218.80, -17276974.58))
        self.assertEqual(fe.cenarios_despesa(12, None, 9, 13)[0][1:], (0, 9, 4))
        self.assertIsNone(fe.cenarios_despesa(8, None, 8, 18)[0][2])
        self.assertEqual(fe.cenarios_despesa(8, None, 8, 18)[1][2], 12)

    def test_receita_sazonal(self):
        p = dict(ano=2026, fim=10, ibge="3502903", taxa_cenario=4.5)
        with patch("fechamento.f.conta", side_effect=[[100], [130]]), patch(
            "fechamento.st.number_input", side_effect=lambda *a, **kw: kw["value"]
        ), patch("fechamento.st.caption"):
            self.assertEqual(
                fe.parametros(p, pd.DataFrame(), pd.DataFrame()), (4.5, 30)
            )
        self.assertIsNone(fe.parametros(dict(p, fim=12), None, None))
