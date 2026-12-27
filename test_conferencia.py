import io
import json
import unittest
from unittest.mock import patch

import openpyxl
import pandas as pd

import conferencia as c
import dados_abertos
import fiscal
import historico
import impressao
import lote
import orcamento


class Conferencia(unittest.TestCase):
    def setUp(self):
        self.p = dict(
            mun_nome="Cidade",
            ano=2026,
            ibge="1234567",
            inicio=1,
            fim=10,
            bimestre=5,
            tcesp={},
            df_rreo=pd.DataFrame(),
        )

    def test_aplicacoes(self):
        for k, v, pct in [
            ("educ", dict(G14=400, G19=600, I144=270), 27),
            ("saude", dict(K26=1000, L55=190, L56=10, L57=10, L58=10), 16),
            (
                "fundeb",
                dict(G39=1100, G52=100, G42=8, G46=1, G50=1, G54=0, H102=720, D89=990),
                72,
            ),
        ]:
            quadros, nota = c.aplicacao(k, v, 5)
            self.assertAlmostEqual(quadros[0][1].iloc[-1, 1], pct)
        self.assertIsNone(c.percentual(None, 100))
        self.assertIsNone(c.percentual(100, 0))

    def test_pessoal(self):
        df = pd.DataFrame(
            [
                ["RGF-Anexo 01", "DespesaComPessoalTotal", "DTP", "Valor", 45],
                ["RGF-Anexo 01", "ReceitaCorrenteLiquidaAjustada", "RCL", "Valor", 100],
            ],
            columns=["anexo", "cod_conta", "conta", "coluna", "valor"],
        )
        self.p["df_rgf_e"] = df
        self.assertIn("45,00%", fiscal.relatorio(self.p, "pessoal")[1])

    def test_12(self):
        with (
            patch("tcesp.mensal", return_value=(None, "HTTP 503")) as req,
            patch("historico.receitas_anuais", return_value={}),
            patch("historico.bases.arquivo_municipal", return_value={}),
        ):
            a, b, _ = historico.buscar("teste", "Teste", 2026, 10)
            self.assertEqual(req.call_count, 24)
            self.assertEqual(
                {(x.args[1], x.args[2]) for x in req.call_args_list},
                {(2026, m) for m in range(1, 11)} | {(2025, 11), (2025, 12)},
            )
            self.p.update(tcesp=a, anterior=b)
            self.assertEqual(historico.cobertura(self.p).iloc[0, 0], "11/2025")

    def test_importacoes(self):
        row = dict(
            municipio="Cidade",
            ano=2026,
            mes=10,
            orgao="PM",
            vl_arrecadacao=100.25,
            fonte_stn="1.500",
        )
        arq = io.BytesIO()
        pd.DataFrame([row]).to_excel(arq, index=False)
        for dados in [arq.getvalue(), json.dumps([row]).encode()]:
            t = dados_abertos.ler_base(dados, "receitas", self.p)
            self.assertEqual(t["receitas"].centavos.iloc[0], 10025)

    def test_lei(self):
        wb = openpyxl.load_workbook(io.BytesIO(orcamento.modelo(self.p)))
        for nome, v in [
            ("Receitas", [100, 120, 30, 90]),
            ("Despesas", [100, 120, 20, 100, 90, 85]),
            ("Emendas", ["Teste"] * len(orcamento.RASTRO) + [30, 20, 10]),
        ]:
            for i, x in enumerate(["PM", "01", "1.500", "12", "Descrição", *v], 4):
                wb[nome].cell(2, i, x)
        buf = io.BytesIO()
        wb.save(buf)
        self.p["quadros"] = orcamento.ler(buf.getvalue(), self.p)
        self.p["filtro_fonte"] = ("Fonte de recurso", "01")
        for k, dif in [("rec", 10), ("des", 20), ("emendas", 10)]:
            r = orcamento.relatorio(self.p, k)
            self.assertEqual(r[2][0][1].iloc[0, -1], dif)
            self.assertTrue(impressao.imprimir(self.p, k, r).startswith(b"%PDF"))
        self.assertTrue(lote.gerar(self.p, ["rec", "des", "emendas"])[0])
        wb["Despesas"].cell(2, 9).value = None
        buf = io.BytesIO()
        wb.save(buf)
        with self.assertRaises(ValueError):
            orcamento.ler(buf.getvalue(), self.p)

    def test_sem_aplicacao(self):
        self.p["df_rreo"] = pd.DataFrame(
            [
                [
                    "RREO-Anexo 14",
                    "Saude",
                    "Serviços públicos de saúde",
                    "% Mínimo a Aplicar no Exercício",
                    15,
                ]
            ],
            columns=["anexo", "cod_conta", "conta", "coluna", "valor"],
        )
        self.assertIn(
            "Percentual aplicado indisponível", fiscal.relatorio(self.p, "saude")[1]
        )
