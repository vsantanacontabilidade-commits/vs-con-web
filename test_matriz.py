import unittest
from unittest.mock import patch
import pandas as pd
import gerencial as g
import matriz as ma
import repasses
import tcesp


class Matriz(unittest.TestCase):
    def setUp(self):
        self.p = dict(
            ibge="3502903",
            ano=2026,
            inicio=1,
            fim=2,
            tcesp=tcesp.montar({}, {}, 2),
            matriz={},
        )
        for m in [1, 2]:
            self.r = dict(
                cod_ibge=3502903,
                exercicio=2026,
                mes_referencia=m,
                classe_conta=6,
                tipo_matriz="MSCC",
                tipo_valor="ending_balance",
                poder_orgao="10131",
                valor=10 * m,
                natureza_conta="C",
                funcao="10",
                subfuncao="301",
                fonte_recursos="1500",
            )
            itens = [
                dict(self.r, conta_contabil=k)
                for k in [
                    "621200000",
                    "622130100",
                    "622130200",
                    "622130300",
                    "622130400",
                    "622920100",
                ]
            ]
            itens.append(
                dict(self.r, conta_contabil="621310100", natureza_conta="D", valor=m)
            )
            self.p["matriz"][m, "msc6"] = ma.extrair(itens, "3502903", 2026, m, 6)

    def test_saldos(self):
        self.assertEqual(
            ma.movimentos(self.p, 2),
            {"Receita arrecadada": 9, "Empenhada": 40, "Liquidada": 20, "Paga": 10},
        )
        del self.p["matriz"][1, "msc6"]
        self.assertEqual(ma.movimentos(self.p, 2), {})
        with self.assertRaises(ValueError):
            ma.extrair([self.r], "3507001", 2026, 2, 6)

    def test_precedencia(self):
        self.p["tcesp"]["receitas"] = pd.DataFrame(
            [dict(competencia="02/2026", centavos=1200)]
        )
        q = g.trilha_tce(self.p)
        self.assertEqual(q[0][2][1][1:5], ["12,00", "40,00", "20,00", "10,00"])
        self.assertIn("MSC", q[0][3])

    def test_recorte(self):
        self.assertFalse(ma.quadros(dict(self.p, orgao="Prefeitura")))
        self.assertFalse(
            ma.quadros(dict(self.p, filtro_fonte=("Fonte de recurso", "01")))
        )
        p = ma.selecao(dict(self.p, filtro_fonte=("Fonte STN", "1.500")))
        self.assertEqual(g.recortar(p)[0]["Empenhada"], 80)
        self.assertEqual(len(ma.quadros(p)), 3)
        self.assertEqual(ma.quadros(p)[2][2][0][0], "10 • Saúde")
        self.assertEqual(ma.quadros(p)[1][2][-1][1], "—")

    def test_abertura_e_totais(self):
        paginas = [g.trilha_tce(self.p)]
        ma.complementar(self.p, pd.DataFrame(), paginas, ["Abertura"])
        self.assertEqual(
            paginas[0][0][2][-1],
            ["Total do período", "18,00", "80,00", "40,00", "20,00", "—"],
        )
        self.assertTrue(paginas[0][1][0].startswith("Receitas identificadas"))
        self.assertEqual(paginas[0][2][0], "Despesas por função")
        self.assertEqual(len(paginas[1]), 2)
        del self.p["matriz"][1, "msc6"]
        self.assertEqual(g.trilha_tce(self.p)[0][2][-1][1], "—")

    def test_saldo_camara(self):
        def obter(ibge, ano, m, tipo):
            self.assertEqual(tipo, "ending_balance")
            return pd.DataFrame([dict(centavos=m * 35850000)])

        with patch("repasses.carregar", return_value=({1: 358500}, [])), patch(
            "repasses.obter", side_effect=obter
        ), patch("repasses.db.salvar"), patch("repasses.time.sleep"):
            self.assertEqual(repasses.atualizar("3502903", 2026, 2)[0][2], 358500)
