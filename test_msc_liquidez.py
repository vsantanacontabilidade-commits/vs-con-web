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

    def test_prefeitura_isolada(self):
        p = dict(P, mun_nome="Araçoiaba da Serra", orgao="PREFEITURA MUNICIPAL DE ARACOIABA DA SERRA")
        df = base()
        tabela = pd.concat([df, df.assign(poder="20231"), df.assign(poder="99999")])
        self.assertEqual(m.recortar(tabela, p, "Prefeitura", False)["disp"], 100)
        self.assertTrue(m.aplicavel(p, "Prefeitura"))
        self.assertFalse(m.aplicavel(dict(p, orgao="Prefeitura Municipal de Capela do Alto"), "Prefeitura"))
        self.assertFalse(m.aplicavel(dict(p, orgao="Instituto Municipal"), "Prefeitura"))
        self.assertFalse(m.aplicavel(dict(p, filtro_fonte=("Fonte de recurso", "01")), "Prefeitura"))
        with patch.object(m, "carregar", return_value=(tabela, 10, "")):
            q = l.montar(p, [], [("Prefeitura", "", {"inc": 0})])
            self.assertEqual(q[1][2][-1][1], "65,00")
            q = l.montar(p, [], [("Prefeitura", "", {"emp": 345})])
            self.assertEqual(q[1][2][0][1], "—")

    def test_prefeitura_outubro(self):
        p = dict(P, mun_nome="Araçoiaba da Serra")
        vals = dict(disp=4766362333, rp=607416864, liquidar=3273393942,
                    em_liquidacao=36517747, pagar=410842547, pago=18689209195,
                    disponivel=6572975878, indisponivel=1057822432)
        rows = [("10131", k, v) for k, v in vals.items()]
        rows += [("20231","disp",80730865), ("20231","pago",200000000),
                 ("20231","disponivel",230200000)]
        df = pd.DataFrame(rows,columns=["poder","grupo","centavos"]).assign(fonte="1500")
        pagos = [[f"{i:02d}/2026","","","","358.500,00","MSC"] for i in range(1,11)]
        pagos.append(["Acumulado","","","","3.585.000,00","—"])
        paginas = [[("Duodécimos • Câmara Municipal", [], pagos, "")]]
        with patch.object(m, "carregar", return_value=(df,10,"")):
            q = l.montar(p,paginas,[("Prefeitura","",dict(inc=0,rec=D("47428653.51")))])
            self.assertEqual(q[0][2][0][1],"300.407.617,41")
            self.assertEqual(q[1][2][-1][1],"4.381.912,33")
            self.assertEqual(q[2][2][2][1],"717.000,00")
            self.assertEqual(q[2][2][-1][1],"6.273.638,98")

    def test_conferencia_dotacao_municipal(self):
        p = dict(P, mun_nome="Araçoiaba da Serra", df_rreo=pd.DataFrame([dict(
            cod_ibge=3502903, exercicio=2026, periodo=5, periodicidade="B",
            anexo="RREO-Anexo 01", cod_conta="TotalDespesas",
            coluna="DOTAÇÃO ATUALIZADA (e)", valor=304209617.41)]))
        df = pd.DataFrame([("10131","disponivel",7630798310), ("10131","pago",22409963431),
                           ("20231","disponivel",430200000)], columns=["poder","grupo","centavos"])
        dados = {}
        notas, _ = m.completar(p, "Prefeitura", False, dados, {}, (df,10,""))
        self.assertIn("500.000,00", " ".join(notas))
        self.assertEqual(dados["dot"], D("300407617.41"))

    def test_po_municipal_e_filtro_vazio(self):
        tabela = pd.concat([base().assign(poder=k) for k in ("10111", "10132", "20211")])
        self.assertEqual(m.recortar(tabela, P, "RPPS", False)["disp"], 100)
        for escopo in ("Prefeitura", "Câmara"):
            with self.assertLogs(m.LOG) as logs:
                notas, _ = m.completar(dict(P, mun_nome="Araçoiaba da Serra"), escopo, False,
                                       {}, {}, (tabela, 10, ""))
            self.assertIn(m.ALERTA, notas)
            self.assertIn("10111", str(logs.output))

    def test_rejeita_outra_competencia_ou_ente(self):
        for troca in (dict(mes=9), dict(ano=2025), dict(ibge="3510302")):
            dados = {}
            notas, _ = m.completar(P, "Consolidado", False, dados, {}, (base().assign(**troca),10,""))
            self.assertFalse(dados)
            self.assertIn(m.ALERTA, notas)

    def test_alerta_sem_rreo_e_por_fonte(self):
        df = base()
        self.assertIn(m.ALERTA, m.conferir_dotacao(df,P,10))
        self.assertEqual(m.conferir_dotacao(df,P,9), [])
        valores = dict(Empenhada=0, Liquidada=0, Paga=0)
        with patch("gerencial.recortar", side_effect=[(valores, {}, set(valores), []), TimeoutError()]):
            with self.assertLogs(m.LOG):
                notas = m.conferir_fontes(P)
        self.assertIn("91", notas[-1])
        self.assertNotIn("01", notas[-1])
        self.assertIn(m.ALERTA, notas)

    def test_status_auditoria(self):
        d = dict(disp=100, rp=8, emp=67, liq=50, pago=40, ajuste=0)
        r = l.calcular(10,d)
        self.assertEqual(l.status_auditoria(r, []), "APROVADO")
        self.assertEqual(l.status_auditoria(r, [m.ALERTA]), "ALERTA_DIVERGENCIA")
        self.assertEqual(l.status_auditoria(l.calcular(10,dict(d,rp=None)), []), "BLOQUEADO")

    def test_formatos_fonte_msc_e_local(self):
        from fontes_recurso import codigo_msc, codigo
        for raw, esperado in [("1.500", "1500"), ("1500", "1500"), ("1.500.1001","15001001"),
                              ("2-501-0000","25010000"), ("5000000",""), ("1500x",""),
                              (None,""), ("01",""), ("91","")]:
            self.assertEqual(codigo_msc(raw), esperado)
        self.assertEqual(codigo_msc("5010000", 2), "25010000")
        self.assertEqual(codigo_msc("1500", 2), "")
        for raw, esperado in [("001","01"), ("1","01"), ("091","91"), ("100",""),
                              ("101",""), ("102",""), ("1500","")]:
            self.assertEqual(codigo(raw,"ds_fonte_recurso"),esperado)

    def test_grupo_stn_e_complementos(self):
        df = base()
        tabela = pd.concat([df.assign(fonte=k) for k in
                            ("1.500.1001","15001002","2500","1501","25010000","1759")])
        self.assertEqual(m.recortar(tabela,P,"Prefeitura",True), {})
        self.assertEqual(m.recortar(tabela,P,"Consolidado",True)["disp"],500)
        for codigo, esperado in [("1.500",200), ("1.500.1001",100), ("25000000",None)]:
            p = dict(P,filtro_fonte=("Fonte STN",codigo))
            self.assertEqual(m.recortar(tabela,p,"Consolidado",False).get("disp"),esperado)
        self.assertEqual(m.recortar(df.assign(fonte="01"),P,"Consolidado",True),{})

    def test_sem_rp_na_fonte_nao_gera_zero(self):
        df = base()
        df.loc[df.grupo=="rp","fonte"]="1759"
        d = m.recortar(df,P,"Consolidado",True)
        self.assertNotIn("rp", d)
        self.assertIsNone(l.calcular(10,d)["atual"])

    def test_fr_alternativa_e_conflitos(self):
        from fontes_recurso import fonte_msc, normalizar
        self.assertEqual(fonte_msc(dict(Tipo3="FR",IC3="1.500.0000")), "15000000")
        self.assertEqual(fonte_msc(dict(FR=1500.0)), "1500")
        self.assertEqual(fonte_msc(dict(fonte_recursos="1500",fr="2500")), "")
        self.assertEqual(fonte_msc(dict(fonte="091")), "")
        df = pd.DataFrame({"FR":["091","101","1"]})
        normalizar(df)
        self.assertEqual(list(df.ds_fonte_recurso_codigo),["91","","01"])

    def test_despesa_gerencial_sem_duplicacao(self):
        import roteiro_vs as rv
        df = base()
        df = pd.concat([df, df.assign(fonte="1750"), df.assign(fonte="1799"),
                        df.assign(poder="20231")], ignore_index=True)
        p = dict(P, orgao="Prefeitura Municipal de Araçoiaba da Serra")
        with patch.object(m,"carregar",return_value=(df,10,"")):
            grupos = m.despesas_estimadas(p)
            self.assertEqual(grupos["Est. 01"],[None,67,50,40])
            self.assertEqual(grupos["Sem mapa"],[None,134,100,80])
            self.assertEqual(m.recortar(df,p,"Prefeitura",True)["emp"],67)
            with patch.object(rv.an,"por_grupo",return_value=([],[])):
                q = rv.fonte(p,{})
                self.assertIn(m.ALERTA,q[3])
                self.assertEqual(q[2][-1][2:],["201,00","150,00","120,00"])
            self.assertEqual(rv.fonte(p,{"01":[10,9,8,7]})[2][0][0],"01")
            self.assertEqual(m.despesas_estimadas(dict(p,fim=11)), {})

    def test_tesouro_unificado_preserva_receita_local(self):
        p = dict(P, mun_nome="Araçoiaba da Serra")
        d = dict(inc=0,rec=15)
        with patch.object(m,"conferir_fontes",return_value=[]):
            notas, est = m.completar(p,"Prefeitura",True,d,{},(base(),10,""))
            self.assertTrue(est)
            self.assertEqual(d["rec"],15)
            self.assertIn(m.ALERTA,notas)
            manual = dict(rec=15)
            _, est = m.completar(p,"Prefeitura",True,manual,manual.copy(),(base(),10,""))
            self.assertTrue(est)
            self.assertEqual((manual["rec"], manual["disp"]),(15,100))

class CortesMSC(unittest.TestCase):
    def motor(self,fonte="1500"):
        meses = ["2025-12-31","01/10/2026","12/2026"]
        a = pd.DataFrame([(mes, conta, fonte, v) for mes in meses for conta,v in
                          [("111110000",0),("111310000",100),("632100000",5),("632200000",400)]],
                         columns=["competencia","conta_contabil","fonte_recurso","valor"])
        b = pd.DataFrame([(mes,fonte,200,120,100,90) for mes in meses],
                         columns=["competencia","fonte_recurso","dotacao_atualizada","empenhado","liquidado","pago"])
        return l.MotorApuracaoVSCon(a,b)

    def test_dezembro_real_ou_simulado(self):
        motor=self.motor("1.500.0000")
        dez=motor.gerar_quadro_liquidez(2026,12)
        for c in dez:
            self.assertEqual(dez[c]["liquidez_do_periodo"],65)
            self.assertEqual(dez[c]["liquidez_projetada_media"],65)
            self.assertEqual(dez[c]["liquidez_projetada_saldo_dotacao"],65)
            self.assertEqual(dez[c]["novos_empenhos_media"],0)
        out=motor.gerar_quadro_liquidez(2026,10)
        self.assertEqual(out.iloc[:,1]["liquidez_projetada_media"],41)
        self.assertEqual(out.iloc[:,1]["liquidez_projetada_saldo_dotacao"],-15)

    def test_sem_mistura_e_saldo_zero(self):
        motor=self.motor("01")
        motor.msc.loc[motor.msc.conta_contabil.str.startswith("111"),"valor"]=0
        self.assertEqual(motor.gerar_quadro_liquidez(2026,12)["Tesouro (01 + 91)"]["status_diagnostico"],"OK")
        motor.msc=motor.msc.iloc[:-2]
        q=motor.gerar_quadro_liquidez(2026,12)
        self.assertEqual(q.iloc[0,0],200)
        self.assertEqual(q.loc["competencia_usada"].iloc[1],"10/2026")
        self.assertTrue(pd.isna(q.loc["liquidez_projetada_media"].iloc[1]))
        self.assertIn(m.ALERTA,q.loc["status_diagnostico"].iloc[0])

    def test_isolamento_ente(self):
        motor=self.motor()
        motor.msc["ibge"]="3502903"
        motor.orcamento["ibge"]="3510302"
        with self.assertLogs(m.LOG):
            q=motor.gerar_quadro_liquidez(2026,12)
        self.assertTrue(q.loc["liquidez_do_periodo"].isna().all())

    def test_quadro_dezembro_sem_fechamento(self):
        df=base()
        df=pd.concat([df,df.assign(fonte="1501")])
        with patch.object(m,"carregar",return_value=(df,10,"")):
            q=l.montar(dict(P,fim=12),[],[("Consolidado","",{}),("Consolidado","01 + 91",{})])
        self.assertEqual(len(q),2)
        self.assertIn("10/2026",q[1][1][2])
        self.assertIn("Tesouro estimado (01 + 91)",q[1][1][2])
        self.assertIn("1501 + 2501",q[1][3])
        self.assertEqual(q[1][2][-1][1:],["130,00","130,00"])
        self.assertIn(m.ALERTA,q[1][3])

    def test_reserva_apos_timeout(self):
        df=base()
        with patch.object(m.st,"session_state",{}), patch.object(m.db,"consulta",side_effect=TimeoutError()), patch.object(
                m.db,"carregar_lote",return_value={(10,m.TIPO):df}) as ler, self.assertLogs(m.LOG):
            foto,mes,aviso=m.carregar(dict(P,fim=12))
        ler.assert_called_once_with("3502903",2026,1,11,(m.TIPO,))
        self.assertIs(foto,df)
        self.assertEqual(mes,10)
        self.assertIn(m.ALERTA,aviso)

class IntegracaoTesouro(unittest.TestCase):
    def test_formatos_tesouro(self):
        import fontes_recurso as fr
        for codigo in (1,1.0,"01","091","91","011100000","91.110.0000","1.500","2.501",
                       "15001001","2500000","1.501.0000",2501.0):
            self.assertTrue(fr.tesouro(codigo),codigo)
        for codigo in ("02","100","101","1750","1751","1701","1509",None,float("nan")):
            self.assertFalse(fr.tesouro(codigo),codigo)

    def test_receita_despesa_e_prioridade_local(self):
        import cenarios,orcamento
        p=dict(P,quadros={})
        for k in ("rec","des"):
            df=pd.DataFrame({"Fonte de recurso":["01","91","","02","011100000"],
                             "Fonte STN":["1500","","1.501","1500",""]})
            for c in orcamento.CAMPOS[k]:
                df[c]=[100,200,300,5000,400]
            p["quadros"][k]=df
        v=cenarios.importados(p,True)
        self.assertEqual([v[i] for i in (0,1,3,4,5,6)],[10]*6)

    def test_receita_liquida_e_caixa(self):
        import cenarios
        df=base()
        rec=df.iloc[:1].assign(grupo="arrecadada",centavos=9000)
        zero=rec.assign(fonte="",centavos=0)
        matriz=pd.concat([df,rec,zero,df.assign(fonte="2501"),df.assign(fonte="1750")])
        with patch.object(m,"carregar",return_value=(matriz,10,"")):
            v=cenarios.tesouro_msc(P)
            self.assertEqual((v[1],v[4],v[8],v[9]),(90,134,200,16))
            q=l.montar(P,[],[("Consolidado","",{}),("Consolidado","01 + 91",{})])
            self.assertEqual(q[2][2][1][2],"18,00")
            self.assertEqual(q[1][2][-1][2],"130,00")
            self.assertEqual(q[2][2][-1][2],"121,20")
        matriz.loc[matriz.fonte.eq(""),"centavos"]=99
        d=m.recortar(matriz,P,"Consolidado",True)
        self.assertNotIn("arrecadada",d)
        self.assertEqual(d["disp"],200)

    def test_contas_receita_sem_dupla_contagem(self):
        caixa=resposta(1,[("111110100",80,"D")])
        orc=resposta(6,[("621100000",12,"C"),("621200000",70,"C"),
                        ("621300000",10,"D"),("622130400",15,"C")])
        with patch.object(m.requests,"get",side_effect=[caixa,orc]):
            df=m.obter("3502903",2026,10)
        self.assertEqual(m.recortar(df,P,"Consolidado",True)["arrecadada"],60)

    def test_corte_anterior_so_tesouro(self):
        atual=base().assign(fonte="1700")
        anterior=base().assign(mes=9)
        with patch.object(m,"carregar",side_effect=[(atual,10,""),(anterior,9,"")]):
            q=l.montar(P,[],[("Consolidado","",{}),("Consolidado","01 + 91",{})])
        self.assertIn("09/2026",q[1][1][2])
        self.assertNotIn("09/2026",q[1][1][1])
        self.assertEqual(q[1][2][-1][2],"65,00")
        self.assertEqual(q[2][2][-1][2],"—")

    def test_liquidez_parcial_visivel(self):
        df=base()
        df.loc[df.grupo=="rp","fonte"]="1700"
        with patch.object(m,"carregar",return_value=(df,10,"")):
            q=l.montar(P,[],[("Consolidado","",{}),("Consolidado","01 + 91",{})])
        self.assertEqual(q[1][2][1][2],"—")
        self.assertEqual(q[1][2][-1][2],"73,00")
        self.assertIn("parcial",q[1][1][2])
        self.assertIn(m.ALERTA,q[1][3])


class PadraoTesouroTest(unittest.TestCase):
    def test_normalizacao_por_exercicio(self):
        from normalizador_tesouro import normalizar_fonte_01_91
        casos = {
            "01": [1.0, "01 - TESOURO", "011100000", "1500", "1.500.1001", "1501", 15010000.0],
            "91": ["091", "91.110.0000", "2500", "2.500.0000", 2501.0, "25010000"],
            "OUTRAS": [None, pd.NA, "", "1750", "1751", "1540", "1600", "1500x", -1, "101"],
        }
        for esperado, valores in casos.items():
            for valor in valores:
                with self.subTest(valor=valor):
                    self.assertEqual(normalizar_fonte_01_91(valor), esperado)

    def test_base_original_e_coluna_ausente(self):
        from normalizador_tesouro import aplicar_padrao_tesouro
        df = pd.DataFrame({"FR": ["1501", "2501", "1751", None]}, index=[7, 5, 9, 3])
        copia = df.copy()
        saida = aplicar_padrao_tesouro(df, "FR")
        pd.testing.assert_frame_equal(copia, df)
        self.assertEqual(saida.fonte_padronizada.tolist(), ["01", "91", "OUTRAS", "OUTRAS"])
        self.assertEqual(saida.is_tesouro_01_91.tolist(), [True, True, False, False])
        self.assertFalse(aplicar_padrao_tesouro(df).is_tesouro_01_91.any())
