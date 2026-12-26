import io
import os
import secrets
import tempfile
import time
import unittest
from unittest.mock import patch

import openpyxl
import pandas as pd

import acesso
import fiscal
from complementos import importar, indicadores, modelo
from impressao import imprimir
from planilha import arquivo


class Fiscal(unittest.TestCase):
    def setUp(self):
        df = pd.DataFrame(
            [
                ("TotalReceitas", "Até o Bimestre (c)", 100),
                ("SubtotalDasReceitas", "Até o Bimestre (c)", 999),
                ("TotalDespesas", "DESPESAS EMPENHADAS ATÉ O BIMESTRE (f)", 110),
                ("TotalDespesas", "DESPESAS LIQUIDADAS ATÉ O BIMESTRE (h)", 80),
                ("TotalDespesas", "DESPESAS PAGAS ATÉ O BIMESTRE (j)", 0),
            ],
            columns=["cod_conta", "coluna", "valor"],
        )
        df["anexo"] = "RREO-Anexo 01"
        df["conta"] = df.cod_conta.map(
            {
                "TotalReceitas": "TOTAL DAS RECEITAS (V)",
                "TotalDespesas": "TOTAL DAS DESPESAS (XII)",
                "SubtotalDasReceitas": "SUBTOTAL DAS RECEITAS (III)",
            }
        )
        self.p = dict(
            df_rreo=df,
            df_rgf_e=pd.DataFrame(),
            ano=2026,
            ibge="3552205",
            mun_nome="Sorocaba",
            bimestre=3,
        )

    def test_resultado(self):
        for b, expected in [(3, 20), (6, -10)]:
            self.p["bimestre"] = b
            self.assertEqual(
                fiscal.relatorio(self.p, "orc")[2][0][1].iloc[3, 1], expected
            )
            self.assertEqual(fiscal.relatorio(self.p, "fin")[2][0][1].iloc[2, 1], 100)

    def test_sem_valor(self):
        self.p["df_rreo"] = pd.DataFrame()
        for key in fiscal.REL:
            self.assertFalse(fiscal.relatorio(self.p, key)[2])
        self.assertIsNone(fiscal.calc(100, None))

    def test_projecao(self):
        self.assertEqual(fiscal.proj(100, 3), 200)
        self.assertEqual(fiscal.proj(100, 6), 100)
        self.assertIsNone(fiscal.proj(None, 5))

    def test_eti(self):
        v = {"G39": 1000, "D96": 45, "J96": 5, "B96": 55}
        self.assertEqual(indicadores(8, v, 5)["J103"], 4)
        self.assertEqual(indicadores(8, v, 6)["J103"], 5)
        self.assertNotIn("J103", indicadores(8, {"G39": 1000}, 5))

    def test_modelos(self):
        for a, cell in [(8, "J103"), (12, "J59")]:
            w = openpyxl.load_workbook(io.BytesIO(modelo(a, "contexto")))
            w.active[cell] = 0
            b = io.BytesIO()
            w.save(b)
            self.assertEqual(importar(b.getvalue(), a, "contexto"), {cell: 0})
            self.assertRaises(
                ValueError, importar, b.getvalue(), a, "outra competência"
            )

    def test_arquivos(self):
        self.assertTrue(
            imprimir(self.p, "rec", fiscal.relatorio(self.p, "rec")).startswith(b"%PDF")
        )
        s = openpyxl.load_workbook(io.BytesIO(arquivo(self.p, "rec", "E"))).active
        self.assertEqual(s["I85"].value, 100)
        self.assertEqual(s["E117"].value, 110)
        self.assertEqual(s["J117"].value, 0)


class Acesso(unittest.TestCase):
    def test_minimo_senha(self):
        self.assertFalse(acesso.valida("a" * 7))
        self.assertTrue(acesso.valida("a" * 8))
        self.assertTrue(acesso.valida("a" * 256))
        self.assertFalse(acesso.valida("a" * 257))
        self.assertFalse(acesso.valida(" " * 8))

    def test_acesso(self):
        p = secrets.token_urlsafe(22)
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ,
                {
                    "VS_ADMIN_PASSWORD": "",
                    "VS_ADMIN_TOTP": "",
                    "DATABASE_URL": "",
                    "VS_DB_PATH": tmp + "/teste.db",
                },
            ),
        ):
            acesso.inicializar.clear()
            self.assertFalse(acesso.inicializar())
            os.environ["VS_ADMIN_PASSWORD"] = p
            acesso.inicializar.clear()
            self.assertTrue(acesso.inicializar())
            ticket = acesso.entrar("ADMIN", p)
            self.assertNotIn("senha_hash", acesso.sessao(ticket))
            self.assertIsNone(acesso.sessao((*ticket[:2], time.time() - 1801)))
            for _ in range(5):
                self.assertIsNone(acesso.entrar("admin", ""))
            self.assertIsNone(acesso.entrar("admin", p))
            with acesso.banco() as sql:
                sql("UPDATE usuarios SET ativo=0")
            self.assertIsNone(acesso.sessao(ticket))
            acesso.inicializar.clear()

    def test_cadastro_e_troca(self):
        p = secrets.token_hex(8)
        novo = secrets.token_hex(4)
        m = {"Cidade": {"ibge": "1234567"}}
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ,
                {
                    "VS_DB_PATH": tmp + "/teste.db",
                    "DATABASE_URL": "",
                    "VS_ADMIN_PASSWORD": p,
                    "VS_ADMIN_TOTP": "",
                },
            ),
        ):
            acesso.inicializar.clear()
            self.assertTrue(acesso.inicializar())
            admin = acesso.sessao(acesso.entrar("admin", p))
            self.assertFalse(acesso.solicitar("Teste", "Admin", "Cidade", m, p))
            self.assertTrue(acesso.solicitar("Teste", "teste", "Cidade", m, p))
            acesso.solicitar("Outro", "Teste", "Cidade", m, novo)
            self.assertIsNone(acesso.entrar("teste", p))
            self.assertFalse(acesso.decidir({"perfil": "externo"}, 1, m, True))
            self.assertTrue(acesso.decidir(admin, 1, m, True))
            ticket = acesso.entrar("teste", p)
            self.assertEqual(acesso.sessao(ticket)["perfil"], "externo")
            self.assertFalse(acesso.entrar("teste", "erro", nova_senha=novo))
            self.assertTrue(acesso.entrar("teste", p, nova_senha=novo))
            self.assertIsNone(acesso.sessao(ticket))
            self.assertIsNone(acesso.entrar("teste", p))
            self.assertTrue(acesso.entrar("teste", novo))
            acesso.solicitar("Outro", "outro", "Cidade", m, p)
            with acesso.banco() as sql:
                pid = sql("SELECT id FROM pedidos").fetchone()["id"]
            self.assertTrue(acesso.decidir(admin, pid, m, False))
            self.assertIsNone(acesso.entrar("outro", p))
            acesso.inicializar.clear()
