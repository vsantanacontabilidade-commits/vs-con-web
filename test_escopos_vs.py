"""Casos controlados para isolamento dos recortes e consistência de saldos."""
import unittest
import pandas as pd
import gerencial as g
import liquidez
import cenarios
import orcamento
import tcesp
from decimal import Decimal

class Escopos(unittest.TestCase):
    def test_comparacao_dos_estornos(self):
        eventos=["Empenho","Anulação de empenho","Liquidação","Estorno de liquidação",
                 "Pagamento","Anulação de pagamento","Estorno de pagamento"]
        df=pd.DataFrame(dict(evento=eventos,centavos=[10000,500,9000,-100,8000,500,-300],
                             orgao="Instituto A",competencia="01/2026"))
        p=dict(ano=2026,inicio=1,fim=1,orgao="Instituto A",tcesp={"despesas":df})
        totais,_,_,_=g.recortar(p)
        self.assertEqual(totais,dict(Empenhada=95,Liquidada=89,Paga=72))
        self.assertIn("72,00",tcesp.relatorio(p,"des")[1])
        df.loc[1,"evento"]="Evento desconhecido"
        self.assertFalse(g.recortar(p)[2])
        self.assertIn("sem classificação",tcesp.relatorio(p,"des")[1])

    def test_simulacao_consolidada(self):
        v=[150,100,30,120,90,80,70,80,50,20,0,0]
        simulacao=(cenarios.calcular(v,10,3)*2,3,"Teste",[v,v])
        p=dict(ano=2026,inicio=1,fim=10,orgao=None,simulacao=simulacao)
        for tema in ("prec","pdes","pfin"):
            self.assertTrue(cenarios.relatorio(p,tema)[2])

    def test_planilha_consolidada(self):
        for k in ("rec","des","emendas"):
            p=dict(orgao=None)
            self.assertFalse(orcamento.relatorio(p,k)[2])
        for k in ("rec","des"):
            row=dict(zip(orcamento.CHAVES,["Cidade",2026,10,"Instituto","01","","3","Teste"]))
            row.update(dict.fromkeys(orcamento.CAMPOS[k],100))
            p["quadros"]={k:pd.DataFrame([row])}
            self.assertTrue(orcamento.relatorio(p,k)[2])

    def test_liquidez(self):
        d=dict(disp=300,proc=10,nproc=20,ajuste=-5,dot=190,emp=100,liq=80,pago=75,rec=40,rep=10,inc=10)
        for m in range(1,13):
            v=liquidez.calcular(m,d)
            self.assertEqual(v["atual"],240)
            self.assertEqual(v["integral"],240 if m==12 else 190)
            self.assertEqual(v["ritmo"],240 if m==12 else 270-Decimal(str(round(100*(12-m)/m,2))))
            self.assertIsNone(liquidez.calcular(m,dict(d,disp=None))["integral"])
            self.assertIsNone(liquidez.calcular(m,dict(d,pago=81))["atual"])

    def test_tce_municipio(self):
        import json
        linha=dict(orgao="Prefeitura",municipio="Araçoiaba da Serra",mes=1,vl_arrecadacao="1,00")
        raw=json.dumps([linha]).encode()
        with self.assertRaises(ValueError):
            tcesp.decodificar(raw,"receitas",2025,1,slug="adolfo")
        self.assertEqual(tcesp.decodificar(raw,"receitas",2025,1,slug="aracoiaba-da-serra").centavos.sum(),100)

    def test_limite_siconfi(self):
        import fiscal,threading
        from unittest.mock import Mock, patch
        espera=Mock(status_code=429,headers={"Retry-After":"3"})
        ok=Mock(status_code=200,headers={})
        ok.json.return_value=dict(items=[],count=0,hasMore=False)
        with patch.object(fiscal,"limite",return_value=(threading.Lock(),[0.])),patch.object(
            fiscal.time,"sleep") as pausa,patch.object(fiscal.requests,"get",side_effect=[espera,ok,ok]):
            self.assertTrue(fiscal._demonstrativo_oficial("1",2026,1,"","B").empty)
            self.assertGreaterEqual(pausa.call_args.args[0],3)
            ok.json.return_value["count"]=1
            with self.assertRaises(ValueError):
                fiscal._demonstrativo_oficial("1",2026,1,"","B")

    def test_modelos_rgf(self):
        from unittest.mock import patch
        import fiscal
        completo = pd.DataFrame({"anexo":["RGF-Anexo 01"]})
        for poder in ("E","L"):
            for freq,modelos in (("Q",[None,"RGF Simplificado"]),("S",["RGF Simplificado",None])):
                with patch.object(fiscal,"_demonstrativo_oficial",side_effect=[pd.DataFrame(),completo]) as obter:
                    self.assertIs(fiscal._obter("3500105",2025,2,poder,freq),completo)
                    self.assertEqual([c.args[5] if len(c.args)>5 else None for c in obter.call_args_list],modelos)
                    for c in obter.call_args_list:
                        self.assertEqual(c.args[:5],("3500105",2025,2,poder,freq))

    def test_modelo_semestral_sem_duplicidade(self):
        from unittest.mock import patch
        import fiscal
        base=pd.DataFrame({"anexo":["RGF-Anexo 01"]})
        with patch.object(fiscal,"_demonstrativo_oficial",return_value=base) as obter:
            self.assertIs(fiscal._obter("3500105",2025,2,"E","S"),base)
            obter.assert_called_once_with("3500105",2025,2,"E","S","RGF Simplificado")
