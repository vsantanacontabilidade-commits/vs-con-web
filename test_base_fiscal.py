import os
import time
import unittest
import tempfile
from datetime import datetime
from unittest.mock import patch, Mock
import pandas as pd

import base_fiscal as db
import atualizacao
import coleta
import fiscal
import gerencial

IBGE = "3502903"


def dados(ano, mes, valor):
    return pd.DataFrame(
        [
            dict(
                orgao="Prefeitura",
                competencia=f"{mes:02d}/{ano}",
                centavos=valor,
                evento="Empenhado",
                ds_fonte_recurso_codigo="01",
                id_fornecedor="privado",
            )
        ]
    )


class BaseFiscal(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(
            patch.dict(os.environ, VS_DB_PATH=tmp + "/fiscal.db", DATABASE_URL="")
        )
        db.inicializar()
        db.inicializar()

    def test_competencia_identidade_e_revisoes(self):
        original = dados(2026, 1, 12345)
        self.assertTrue(db.gravar(IBGE, 2026, 1, "despesas", original, 200))
        db.gravar(IBGE, 2026, 1, "despesas", dados(2026, 1, 2), 100)
        self.assertFalse(db.gravar(IBGE, 2026, 2, "despesas", original))
        self.assertFalse(db.gravar(IBGE, 2026, 1, "despesas", pd.DataFrame()))
        self.assertIsNone(db.ler("3507001", 2026, 1, "despesas"))
        self.assertIsNone(db.ler(IBGE, 2026, 1, "receitas"))
        df = db.ler(IBGE, 2026, 1, "despesas")
        self.assertEqual(df.centavos.tolist(), [12345])
        self.assertEqual(df.ds_fonte_recurso_codigo.iloc[0], "01")
        self.assertNotIn("id_fornecedor", df)
        self.assertIn("id_fornecedor", original)

    def test_janela_e_cache(self):
        for y, m in [(2025, 10), (2025, 11), (2025, 12), (2026, 1), (2026, 11)]:
            db.gravar(IBGE, y, m, "receitas", dados(y, m, 100))
        self.assertEqual(
            {(y, k[0]) for y, k, _ in db.janela(IBGE, 2026, 10)},
            {(2025, 11), (2025, 12), (2026, 1)},
        )
        with patch.object(coleta.st, "session_state", {}), patch("coleta.Busca"):
            p = dict(ibge=IBGE, ano=2026, fim=10, mun_nome="Araçoiaba da Serra")
            coleta.iniciar("aracoiaba-da-serra", p, {})
            self.assertEqual(len(p["tcesp"]["partes"]), 1)
            self.assertEqual(len(p["anterior"]["partes"]), 2)
            self.assertIn("Histórico", p["tcesp"]["status"][1, "receitas"])

    def test_siconfi_indisponivel(self):
        df = pd.DataFrame(
            [
                dict(
                    cod_ibge=IBGE,
                    exercicio=2026,
                    periodo=2,
                    anexo="RREO-Anexo 01",
                    coluna="Valor",
                    cod_conta="TotalReceitas",
                    valor=15.50,
                    periodicidade="B",
                )
            ]
        )
        self.assertTrue(db.gravar(IBGE, 2026, 2, "rreo", df))
        self.assertFalse(db.gravar("3507001", 2026, 2, "rreo", df))
        with patch("fiscal._obter", side_effect=TimeoutError) as portal:
            fresco = fiscal.consultar_oficial(IBGE, 2026, 2)
            portal.assert_not_called()
            reserva = fiscal.consultar_oficial(IBGE, 2026, 2, forcar=True)
            self.assertEqual(reserva.valor.tolist(), fresco.valor.tolist())
            self.assertTrue(db.aviso(reserva))
            with self.assertRaises(TimeoutError):
                fiscal.consultar_oficial(IBGE, 2026, 1)

    def test_rcl_parcial(self):
        df = pd.DataFrame(
            [["01/2026", 15.5], ["02/2026", 25]], columns=["Mês", "Valor"]
        )
        db.rcl(IBGE, 2026, 2, lambda: df)
        r = db.rcl(IBGE, 2026, 2, lambda: df.iloc[1:], True)
        self.assertTrue(r.attrs["reserva"])
        self.assertEqual(r.Valor.tolist(), [15.5, 25])

    def test_retorno_durante_atualizacao(self):
        p = dict(ibge=IBGE, ano=2026, fim=1, tcesp=dict(partes={}, status={}))
        job = Mock(
            chave=(IBGE, 2026, 1),
            reserva={"tcesp": {(1, "receitas"): dados(2026, 1, 123)}},
        )
        with patch.object(coleta.st, "session_state", dict(busca_portal=job)):
            visao = coleta.com_historico(p)
            self.assertEqual(visao["tcesp"]["receitas"].centavos.tolist(), [123])
            self.assertFalse(p["tcesp"]["partes"])
            self.assertIsNot(coleta.com_historico(dict(p, ibge="3507001")), visao)
            self.assertNotIn(
                "receitas", coleta.com_historico(dict(p, ibge="3507001"))["tcesp"]
            )

    def test_agenda(self):
        db.agendar(IBGE)
        with db.banco() as sql:
            sql("UPDATE fiscal_coleta SET proxima=0")
        with patch("atualizacao.atualizar", return_value="Concluída") as job:
            atualizacao.executar()
            atualizacao.executar()
            job.assert_called_once()
            with db.banco() as sql:
                linha = sql("SELECT * FROM fiscal_coleta").fetchone()
                self.assertEqual(linha["situacao"], "Concluída")
                self.assertGreater(linha["proxima"], time.time())
                sql("UPDATE fiscal_coleta SET ativo=0,proxima=0")
            db.agendar(IBGE)
            atualizacao.executar()
            job.assert_called_once()

    def test_rotina_de_janeiro(self):
        def fake(slug, nome, ano, fim, atuais, anteriores, progresso):
            self.assertEqual((ano, fim), (2025, 12))
            for mes in range(1, 13):
                for tipo in db.TIPOS:
                    progresso(ano, (mes, tipo), dados(ano, mes, 123), "ok")

        with patch("matriz.atualizar", return_value={}), patch(
            "historico.buscar", side_effect=fake
        ), patch("fiscal.consultar_oficial", return_value=pd.DataFrame()), patch(
            "dados_abertos.consultar_rcl", side_effect=TimeoutError
        ), patch(
            "repasses.atualizar", return_value=({}, [])
        ), patch(
            "tcesp.mensal", return_value=(None, "")
        ):
            status = atualizacao.atualizar(IBGE, datetime(2026, 1, 2))
        self.assertIn("24/24", status)
        self.assertIn("pendente", status)
        self.assertEqual(len(list(db.janela(IBGE, 2025, 12))), 24)

    def test_grafico(self):
        partes = {(m, "receitas"): dados(2026, m, 100) for m in (1, 3)}
        p = dict(
            ano=2026,
            inicio=1,
            fim=3,
            tcesp=coleta.tcesp.montar(partes, {}, 3),
            orgao="Prefeitura",
            filtro_fonte=("Fonte de recurso", "01"),
        )
        serie = gerencial.serie_mensal(p)
        self.assertEqual(serie["Receita arrecadada"].iloc[0], 1)
        self.assertTrue(pd.isna(serie["Receita arrecadada"].iloc[1]))
