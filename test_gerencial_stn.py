"""Regressões da rota oficial, sem rede."""

import unittest
from unittest.mock import patch
from decimal import Decimal as D
import pandas as pd
import ingestao_stn as stn
import gerencial_stn as rel
import regras_stn as regras

SP = stn.Ente("3502903", "Araçoiaba da Serra", 2026, 10)


def linha(conta="622130400", v=10, **kw):
    return dict(
        dict(
            cod_ibge=3502903,
            exercicio=2026,
            mes_referencia=10,
            classe_conta=int(conta[0]),
            conta_contabil=conta,
            poder_orgao="10131",
            ano_fonte_recursos=1,
            fonte_recursos="1500",
            natureza_conta="D" if conta.startswith("1") else "C",
            entrada_msc=1,
            valor=v,
            tipo_matriz="MSCC",
            tipo_valor="ending_balance",
        ),
        **kw
    )


def matriz(*rows):
    return stn.normalizar(
        [dict(row, entrada_msc=i) for i, row in enumerate(rows)],
        SP.ibge,
        2026,
        10,
        rows[0]["classe_conta"],
    )


class TestNacional(unittest.TestCase):
    def test_fontes_e_isolamento(self):
        fontes = ["1500", "1501", "2500", "2501", "1540", "1600", "1750", "1751"]
        df = matriz(
            *(linha(fonte_recursos=f, ano_fonte_recursos=int(f[0])) for f in fontes),
            linha(poder_orgao="20231")
        )
        d = stn.Dados(SP, {(2026, 10, 6): df})
        livre = stn.recorte(d, 2026, 10, 6, "10131", "Livres")
        self.assertEqual(set(livre.fr), set(fontes[:4]))
        self.assertEqual(stn.soma(livre, "62213"), 40)
        self.assertTrue(stn.recorte(d, 2025, 10).empty)
        self.assertTrue(stn.recorte(d, 2026, 9).empty)

    def test_escopo(self):
        for k, v in [
            ("cod_ibge", 3510302),
            ("mes_referencia", 9),
            ("tipo_valor", "period_change"),
            ("natureza_conta", ""),
            ("valor", "NaN"),
        ]:
            with self.assertRaises(ValueError):
                matriz(linha(**{k: v}))
        with self.assertRaises(ValueError):
            stn.normalizar([linha(), linha()], SP.ibge, 2026, 10, 6)

    def test_liquidez(self):
        orc = matriz(
            linha("622130100", 15),
            linha("622130300", 20),
            linha(),
            linha("632100000", 5),
            linha("631100000", 2),
        )
        caixa = matriz(
            linha("111110000", 100), linha("111110000", 1, natureza_conta="C")
        )
        s = stn.saldos(orc, caixa)
        self.assertEqual(
            [s[x] for x in ("emp", "liq", "pago", "disp")], [45, 30, 10, 99]
        )
        self.assertEqual(regras.liquidez(s), 57)
        self.assertIsNone(regras.liquidez(stn.saldos(matriz(linha()), caixa)))
        self.assertEqual(regras.risco_fontes(orc, caixa), {"1500": 57})

    def test_regional(self):
        self.assertEqual(regras.perfil_regra(SP.uf), "TCE_SP")
        self.assertEqual(
            regras.perfil_regra(stn.Ente("2304400", "Fortaleza", 2026, 10).uf),
            "STN_NACIONAL",
        )
        caixa = {"1500": D(-50)}
        self.assertEqual(
            regras.cobertura_rpnp(matriz(linha("622130100", 25)), caixa), {"1500": 25}
        )
        e = stn.Ente(SP.ibge, SP.nome, 2028, 12)
        self.assertIn("maio", regras.julgamento(e, caixa)[2])

    def test_aplicacoes(self):
        df = matriz(
            linha(funcao=10, complemento_fonte="1002"),
            linha(funcao=10),
            linha(funcao=10, fonte_recursos="1600"),
            linha(
                funcao=12,
                subfuncao=368,
                natureza_despesa="319011",
                fonte_recursos="1540",
            ),
        )
        for perfil, alvo in [("TCE_SP", 10), ("STN_NACIONAL", 20)]:
            v, _ = regras.aplicacoes(df, 2026, 10, perfil)
            self.assertEqual([x[1] for x in v.values()], [10, 10, alvo, 10, 10])

    def test_base_com_percentual(self):
        d = stn.Dados(
            SP,
            {
                (2026, 10, 6): matriz(
                    linha("621200000", 100, natureza_receita="11125001")
                )
            },
        )
        linha_rreo = [regras.NOMES[0], "—", "25,00", "25%", "25,00%", "OK"]
        with patch(
            "gerencial.quadros", return_value=[[], [[None, None, [linha_rreo]]]]
        ):
            self.assertEqual(
                rel.indicadores(d, "TCE_SP")[0][0][1:3], ["100,00", "25,00"]
            )

    def test_sazonal(self):
        self.assertEqual(
            regras.projetar(D(100), 10, [(D(80), D(100)), (None, None)])[0], 125
        )
        self.assertEqual(regras.projetar(D(100), 12, [])[0], 100)
        self.assertIsNone(regras.projetar(None, 10, [])[0])

    def test_indisponibilidade(self):
        def falha(*args):
            raise TimeoutError()

        with self.assertLogs("ingestao_stn"):
            d = stn.ingerir(SP, leitor=falha)
        p = rel.montar(d)
        self.assertIn(rel.ALERTA, p[0][0][3])
        self.assertEqual(p[3][0][2][-1][1], rel.AUSENTE)
        self.assertTrue(rel.pdf(d, p).startswith(b"%PDF"))
