import json
import unittest
from unittest.mock import Mock, patch

import requests

import previa
import tcesp
from impressao import imprimir


class TestePortal(unittest.TestCase):
    def test_valores(self):
        for v in (1234.56, "1234.56", "1.234,56", "1234,56"):
            self.assertEqual(tcesp.centavos(v), 123456)
        self.assertEqual(tcesp.centavos("-2,30"), -230)

    def test_xml(self):
        xml = b"<dados><item><orgao>Prefeitura</orgao><mes>Janeiro</mes><vl_arrecadacao>10,10</vl_arrecadacao></item></dados>"
        with patch(
            "tcesp.requests.get",
            side_effect=[requests.Timeout(), Mock(status_code=200, content=xml)],
        ) as req:
            df, _ = tcesp.mensal("sorocaba", 2026, 1, "receitas")
        self.assertEqual(req.call_count, 2)
        self.assertEqual(df.centavos.iloc[0], 1010)
        self.assertRaises(ValueError, tcesp.decodificar, xml, "receitas", 2026, 2)

    def test_indisponivel(self):
        with patch("tcesp.requests.get", return_value=Mock(status_code=503)):
            df, status = tcesp.mensal("sorocaba", 2026, 1, "receitas")
            self.assertIsNone(df)
            self.assertIn("503", status)

    def test_parcial_e_retentativa(self):
        def get(url, **kw):
            m = int(url[-1])
            if m == 2:
                return Mock(status_code=503)
            linha = (
                {"orgao": "Prefeitura", "mes": m, "vl_arrecadacao": "123,45"}
                if "receitas" in url
                else {
                    "orgao": "Prefeitura",
                    "mes": m,
                    "evento": "Pago",
                    "vl_despesa": "30,00",
                }
            )
            return Mock(status_code=200, content=json.dumps([linha]).encode())

        with patch("tcesp.requests.get", side_effect=get):
            t = tcesp.consultar("sorocaba", 2026, 2)
        p = dict(mun_nome="Sorocaba", ano=2026, bimestre=1, ibge="3552205", tcesp=t)
        for k in ("rec", "des"):
            rel = tcesp.relatorio(p, k)
            self.assertIn("parcial", rel[1])
            pdf = imprimir(p, k, rel)
            self.assertTrue(pdf.startswith(b"%PDF"))
            self.assertTrue(previa.renderizar(pdf, 0)[0].startswith(b"\x89PNG"))
        with patch(
            "tcesp.mensal", return_value=(None, "Sem lançamentos publicados")
        ) as req:
            novo = tcesp.consultar("sorocaba", 2026, 2, t)
            self.assertEqual(req.call_count, 2)
            self.assertEqual(len(novo["despesas"]), 1)
