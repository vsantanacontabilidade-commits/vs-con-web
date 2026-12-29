import unittest
from unittest.mock import patch
from decimal import Decimal
import tce_aplicacoes as tc
import resumo_vs as rv

class TestTCE(unittest.TestCase):
    def test_indice(self):
        index=tc.Indice("Araçoiaba da Serra",10)
        for org,mes,id in [("CÂMARA","outubro",1),("PREFEITURA","julho",2),("PREFEITURA","outubro",3)]:
            index.feed(f'<tr><td>{org} MUNICIPAL DE ARACOIABA DA SERRA</td><td>{mes}</td><td><a href="https://audesp.tce.sp.gov.br/instrucoes/{id}.pdf">Ver Documento</a></td></tr>')
        self.assertEqual(index.links,["https://audesp.tce.sp.gov.br/instrucoes/3.pdf"])

    def test_extracao(self):
        txt="""Prefeitura Municipal de Exemplo
        Outubro de 2026
        ASPS percentual aplicado 15,20%
        FUNDEB remuneração dos profissionais aplicado 72,00%
        Aplicação total do FUNDEB 95,00%
        FUNDEB tempo integral aplicado 4,10%
        Mínimo aplicado ASPS 15,00%
        ASPS aplicado 10,20% 11,20%"""
        self.assertEqual(tc.extrair(txt,"Exemplo",2026,10),{tc.SAUDE:{Decimal('15.20')},tc.FOLHA:{72},tc.FUNDO:{95},tc.ETI:{Decimal('4.1')}})
        self.assertFalse(tc.extrair(txt,"Exemplo",2026,8))
        self.assertFalse(tc.extrair(txt,"Outra",2026,10))

    def test_limites(self):
        p=dict(inicio=1,fim=10,ano=2026,mun_nome="Araçoiaba da Serra")
        linhas=[[k,"—","—","Mín. 15,00%","—","Sem apuração"] for k in tc.PADROES]
        pg=[[("Limites e aplicações",list("abcdef"),linhas,"")]]
        with patch.object(tc,"consultar",return_value={tc.SAUDE:{Decimal("15.5")},tc.ETI:{0},tc.FUNDO:{90,91}}) as busca:
            tc.aplicar(p,pg)
            busca.assert_called_once()
        dados={r[0]:r for r in pg[0][0][2]}
        self.assertEqual(dados[tc.ETI][4],"0,00%")
        self.assertEqual(dados[tc.SAUDE][5],"Atende no período")
        self.assertEqual(dados[tc.FOLHA][5],tc.PREJ)
        self.assertIn("Divergência",dados[tc.FUNDO][5])

    def test_conciliar(self):
        dados=[(nome,list("ABCDE"),[[ref,"","","",v]],"") for nome,ref,v in [
            ("Movimentos mensais • despesas","Total","189.207.668,00"),
            ("Despesas por natureza","Total","189.235.788,27"),
            ("Despesas por exercício","2026","189.235.788,27")]]
        aviso=rv.divergencia_pagamentos(dados,2026)
        for t in ("28.120,27","Movimentos mensais","Despesas por natureza","Despesas por exercício"):
            self.assertIn(t,aviso)
        self.assertFalse(rv.divergencia_pagamentos(dados[1:],2026))
