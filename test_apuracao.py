from io import BytesIO
import unittest

import apuracao as a


class ApuracaoTest(unittest.TestCase):
    def test_municipio_periodo_duplicidade(self):
        v = {"Impostos próprios": 100.25, "ICMS": 0.0}
        data = a.modelo("Cidade", 2026, 10, v)
        self.assertEqual(a.tabela(data, "Cidade", 2026, 10), v)
        for args in [("Outra", 2026, 10), ("Cidade", 2026, 8)]:
            with self.assertRaises(ValueError):
                a.tabela(data, *args)
        with self.assertRaises(ValueError):
            a.importar([BytesIO(data)] * 2, "Cidade", 2026, 10)

    def test_bases(self):
        v = dict.fromkeys(a.CAMPOS, 0.0)
        v.update({"Impostos próprios": 100, "FPM extraordinário": 20,
                  "ASPS próprios": 17, "Deduções ASPS": 2, "Ensino fundamental": 30})
        d = a.calcular(v, 2026)
        self.assertEqual(d["Saúde • ASPS"][:3], (100, 15, 15))
        self.assertEqual(d["Ensino • MDE"][:3], (120, 30, 25))
        del v["Deduções ASPS"]
        self.assertIsNone(a.calcular(v, 2026)["Saúde • ASPS"][2])

    def test_fundeb(self):
        d = a.calcular({"Fundeb principal sem VAAR": 95, "Rendimentos sem VAAR": 5,
                        "VAAR com rendimentos": 10, "Profissionais sem VAAR": 70,
                        "Aplicação Fundeb": 99}, 2026)
        self.assertEqual(d["Fundeb • remuneração"][2], 70)
        self.assertEqual(d["Fundeb • execução"][2], 90)
        self.assertIsNone(d["ETI • Fundeb"][2])

    def test_projecao(self):
        self.assertEqual(a.projetar(100, 20, 3, 10), 120.6)
        self.assertIsNone(a.projetar(100, None, 3, 11))
        self.assertEqual(a.projetar(100, 20, 3, 12), 100)
