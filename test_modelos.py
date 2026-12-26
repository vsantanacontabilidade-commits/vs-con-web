import unittest
from io import BytesIO

import pandas as pd
from openpyxl import Workbook, load_workbook

import mdf_pdf
import planilha
import resultados


class Modelos(unittest.TestCase):
    def test_rp_e_rcl(self):
        df = pd.DataFrame(
            [
                (
                    "RREO-Anexo 07",
                    "TOTAL (III) = (I + II)",
                    "saldo",
                    "Saldo Total L = (e + k)",
                    12,
                ),
                (
                    "RREO-Anexo 07",
                    "PODER EXECUTIVO",
                    "saldo",
                    "Saldo Total L = (e + k)",
                    10,
                ),
                ("RREO-Anexo 03", "IPTU", "IPTU", "<MR>", 11),
            ],
            columns=["anexo", "conta", "cod_conta", "coluna", "valor"],
        )
        p = dict(df_rreo=df, ano=2026, mun_nome="Teste", bimestre=5)
        for k, addr, valor in [("rp", "M22", 12), ("rcl", "M15", 11)]:
            dados = planilha.arquivo(p, k, "E")
            s = load_workbook(BytesIO(dados)).active
            self.assertEqual(s[addr].value, valor)
            self.assertTrue(mdf_pdf.gerar(dados, p, k, "E").startswith(b"%PDF"))

    def test_quadro(self):
        w = Workbook()
        s = w.active
        s.title = "Teste"
        for i in range(40, 71):
            for col in "CDGHIJLM":
                s[f"{col}{i}"] = 0
        s["B38"] = "Outubro"
        s["G40"] = 2
        s["F43"] = "Outubro de 2026"
        s["F53"] = "Liquidez projetada"
        s["B61"] = "Saldo antes dos repasses"
        b = BytesIO()
        w.save(b)
        self.assertTrue(
            resultados.gerar(b.getvalue(), "Teste", 2026, 10).startswith(b"%PDF")
        )
        with self.assertRaises(ValueError):
            resultados.gerar(b.getvalue(), "Teste", 2026, 9)
        s["G53"] = 150
        b = BytesIO()
        w.save(b)
        with self.assertRaises(ValueError):
            resultados.gerar(b.getvalue(), "Teste", 2026, 10)
