import unittest
from decimal import Decimal

import pypdfium2 as pdfium

import audesp
import lote


class Selecao(unittest.TestCase):
    def setUp(self):
        self.p = dict(
            ano=2026,
            ibge="3502903",
            mun_nome="Araçoiaba da Serra",
            independente=True,
            mes=10,
        )
        self.local = dict(
            mes=10,
            tipo="Consolidado",
            origem="Manual",
            valores=list(map(Decimal, [100, 90, 80, 70])),
        )

    def test_ordem(self):
        data, ausentes, _ = lote.gerar(self.p, ["des", "rec"], local=self.local)
        self.assertFalse(ausentes)
        with pdfium.PdfDocument(data) as pdf:
            self.assertEqual(len(pdf), 2)
            for i, titulo in enumerate(["Execução da Despesa", "Execução da Receita"]):
                pg = pdf[i]
                tx = pg.get_textpage()
                try:
                    self.assertIn(titulo, tx.get_text_bounded())
                finally:
                    tx.close()
                    pg.close()

    def test_todos(self):
        keys = [*audesp.OPCOES, "aud"]
        data, ausentes, _ = lote.gerar(self.p, keys, local=self.local)
        self.assertFalse(ausentes)
        with pdfium.PdfDocument(data) as pdf:
            self.assertEqual(len(pdf), len(keys))

    def test_faltantes(self):
        self.local["valores"] = [Decimal(0), None, None, None]
        data, ausentes, _ = lote.gerar(self.p, ["rec", "des"], local=self.local)
        self.assertEqual(ausentes, ["des"])
        with pdfium.PdfDocument(data) as pdf:
            self.assertEqual(len(pdf), 1)
        self.assertIsNone(lote.gerar(self.p, ["des"], local=self.local)[0])
