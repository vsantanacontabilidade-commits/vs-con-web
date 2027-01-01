import unittest
from contextlib import closing
from auditoria_competencias import Escopo, Registro, Estado, auditar, TAG
import relatorios_auditados as ra
import pandas as pd


def dados(slug, ano, mes, serie):
    return (
        pd.DataFrame(
            [
                dict(
                    competencia=f"{mes:02}/{ano}",
                    orgao="Prefeitura A",
                    centavos=100,
                    evento="Empenho",
                ),
                dict(
                    competencia=f"{mes:02}/{ano}",
                    orgao="Prefeitura B",
                    centavos=9900,
                    evento="Empenho",
                ),
            ]
        ),
        "ok",
    )


class TesteAnual(unittest.TestCase):
    e = Escopo("3500105", 2026, "Prefeitura A")

    def test_combinacoes(self):
        for mascara in range(4096):
            meses = [m for m in range(1, 13) if mascara & 1 << (m - 1)]
            a = auditar(
                self.e,
                ["des"],
                [Registro(self.e, "des", m, Estado.PRESENTE) for m in reversed(meses)],
            )
            lacunas = sorted(set(range(1, 13)) - set(meses))
            self.assertEqual(a.continuo, lacunas[0] - 1 if lacunas else 12)
            self.assertEqual(a.ultimo, max(meses, default=0))
            self.assertEqual(a.faltas, tuple(lacunas))
            self.assertEqual("DADO PARCIAL" in a.alerta, bool(lacunas))
            self.assertNotEqual(TAG, a.tag)

    def test_limites(self):
        for ano in (2027, 2026.0, True, None):
            with self.assertRaises(ValueError):
                Escopo("3500105", ano)
        x = Registro(self.e, "d", 1, Estado.PRESENTE)
        for registros in (
            [x, x],
            [Registro(self.e, "d", 13, Estado.PRESENTE)],
            [Registro(Escopo("3500105", 2025), "d", 1, Estado.PRESENTE)],
            [Registro(self.e, "d", 1, Estado.CONFIRMADO)],
        ):
            with self.assertRaises(ValueError):
                auditar(self.e, ["d"], registros)

    def test_calendarios(self):
        for intervalo in (2, 4, 6):
            a = auditar(
                self.e,
                ["x"],
                [
                    Registro(self.e, "x", m, Estado.PRESENTE)
                    for m in range(intervalo, 13, intervalo)
                ],
                intervalo,
            )
            self.assertFalse(a.faltas)
            self.assertEqual(a.continuo, 12)

    def test_falha_no_meio(self):
        def consulta(s, y, m, t):
            if m == 9 and t == "despesas":
                raise TimeoutError("Não deve aparecer no relatório")
            return dados(s, y, m, t)

        a, b = ra.movimentos(self.e, consulta)
        self.assertEqual((a.continuo, a.ultimo, a.faltas), (8, 12, (9,)))
        self.assertEqual(b["receitas"].centavos.sum(), 800)
        self.assertEqual(b["despesas"].centavos.sum(), 800)
        self.assertNotEqual(a.tag, TAG)

    def test_ano_pdf(self):
        pdf, m = ra.gerar(self.e, mensal=dados)
        self.assertFalse(m["parcial"], m["relatorios"])
        self.assertEqual(len(m["relatorios"]), 3)
        self.assertIn(b"%PDF", pdf[:5])

    def test_falta_dezembro(self):
        def consulta(s, y, m, t):
            return dados(s, y, m, t) if m != 12 else (None, "HTTP 503")

        pdf, m = ra.gerar(self.e, mensal=consulta)
        self.assertTrue(m["parcial"])
        self.assertEqual(m["auditorias"][0]["corte"], 11)
        self.assertTrue(
            all(i["situacao"] == "Gerado" for i in m["relatorios"]), m["relatorios"]
        )
        with ra.pdfium.PdfDocument(pdf) as doc:
            for n in (0, len(doc) - 1):
                with closing(doc[n]) as pg, closing(pg.get_textpage()) as tp:
                    texto = " ".join(tp.get_text_bounded().split())
                    self.assertIn("DADO PARCIAL", texto)
                    self.assertIn("Novembro/2026", texto)
                    self.assertIn("Dezembro/2026", texto)
                    self.assertNotIn(TAG, texto)

    def test_erro_isolado(self):
        a = auditar(self.e, ["des"], [])
        pdf, m = ra.emitir(
            [a],
            {"inválido": lambda: b"X", "válido": lambda: ra.pagina("teste", ["teste"])},
        )
        self.assertTrue(m["parcial"])
        self.assertIn("Falha técnica", m["relatorios"][0]["situacao"])
        self.assertEqual(m["relatorios"][1]["situacao"], "Gerado")

    def test_camara_sem_receita(self):
        e = Escopo("3500105", 2026, "CÂMARA MUNICIPAL DE ADAMANTINA")
        a, _ = ra.movimentos(e, dados)
        self.assertEqual(len(a.registros), 12)
        self.assertEqual(a.continuo, 0)

    def test_ausencia_total(self):
        pdf, m = ra.gerar(
            Escopo("3500105", 2026),
            mensal=lambda *x: (None, "HTTP 503"),
            oficial=lambda *x: pd.DataFrame(),
            periodicidades={"E": "Q", "L": "S"},
        )
        self.assertEqual(len(m["auditorias"]), 4)
        self.assertTrue(all(x["corte"] == 0 for x in m["auditorias"]))
        self.assertTrue(
            all(x["situacao"] == "Sem base suficiente" for x in m["relatorios"])
        )
        self.assertTrue(pdf)

    def test_erro_de_transporte_nao_interrompe_outros_meses(self):
        chamadas = []

        def obter(slug, ano, m, t):
            chamadas.append((m, t))
            return None, "HTTP 503"

        a, _ = ra.movimentos(self.e, obter)
        self.assertEqual(len(set(chamadas)), 24)
        self.assertEqual(a.continuo, 0)
        self.assertNotEqual(a.tag, TAG)

    def test_confirmacao_explicita(self):
        r = Registro(
            self.e,
            "despesas",
            12,
            Estado.CONFIRMADO,
            "https://www.tce.sp.gov.br/exemplo-de-teste",
        )
        a = auditar(self.e, ["despesas"], [r])
        self.assertEqual(a.tag, TAG)
        self.assertIn(TAG, a.resumo())

    def test_nao_misturar_competencias(self):
        def incorreta(slug, ano, m, t):
            return dados(slug, ano, 2 if m == 1 else m, t)

        a, base = ra.movimentos(self.e, incorreta)
        self.assertEqual(a.continuo, 0)
        self.assertEqual(a.ultimo, 12)
        self.assertTrue(base["despesas"].empty)
        self.assertEqual(a.registros[0].estado, Estado.INVALIDO)

    def test_todos_os_temas_identificados(self):
        pdf, m = ra.gerar(
            Escopo("3500105", 2026), mensal=dados, oficial=lambda *args: pd.DataFrame()
        )
        chaves = [x["relatorio"] for x in m["relatorios"]]
        for tema in ra.fiscal.REL.values():
            self.assertTrue(
                any(x.startswith(tema.replace("•", "-")) for x in chaves), tema
            )

    def test_cadastros(self):
        self.assertEqual(len(ra.CADASTRO), 644)
        for ibge in ra.CADASTRO:
            for ano in (2025, 2026):
                for grupo in ("", "Prefeitura", "Câmara", "Instituto", "Autarquia"):
                    e = Escopo(ibge, ano, grupo)
                    reg = [
                        Registro(e, "despesa", m, Estado.PRESENTE) for m in range(1, 12)
                    ]
                    a = auditar(e, ["despesa"], reg)
                    self.assertEqual((a.continuo, a.faltas), (11, (12,)))
