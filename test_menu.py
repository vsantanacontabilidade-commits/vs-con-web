import os
import secrets
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

import acesso
import fiscal


class Menu(unittest.TestCase):
    def test_filtros(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ,
                dict(
                    VS_ADMIN_PASSWORD=secrets.token_urlsafe(20),
                    DATABASE_URL="",
                    VS_ADMIN_TOTP="",
                    VS_DB_PATH=tmp + "/db",
                ),
            ),
        ):
            acesso.inicializar.clear()
            at = AppTest.from_file("app.py", default_timeout=15).run()
            self.assertFalse(at.selectbox)
            at.text_input[0].input("admin")
            at.text_input[1].input(os.environ["VS_ADMIN_PASSWORD"])
            at.button[0].click().run()
            self.assertEqual(at.sidebar.radio[0].value, "Relatórios")
            self.assertEqual(at.radio(key="visao_oficial").value, "Gerencial")
            self.assertFalse(at.expander)
            self.assertIn("Câmara", at.selectbox(key="ambito_exec").options)
            at.selectbox(key="ambito_exec").select("Câmara")
            at.selectbox[0].select("Sorocaba").run()
            self.assertEqual(at.selectbox(key="ambito_exec").value, "Câmara")
            self.assertEqual(at.selectbox[0].value, "Sorocaba")
            self.assertEqual(at.radio(key="visao_oficial").value, "Gerencial")
            self.assertIn("Fonte STN", at.selectbox(key="fonte_gerencial").options)
            at.radio(key="visao_oficial").set_value("Relatórios detalhados").run()
            self.assertNotIn(
                "Despesa com Ensino", at.selectbox(key="tema_oficial").options
            )
            self.assertEqual(len(at.selectbox(key="tema_oficial").options), 13)
            at.selectbox(key="ambito_exec").select("Prefeitura").run()
            self.assertEqual(len(at.selectbox(key="tema_oficial").options), 21)
            self.assertNotIn("Impressão", at.sidebar.radio[0].options)
            self.assertNotIn("Painel", at.sidebar.radio[0].options)
            self.assertFalse(at.exception)
            self.assertIn("Importar e exportar dados", [e.label for e in at.expander])
            for k, especificos in [
                ("rreo", {"Bimestre"}),
                ("rgf", {"Período", "Poder"}),
                ("rec", set()),
            ]:
                at.selectbox(key="tema_oficial").select(k).run()
                self.assertFalse(at.exception)
                self.assertEqual(
                    {x.label for x in at.selectbox}
                    & {"RREO", "RGF", "Bimestre", "Período", "Poder"},
                    especificos,
                )
            at.number_input(key="de_exec").set_value(5)
            at.number_input(key="ate_exec").set_value(3).run()
            self.assertIn("mês final", at.error[0].value)
            acesso.inicializar.clear()

    def test_anexos(self):
        df = pd.DataFrame(
            [["A", "X", "Receita", "Valor", 1], ["B", "Y", "Despesa", "Valor", 2]],
            columns=["anexo", "cod_conta", "conta", "coluna", "valor"],
        )
        self.assertEqual(len(fiscal.demonstrativo(df, None, "")[2]), 2)
        self.assertEqual(fiscal.demonstrativo(df, "B", "E")[2][0][1].iloc[0, 1], 2)
