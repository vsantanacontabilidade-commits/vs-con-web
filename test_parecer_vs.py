import io, unittest
from unittest.mock import patch
import pandas as pd
import docx
import pypdfium2 as pdf
import consultoria, gerencial as g, matriz, parecer_vs as vs, tcesp, cenarios
import test_matriz, test_projecao_fontes

class ParecerVS(unittest.TestCase):
    def setUp(self):
        obj=test_matriz.Matriz()
        obj.setUp()
        self.p=dict(obj.p,ibge="3552205",mun_nome="Sorocaba",orgao="Câmara Municipal de Sorocaba")
        for df in self.p["matriz"].values():
            df["ibge"]="3552205"
            df.loc[df.grupo=="des","poder"]="20231"

    def test_legislativo_independente(self):
        d=pd.DataFrame([["RGF-Anexo 01","ReceitaCorrenteLiquidaAjustada","Valor",100],
                       ["RGF-Anexo 01","DespesaComPessoalTotal","Valor",4]],
                       columns=["anexo","cod_conta","coluna","valor"])
        with patch("fiscal.consultar_oficial",side_effect=lambda i,a,m,k,f:d if k=='L' and f=='S' else pd.DataFrame()) as call:
            r,e,ref,l=g.consultar('3552205',2026,5,legislativo=True)
            self.assertEqual(ref,'06/2026')
            self.assertTrue(all(x.args[3]=="L" for x in call.call_args_list))
            q=g.quadros(r,e,5,ref,{},2026,l)
            self.assertIn("4,00%",str(q[1][0]))

    def test_camara_sem_tce(self):
        for filtro in [None,("Fonte STN","1.500")]:
            p=self.p.copy()
            if filtro: p["filtro_fonte"]=filtro
            p=matriz.selecao(p)
            v,m,*_=g.recortar(p)
            self.assertEqual(v["Empenhada"],80)
            self.assertEqual(m["Paga"],10)
            self.assertNotIn("Receita arrecadada",v)
            self.assertIn("D2",str(g.analise_recorte(p)))
            self.assertNotIn("R2 •",str(g.analise_recorte(p)))
        p=matriz.selecao(dict(self.p,filtro_fonte=("Fonte de recurso","01")))
        self.assertNotIn("quadros",p)

    def test_municipal_sem_rreo(self):
        p=self.p.copy()
        del p["orgao"]
        s=g.complementar_saldos(p,{})
        self.assertEqual(s["Total - Arrecadada"],18)
        self.assertEqual(s["Empenhos líquidos"],80)
        self.assertEqual(g.complementar_saldos(self.p,{}),{})

    def test_municipio_incompativel(self):
        self.assertIsNone(matriz.recorte(dict(self.p,ibge="3502903"),2))

    def test_cobertura(self):
        for nome,info in vs.MUNICIPIOS.items():
            p=dict(self.p,mun_nome=nome,ibge=info["ibge"],fim=10,orgao="Prefeitura")
            a=vs.localizar(p,lambda m:{})
            self.assertEqual({k[0] for k in a if k[3]=="V"},{2,6,8,10})
            self.assertEqual(vs.localizar(dict(p,ano=2025),lambda m:{}),{})

    def test_dezembro(self):
        obj=test_projecao_fontes.Projecoes()
        obj.setUp()
        for k in ("prec","pdes"):
            tabela=cenarios.relatorio(dict(obj.p,fim=12),k)[2][0][1]
            self.assertEqual(len(tabela),1)
            self.assertEqual(tabela.iloc[0,3],"0,00")

    def test_ocorrencias(self):
        p=dict(self.p,fim=10,orgao="Prefeitura")
        dados=vs.localizar(p,lambda m:{})
        self.assertEqual(len(dados),4)
        self.assertFalse(vs.localizar(self.p,lambda m:{}))
        arq=(";".join(vs.CAMPOS)+"\n3552205;2026;10;Prefeitura;3581/989/26;V;Resolvido;Baixa teste\n3552205;2026;8;Prefeitura;3581/989/26;V;Pendente;Ofício teste\n3502903;2026;8;Prefeitura;999;V;Pendente;Outro\n").encode()
        resultado=vs.conciliar(p,dados,arq)
        self.assertEqual(len(resultado),3)
        self.assertEqual(sum(v[0]=="Pendente" for v in resultado.values()),1)
        self.assertEqual(vs.conciliar(self.p,{},arq),{})
        self.assertEqual(vs.linhas_oficiais("ALERTA AOS PREFEITOS 531 3581/989/26 Sorocaba NOME TESTE V 532"),{"3552205":["V"]})

    def test_word_pdf(self):
        p=matriz.selecao(dict(self.p,filtro_fonte=("Fonte STN","1.500")))
        paginas=g.analise_recorte(p)
        titulos=['Execução']
        with patch('consultoria.comparativo',return_value=consultoria.comparar(2026,{},{},"",True)):
            consultoria.incluir(p,paginas,titulos)
        word=docx.Document(io.BytesIO(vs.word("Sorocaba",paginas[-1])))
        text=" ".join(r.text for r in word.paragraphs)
        data=g.pdf("Sorocaba",2026,1,[paginas[-1]],recorte=p,secoes=titulos[-1:])
        with pdf.PdfDocument(data) as f:
            content=" ".join(page.get_textpage().get_text_bounded() for page in f)
        for s in (text,content):
            for item in ("Sorocaba","Câmara","1.500","80,00","Recomendações","VS SANTANA"):
                self.assertIn(item,s)
            self.assertNotIn("Araçoiaba",s)
            self.assertNotIn("FUNDEB",s)
