import unittest
from unittest.mock import patch

import pandas as pd

import coleta
import tcesp


class TestColeta(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("historico.bases.arquivo_municipal", return_value={}))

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

        def buscar(*args, **kwargs):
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
        self.assertEqual(
            sum(bool(ch.kwargs.get("primeiro_xml")) for ch in mensal.call_args_list), 1
        )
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

    @patch("historico.receitas_anuais", return_value={})
    @patch("tcesp.mensal", return_value=(None, "Limite de consultas do TCE-SP"))
    def test_fim_da_fila(self, mensal, csv):
        p = self.base()
        job = coleta.Busca("x", p)
        job.futuro.result(timeout=5)
        job.tentativas = 8
        job.aplicar(p)
        self.assertTrue(job.final)
        for nome in ("tcesp", "anterior"):
            for msg in p[nome]["status"].values():
                self.assertIn("Sem retorno", msg)

    @patch("historico.receitas_anuais", return_value={})
    @patch("tcesp.mensal", return_value=(None, "Sem lançamentos publicados"))
    @patch("historico.bases.arquivo_municipal")
    def test_arquivo_antes_da_api(self, arquivo, mensal, csv):
        p = self.base()

        def carregar(slug, nome, ano, tipo):
            if ano == 2026 and tipo == "despesas":
                return {
                    "partes": {(1, tipo): pd.DataFrame([{"centavos": 500}])},
                    "status": {(1, tipo): "Excel • 1 registro"},
                }
            return {}

        arquivo.side_effect = carregar
        job = coleta.Busca("x", p)
        job.futuro.result(timeout=5)
        job.aplicar(p)
        self.assertEqual(mensal.call_count, 23)
        self.assertEqual(p["tcesp"]["despesas"].centavos.tolist(), [500])

    @patch("historico.receitas_anuais", return_value={})
    @patch("tcesp.mensal", return_value=(None, "HTTP 503"))
    def test_preserva_com_aviso(self, mensal, csv):
        p = self.base()
        chave = (1, "receitas")
        anterior = pd.DataFrame([{"centavos": 1250}])
        job = coleta.Busca("x", p, {"tcesp": {chave: anterior}})
        job.futuro.result(timeout=5)
        job.tentativas = 3
        job.aplicar(p)
        self.assertTrue(job.final)
        self.assertEqual(p["tcesp"]["receitas"].centavos.tolist(), [1250])
        self.assertIn("Consulta anterior", p["tcesp"]["status"][chave])
