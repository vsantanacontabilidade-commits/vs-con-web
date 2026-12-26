import unittest

import pandas as pd

import audesp
import lote
import tcesp


class Periodo(unittest.TestCase):
    def setUp(self):
        df = pd.DataFrame(
            [
                dict(orgao=o, competencia=f"{m:02d}/2026", centavos=v, evento="Pago")
                for m in range(1, 6)
                for o, v in [("Prefeitura", 1100), ("Câmara", 500)]
            ]
        )
        self.p = dict(
            ano=2026,
            ibge="3502903",
            mun_nome="Araçoiaba da Serra",
            inicio=2,
            fim=4,
            bimestre=2,
            tcesp=dict(receitas=df.drop(4), despesas=df),
        )

    def test_consolidado(self):
        self.assertEqual(tcesp.relatorio(self.p, "des")[2][0][1].iloc[0, 1], 48)
        self.assertEqual(tcesp.relatorio(self.p, "rec")[2][0][1].iloc[0, 1], 37)
        self.p["inicio"] = 4
        self.assertEqual(tcesp.relatorio(self.p, "des")[2][0][1].iloc[0, 1], 16)

    def test_isolado(self):
        self.p["orgao"] = "Prefeitura"
        _, nota, blocos = tcesp.relatorio(self.p, "rec")
        self.assertIn("parcial", nota)
        self.assertIn("03/2026", nota)
        self.assertEqual(blocos[0][1].iloc[0, 1], 22)
        self.assertEqual(tcesp.relatorio(self.p, "des")[2][0][1].iloc[0, 1], 33)
        data, ausentes, avisos = lote.gerar(self.p, ["des", "rec", "rgf"])
        self.assertEqual(ausentes, ["rgf"])
        self.assertTrue(data and avisos)
        self.p.update(orgao="Autarquia", inicio=1)
        self.assertIsNone(lote.gerar(self.p, ["rec"])[0])

    def test_saldos(self):
        x = dict(
            origem="Manual",
            tipo="Isolado",
            entidades="1",
            mes=5,
            valores=[110, 95, None, 60],
        )
        anterior = dict(x, mes=2, valores=[40, None, 30, 25])
        self.assertEqual(
            audesp.recorte(x, [anterior], 3)["valores"], [70, None, None, 35]
        )
        with self.assertRaises(ValueError):
            audesp.recorte(x, [dict(anterior, entidades="2")], 3)

    def test_categorias(self):
        nomes = [
            "PREFEITURA MUNICIPAL",
            "CAMARA MUNICIPAL",
            "SAAE",
            "Instituto de Previdência",
            "Fundação Cultural",
        ]
        for nome, grupo in zip(nomes, tcesp.CATEGORIAS):
            self.assertEqual(tcesp.categoria(nome), grupo)
        self.assertEqual(tcesp.orgaos(self.p, "Prefeitura"), ["Prefeitura"])
        self.assertEqual(tcesp.orgaos(self.p, "Câmara"), ["Câmara"])
        self.assertEqual(tcesp.orgaos(self.p, "Autarquias"), [])
        self.assertEqual(len(tcesp.orgaos(self.p)), 2)

    def test_mensal_e_acumulado(self):
        for k, acumulado in (("des", 48), ("rec", 37)):
            t = tcesp.relatorio(self.p, k)[2][0][1]
            self.assertIn("04/2026", t.columns[2])
            self.assertEqual(list(t.iloc[0, 1:]), [acumulado, 16])
        self.p.update(orgao="Prefeitura", fim=3)
        t = tcesp.relatorio(self.p, "rec")[2][0][1]
        self.assertTrue(pd.isna(t.iloc[0, 2]))
        self.assertIn("parcial", t.columns[1])

    def test_diferenca_mensal(self):
        x = dict(
            tipo="Isolado",
            origem="Manual",
            entidades="10",
            valores=[140, 120, 90, 50],
            mes=6,
        )
        anterior = dict(x, mes=5, valores=[110, 90, None, 50])
        inicial = dict(x, mes=2, valores=[45, 40, 30, 20])
        saldos = [anterior, inicial]
        y = audesp.recorte(audesp.com_mensal(x, saldos), saldos, 3)
        t = audesp.quadro(y, 2026, "rec")[2][0][1]
        self.assertEqual(list(t.iloc[0, 1:]), [95, 30])
        t = audesp.quadro(y, 2026, "des")[2][0][1]
        self.assertEqual(list(t.iloc[0, 1:]), [80, 30])
        self.assertTrue(pd.isna(t.iloc[1, 2]))
        self.assertEqual(t.iloc[2, 2], 0)
