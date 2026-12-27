from datetime import date
import os, secrets, tempfile, unittest
from unittest.mock import patch
import acesso, assinaturas as a, consultoria as c
import test_gerencial


class Parecer(unittest.TestCase):
    def test_crescimento(self):
        rec, emp = c.IND[:2]
        comp = c.comparar(2026, {rec: 103, emp: 110}, {rec: 100, emp: 100}, "")
        self.assertEqual(comp[2][2][4], "—")
        alertas, _ = c.avaliar([], comp, "Teste")
        self.assertEqual(alertas[2][0][0], "Ritmo dos empenhos")
        self.assertIn("10,00%", alertas[2][0][1])

    def test_lacunas(self):
        comp = c.comparar(2026, {}, {}, "")
        risco, _ = c.avaliar([], comp, "Teste")
        self.assertEqual(risco[2][0][0], "Dados incompletos")
        self.assertIn("Comparação", risco[3])

    def test_orgao_fonte(self):
        obj = test_gerencial.Recorte()
        obj.setUp()
        p = dict(obj.p, filtro_fonte=("Fonte de recurso", "01"))
        self.assertEqual(c.movimentos(p)[c.IND[0]], 300)
        p["orgao"] = "Câmara"
        v = c.movimentos(p)
        self.assertEqual(v["Empenhada"], 1470)
        self.assertEqual(len(c.comparar(2026, v, v, "", True)[2]), 3)
        p["fim"] = 4
        self.assertFalse(c.movimentos(p))

    def test_prioridade(self):
        q = (
            "Limites e aplicações",
            [],
            [["Pessoal", "100", "60", "54%", "60%", "Acima do máximo"]],
            "",
        )
        risco, _ = c.avaliar([[q]], c.comparar(2026, {}, {}, ""), "Teste")
        self.assertEqual(risco[2][0][0], "Pessoal")


class Assinaturas(unittest.TestCase):
    def test_ciclo(self):
        with tempfile.TemporaryDirectory() as pasta, patch.dict(
            os.environ,
            VS_DB_PATH=pasta + "/teste.db",
            DATABASE_URL="",
            VS_ADMIN_PASSWORD=secrets.token_hex(16),
            VS_ADMIN_TOTP="",
        ):
            acesso.inicializar.clear()
            self.addCleanup(acesso.inicializar.clear)
            acesso.inicializar()
            a.inicializar()
            u = dict(id=1, perfil="admin")
            dados = (
                u,
                "Cliente",
                "3502903",
                "Prefeitura",
                "Plano",
                123.45,
                date(2026, 1, 1),
                date(2026, 12, 31),
                "Vigente",
            )
            with self.assertRaises(PermissionError):
                a.listar(dict(perfil="externo"))
            with self.assertRaises(ValueError):
                a.salvar(*dados, uid=1)
            a.salvar(*dados)
            r = a.listar(u)[0]
            self.assertEqual(r["centavos"], 12345)
            self.assertEqual(a.situacao(r, date(2026, 12, 10)), "Vence em até 30 dias")
            self.assertEqual(a.situacao(r, date(2027, 1, 1)), "Vencida")
            with self.assertRaises(ValueError):
                a.salvar(*dados)
            a.salvar(*dados[:-1], "Suspensa", atual=r)
            with self.assertRaises(ValueError):
                a.salvar(*dados, atual=r)
            self.assertEqual(a.listar(u)[0]["estado"], "Suspensa")
            with acesso.banco() as sql:
                self.assertEqual(
                    len(
                        list(
                            sql(
                                "SELECT evento FROM auditoria WHERE evento LIKE 'Assinatura %'"
                            )
                        )
                    ),
                    2,
                )
