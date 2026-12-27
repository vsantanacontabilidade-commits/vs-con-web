import unittest

import audesp
import dados_abertos
import lote
import tcesp
from test_audesp import exemplo


class FontesRecurso(unittest.TestCase):
    def setUp(self):
        self.p = dict(
            mun_nome="Teste",
            ibge="1234567",
            ano=2026,
            inicio=1,
            fim=2,
            bimestre=1,
            tcesp={},
        )
        for tipo in ("receitas", "despesas"):
            dados = f"""municipio;ano;mes;orgao;evento;{tcesp.TIPOS[tipo]};Fonte de recurso;Fonte STN
Teste;2026;1;PM;Pago;15,50;01 - Tesouro;1.500
Teste;2026;2;PM;Pago;20,00;01;1.501
Teste;2026;2;PM;Pago;40,00;02;1.500
Teste;2026;2;CM;Pago;50,00;01;1.500"""
            self.p["tcesp"] = dados_abertos.ler_base(dados.encode(), tipo, self.p)

    def test_filtro(self):
        self.p["orgao"] = "PM"
        for modo, cod, acum, mes in [
            ("Fonte de recurso", "01", 35.5, 20),
            ("Fonte STN", "1.500", 55.5, 40),
        ]:
            self.p["filtro_fonte"] = (modo, cod)
            for k in ("rec", "des"):
                ref, _, blocos = tcesp.relatorio(self.p, k)
                self.assertIn(modo + " " + cod, ref)
                self.assertEqual(list(blocos[0][1].iloc[0, 1:]), [acum, mes])
            data, faltantes, _ = lote.gerar(self.p, ["rec", "des", "rgf"])
            self.assertTrue(data.startswith(b"%PDF"))
            self.assertEqual(faltantes, ["rgf"])

    def test_sem_fonte(self):
        self.p["filtro_fonte"] = ("Fonte STN", "1.500")
        self.assertFalse(tcesp.compativel(self.p))
        dados = b"municipio;ano;mes;orgao;evento;vl_despesa\nTeste;2026;2;PM;Pago;100"
        self.p["tcesp"] = dados_abertos.ler_base(
            dados, "despesas", self.p, substituir=True
        )
        _, nota, blocos = tcesp.relatorio(self.p, "des")
        self.assertIn("parcial", nota)
        self.assertEqual(blocos[0][1].iloc[0, 1], 15.5)
        self.p["inicio"] = 2
        self.assertFalse(tcesp.relatorio(self.p, "des")[2])

    def test_xml(self):
        xml = exemplo().replace(
            b"<CodigoContabil>",
            b"<CodigoContabil><FonteRecurso>01</FonteRecurso><FonteSTN>1.500</FonteSTN>",
        )
        self.assertEqual(audesp.fontes_xml(xml), [("01", "1.500")])
        x = audesp.ler(xml, "6157", 2026, fontes=("01", "1.500"))
        self.assertIn("Fonte STN 1.500", audesp.descricao(x))
        with self.assertRaises(ValueError):
            audesp.recorte(x, [dict(x, mes=9, fontes=("02", "1.500"))], 10)
