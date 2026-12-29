import unittest
from unittest.mock import patch
import verificacao as v
import repasses
from municipios import MUNICIPIOS

class Visita(unittest.TestCase):
    def setUp(self):
        self.p=dict(ibge="3502903",ano=2026,inicio=1,fim=2)
        self.user=dict(id=1,perfil="admin",nome="Teste")

    def test_cadastro(self):
        self.assertEqual(len(MUNICIPIOS),644)
        for campo in ("ibge","audesp","slug"):
            self.assertEqual(len({c[campo] for c in MUNICIPIOS.values()}),644)
        self.assertEqual(MUNICIPIOS["Campinas"]["ibge"],"3509502")
        self.assertNotIn("São Paulo", MUNICIPIOS)
        self.assertTrue(all(c["ibge"].startswith("35") for c in MUNICIPIOS.values()))

    def test_isolamento(self):
        with self.assertRaises(PermissionError):
            v.chave(dict(self.user,perfil="cliente",municipio_ibge="3509502"),self.p)
        for p in [dict(self.p,ibge="3509502"),dict(self.p,orgao="Câmara"),dict(self.p,filtro_fonte=["Fonte","01"]),dict(self.p,fim=3)]:
            self.assertNotEqual(v.chave(self.user,self.p),v.chave(self.user,p))

    def evento(self,nome,antes,depois):
        r=v.monetaria(nome,antes)
        if nome.startswith("Duodécimo"):
            r[1]=antes
        return dict(original=r,origem=v.identidade(r,""),acao="Informar dados do município",linha=v.monetaria(nome,depois),data="29/12/2026",credito="2026-01-10")

    def test_mensal(self):
        nome="Pagamento • 01/2026"
        ev=self.evento(nome,"100,00","80,00")
        rows=[["01/2026","","","100,00"],["02/2026","","","20,00"],["Total","","","120,00"]]
        q=("Movimentos mensais • despesas",list("abcd"),rows,"")
        with patch("acesso.sessao",return_value=self.user),patch.object(v,"registros",return_value={nome:[ev]}),patch.object(v,"painel"):
            pg=[[q]]
            eventos=v.montar(self.p,pg,["Despesas"])
            self.assertEqual(pg[0][0][2][-1][3],"100,00")
            self.assertEqual(rows[-1][3],"120,00")
            texto=("",[],[["Emissão","Data"],["Responsável","VS"]],"")
            v.finalizar(pg,eventos,texto)
            self.assertIn("Validada no cliente",str(texto))
            rows[0][3]="90,00"
            self.assertFalse(v.montar(self.p,[[q]],["Despesas"]))

    def test_repasse(self):
        nome="Duodécimo • 01/2026"
        ev=self.evento(nome,"100,00","80,00")
        with patch("acesso.sessao",return_value=self.user),patch.object(v,"registros",return_value={nome:[ev]}):
            oficial={1:100,2:20}
            doc=v.repasses_locais(self.p,{},oficial)
            q=repasses.quadros(doc,2026,2,oficial)
            self.assertEqual(q[0][2][-1][4],"100,00")
            self.assertEqual(q[0][2][-1][2],"120,00")
            ev["acao"]="Desfazer"
            self.assertIsNone(v.repasses_locais(self.p,{},oficial)["repasses"][0][2])

    def test_base_municipal(self):
        r=["Saúde • ASPS","—","—","Mín. 15,00%","—","Análise prejudicada"]
        self.assertEqual(v.calcular(r,"1000","160")[4:],["16,00%","Atende no período"])

    def test_alerta_fora_da_lista_inicial(self):
        import parecer_vs as pv
        p=dict(self.p,ibge="3509502",mun_nome="Campinas",fim=8)
        dado=pv.linhas_oficiais("ALERTA AOS PREFEITOS 9999/989/26 CAMPINAS PREFEITO TESTE I, V")
        self.assertEqual(len(pv.localizar(p,lambda m:dado if m==6 else {})),2)
        self.assertFalse(pv.localizar(p,lambda m:{}))
