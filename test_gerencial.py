import unittest
import pandas as pd
import gerencial as g
import pypdfium2 as pdfium


class Gerencial(unittest.TestCase):
    def test_subtracao(self):
        self.assertEqual(g.subtracao(15, None), "—")
        self.assertEqual(g.subtracao(15, 0), "15,00 - 0,00")
        self.assertEqual(g.subtracao(15, -3), "15,00 - (-3,00)")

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
            linhas = q[0][3][2]
            self.assertEqual(linhas[0][2], esperado)
            self.assertIn(["Receita arrecadada - despesa liquidada", "100,00 - 85,00", "15,00", "Superávit"], linhas)
            self.assertIn(["Receita arrecadada - despesa empenhada", "100,00 - 110,00", "-10,00", "Déficit"], linhas)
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


class Recorte(unittest.TestCase):
    def setUp(self):
        self.p = dict(inicio=1, fim=3, ano=2026, orgao="Prefeitura", tcesp={})
        for tipo in ("receitas", "despesas"):
            rows = []
            for mes in [1, 2, 3]:
                for orgao, fr, stn, v in [
                    ("Prefeitura", "01", "1.500", 100),
                    ("Prefeitura", "02", "1.501", 200),
                    ("Câmara", "01", "1.500", 500),
                ]:
                    for evento, valor in (
                        [("Arrecadada", v)]
                        if tipo == "receitas"
                        else [
                            ("Empenhado", v),
                            ("Anulação", 10),
                            ("Valor Liquidado", 40),
                            ("Pago", 25),
                        ]
                    ):
                        rows.append(
                            dict(
                                orgao=orgao,
                                competencia=f"{mes:02d}/2026",
                                evento=evento,
                                centavos=valor * 100,
                                ds_fonte_recurso=fr,
                                fonte_stn=stn,
                            )
                        )
            self.p["tcesp"][tipo] = pd.DataFrame(rows)

    def test_combinado(self):
        for filtro, valor in [
            (("Fonte de recurso", "01"), 100),
            (("Fonte STN", "1.501"), 200),
        ]:
            self.p["filtro_fonte"] = filtro
            v, m, proj, _ = g.recortar(self.p)
            self.assertEqual(v["Receita arrecadada"], valor * 3)
            self.assertEqual(proj["Empenhada"], 12 * (valor - 10))
            self.assertEqual(m["Liquidada"], 40)
            self.assertEqual(m["Paga"], 25)
            comparativos = g.analise_recorte(self.p)[0][1][2]
            self.assertEqual(comparativos[0][2], "30,00")
            self.assertEqual(comparativos[1][1], f"{valor * 3},00 - 120,00")

    def test_sem_rateio(self):
        self.p["filtro_fonte"] = ("Fonte de recurso", "02")
        self.p["orgao"] = "Câmara"
        self.assertEqual(g.analise_recorte(self.p), [])
        del self.p["orgao"]
        self.assertEqual(g.recortar(self.p)[0]["Receita arrecadada"], 600)
        self.p["filtro_fonte"] = ("Fonte de recurso", "01")
        self.assertEqual(g.recortar(self.p)[0]["Receita arrecadada"], 1800)

    def test_parcial(self):
        self.p["fim"] = 4
        self.assertFalse(g.recortar(self.p)[2])
        self.p.update(inicio=2, fim=3)
        self.assertFalse(g.recortar(self.p)[2])

    def test_legislativo(self):
        self.p["orgao"] = "Câmara"
        q = g.quadros(pd.DataFrame(), pd.DataFrame(), 1, None)
        paginas = g.analise_recorte(self.p, q, "Sem RGF.")
        self.assertIn("Pessoal • Legislativo", str(paginas))
        self.assertNotIn("Saúde", str(paginas))
        self.assertNotIn("Primário", str(paginas))
