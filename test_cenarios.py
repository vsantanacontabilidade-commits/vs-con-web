import unittest

import cenarios
import fiscal
import lote


class Cenarios(unittest.TestCase):
    def test_perfis(self):
        self.assertEqual(set(lote.opcoes_perfil("Prefeitura")), set(fiscal.REL))
        for grupo in ("Câmara", "Autarquias", "Institutos", "Outros órgãos"):
            self.assertEqual(
                set(fiscal.REL) - set(lote.opcoes_perfil(grupo)),
                {"educ", "fundeb", "eti", "rp", "saude", "aud", "resumo", "rreo"},
            )

    def test_projecao(self):
        v = [100, 75, 30, 150, 110, 85, 80, 50, 60, 10, 4, 3]
        a, b = cenarios.calcular(v, 10, 5)
        self.assertEqual(a[4], 6.5)
        self.assertEqual(a[9], 130)
        self.assertEqual(a[10], 102)
        self.assertEqual(a[14], 24.5)
        self.assertEqual(b[9], 150)
        self.assertEqual(b[14], -2)
        self.assertEqual(cenarios.calcular(v, 12, 5)[0][4], -25)
        self.assertEqual(cenarios.calcular(v, 12, 5)[1][9], 110)
        v[2] = None
        self.assertIsNone(cenarios.calcular(v, 10, 5)[0][4])
