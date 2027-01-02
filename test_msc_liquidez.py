import unittest
from decimal import Decimal as D
from unittest.mock import Mock, patch

import pandas as pd
import liquidez as l
import msc_liquidez as m

P = dict(ibge="3502903", ano=2026, inicio=1, fim=10, tcesp={})


def resposta(classe, rows):
    items = [
        dict(entrada_msc=i, tipo_matriz="MSCC", classe_conta=classe,
             cod_ibge=3502903, exercicio=2026, mes_referencia=10,
             tipo_valor="ending_balance", conta_contabil=c, poder_orgao="10131",
             fonte_recursos="1500", valor=v, natureza_conta=n)
        for i, (c, v, n) in enumerate(rows)
    ]
    r = Mock()
    r.json.return_value = dict(items=items, count=len(items), hasMore=False, offset=0)
    return r


def base():
    caixa = resposta(1, [("111110100", 120, "D"), ("111111900", 20, "C"),
                         ("112000000", 400, "D")])
    orc = resposta(6, [("631100000", 5, "C"), ("632100000", 3, "C"),
                       ("632200000", 30, "C"), ("631400000", 80, "C"),
                       ("631990000", 17, "C"), ("622130100", 15, "C"),
                       ("622130200", 2, "C"), ("622130300", 10, "C"),
                       ("622130400", 40, "C")])
    with patch.object(m.requests, "get", side_effect=[caixa, orc]):
        return m.obter("3502903", 2026, 10)


class LiquidezMSC(unittest.TestCase):
    def test_sinais_e_contas(self):
        d = m.recortar(base(), P, "Consolidado", False)
        self.assertEqual(d, dict(disp=100, rp=8, emp=67, liq=50, pago=40))
        for ajuste in ("", None, 0, -2):
            r = l.calcular(10, dict(d, ajuste=ajuste))
            self.assertEqual(r["atual"], 65 + (ajuste or 0))
            self.assertEqual(any("0,00" in s for s in r["avisos"]), not ajuste)
        for k in d:
            self.assertIsNone(l.calcular(10, dict(d, **{k: None}))["atual"])

    def test_total_quadro_e_prioridade_manual(self):
        rp = ("Restos a pagar por fonte • 2026", [], [["Total informado", "9,00"]], "")
        with patch.object(m, "carregar", return_value=(base(), 10, "")):
            q = l.montar(P, [[rp]], [("Consolidado", "", {"disp": 125})])
        self.assertEqual(q[1][2][1][1], "9,00")
        self.assertEqual(q[1][2][-1][1], "89,00")

    def test_fonte_e_orgao(self):
        df = base()
        self.assertEqual(m.recortar(df, P, "Câmara", False), {})
        self.assertEqual(m.recortar(df, P, "Prefeitura", False), {})
        for tipo, cod, esperado in [("Fonte STN", "1.500", 100), ("Fonte STN", "2500", None),
                                     ("Fonte de recurso", "01", None)]:
            self.assertEqual(m.recortar(df, dict(P, filtro_fonte=(tipo, cod)),
                                        "Consolidado", False).get("disp"), esperado)
        d = {}
        l.completar_rp(P, d, True, lambda _: [["01", "12,00"], ["91", "0,50"], ["Total", "88,00"]])
        self.assertEqual(d["rp"], D("12.50"))

    def test_anexo7_sem_duplicar(self):
        df = pd.DataFrame([dict(cod_ibge=3502903, exercicio=2026, periodo=5, periodicidade="B",
                                anexo="RREO-Anexo 07", cod_conta="SaldoTotal",
                                conta=x, coluna="Saldo Total L = (e + k)", valor=15)
                           for x in ("PODER EXECUTIVO", "TOTAL (III) = (I + II)")])
        p = dict(P, df_rreo=df)
        self.assertEqual(m.saldo_anexo7(p), 15)
        self.assertIsNone(m.saldo_anexo7(dict(p, fim=8)))
        self.assertIsNone(m.saldo_anexo7(dict(p, orgao="Câmara")))

    def test_reprocessar(self):
        cache = {"msc_liquidez_v1_3510302_2026": "outro"}
        with patch.object(m.st, "session_state", cache), patch.object(
                m.db, "consulta", side_effect=[pd.DataFrame(), base()]) as ler:
            m.atualizar("3502903", 2026)
            df, mes, _ = m.carregar(dict(P, fim=11))
            self.assertEqual(mes, 10)
            self.assertTrue(all(c.kwargs["forcar"] for c in ler.call_args_list))
            self.assertEqual(cache["msc_liquidez_v1_3510302_2026"], "outro")
            self.assertIs(m.carregar(dict(P, fim=11))[0], df)
            with self.assertRaises(ValueError):
                m.validar(df, "3510302", 2026, 10)

    def test_pagina_invalida(self):
        r = resposta(1, [("111110100", 12, "D")])
        r.json.return_value["hasMore"] = True
        with patch.object(m.requests, "get", return_value=r), self.assertRaises(ValueError):
            m.obter("3502903", 2026, 10)

    def test_falha_externa(self):
        with patch.object(m.st, "session_state", {}), patch.object(
                m.db, "consulta", side_effect=TimeoutError()), self.assertLogs(m.LOG):
            q = l.montar(P, [], [("Consolidado", "", {})])
        self.assertIn(m.ALERTA, q[1][3])
        self.assertEqual(q[1][2][-1][1], "—")

    def test_camara_sem_presuncao(self):
        from auditoria_camara import conferir_quadros
        p = dict(P, orgao="CÂMARA MUNICIPAL")
        d = dict(disp=45, rp=12, emp=100, liq=90, pago=80, dot=95)
        q = l.resumir(l.calcular(10, d, "Câmara"), None, "Câmara", 10)
        self.assertEqual([x["Situação"] for x in conferir_quadros(p, q)],
                         ["ALERTA", "DADO_INDISPONIVEL"])
        self.assertEqual(conferir_quadros(P, q), [])
