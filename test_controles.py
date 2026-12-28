import unittest
from io import BytesIO
from datetime import datetime
import openpyxl as xl
import pandas as pd
import gerencial
import controles as c
import dados_abertos
import tcesp


class Testes(unittest.TestCase):
    def test_modelo(self):
        data = c.modelo("Cidade", 2026, 2)
        v = c.ler(data, "Cidade", 2026, 2)
        self.assertEqual(c.suplementacao(v)[2][0][-1], "Pendente")
        with self.assertRaises(ValueError):
            c.ler(data, "Cidade", 2026, 4)
        wb = xl.load_workbook(BytesIO(data))
        for j, x in enumerate(
            [1000000, 100000, 69000, 10000, 7000, 100000, 10, 1, 1500, 1300], 5
        ):
            wb["Parâmetros"].cell(j, 2, x)
        for i in [1, 2]:
            for j, x in enumerate([5000, 5000, datetime(2026, i, 19 + i), 0], 2):
                wb["Duodécimos"].cell(i + 1, j, x)
            for j, x in enumerate(
                [
                    datetime(2026, 1, 1),
                    "Decreto 1",
                    i,
                    "Artigo 1",
                    c.TIPOS[i - 1],
                    c.ORIGENS[0],
                    "01",
                    9000,
                ],
                1,
            ):
                wb["Alterações"].cell(i + 1, j, x)

        def ler():
            b = BytesIO()
            wb.save(b)
            return c.ler(b.getvalue(), "Cidade", 2026, 2)

        v = ler()
        su = c.suplementacao(v)
        self.assertEqual(su[2][0][2], "9.000,00")
        self.assertEqual(su[2][1][-1], "Extrapolado")
        self.assertIn("insuficiente", su[3])
        self.assertIn("meses 2", c.camara(v, 2026, 2)[3])
        wb["Alterações"]["C3"] = 1
        with self.assertRaises(ValueError):
            ler()

    def test_faixas(self):
        self.assertEqual(
            [c.faixa(n) for n in [100000, 100001, 300001, 500001, 3000001, 8100000]],
            [7, 6, 5, 4.5, 4, 3.5],
        )

    def test_rcl(self):
        df = dados_abertos.ler_base(
            b"ds_municipio;ano_referencia;mes_referencia;vrcl\nCidade;2026;2;200.50",
            "rcl",
            dict(mun_nome="Cidade", ano=2026, inicio=1, fim=2),
        )
        self.assertEqual(df.iloc[0, 1], 200.50)

    def test_excesso(self):
        self.assertEqual(c.excesso(dict(extra=1, usado=2), 10, 15)[2][0][-1], "2,00")
        self.assertEqual(c.excesso({}, 10, 15)[2][0][-1], "—")

    def test_tce(self):
        p = dict(inicio=1, ano=2026, fim=2, mun_nome="Cidade")
        dados = {
            (m, k): pd.DataFrame(
                [
                    dict(
                        competencia=f"{m:02}/2026",
                        orgao="PM",
                        evento="Empenhado",
                        centavos=10000 if k == "receitas" else 8000,
                    )
                ]
            )
            for m in (1, 2)
            for k in tcesp.TIPOS
        }
        for completo in [True, False]:
            if not completo:
                del dados[2, "despesas"]
            p["tcesp"] = tcesp.montar(dados, {}, 2)
            q = gerencial.relatorio_municipal(
                p, pd.DataFrame(), pd.DataFrame(), None, pd.DataFrame(), {}, None, {}
            )
            self.assertEqual(q[0][2][2][-1][1], "270,00" if completo else "—")
            self.assertEqual(len(q[3][0][2]), 3)
            self.assertEqual(
                q[3][0][2][-1][:3],
                ["Total do período", "200,00", "160,00" if completo else "—"],
            )
            self.assertIn(
                b"%PDF", gerencial.pdf("Cidade", 2026, 1, q, secoes=list("ABCD"))
            )
