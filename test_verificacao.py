import tempfile, os, unittest
from unittest.mock import patch
from verificacao import calcular, registros, preparar, identidade, finalizar, SELO
from acesso import banco


class TesteCliente(unittest.TestCase):
    def setUp(self):
        self.r = [
            "Ensino • MDE",
            "135.991.079,98",
            "48.619.760,26",
            "Mín. 25,00%",
            "35,75%",
            "Divergência • conferir",
        ]
        self.nota = "Conciliar Ensino no Siconfi 35,84%."
        self.p = dict(ibge="3502903", ano=2026, inicio=1, fim=10)
        self.user = dict(id=1, perfil="admin")

    def test_confirmar(self):
        self.assertEqual(
            calcular(self.r, "", "", True)[4:], ["35,75%", "Atende no período"]
        )

    def test_atencao(self):
        self.assertEqual(
            calcular(self.r, "100.000,00", "20.000,00")[4:],
            ["20,00%", "Abaixo do mínimo"],
        )

    def test_arredondamento(self):
        self.assertEqual(calcular(self.r, "1000", "249,99")[-1], "Abaixo do mínimo")

    def test_sem_base(self):
        with self.assertRaises(ValueError):
            calcular(self.r, "0", "1")

    def test_pessoal(self):
        row = ["Pessoal • Executivo", "—", "—", "Máx. 54,00%", "—", "Sem apuração"]
        self.assertIn("Prudencial", calcular(row, "100", "52")[-1])

    def test_persistencia(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, DATABASE_URL="", VS_DB_PATH=tmp + "/teste.db"
        ), patch("acesso.sessao", return_value=self.user):
            with banco() as sql:
                sql("CREATE TABLE auditoria (momento TEXT,usuario INTEGER,evento TEXT)")
            ev = dict(
                original=self.r,
                origem=identidade(self.r, self.nota),
                acao="Confirmar",
                versao=1,
                linha=calcular(self.r, "", "", True),
                data="28/12/2026",
            )
            registros(self.user, self.p, ev)
            self.assertFalse(registros(dict(self.user, id=2), self.p))
            self.assertFalse(registros(self.user, dict(self.p, fim=9)))
            self.assertFalse(registros(self.user, dict(self.p, orgao="Câmara")))
            self.assertFalse(
                registros(
                    self.user, dict(self.p, filtro_fonte=["Fonte de recurso", "01"])
                )
            )

            def quadro(nota):
                return [[("Limites e aplicações", ["a"] * 6, [self.r], nota)]]

            self.assertFalse(preparar(self.p, quadro("Ensino no Siconfi 36,12%.")))
            pags = quadro(self.nota)
            v = preparar(self.p, pags)
            finalizar(pags, v, ("", [], [], ""))
            self.assertEqual(pags[0][0][2][0][-1], SELO)
            registros(self.user, self.p, dict(ev, acao="Desfazer", versao=2))
            self.assertFalse(preparar(self.p, quadro(self.nota)))
