import unittest
from decimal import Decimal

import audesp
from impressao import imprimir


def exemplo():
    xml = """<BalanceteContabilGeral xmlns="http://www.tce.sp.gov.br/audesp/xml/dadoscontabeis" xmlns:gen="http://www.tce.sp.gov.br/audesp/xml/generico">
    <Descritor><gen:Municipio>6157</gen:Municipio><gen:Entidade>1</gen:Entidade><gen:AnoExercicio>2026</gen:AnoExercicio>
    <gen:MesExercicio>10</gen:MesExercicio><gen:TipoDocumento>BALANCETE-ISOLADO-CONTA-CONTABIL</gen:TipoDocumento></Descritor>"""
    for cod, v in [
        ("621200000", 200),
        ("621210000", 180),
        ("621300000", -10),
        ("622130000", 160),
        ("622130300", 20),
        ("622130400", 100),
    ]:
        xml += f"""<MovimentoMensal><CodigoContabil><EntidadeCtb>1</EntidadeCtb><ContaContabil>{cod}</ContaContabil></CodigoContabil>
        <MovimentoContabil><SaldoInicial>0</SaldoInicial><NatInicial>C</NatInicial>
        <MovimentoCredito>{max(v, 0)}</MovimentoCredito><MovimentoDebito>{max(-v, 0)}</MovimentoDebito>
        <SaldoFinal>{abs(v)}</SaldoFinal><NatFinal>{"D" if v < 0 else "C"}</NatFinal></MovimentoContabil></MovimentoMensal>"""
    return (xml + "</BalanceteContabilGeral>").encode()


class Teste(unittest.TestCase):
    def test_xml(self):
        x = audesp.ler(exemplo(), "6157", 2026, 5)
        self.assertEqual(x["valores"], [190, 160, 120, 100])
        p = dict(
            local=x, bimestre=5, ano=2026, mun_nome="Araçoiaba da Serra", ibge="3502903"
        )
        for k in [*audesp.OPCOES, "aud"]:
            r = audesp.quadro(x, 2026, k)
            self.assertTrue(imprimir(p, k, r).startswith(b"%PDF"))

    def test_recusa(self):
        for args in [("6157", 2025, 5), ("6157", 2026, 6), ("7145", 2026, 5)]:
            self.assertRaises(ValueError, audesp.ler, exemplo(), *args)
        for data in [
            b"<invalido/>",
            exemplo().replace(b"621210000", b"621200000"),
            exemplo().replace(b"200</SaldoFinal>", b"201</SaldoFinal>"),
        ]:
            self.assertRaises(ValueError, audesp.ler, data, "6157", 2026, 5)

    def test_ausente(self):
        x = audesp.ler(exemplo().replace(b"621300000", b"621310000"), "6157", 2026, 5)
        self.assertIsNone(x["valores"][0])

    def test_manual(self):
        self.assertEqual(audesp.manual("1.250.000,15"), Decimal("1250000.15"))
        self.assertEqual(audesp.manual("0"), 0)
        self.assertIsNone(audesp.manual(" "))
        self.assertRaises(ValueError, audesp.manual, "incerto")

    def test_mensal_sem_demonstrativos(self):
        x = audesp.ler(exemplo(), "6157", 2026, competencia=10)
        with self.assertRaises(ValueError):
            audesp.ler(exemplo(), "6157", 2026, competencia=9)
        p = dict(
            local=x,
            ano=2026,
            mun_nome="Araçoiaba da Serra",
            ibge="3502903",
            independente=True,
        )
        for k in [*audesp.OPCOES, "aud"]:
            r = audesp.quadro(x, 2026, k)
            self.assertNotIn("RREO", str(r))
            self.assertTrue(imprimir(p, k, r).startswith(b"%PDF"))
