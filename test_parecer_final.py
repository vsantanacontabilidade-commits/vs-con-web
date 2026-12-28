import unittest
from gerencial import incluir_parecer, paginas_parecer, SECAO_PARECER, pdf
import pypdfium2 as pdfium


class TesteFinal(unittest.TestCase):
    def test_final(self):
        dados = ("Execução", ["Item", "Total"], [["Receitas", "100"]], "")
        parecer = (
            "Minuta",
            ["Tema", "Análise"],
            [
                ["Situações favoráveis", "Achado positivo"],
                ["Conferência local", "Validada no cliente"],
                ["Recomendações", "Conferir saldos"],
                ["Emissão", "Data de emissão"],
                ["Responsável", "ASSINATURA VS"],
            ],
            "Para revisão",
        )
        for modo in (
            "Relatório resumido",
            "Relatório completo",
            "Parecer técnico • minuta",
        ):
            secoes = {"Receitas": [dados], "Metodologia": [dados]}
            incluir_parecer(secoes, modo, [parecer, dados])
            self.assertEqual(list(secoes)[-1], SECAO_PARECER)
            buf = pdf("Teste", 2026, 5, list(secoes.values()), secoes=list(secoes))
            with pdfium.PdfDocument(buf) as arq:
                pagina = arq[len(arq) - 1]
                t = pagina.get_textpage().get_text_bounded()
                for palavra in (
                    "Achado positivo",
                    "Validada no cliente",
                    "Conferir saldos",
                    "ASSINATURA VS",
                ):
                    self.assertIn(palavra, t)

    def test_individual(self):
        q = {"Receitas": []}
        incluir_parecer(q, "Receitas", [1])
        self.assertNotIn(SECAO_PARECER, q)

    def test_longo(self):
        linhas = [["A conferir", "Revisar saldos." * 4] for i in range(80)]
        linhas.extend([["Emissão", "Data"], ["Responsável", "Empresa"]])
        paginas = paginas_parecer(("", [], linhas, "Minuta"), 740)
        self.assertTrue(all(len(p) <= 27 for p in paginas))
        self.assertEqual(
            paginas[-1][-2:], [("texto", "Data"), ("assinatura", "Empresa")]
        )
