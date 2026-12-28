import unittest
import pandas as pd
import gerencial
import consultoria
import analises
import matriz
import tcesp


class ValidacaoOrgao(unittest.TestCase):
    def setUp(self):
        self.p = dict(ibge="3552205", ano=2026, inicio=1, fim=2,
                      matriz={}, tcesp=tcesp.montar({}, {}, 2))
        itens = [dict(cod_ibge=3552205, exercicio=2026, mes_referencia=2,
                      classe_conta=6, tipo_matriz="MSCC", tipo_valor="ending_balance",
                      natureza_conta="C", poder_orgao=poder, conta_contabil=conta,
                      valor=valor, natureza_despesa=nat, funcao=funcao)
                 for poder,conta,valor,nat,funcao in [
                     ("20231","622130400",10,"33900000","01"),
                     ("10131","622130400",90,"33900000","10"),
                     ("10132","622110000",20,"99999999","99")]]
        self.p["matriz"][2,"msc6"] = matriz.extrair(itens,"3552205",2026,2,6)
        self.d = pd.DataFrame([
            ["TotalDespesas","DOTAÇÃO ATUALIZADA",100],
            ["ReservaDoRPPS","DOTAÇÃO ATUALIZADA",20],
            ["TotalDespesas","DESPESAS PAGAS ATÉ O BIMESTRE",95],
            ["OutrasDespesasCorrentes","DESPESAS PAGAS ATÉ O BIMESTRE",95],
        ],columns=["cod_conta","coluna","valor"]).assign(
            cod_ibge=3552205, exercicio=2026, periodo=1, anexo="RREO-Anexo 01")

    def test_resumo_e_parecer(self):
        pags = [[]]
        matriz.complementar(self.p, self.d, pags, ["Inicial"])
        q = analises.sintese(pags)[0]
        self.assertIn("reserva do RPPS", q[2][0][0])
        self.assertEqual(q[2][1][-1], "5,00")
        self.assertIn("Parcela", q[2][2][0])
        alertas, _ = consultoria.avaliar(pags,consultoria.comparar(2026, {}, {}, ""), "Teste")
        self.assertEqual(sum("MSC menos RREO" in r[1] for r in alertas[2]),1)

    def test_sem_misturar_referencias(self):
        for k,v in [("periodo",2),("cod_ibge",3502903),("exercicio",2025)]:
            self.assertEqual(matriz.divergencias(self.p,self.d.assign(**{k:v})),[])
        for ctx in [dict(orgao="Câmara"),dict(orgao="Prefeitura"),
                    dict(filtro_fonte=("Fonte STN","1.500"))]:
            self.assertFalse(matriz.divergencias(dict(self.p,**ctx),self.d))

    def test_legislativo_e_prefeitura(self):
        p = dict(self.p,orgao="Câmara Municipal")
        self.assertEqual(gerencial.recortar(matriz.selecao(p))[0]["Paga"],10)
        p["orgao"] = "Prefeitura Municipal"
        self.assertEqual(gerencial.recortar(matriz.selecao(p))[0],{})
        p["tcesp"]["despesas"] = pd.DataFrame([
            dict(orgao=o, evento="Pago", competencia="02/2026", centavos=v)
            for o,v in [("Câmara Municipal",1000),("Prefeitura Municipal",7000),
                        ("Autarquia",2000)]])
        self.assertEqual(gerencial.recortar(matriz.selecao(p))[0]["Paga"],70)
