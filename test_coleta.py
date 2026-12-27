import unittest
from unittest.mock import patch

import pandas as pd

import coleta
import tcesp


class TestColeta(unittest.TestCase):
    def base(self):
        return dict(
            ibge="x",
            mun_nome="Teste",
            ano=2026,
            fim=10,
            tcesp=tcesp.montar({}, {}, 10),
            anterior=tcesp.montar({}, {}, 12),
        )

    @patch("historico.receitas_anuais", return_value={})
    @patch("tcesp.mensal")
    def test_retoma_apenas_pendencias(self, mensal, csv):
        p = self.base()

        def buscar(*args):
            if mensal.call_count == 4:
                return None, "Limite de consultas do TCE-SP"
            return pd.DataFrame([{"centavos": 100}]), "1 registro"

        mensal.side_effect = buscar
        job = coleta.Busca("x", p)
        job.futuro.result(timeout=5)
        job.aplicar(p)
        self.assertFalse(job.final)
        self.assertEqual(len(p["tcesp"]["partes"]), 3)
        job.proxima = 0
        job.iniciar(p)
        job.futuro.result(timeout=5)
        job.aplicar(p)
        self.assertTrue(job.final)
        self.assertEqual(len(p["anterior"]["partes"]), 4)
        self.assertEqual(len(p["tcesp"]["partes"]), 20)
        self.assertEqual(mensal.call_count, 25)
        self.assertEqual(len({c.args for c in mensal.call_args_list}), 24)

    @patch("historico.receitas_anuais", return_value={})
    @patch("tcesp.mensal", return_value=(None, "HTTP 503"))
    def test_falha_temporaria(self, mensal, csv):
        p = self.base()
        job = coleta.Busca("x", p)
        for i in range(3):
            job.proxima = 0
            job.iniciar(p)
            job.futuro.result(timeout=5)
            job.aplicar(p)
            self.assertEqual(job.final, i == 2)
        self.assertFalse(p["tcesp"]["partes"])

    def test_prazo(self):
        self.assertEqual(tcesp.prazo("90"), 90)
        self.assertEqual(tcesp.prazo(None), 60)
