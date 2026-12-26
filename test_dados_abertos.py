import unittest
from io import BytesIO
from zipfile import ZipFile

import dados_abertos as d


class Fontes(unittest.TestCase):
    def setUp(self):
        self.p = dict(ano=2026, bimestre=1, mun_nome="Araçoiaba da Serra", tcesp={})

    def test_importacao(self):
        dados = "nm_municipio;ano;mes;orgao;vl_arrecadacao\nAraçoiaba da Serra;2026;1;PM;1.230,00\nSorocaba;2026;1;PM;45,00\nAraçoiaba da Serra;2025;1;PM;12,34\nAraçoiaba da Serra;2026;3;PM;5,00\n"
        buf = BytesIO()
        with ZipFile(buf, "w") as arq:
            arq.writestr("rec.csv", dados.encode("latin1"))
        t = d.ler_base(buf.getvalue(), "receitas", self.p)
        self.assertEqual(t["receitas"].centavos.tolist(), [123000])
        self.p["tcesp"] = t
        with self.assertRaises(ValueError):
            d.ler_base(buf.getvalue(), "receitas", self.p)
        despesas = b"municipio;exercicio;mes;orgao;evento;vl_despesa\nAracoiaba da Serra;2026;Janeiro;PM;Pago;123,00"
        t = d.ler_base(despesas, "despesas", self.p)
        self.assertEqual(t["despesas"].centavos.tolist(), [12300])
        self.assertEqual(len(t["partes"]), 2)

    def test_rcl(self):
        dados = b"municipio;ano;mes;rcl\nAracoiaba da Serra;2026;1;99,50"
        self.assertEqual(d.ler_base(dados, "rcl", self.p).iloc[0, 1], 99.5)
        with self.assertRaises(ValueError):
            d.ler_base(dados + b"\nAracoiaba da Serra;2026;1;75,00", "rcl", self.p)

    def test_portal(self):
        dados = dict(
            ref=dict(ano=2026, mes=10),
            cidades=[
                dict(slug="cidade", ano=2026, mes_referencia=9, tcereceita=150.15)
            ],
        )
        ano, m, v = d.referencia(dados, "cidade")
        self.assertEqual((ano, m, v["tcereceita"]), (2026, 9, 150.15))
        self.assertFalse(d.quadro(v, "des")[2])
        with self.assertRaises(ValueError):
            d.referencia(dados, "outra")
