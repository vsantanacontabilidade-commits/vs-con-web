import unittest
import pandas as pd
import gerencial as g
import pypdfium2 as pdfium


class Gerencial(unittest.TestCase):
    def test_criterio_e_pdf(self):
        d = pd.DataFrame(
            [
                ["RREO-Anexo 01", "TotalReceitas", "Até o Bimestre (c)", 100],
                [
                    "RREO-Anexo 01",
                    "TotalDespesas",
                    "DESPESAS EMPENHADAS ATÉ O BIMESTRE (f)",
                    110,
                ],
                [
                    "RREO-Anexo 01",
                    "TotalDespesas",
                    "DESPESAS LIQUIDADAS ATÉ O BIMESTRE (h)",
                    85,
                ],
                [
                    "RREO-Anexo 14",
                    "AplicacaoTotalDasDespesasComAcoesEServicosPublicosDeSaude",
                    "% Mínimo a Aplicar no Exercício",
                    15,
                ],
            ],
            columns=["anexo", "cod_conta", "coluna", "valor"],
        )
        for b, esperado in [(5, "15,00"), (6, "-10,00")]:
            q = g.quadros(d, pd.DataFrame(), b, None)
            self.assertEqual(q[0][3][2][0][1], esperado)
            self.assertEqual(q[1][0][2][2][-1], "Sem apuração")
            self.assertEqual(q[0][2][2][-1][-1], "—")
            with pdfium.PdfDocument(g.pdf("Teste", 2026, b, q)) as doc:
                self.assertEqual(len(doc), 2)

    def test_limite(self):
        rgf = pd.DataFrame(
            [
                ["RGF-Anexo 01", c, "Valor", v]
                for c, v in [
                    ("ReceitaCorrenteLiquidaAjustada", 100),
                    ("DespesaComPessoalTotal", 55),
                    ("LimiteMaximoDespesaComPessoalTotal", 54),
                ]
            ],
            columns=["anexo", "cod_conta", "coluna", "valor"],
        )
        q = g.quadros(pd.DataFrame(), rgf, 5, "08/2026")
        self.assertEqual(q[1][0][2][-1][-1], "Acima do máximo")
