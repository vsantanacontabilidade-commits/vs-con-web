"""VS Con Web — Plataforma de Inteligência Contábil e Gestão Fiscal Municipal."""

from __future__ import annotations

import base64
import io
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd
import requests
import streamlit as st
from defusedxml import ElementTree as ET

import acesso as auth
import audesp
import cenarios
import coleta
import dados_abertos as abertos
import fiscal as f
from municipios import MUNICIPIOS
import atualizacao
import base_fiscal as db
import gerencial
import matriz
import consultoria
import assinaturas
import analises as an
import fontes_recurso as fr
import historico
import lote
import mdf_pdf
import orcamento
import previa
import tcesp
from complementos import importar, modelo
from impressao import mes, numero, periodo
from marca import LOGO, marcar_planilha
from planilha import arquivo

st.set_page_config(
    page_title="VS Con — Inteligência Contábil e Gestão Fiscal",
    page_icon=str(LOGO),
    layout="wide",
    initial_sidebar_state="expanded",
)

BASE_DIR = Path(__file__).resolve().parent
# Uma sessão em execução pode conservar referências ao cadastro anterior.
# Atualize os objetos compartilhados sem desfazer os vínculos existentes.
if len(MUNICIPIOS) < 644:
    import json
    cadastro_sp = json.loads((BASE_DIR / "cidades_sp.json").read_text(encoding="utf-8"))
    MUNICIPIOS.update({nome:dict(ibge=ibge,slug=slug,audesp=siafi.lstrip("0"))
                       for nome,ibge,slug,siafi in cadastro_sp})
if len(db.CIDADES) != len(MUNICIPIOS):
    db.CIDADES.update({m["ibge"]:(nome,m["slug"]) for nome,m in MUNICIPIOS.items()})

st.html(BASE_DIR / "portugues.html", unsafe_allow_javascript=True)

LOGO_HTML = (
    '<img src="data:image/png;base64,'
    + base64.b64encode(LOGO.read_bytes()).decode("ascii")
    + '" alt="VS Santana Contabilidade" style="width:clamp(64px,9vw,108px);height:auto;filter:grayscale(1) contrast(350%);mix-blend-mode:screen;flex-shrink:0">'
)
SICONFI_BASE = "https://apidatalake.tesouro.gov.br/ords/siconfi/tt"

HEADERS = {"User-Agent": "Mozilla/5.0 VS-Con-Web/8.0"}

BIMESTRES_LABEL = {
    1: "1º Bimestre (Jan–Fev)",
    2: "2º Bimestre (Mar–Abr)",
    3: "3º Bimestre (Mai–Jun)",
    4: "4º Bimestre (Jul–Ago)",
    5: "5º Bimestre (Set–Out)",
    6: "6º Bimestre (Nov–Dez)",
}

MAPA_COLUNAS_TCE = {
    "orgao": "Órgão",
    "mes": "Mês",
    "evento": "Evento",
    "nr_empenho": "Nº Empenho",
    "id_fornecedor": "CPF/CNPJ",
    "nm_fornecedor": "Fornecedor / Credor",
    "dt_emissao_despesa": "Data Emissão",
    "vl_despesa": "Valor (R$)",
    "vl_arrecadacao": "Arrecadação (R$)",
    "competencia": "Competência",
}


def formatar_tabela_tce(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.drop(columns=["centavos"], errors="ignore").copy()
    for col in tcesp.TIPOS.values():
        if col in out:
            out[col] = df.centavos.map(lambda v: numero(v / 100))
    return out.rename(
        columns={
            **MAPA_COLUNAS_TCE,
            "ds_fonte_recurso": "Fonte",
            "ds_cd_aplicacao_fixo": "Aplicação",
            "ds_alinea": "Alínea",
            "ds_subalinea": "Subalínea",
        }
    )


def conjuntos(p, aberto=False):
    with st.expander("Movimentos • CSV, Excel, JSON ou ZIP", expanded=aberto):
        st.link_button("Abrir catálogo oficial", abertos.CATALOGO)
        st.caption(
            "Use dados com município, ano e mês. A importação preserva os meses já preenchidos. Para a base de despesas de todos os municípios, envie um recorte municipal com todos os registros dos meses desejados."
        )
        tipo = st.selectbox(
            "Base aberta",
            ["receitas", "despesas", "rcl"],
            format_func={
                "receitas": "Receitas",
                "despesas": "Despesas",
                "rcl": "Receita Corrente Líquida mensal",
            }.get,
        )
        if tipo == "despesas":
            st.info(
                "O arquivo anual de todos os municípios ultrapassa o limite de envio de 75 MB. Use o recorte municipal ou consulte a API mensal."
            )
        arq = st.file_uploader(
            "Movimentos municipais • informe município, ano e mês em cada linha",
            type=["zip", "csv", "xlsx", "json"],
            max_upload_size=75,
            key=f"base_{p['ibge']}_{p['ano']}_{p['bimestre']}_{tipo}",
        )
        substituir = False
        if tipo != "rcl":
            st.caption(
                "Para filtrar por fonte, informe o código local na coluna fonte_recurso (01, 02, 05 etc.)."
            )
            if arq is not None:
                substituir = st.checkbox(
                    "Substituir os meses já carregados pelos dados deste arquivo completo",
                    key="substituir_" + tipo,
                )
        importar = arq is not None and st.button("Importar base selecionada")
        buscar = tipo != "despesas" and st.button(
            "Buscar RCL mensal no TCE-SP"
            if tipo == "rcl"
            else f"Buscar receitas de {p['ano']} no TCE-SP"
        )
        if importar or buscar:
            try:
                with st.spinner("Filtrando município e competência…"):
                    data = (
                        arq.getvalue()
                        if importar
                        else abertos.baixar(
                            "rcl_completo.zip"
                            if tipo == "rcl"
                            else f"receitas-{p['ano']}.zip"
                        )
                    )
                    resultado = abertos.ler_base(
                        data, tipo, p, substituir=substituir and importar
                    )
                if tipo == "rcl":
                    p["rcl_tce"] = resultado
                    p["rcl_origem"] = (
                        "Arquivo enviado pelo usuário"
                        if importar
                        else "TCE-SP • Base aberta"
                    )
                else:
                    if importar:
                        for chave, msg in resultado["status"].items():
                            if (
                                (
                                    substituir
                                    or chave not in p["tcesp"].get("partes", {})
                                )
                                and chave[1] == tipo
                                and msg.startswith(("CSV", "Excel", "JSON"))
                            ):
                                resultado["status"][chave] = "Importado • " + msg
                    p["tcesp"] = resultado
                    p["preferida"] = "TCE-SP"
                st.session_state.aviso_importacao = "Base carregada. A situação mensal e os relatórios foram atualizados."
                st.rerun()
            except requests.RequestException:
                st.warning(
                    "Arquivo indisponível no portal para esta consulta. Verifique o exercício no catálogo e tente importar o CSV."
                )
            except Exception as exc:
                st.error(
                    str(exc)
                    if isinstance(exc, ValueError)
                    and str(exc).startswith(
                        (
                            "Envie",
                            "Cabeçalho",
                            "Não há",
                            "As competências",
                            "Mais de uma",
                            "Use um recorte",
                            "Use uma aba",
                        )
                    )
                    else "Arquivo incompatível. Confira o cabeçalho, o mês e os valores."
                )
        if "rcl_tce" in p:
            st.caption(
                "RCL mensal • "
                + p["rcl_origem"]
                + ". Confira a entrega dos balancetes de todos os órgãos."
            )
            st.dataframe(p["rcl_tce"], hide_index=True)
        st.link_button("Dívida ativa • arquivos históricos do TCE-SP", abertos.CATALOGO)


def pdf_auditado_anual(nome, ibge, ano, grupo):
    import hashlib
    import json
    import logging

    if ano > 2026 or ano >= datetime.now().year:
        st.info("Selecione um exercício encerrado até 2026 para gerar o PDF auditado.")
        return

    st.caption(f"{nome} · Janeiro a dezembro de {ano} · Todas as fontes de recurso")
    orgao = ""
    frequencias = {}
    arquivo_emendas = None
    if grupo == "Consolidado":
        for poder, coluna in zip(("Executivo", "Legislativo"), st.columns(2)):
            freq = coluna.selectbox(
                f"RGF do {poder}", ["Não informado", "Quadrimestral", "Semestral"],
                key=f"aud_{ibge}_{ano}_{poder}",
            )
            if freq != "Não informado":
                frequencias[poder[0]] = freq[0]
        arquivo_emendas = st.file_uploader(
            "Emendas · Modelo XLSX do VS Con (opcional)", type=["xlsx"],
            key=f"aud_emendas_{ibge}_{ano}",
        )
        st.caption("Sem a periodicidade do RGF ou a planilha de emendas, os respectivos demonstrativos ficam pendentes.")
    else:
        orgao = st.text_input(
            "Nome oficial exato do órgão no TCE-SP", max_chars=240,
            key=f"aud_orgao_{ibge}_{ano}_{grupo}",
        ).strip()
        if not orgao:
            return
        if grupo != "Isolado por nome" and tcesp.categoria(orgao) != grupo:
            st.warning("Confira a categoria ou selecione “Isolado por nome” para usar o nome oficial.")
            return

    if not st.button("Gerar PDF auditado", type="primary"):
        return

    log = logging.getLogger(__name__)
    contexto = (ibge, ano, orgao or "Consolidado")
    try:
        from auditoria_competencias import Escopo
        import relatorios_auditados as auditoria

        escopo = Escopo(ibge, ano, orgao)
        planilha = None
        if arquivo_emendas is not None:
            try:
                planilha = arquivo_emendas.getvalue()
            except Exception as exc:
                log.warning("Leitura de emendas escopo=%r erro=%s", contexto, type(exc).__name__)
        with st.spinner("Consultando competências e gerando o PDF auditado…"):
            pdf, manifesto = auditoria.gerar(
                escopo, periodicidades=frequencias,
                planilha=planilha,
            )
        if (manifesto["ibge"], manifesto["ano"], manifesto["orgao"]) != (ibge, ano, orgao):
            raise ValueError("Escopo divergente")
        if hashlib.sha256(pdf).hexdigest() != manifesto["sha256"]:
            raise ValueError("PDF divergente do manifesto")

        lacunas = [a for a in manifesto["auditorias"] if a["ausentes"]]
        itens = manifesto["relatorios"]
        titulo_emendas = f.REL["emendas"].replace("•", "-").replace("·", "-")
        emendas_pendentes = arquivo_emendas is not None and any(
            i["relatorio"] == titulo_emendas and i["situacao"] != "Gerado"
            for i in itens
        )
        if lacunas or emendas_pendentes:
            aviso = "DADO PARCIAL / PENDÊNCIA DE FONTE EXTERNA"
            log.warning("%s escopo=%r competências=%s", aviso, contexto,
                        [a["ausentes"] for a in lacunas])
            st.warning(aviso + " · Potencial Cliente — pendência a verificar.")
            capa = auditoria.pagina(f"VS Con - {nome} - {contexto[2]} - {ano}", [
                aviso, "POTENCIAL CLIENTE - Pendência a verificar",
                "A pendência não comprova falta de envio. Consulte as competências e os documentos no resumo da auditoria.",
            ])
            pdf = auditoria.unir([capa, pdf])
            manifesto["sha256"] = hashlib.sha256(pdf).hexdigest()

        gerados = sum(i["situacao"] == "Gerado" for i in itens)
        if not gerados:
            st.warning("Somente a auditoria está disponível. Nenhum demonstrativo financeiro foi gerado.")
        elif manifesto["parcial"]:
            st.warning(f"Emissão parcial. {gerados} de {len(itens)} demonstrativos gerados.")
        else:
            st.success(f"Emissão concluída. {gerados} demonstrativos gerados.")
        base = f"VS_Auditado_{ibge}_{ano}_{manifesto['sha256'][:10]}"
        st.download_button("Baixar PDF auditado", pdf, base + ".pdf", "application/pdf", on_click="ignore")
        st.download_button(
            "Baixar manifesto da auditoria", json.dumps(manifesto, ensure_ascii=False, indent=2).encode(),
            base + ".json", "application/json", on_click="ignore",
        )
    except Exception as exc:
        log.error("Emissão auditada escopo=%r erro=%s", contexto, type(exc).__name__, exc_info=True)
        st.error("Falha técnica na emissão auditada. Tente novamente ou consulte o registro de erros.")


def acao_pdf():
    return "Visualizar" if st.toggle("Visualizar PDF") else "Consulta"


def comunidade(nome, ibge):
    st.subheader("Transparência SP • Última competência publicada")
    st.caption(
        "Fonte comunitária baseada nos dados do TCE-SP. Os totais podem ter abrangência diferente do balancete municipal. Consulte a fonte oficial para conferência."
    )
    st.markdown(
        "[Consultar metodologia e indicadores](https://transparenciasp.com.br/portal/)"
    )
    if st.button("Atualizar indicadores"):
        abertos.cidades.clear()
    try:
        with st.spinner("Consultando o Transparência SP…"):
            ano, m, vals = abertos.referencia(
                abertos.cidades(), MUNICIPIOS[nome]["slug"]
            )
    except Exception:
        st.warning(
            "Não foi possível confirmar os dados desta cidade. Tente atualizar os indicadores ou escolha Consultas oficiais."
        )
        return
    st.write(f"**{nome} • Janeiro a {tcesp.MESES[m - 1]} de {ano}**")
    p = dict(
        ano=ano,
        mes=m,
        mun_nome=nome,
        ibge=ibge,
        independente=True,
        local={"mes": m, "origem": "Transparência SP / transparenciasp.com.br"},
    )
    opcoes = {
        "aud": "Resumo da execução mensal",
        "rec": "Execução da Receita",
        "des": "Execução da Despesa",
    }
    marcados = lote.selecionar(opcoes, "comunidade")
    if marcados is not None:
        lote.emitir(p, marcados, comunidade=vals)
        return
    k = st.selectbox("Selecione o relatório", list(opcoes), format_func=opcoes.get)
    r = abertos.quadro(vals, k)
    if not r[2]:
        st.info("Indicadores indisponíveis para este relatório.")
        return
    tabela = r[2][0][1].copy()
    tabela["Valor (R$)"] = tabela["Valor (R$)"].map(numero)
    st.dataframe(tabela, hide_index=True, width="stretch")
    st.caption(r[1])
    acao = acao_pdf()
    previa.opcoes(p, k, r, f"VS_{ibge}_{ano}_M{m:02d}_TransparenciaSP_{k}.pdf", acao)


def cobertura(p):
    t = p["tcesp"]
    meses = tcesp.intervalo(p)
    total = len(meses)
    slug = MUNICIPIOS[p["mun_nome"]]["slug"]
    st.subheader("TCE-SP • Execução municipal")
    partes = t.get("partes", {})
    contagem = {tipo: sum((m, tipo) in partes for m in meses) for tipo in tcesp.TIPOS}
    st.write(
        " · ".join(
            f"{k.capitalize()} — {n} de {total} meses com dados"
            for k, n in contagem.items()
        )
    )
    falta = any(n < total for n in contagem.values())
    if any(
        msg.startswith("Consulta anterior")
        for (m, _), msg in t.get("status", {}).items()
        if m in meses
    ):
        st.warning(
            "Alguns meses não puderam ser atualizados. Os valores da consulta anterior estão identificados na tabela."
        )
    if falta:
        st.warning(
            "Há competências sem retorno do TCE-SP. Consulte a situação abaixo. Os dados do Siconfi permanecem separados."
        )
    with st.expander("Situação por mês e acesso ao portal", expanded=False):
        st.dataframe(tcesp.situacao(p), hide_index=True, width="stretch")
        movimentos = historico.movimentos(p)
        if len(movimentos.columns) > 1:
            st.caption(
                "Movimentos por competência do município • o traço indica ausência de valor. Os estágios da despesa são separados."
            )
            st.dataframe(
                movimentos[
                    movimentos["Competência"].isin(
                        [f"{m:02d}/{p['ano']}" for m in meses]
                    )
                ],
                hide_index=True,
                width="stretch",
            )
        for tipo in tcesp.TIPOS:
            st.link_button(
                f"Abrir {tipo} no TCE-SP",
                f"{tcesp.BASE}/municipio/{slug}/{p['ano']}/{tipo}",
            )
    if falta:
        with st.expander(
            "Importar resposta do portal se a consulta estiver indisponível"
        ):
            faltantes = [
                (m, tipo)
                for m in meses
                for tipo in tcesp.TIPOS
                if (m, tipo) not in partes
            ]
            m, tipo = st.selectbox(
                "Consulta mensal",
                faltantes,
                format_func=lambda j: f"{j[1].capitalize()} • {j[0]:02d}/{p['ano']}",
            )
            url = f"{tcesp.BASE}/api/json/{tipo}/{slug}/{p['ano']}/{m}"
            st.link_button("Abrir dados do mês no portal", url)
            st.caption(
                "Salve o JSON do link acima. Confirme o município e o exercício antes de importar. A resposta do portal pode omitir esses campos."
            )
            key = f"{slug}_{p['ano']}_{m}_{tipo}"
            arq = st.file_uploader(
                "Resposta do TCE-SP",
                type=["json", "xml"],
                key="resposta" + key,
                max_upload_size=35,
            )
            if arq and st.button(
                f"Importar {tipo} de {p['mun_nome']} • {m:02d}/{p['ano']}"
            ):
                try:
                    df = tcesp.decodificar(arq.getvalue(), tipo, p["ano"], m)
                    if df.empty:
                        raise ValueError()
                except Exception:
                    st.error("Confira o formato, o tipo e o mês do arquivo.")
                else:
                    t.setdefault("partes", {})[(m, tipo)] = df
                    t.setdefault("status", {})[
                        (m, tipo)
                    ] = f"Importado • {len(df)} registros"
                    p["tcesp"] = tcesp.montar(t["partes"], t["status"], meses[-1])
                    p["preferida"] = "TCE-SP"
                    st.rerun()
    if falta and "busca_portal" not in st.session_state:
        st.caption(
            "Os meses sem dados ficam fora dos totais. Importe os movimentos em CSV ou Excel ou consulte novamente em Consultas oficiais."
        )


@st.cache_data(ttl=3600, show_spinner=False)
def buscar_ipca_12m() -> Optional[float]:
    try:
        r = requests.get(
            "https://api.bcb.gov.br/dados/serie/bcdata.sgs.13522/dados/ultimos/1?formato=json",
            timeout=15,
        )
        if r.status_code == 200 and r.json():
            return float(r.json()[-1]["valor"])
    except Exception:
        pass
    return None


def regra_ipca_confiatta(ipca: Optional[float]) -> Optional[float]:
    if ipca is None:
        return None
    return 1.5 if ipca < 1.5 else (3.0 if ipca <= 4.5 else 4.5)


def ler_xml_audesp(conteudo_bytes: bytes, nome_arquivo: str) -> pd.DataFrame:
    linhas = []
    try:
        root = ET.fromstring(conteudo_bytes)
        for elem in root.iter():
            filhos = list(elem)
            if filhos and any(f.text and f.text.strip() for f in filhos):
                reg = {"arquivo": nome_arquivo, "bloco": elem.tag.split("}")[-1]}
                for filho in filhos:
                    if (filho.text or "").strip():
                        reg[filho.tag.split("}")[-1]] = filho.text.strip()
                if len(reg) >= 3:
                    linhas.append(reg)
    except Exception:
        st.error("Não foi possível ler o XML. Confira o formato do arquivo.")
    return pd.DataFrame(linhas)


def gerar_excel_bytes(pack: dict) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame(
            {
                "Município": [pack["mun_nome"]],
                "Exercício": [pack["ano"]],
                "Abrangência": [pack.get("orgao") or "Consolidado"],
                "Período": [
                    periodo(pack, "rgf" if pack["freq"] in ("Q", "S") else "rec")
                ],
            }
        ).to_excel(writer, sheet_name="Referência", index=False)
        marcar_planilha(writer.sheets["Referência"], "E1")
        for idx, x in enumerate(pack.get("locais", {}).values(), 1):
            tabela = comparativo(pack, x)[2][0][1].copy()
            tabela.insert(0, "Origem", audesp.descricao(x))
            tabela.to_excel(writer, sheet_name=f"Execução {idx}", index=False)
        for nome, df in (
            ("SICONFI_RREO", pack["df_rreo"]),
            ("SICONFI_RGF_Executivo", pack["df_rgf_e"]),
            ("SICONFI_RGF_Legislativo", pack["df_rgf_l"]),
            ("RCL_mensal", pack.get("rcl_tce", pd.DataFrame())),
            (
                "Cobertura_TCE",
                tcesp.situacao(pack) if pack["freq"] == "B" else pd.DataFrame(),
            ),
            ("TCESP_Despesas", tcesp.movimentos(pack, "despesas")),
            ("TCESP_Receitas", tcesp.movimentos(pack, "receitas")),
        ):
            if not df.empty:
                df.drop(columns=["centavos"], errors="ignore").to_excel(
                    writer, sheet_name=nome, index=False
                )
    buf.seek(0)
    return buf.getvalue()


st.markdown(
    """
    <style>
      #MainMenu, footer, [data-testid="stToolbarActions"] { visibility: hidden; height: 0; }
      .stApp { background: #F1F5F9; }
      [data-testid="stSidebar"] { background: #112D49 !important; }
      [data-testid="stSidebar"] * { color: #E2E8F0 !important; }
      [data-testid="stSidebar"] [data-testid="stImage"] { background: #FFF; padding: 10px; border-radius: 12px; }
      div.stButton > button[kind="primary"], div.stFormSubmitButton > button[kind="primary"] {
        background: #144569 !important; color: #FFF !important; border: none !important;
      }
      .vs-cabecalho {
        background: #112D49;
        color: #FFF; padding: 20px 26px; border-radius: 14px; margin-bottom: 18px;
        display: flex; justify-content: space-between; align-items: center; gap:18px; flex-wrap:wrap;
      }
      .vs-cabecalho h1 { margin: 0; font-size: 21px; color: #FFF; }
      .vs-cabecalho p { margin: 4px 0 0; font-size: 12.5px; color: #CBD5E1; }
      .stApp {color:#122e49;background:#f5f8fb}
      [data-testid="stHeader"] {background:transparent; height:2.2rem}
      .vs-marca {display:flex;gap:14px;align-items:center;margin-bottom:10px;font-size:23px;font-weight:700}
      .vs-marca img {width:78px!important;background:transparent;padding:5px}
      .vs-marca small {display:block;font-size:14px;font-weight:400}
      .stMain h1 {font-size:1.85rem;letter-spacing:-.03em;padding:0 0 .25rem}
      .stMain h4 {font-size:1.1rem;color:#123353}
      .stMain [data-testid="stWidgetLabel"] p {font-size:15px;font-weight:600}
      .stMain [data-testid="stCaptionContainer"] p, .stMain [data-testid="stCaptionContainer"] {font-size:15px;color:#415b71!important}
      .st-key-filtros,.st-key-saida,.st-key-quadros [data-testid="stExpander"] {
        background:white;border-radius:6px;box-shadow:none}
      .stMain [data-baseweb="select"] > div,.stMain [data-baseweb="input"] {
        background:#f8fafc;border-color:#bdcdd9}
      .stMain [data-baseweb="select"]:focus-within > div {outline:2px solid #097569}
      .st-key-quadros summary p {font-size:17px;font-weight:650;color:#134569}
      .st-key-quadros table {font-variant-numeric:tabular-nums}
      .st-key-quadros table :is(td,th) {font-size:16px;padding:10px 12px}
      .st-key-quadros th {background:#e6f0f5;color:#163d5a}
      .st-key-quadros tr:nth-child(even) td {background:#f6f9fb}
      .st-key-quadros [data-testid="stTable"] {overflow-x:auto}
      @media(max-width:700px){.stMain .block-container{padding:3rem 1rem 2rem}
        .stMain h1{font-size:1.55rem}.st-key-quadros table :is(td,th){padding:8px}}
      [data-testid="stMetric"] {background:white; border:1px solid #d2dee8; padding:16px; border-radius:6px;}
      [data-testid="stMetricValue"] {font-size:clamp(17px,1.65vw,28px);font-weight:700;color:#123353}
      [data-testid="stSidebar"] button {background:#1B4266;border:1px solid #6083a4;}
      .block-container {padding-top: 2rem; max-width:1360px;}
      .vs-cabecalho p {font-size:15px;}
      .vs-cabecalho h1 {font-size:26px;}
      [data-testid="stSidebar"] [role="radiogroup"] {gap: 5px;}
      [data-testid="stSidebar"] [role="radiogroup"] label {padding: 9px 10px; border-radius: 8px; width:100%;}
      [data-testid="stSidebar"] [role="radiogroup"] label:hover {background:#1c3e61;}
      [data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {background:#17586A;box-shadow:inset 4px 0 #62d8c3;}
      [data-testid="stSidebar"] [role="radiogroup"] label p {font-size:16px;font-weight:500;}
      .vs-rodape { margin-top: 28px; padding-top: 12px; border-top: 1px solid #CBD5E1; font-size: 11.5px; color: #64748B; text-align: center; }
    </style>
    """,
    unsafe_allow_html=True,
)


ABRANGENCIAS = ["Consolidado", *tcesp.CATEGORIAS, "Isolado por nome"]


def tela_login() -> None:
    _, col, _ = st.columns([1, 1.5, 1])
    with col:
        st.markdown(
            '<div class="vs-cabecalho" style="display:block;text-align:center;">'
            + LOGO_HTML
            + "<h1>VS Con — Acesso Seguro</h1><p>VS Santana Contabilidade LTDA</p></div>",
            unsafe_allow_html=True,
        )
        acao = st.radio(
            "Acesso",
            ["Entrar", "Cadastrar-se", "Alterar senha"],
            horizontal=True,
            label_visibility="collapsed",
        )
        if acao == "Cadastrar-se":
            st.caption(
                "O administrador precisa aprovar seu cadastro antes do primeiro acesso."
            )
            with st.form("pedido", clear_on_submit=True):
                nome = st.text_input("Nome ou órgão", max_chars=100)
                mun = st.selectbox(
                    "Município",
                    list(MUNICIPIOS),
                    index=None,
                    placeholder=f"Pesquise entre {len(MUNICIPIOS)} municípios",
                )
                login = st.text_input(
                    "Usuário",
                    max_chars=50,
                    help="Use de 3 a 50 caracteres. Comece com letra ou número. Também são permitidos ponto, hífen e sublinhado. Use letras sem acento.",
                )
                senha = st.text_input(
                    "Senha • mínimo de 8 caracteres", type="password", max_chars=256
                )
                repetir = st.text_input(
                    "Confirme a senha", type="password", max_chars=256
                )
                if st.form_submit_button(
                    "Solicitar cadastro", width="stretch", type="primary"
                ):
                    if senha != repetir:
                        st.error("As senhas precisam ser iguais.")
                    elif auth.solicitar(nome, login, mun, MUNICIPIOS, senha):
                        st.success(
                            "Se o usuário estiver disponível, o pedido seguirá para aprovação. Após a liberação, selecione Entrar."
                        )
                    else:
                        st.error(
                            "Confira nome, município e senha. Escolha um usuário de pelo menos 3 caracteres, sem espaços ou acentos. O nome admin é reservado."
                        )
            return
        troca = acao == "Alterar senha"
        if troca:
            st.caption(
                "Informe a senha atual. Se a esqueceu, procure o responsável pelo sistema."
            )
        with st.form("troca_publica" if troca else "form_login", clear_on_submit=True):
            u = st.text_input("Usuário")
            p = st.text_input(
                "Senha atual" if troca else "Senha", type="password", max_chars=256
            )
            if troca:
                nova = st.text_input(
                    "Nova senha • mínimo de 8 caracteres",
                    type="password",
                    max_chars=256,
                )
                confirmar = st.text_input(
                    "Confirme a nova senha", type="password", max_chars=256
                )
            otp = (
                st.text_input("Código do administrador", max_chars=6)
                if auth.setting("VS_ADMIN_TOTP")
                else ""
            )
            if st.form_submit_button(
                "Salvar nova senha" if troca else "Entrar no sistema",
                width="stretch",
                type="primary",
            ):
                if troca and (not auth.valida(nova) or nova != confirmar or p == nova):
                    st.error(
                        "Use uma nova senha diferente da atual, com pelo menos 8 caracteres, e confirme nos dois campos."
                    )
                    return
                resultado = auth.entrar(u, p, otp, nova_senha=nova if troca else None)
                if not resultado:
                    st.error("Acesso recusado. Após 5 erros, aguarde 15 minutos.")
                elif troca:
                    st.success("Senha alterada. Selecione Entrar e use a nova senha.")
                else:
                    st.session_state.clear()
                    st.session_state.ticket = resultado
                    st.rerun()


def carregar(nome, ibge, ano, bim, freq, per, consultar=True):
    p = dict(
        mun_nome=nome,
        ibge=ibge,
        ano=ano,
        bimestre=bim,
        freq=freq,
        periodo=per,
        anexos={},
        tcesp={"receitas": pd.DataFrame(), "despesas": pd.DataFrame()},
        avisos=[],
    )
    for campo in ("df_rreo", "df_rgf_e", "df_rgf_l"):
        p[campo] = pd.DataFrame()
    if consultar:
        try:
            p["df_rreo"] = f.consultar(ibge, ano, bim, "", "B")
            if p["df_rreo"].empty:
                p["avisos"].append("Siconfi • sem declaração para o período.")
        except (requests.RequestException, ValueError, KeyError, TypeError):
            p["avisos"].append(
                "Siconfi • falha na consulta ou resposta incompatível. Tente novamente."
            )
    return p


def entrada_execucao(p, ctx):
    fontes = p["locais"]
    st.caption(
        "Os saldos são acumulados desde janeiro. Uma nova inclusão da mesma origem, competência e abrangência substitui a anterior nesta sessão."
    )
    if p["origem"] == "XML AUDESP":
        st.write(
            "Use o arquivo BalanceteContabilGeral enviado ao TCE-SP. Confira os saldos antes de utilizá-los."
        )
        arq = st.file_uploader(
            "Balancete mensal • até 20 MB",
            type=["xml"],
            max_upload_size=20,
            key="xml" + ctx,
        )
        par = None
        if arq:
            try:
                pares = audesp.fontes_xml(arq.getvalue())
                if any(any(v) for v in pares):
                    par = st.selectbox(
                        "Fonte no XML",
                        pares,
                        format_func=lambda v: (
                            fr.rotulo(v) or "Sem identificação de fonte"
                        ),
                    )
                else:
                    st.caption(
                        "Este balancete não discrimina as fontes reconhecidas. Para filtrar, use um arquivo detalhado ou a inclusão manual."
                    )
            except ValueError as exc:
                st.error(str(exc))
                arq = None
        if arq and st.button("Validar e importar XML"):
            try:
                x = audesp.ler(
                    arq.getvalue(),
                    MUNICIPIOS[p["mun_nome"]]["audesp"],
                    p["ano"],
                    competencia=p["mes"],
                    fontes=par,
                )
                fontes[audesp.descricao(x)] = x
                st.success("Balancete incluído. Confira as contas abaixo.")
            except ValueError as exc:
                st.error(str(exc))
        st.caption(
            "Leitura em validação. Receita líquida exige os saldos 6212 e 6213. Empenhos usam 62213, liquidações usam 6221303 e 6221304, pagamentos usam 6221304. Contas ausentes ficam sem valor."
        )
    else:
        with st.form("manual" + ctx, clear_on_submit=True):
            m = p["mes"]
            grupo_manual = st.selectbox(
                "Abrangência",
                ["Consolidado", *tcesp.CATEGORIAS],
                index=(
                    ABRANGENCIAS.index(st.session_state.grupo_ativo)
                    if st.session_state.get("grupo_ativo") in tcesp.CATEGORIAS
                    else 0
                ),
            )
            tipo = "Consolidado" if grupo_manual == "Consolidado" else "Isolado"
            ent = st.text_input(
                "Código da entidade • obrigatório exceto no consolidado", max_chars=10
            ).strip()
            recurso = st.text_input(
                "Fonte de recurso", placeholder="Ex. 01, 02 ou 05", max_chars=2
            ).strip()
            stn = ""
            campos = [
                st.text_input(c + " (R$)", placeholder="1.234,56", max_chars=26)
                for c in audesp.CAMPOS
            ]
            if st.form_submit_button("Incluir valores acumulados"):
                try:
                    par = fr.validar(recurso, stn)
                    v = [audesp.manual(txt) for txt in campos]
                    if not any(a is not None for a in v):
                        raise ValueError("Preencha ao menos um saldo.")
                    if tipo == "Isolado" and not ent.isdecimal():
                        raise ValueError("Informe o código numérico da entidade.")
                    if any(a is not None and a < 0 for a in v[1:]) or any(
                        a is not None and b is not None and b > a
                        for a, b in [(v[1], v[2]), (v[1], v[3]), (v[2], v[3])]
                    ):
                        raise ValueError(
                            "Confira as despesas. Os pagamentos devem caber nas liquidações e estas nos empenhos."
                        )
                    x = dict(
                        mes=m,
                        tipo=tipo,
                        entidades=ent if tipo == "Isolado" else "",
                        origem="Manual",
                        fontes=par if any(par) else None,
                        grupo=grupo_manual if tipo == "Isolado" else "",
                        valores=v,
                    )
                    fontes[audesp.descricao(x)] = x
                    st.success("Valores incluídos em Relatórios.")
                except ValueError as exc:
                    st.error(str(exc))
    for idx, (label, x) in enumerate(list(fontes.items())):
        if x["mes"] != p["mes"] or x["origem"] != p["origem"]:
            continue
        with st.expander("Gerenciar dados • " + label):
            resumo = audesp.quadro(x, p["ano"], "aud")[2][0][1]
            buf = io.BytesIO()
            with pd.ExcelWriter(buf, engine="openpyxl") as writer:
                resumo.to_excel(writer, sheet_name="Execução", index=False, startrow=3)
                ws = writer.sheets["Execução"]
                ws["A1"] = f"{p['mun_nome']} • {p['mes']:02d}/{p['ano']}"
                ws["A2"] = label
                ws.column_dimensions["A"].width = 52
                ws.column_dimensions["B"].width = 24
                marcar_planilha(ws, "D1")
                if "contas" in x:
                    x["contas"].to_excel(writer, sheet_name="Contas", index=False)
            st.download_button(
                "Exportar saldos em Excel",
                buf.getvalue(),
                file_name=f"VS_{p['ibge']}_{p['ano']}_M{p['mes']:02d}_{x['tipo']}_{idx + 1}.xlsx",
                key=f"excel{ctx}_{idx}",
                on_click="ignore",
            )
            if "contas" in x:
                with st.expander("Conferir contas contábeis"):
                    st.dataframe(x["contas"], hide_index=True)
            if st.button("Remover dados", key="remover" + ctx + str(idx)):
                del fontes[label]
                st.rerun()


def comparativo(p, x):
    of = None
    if (
        not p["df_rreo"].empty
        and not x.get("fontes")
        and x["mes"] == p["bimestre"] * 2
        and x["tipo"] == "Consolidado"
    ):
        a = f.anexo(p["df_rreo"], 1)
        r, e, pg = f.conta(a)
        of = [r, e, f.liquidada(a), pg]
    return audesp.quadro(x, p["ano"], "aud", of)


def fontes(p, ctx):
    st.caption(
        "Os arquivos ficam nesta sessão e nesta competência. Salve uma cópia antes de trocar de município ou encerrar a sessão."
    )
    if p["ano"] == 2026 and tcesp.compativel(p):
        with st.expander(
            "Complementar saúde, MDE, Fundeb e ETI • MDF 15", expanded=False
        ):
            st.write(
                "Baixe a planilha da competência, transcreva os valores publicados pelo município nas células azuis e importe o arquivo. Deixe os campos desconhecidos em branco."
            )
            for col, n, tema in zip(
                st.columns(2), (8, 12), ("Educação e Fundeb • SIOPE", "Saúde • SIOPS")
            ):
                with col:
                    st.markdown(f"**Anexo {n} · {tema}**")
                    st.download_button(
                        "Baixar modelo de preenchimento",
                        modelo(n, ctx),
                        file_name=f"RREO_{n}_{p['ibge']}_{p['ano']}_{p['bimestre']}.xlsx",
                        key=f"dl{n}",
                    )
                    arq = st.file_uploader(
                        f"Importar Anexo {n}", type="xlsx", key=f"file{n}{ctx}"
                    )
                    if arq and st.button(f"Validar e usar Anexo {n}"):
                        try:
                            p["anexos"][n] = importar(arq.getvalue(), n, ctx)
                        except Exception:
                            st.error(
                                "Confira o município, o período e a estrutura do modelo. Use valores numéricos, sem fórmulas e sem o símbolo %."
                            )
                    if n in p["anexos"]:
                        st.success(f"{len(p['anexos'][n])} valores em uso.")
                        if st.button(f"Remover Anexo {n}"):
                            del p["anexos"][n]
                            st.rerun()
    with st.expander("Outros arquivos • conferência sem incorporação aos relatórios"):
        arquivos = st.file_uploader(
            "Arquivos de conferência",
            type=["xml", "csv", "xlsx"],
            accept_multiple_files=True,
            key="aud" + ctx,
        )
        for a in arquivos:
            try:
                data = a.getvalue()
                df = (
                    ler_xml_audesp(data, a.name)
                    if a.name.lower().endswith(".xml")
                    else (
                        pd.read_csv(io.BytesIO(data), sep=None, engine="python")
                        if a.name.lower().endswith(".csv")
                        else pd.read_excel(io.BytesIO(data))
                    )
                )
                st.dataframe(df, hide_index=True)
            except Exception:
                st.error("Arquivo ilegível ou incompatível.")
    with st.expander("Movimentos do TCE-SP e IPCA", expanded=False):
        if st.button("Consultar IPCA"):
            p["ipca"] = buscar_ipca_12m()
        if p.get("ipca") is not None:
            st.write(
                "IPCA em 12 meses • última divulgação do BCB", numero(p["ipca"]) + "%"
            )
        for tipo in tcesp.TIPOS:
            df = tcesp.movimentos(p, tipo)
            if not df.empty:
                st.write(tipo.capitalize())
                meses = list(df.competencia.unique())
                m = st.selectbox("Competência das " + tipo, meses, index=len(meses) - 1)
                st.dataframe(
                    formatar_tabela_tce(df[df.competencia == m]), hide_index=True
                )
    with st.expander("Dados brutos • Siconfi"):
        for key in ("df_rreo", "df_rgf_e", "df_rgf_l"):
            if not p[key].empty:
                st.dataframe(
                    p[key].rename(
                        columns={
                            "exercicio": "Exercício",
                            "periodo": "Período",
                            "periodicidade": "Periodicidade",
                            "instituicao": "Instituição",
                            "cod_ibge": "Código IBGE",
                            "uf": "UF",
                            "populacao": "População",
                            "anexo": "Anexo",
                            "esfera": "Esfera",
                            "rotulo": "Rótulo",
                            "coluna": "Coluna",
                            "cod_conta": "Código da conta",
                            "conta": "Conta",
                            "valor": "Valor",
                            "co_poder": "Poder",
                            "demonstrativo": "Demonstrativo",
                        }
                    ),
                    hide_index=True,
                )
    st.download_button(
        "Exportar bases consultadas em Excel",
        gerar_excel_bytes(p),
        file_name=f"VS_{p['ibge']}_{p['ano']}_B{p['bimestre']}.xlsx",
    )


def filtrar_fonte(p, k, modo=None):
    modo = modo or st.selectbox(
        "Filtrar por", ["Todas as fontes", "Fonte de recurso"], key="criterio_fonte"
    )
    if modo not in fr.CAMPOS:
        return p
    temas = k if isinstance(k, tuple) else (k,)
    if set(temas).intersection({"prec", "pdes"}):
        temas = (*temas, "rec", "des")
    fontes = {}
    for tema, tipo in (("rec", "receitas"), ("des", "despesas")):
        if tema not in temas:
            continue
        df = tcesp.movimentos(p, tipo)
        campo = fr.CAMPOS[modo]
        codigos = fr.codigos(df, campo)
        tabela = p.get("quadros", {}).get(tema)
        if tabela is not None and p["inicio"] == 1:
            if p.get("orgao"):
                tabela = tabela[tabela["Órgão"] == p["orgao"]]
            for valor in tabela[modo].unique():
                if valor:
                    fontes[valor] = valor
        if not codigos.ne("").any() and tabela is None:
            st.warning(
                f"Sem {modo.lower()} identificada nas {tipo}. Importe os movimentos com a coluna {campo} ou use Digitar saldos."
            )
            continue
        if campo not in df:
            continue
        for codigo, descricao in zip(codigos, df[campo]):
            if codigo:
                fontes.setdefault(codigo, str(descricao).strip())
    tabela = p.get("quadros", {}).get("emendas")
    if "emendas" in temas and tabela is not None:
        for valor in tabela[modo].unique():
            if valor:
                fontes[valor] = valor
    fontes = {k:v for k,v in fontes.items() if len(str(k)) == 2 and str(k).isdigit()}
    if not fontes:
        st.info("Nenhum código disponível para o filtro selecionado.")
        return None
    codigo = st.selectbox(
        "Código da fonte de recurso",
        sorted(fontes),
        format_func=lambda v: (
            fontes[v] if fontes[v].startswith(v) else f"{v} • {fontes[v]}"
        ),
        index=None,
        placeholder="Escolha o código",
        key=f"codigo_{modo}_{p.get('orgao', '')}_{p['ibge']}",
    )
    if not codigo:
        return None
    return {**p, "filtro_fonte": (modo, codigo), "locais": {}}


def selecionar_relatorio(independente):
    st.subheader("Escolha dos quadros")
    opcoes = (
        {**{k: f.REL[k] for k in audesp.OPCOES}, "aud": "Resumo da execução mensal"}
        if independente
        else lote.opcoes_perfil(st.session_state.grupo_ativo)
    )
    marcados = lote.selecionar(
        opcoes,
        (
            st.session_state.origem_ativa
            if independente
            else st.session_state.origem_ativa + "_" + st.session_state.grupo_ativo
        ),
    )
    if marcados is not None:
        return marcados
    keys = list(opcoes)
    ultimo = st.session_state.get("ultimo", "rec")
    k = st.selectbox(
        "Selecione o relatório",
        keys,
        index=keys.index(ultimo) if ultimo in keys else 0,
        format_func=opcoes.get,
        key="tema_mensal" if independente else "tema_oficial",
    )
    st.session_state.ultimo = k
    return k


def resumo_orgao(p):
    perfil = tcesp.categoria(p["orgao"]) if p.get("orgao") else "Consolidado"
    b = p["fim"] // 2
    municipal = ref = None
    if b and perfil in ("Consolidado", "Prefeitura", "Câmara"):
        chave = (p["ibge"], p["ano"], b, perfil)
        if p.get("ref_gerencial") is None or p["ref_gerencial"][0] != chave:
            with st.spinner("Verificando metas e limites do município…"):
                dados = gerencial.consultar(*chave[:3], legislativo=perfil == "Câmara")
                st.session_state.pack["ref_gerencial"] = (chave, b, dados)
        _, b, (d, g, periodo, leg) = st.session_state.pack["ref_gerencial"]
        base = st.session_state.get("base_gerencial")
        saldos = base[3] if perfil != "Câmara" and base and base[:3] == (p["ibge"], p["ano"], b) else {}
        if not d.empty or not g.empty or not leg.empty or saldos:
            municipal = gerencial.quadros(d, g, b, periodo, saldos, p["ano"], leg)
            ref = (
                "RGF " + (periodo or "indisponível")
                if perfil == "Câmara"
                else f"Referência municipal até {2*b:02d}/{p['ano']}"
            ) + "."
    if perfil != "Câmara" and p["inicio"] == 1:
        p["taxa_cenario"], p["meta_periodo"] = an.parametros(p)
    if b and perfil in ("Consolidado", "Prefeitura", "Câmara"):
        aviso = db.aviso(d, g, leg)
        if aviso:
            st.warning(aviso)
    gerencial.evolucao(p)
    paginas = gerencial.analise_recorte(p, municipal, ref)
    if not paginas and perfil == "Câmara":
        paginas = [[("Execução da Câmara", ["Escopo", "Situação"],
                     [[p["orgao"], "Sem execução para a seleção"]],
                     "Confira a competência e a fonte. Os repasses e o RGF abaixo abrangem o Poder inteiro.")]]
        if municipal:
            limites = municipal[1][0]
            paginas[0].append(("Pessoal do Legislativo • todas as fontes", limites[1],
                               [r for r in limites[2] if r[0] == "Pessoal • Legislativo"], ref))
    if not paginas:
        st.info("Sem execução para este recorte. Confira os movimentos do órgão e da fonte.")
        paginas=[[("Execução do período",["Abrangência","Situação"],
                   [[p.get("orgao") or perfil,"Sem movimentos identificados"]],"")]]
    titulos = ["Análise do recorte", "Referência municipal"][: len(paginas)]
    if perfil in ("Consolidado", "Prefeitura", "Câmara"):
        v = gerencial.controles.entrada(p["mun_nome"], p["ano"], p["fim"])
        if v is None:
            return
        pagina = gerencial.repasses.relatorio(p, v)
        paginas.append(pagina)
        titulos.append("Duodécimos da Câmara")
        if perfil != "Câmara":
            paginas.append([gerencial.controles.suplementacao(v)])
            titulos.append("Suplementação • todas as fontes")
    projecoes = [
        q
        for q in paginas[0]
        if q[0]
        in (
            "Receita até 31/12",
            "Excesso ou frustração de receita",
            "Comparação com o orçamento",
            "Projeções para 31/12",
            "Encerramento em 31/12",
        )
    ]
    if projecoes:
        paginas[0] = [q for q in paginas[0] if q not in projecoes]
        paginas.append(projecoes)
        titulos.append("Projeção até 31/12")
    complementos = []
    for k in (("des",) if perfil == "Câmara" else ("rec", "des")):
        grupo, categoria = an.por_grupo(p, k, gerencial.classificar)
        if grupo:
            complementos.extend([grupo, categoria])
    if perfil != "Câmara" and p["inicio"] == 1:
        complementos.append(an.emendas(p))
    if perfil in ("Prefeitura", "Consolidado"):
        complementos.append(an.creditos(v))
    if complementos:
        paginas.append(complementos)
        titulos.append("Fontes e classificações")
    matriz.complementar(p, pd.DataFrame(), paginas, titulos)
    caixas=None
    if p["inicio"]!=1:
        import liquidez
        with st.popover("Saldos para a projeção financeira"):
            st.caption("Para a liquidez, informe os saldos na data final e a execução acumulada desde janeiro.")
            caixas=liquidez.entrada_orgao(p,perfil)
    elif perfil=="Prefeitura" and not p.get("filtro_fonte"):
        with st.popover("Saldos para a projeção financeira"):
            caixas=gerencial.fechamento.caixa(p,prefeitura=True)
    else:
        import liquidez
        with st.popover("Saldos para a projeção financeira"):
            caixas=liquidez.entrada_orgao(p,perfil)
    consultoria.incluir(p, paginas, titulos, caixas=caixas)
    gerencial.emitir(p["mun_nome"], p["ibge"], p["ano"], b, paginas, titulos, p)


def visualizar(p, k, poder="E"):
    independente = p.get("independente", False)
    if isinstance(k, tuple):
        lote.emitir(p, k, comparar=comparativo)
        return
    escolha = None
    x = None
    if independente:
        fontes = p["locais"]
        if not fontes:
            st.info(
                "Em Relatórios, importe o XML ou inclua os valores do mês selecionado."
            )
            return
        opcoes_locais = list(fontes)
        padrao = p.get("selecao")
        escolha = st.selectbox(
            "Balancete ou lançamento",
            opcoes_locais,
            index=opcoes_locais.index(padrao) if padrao in fontes else 0,
        )
        st.session_state["saldo_escolhido"] = escolha
        x = fontes[escolha]
    elif (k in audesp.OPCOES or k == "aud") and not (
        k in cenarios.TEMAS and p.get("simulacao")
    ):
        fontes = p.get("locais", {})
        if k == "aud" and not fontes:
            st.info(
                "Em Relatórios, escolha Digitar saldos e informe os saldos."
            )
            return
        opcoes = ([] if k == "aud" else ["Siconfi • RREO"]) + list(fontes)
        if k in ("rec", "des"):
            tipo = "receitas" if k == "rec" else "despesas"
            if not tcesp.compativel(p):
                opcoes = ["TCE-SP"]
            else:
                opcoes.insert(
                    (
                        0
                        if "busca_portal" in st.session_state
                        or not p["tcesp"][tipo].empty
                        else 1
                    ),
                    "TCE-SP",
                )
        if k in p.get("quadros", {}) and p.get("inicio") == 1:
            opcoes.insert(0, "Planilha • Lei 4.320/64")
        preferida = None if opcoes[0].startswith("Planilha") else p.get("preferida")
        escolha = st.selectbox(
            "Fonte da execução",
            opcoes,
            index=opcoes.index(preferida) if preferida in opcoes else 0,
        )
        if p.get("consultado") or escolha in fontes:
            p["preferida"] = escolha
        x = fontes.get(escolha)
    if k == "fin" and not x:
        with st.expander("Complementar saldo e demais fluxos financeiros"):
            with st.form("fluxo" + st.session_state.ctx):
                vals = [
                    st.number_input(label, value=None, format="%.2f")
                    for label in [
                        "Saldo inicial",
                        "Outros ingressos",
                        "Outros pagamentos, inclusive RP",
                    ]
                ]
                if st.form_submit_button("Aplicar valores"):
                    if None in vals:
                        st.error("Preencha os três campos.")
                    else:
                        p["caixa"] = vals
            if st.button("Retirar complemento"):
                p.pop("caixa", None)
    if k == "rcl" and "rcl_tce" in p:
        escolha = st.selectbox("Fonte da RCL", ["TCE-SP", "Siconfi • RREO"])
    if k in cenarios.TEMAS and p.get("simulacao"):
        r = cenarios.relatorio(p, k)
    elif k in ("rgf", "rreo"):
        df = p["df_rreo"] if k == "rreo" else p["df_rgf_" + poder.lower()]
        if df.empty:
            return
        anexo = st.selectbox(
            "Anexo",
            ["Todos os anexos disponíveis", *sorted(df.anexo.unique())],
            key="anexo_" + k,
        )
        r = f.demonstrativo(
            df, None if anexo == "Todos os anexos disponíveis" else anexo, poder
        )
    elif k == "rcl" and escolha == "TCE-SP":
        r = (
            "TCE-SP • RCL mensal",
            "Origem dos valores • "
            + p["rcl_origem"]
            + ". Meses disponíveis, sem somar competências. Confira a entrega dos balancetes de todos os órgãos.",
            [("RCL mensal", p["rcl_tce"])],
        )
    elif escolha == "Planilha • Lei 4.320/64" or k == "emendas":
        r = orcamento.relatorio(p, k)
    elif escolha == "TCE-SP":
        r = tcesp.relatorio(p, k)
        if not r[2] and tcesp.compativel(p) and not p["df_rreo"].empty:
            alternativo = f.relatorio(p, k, poder)
            if alternativo[2]:
                st.warning(
                    f"O TCE-SP não retornou {tipo} para este período. A consulta abaixo e o PDF usam exclusivamente o RREO do Siconfi."
                )
                escolha = "Siconfi • RREO"
                r = alternativo
    elif x:
        r = (
            comparativo(p, x)
            if k == "aud" and not independente
            else audesp.quadro(x, p["ano"], k)
        )
        p = {**p, "local": x}
    else:
        r = f.relatorio(p, k, poder)
    ref, nota, blocos = r
    if not blocos:
        if "busca_portal" in st.session_state and k in ("rec", "des"):
            st.info(
                "Aguardando os primeiros registros do TCE-SP. O relatório abrirá automaticamente."
            )
            return
        if k in cenarios.TEMAS and p.get("simulacao"):
            st.info(
                "Complete as premissas para projetar a receita ou a despesa. O fator histórico e os saldos financeiros são necessários para os cenários completos."
            )
            return
        if k == "emendas" or escolha == "Planilha • Lei 4.320/64":
            st.info(
                "Preencha o modelo em Lei 4.320/64 para a competência, o órgão e a fonte selecionados."
            )
            return
        if independente:
            st.warning(
                "O balancete selecionado não contém os saldos necessários para este relatório."
            )
            return
        if k in ("rec", "des") and escolha == "TCE-SP":
            meses = tcesp.intervalo(p)
            status = p["tcesp"].get("status", {})
            detalhe = (
                f" • {status[meses.start, tipo]}"
                if len(meses) == 1 and (meses.start, tipo) in status
                else ""
            )
            sujeito = " de " + p["orgao"] if p.get("orgao") else ""
            st.warning(
                f"Sem registros de {tipo}{sujeito} no TCE-SP para o período escolhido{detalhe}. Confira os meses recebidos ou importe a base. A ausência de registros não indica valor zero."
            )
        else:
            st.warning("Sem dados suficientes para este relatório.")
        if k in ("educ", "eti", "saude", "fundeb") and p["ano"] == 2026:
            st.info(
                "Em Relatórios → Importar e exportar dados, complete o Anexo "
                + ("12" if k == "saude" else "8")
                + " do RREO."
            )
        return
    st.markdown(f"**{ref} · {periodo(p, k)}**")
    if blocos and all(
        (tab.iloc[:, 1:].isna() | tab.iloc[:, 1:].eq(0)).all().all()
        for _, tab in blocos
    ):
        st.warning(
            "A fonte só retornou valores zerados ou ausentes. Confira o período e os arquivos antes de usar este relatório."
        )
    if "Consulta parcial" in nota:
        st.warning(nota)
    else:
        st.caption(nota)
    nome = (
        f"VS_{p['ibge']}_{p['ano']}_"
        + (
            f"{p['freq']}{p['periodo']}_{poder}"
            if k in ("pessoal", "rgf")
            else (
                f"M{x.get('inicio', 1):02d}"
                if independente
                else (
                    f"M{p['inicio']:02d}_M{p['fim']:02d}"
                    if "inicio" in p and k in ("rec", "des", "prec", "pdes")
                    else f"B{p['bimestre']}"
                )
            )
        )
        + (f"_M{x['mes']}_{x['origem'].split()[0]}_{x['tipo']}" if x else "")
        + (
            "_" + "_".join(p["filtro_fonte"]).replace(" ", "_")
            if p.get("filtro_fonte")
            else ""
        )
        + ("_TCESP" if escolha == "TCE-SP" else "")
        + ("_" + abertos.normal(p["orgao"])[:65] if p.get("orgao") else "")
        + f"_{k}.pdf"
    )
    if k in ("rgf", "rreo") and anexo != "Todos os anexos disponíveis":
        nome = nome[:-4] + "_" + anexo.replace(" ", "_") + ".pdf"
    original = (
        None
        if x or escolha in ("TCE-SP", "Planilha • Lei 4.320/64")
        else arquivo(p, k, poder)
    )
    formato = None
    if original:
        formato = st.selectbox(
            "Formato do PDF",
            ["Anexo completo • MDF 15", "Relatório individual"],
            index=1,
        )
    acao = "Visualizar" if not independente else acao_pdf()
    if formato and formato.startswith("Anexo"):
        st.caption(
            "O anexo completo segue a estrutura municipal do MDF. Confira campos vazios e eventuais pendências antes de usar."
        )
        previa.exibir(
            mdf_pdf.gerar(original, p, k, poder),
            nome[:-4] + "_MDF.pdf",
            acao,
            "A3",
        )
    else:
        previa.opcoes(p, k, r, nome, acao)
    if original:
        st.download_button(
            "Baixar anexo em Excel • modelo MDF 15",
            original,
            file_name=nome[:-4] + ".xlsx",
        )
    for title, df in blocos:
        st.markdown("**" + title + "**")
        view = df.copy()
        for c in df.columns[1:]:
            view[c] = view[c].map(numero)
        view.columns = [mes(c, p, k) for c in view.columns]
        st.dataframe(
            view,
            hide_index=True,
            width="stretch",
            column_config={"Especificação": st.column_config.TextColumn(width="large")},
        )


def consulta_fiscal(nome, ibge, ano, k):
    ss = st.session_state
    if k == "rreo":
        per = st.selectbox(
            "Bimestre",
            list(BIMESTRES_LABEL),
            index=ss.get("bim_ativo", 5) - 1,
            format_func=BIMESTRES_LABEL.get,
            key="bimestre_rreo",
        )
        freq, poder = "B", ""
    else:
        periodos = {
            ("Q", 1): "1º quadrimestre • jan–abr",
            ("Q", 2): "2º quadrimestre • mai–ago",
            ("Q", 3): "3º quadrimestre • set–dez",
            ("S", 1): "1º semestre • jan–jun",
            ("S", 2): "2º semestre • jul–dez",
        }
        a, b = st.columns(2)
        freq, per = a.selectbox(
            "Período",
            list(periodos),
            index=list(periodos).index(ss.get("periodo_pessoal", ("Q", 2))),
            format_func=periodos.get,
            key="periodo_rgf",
        )
        poder = b.selectbox(
            "Poder",
            ["E", "L"],
            index=int(
                ss.get("grupo_ativo") == "Câmara"
                or (
                    ss.get("grupo_ativo") != "Prefeitura"
                    and ss.get("poder_ativo", "E") == "L"
                )
            ),
            format_func={"E": "Executivo", "L": "Legislativo"}.get,
            key="poder_rgf_" + ss.get("grupo_ativo", "Consolidado"),
        )
        ss.periodo_pessoal = (freq, per)
        ss.poder_ativo = poder
    chave = (ibge, ano, per, poder, freq)
    atual = ss.get("consulta_fiscal", {})
    pronto = atual.get("chave") == chave
    if st.button(
        "Atualizar consulta" if pronto else "Consultar dados oficiais", type="primary"
    ):
        with st.spinner("Consultando o Siconfi…"):
            try:
                if pronto:
                    f.consultar.clear(*chave)
                dados = f.consultar(*chave)
            except (requests.RequestException, ValueError, KeyError, TypeError):
                st.warning(
                    "Não foi possível atualizar o demonstrativo. Tente novamente."
                )
                return
            ss.consulta_fiscal = {"chave": chave, "dados": dados}
            st.rerun()
    if not pronto:
        return
    aviso = db.aviso(atual["dados"])
    if aviso:
        st.warning(aviso)
    if atual["dados"].empty:
        st.info("O Siconfi não retornou declaração para o período selecionado.")
        return
    bim = per if k == "rreo" else per * (2 if freq == "Q" else 3)
    p = carregar(nome, ibge, ano, bim, freq, per, False)
    p["df_rreo" if k == "rreo" else "df_rgf_" + poder.lower()] = atual["dados"]
    visualizar(p, k, poder)
    if k == "rgf":
        with st.expander("Dados da declaração"):
            st.dataframe(atual["dados"], hide_index=True)
            st.download_button(
                "Exportar declaração em Excel",
                gerar_excel_bytes(p),
                file_name=f"VS_{ibge}_{ano}_RGF_{freq}{per}_{poder}.xlsx",
            )


def main():
    if not auth.inicializar():
        _, centro, _ = st.columns([1, 4, 1])
        with centro:
            st.markdown(
                '<div class="vs-cabecalho">'
                + LOGO_HTML
                + '<div style="flex:1"><h1>VS Con</h1><p>Gestão fiscal municipal</p></div></div>',
                unsafe_allow_html=True,
            )
            st.subheader("Primeiro acesso")
            st.info("Aguardando a configuração da senha inicial pelo administrador.")
            with st.expander("Onde cadastrar a primeira senha?", expanded=True):
                st.markdown(
                    """1. Entre no [painel do Streamlit](https://share.streamlit.io/) com a conta responsável pelo VS Con.
2. Ao lado de **vs-con-web**, abra **⋮** e escolha **Configurações** (*Settings*).
3. Na aba **Segredos** (*Secrets*), adicione a chave `VS_ADMIN_PASSWORD` e atribua uma senha exclusiva de 8 a 256 caracteres entre aspas. Preserve as demais configurações.
4. Clique em **Salvar** (*Save*) e, no menu **⋮**, escolha **Reiniciar aplicativo** (*Reboot app*).
5. Volte ao VS Con e entre com o usuário `admin` e a senha cadastrada."""
                )
            st.caption(
                "Depois de entrar, use o menu lateral → Alterar senha → Salvar e sair. A senha é pessoal e deve permanecer em sigilo."
            )
        return
    try:
        atualizacao.iniciar()
        historico_ok = True
    except Exception:
        historico_ok = False
        st.warning(
            "Banco fiscal indisponível. O histórico e a coleta automática estão temporariamente desativados."
        )
    ss = st.session_state
    user = auth.sessao(ss.get("ticket"))
    if not user:
        coleta.interromper()
        if "ticket" in ss:
            auth.sair()
        tela_login()
        return
    ss.ticket = (*ss.ticket[:2], int(auth.time.time()))
    admin = user["perfil"] == "admin"
    with st.sidebar:
        st.markdown(
            '<div class="vs-marca">'
            + LOGO_HTML
            + "<div>VS Con<small>Gestão fiscal</small></div></div>",
            unsafe_allow_html=True,
        )
        st.text(user["nome"])
        if admin:
            st.caption(f"{len(MUNICIPIOS)} municípios disponíveis")
        area = st.radio(
            "Navegação",
            [
                "Relatórios",
            ]
            + (["Administração"] if admin else [])
            + ["Alterar senha"],
        )
        st.divider()
        if st.button("Encerrar sessão", width="stretch"):
            coleta.interromper()
            auth.sair()
        st.markdown(f"[Manual da STN]({f.MDF})")
    if area == "Administração" and admin:
        st.subheader(area)
        if historico_ok:
            atualizacao.painel()
        with st.expander(
            "Clientes e assinaturas", on_change="rerun", key="comercial"
        ) as cadastro:
            if cadastro.open:
                assinaturas.painel(user)
        auth.administrar(user, MUNICIPIOS)
        return
    if area == "Alterar senha":
        st.subheader(area)
        auth.senha(user)
        return
    st.title("Consultas oficiais", anchor=False)
    filtros = st.container(border=True, key="filtros")
    origem_col, formato_col = filtros.columns([1.45, 1])
    escolha = origem_col.selectbox(
        "Como obter os dados",
        ["TCE-SP e Siconfi", "Transparência SP", "XML AUDESP",
         "CSV, Excel, JSON ou ZIP", "Digitar saldos"],
        key="via_consulta_vs",
    )
    if escolha in ("TCE-SP e Siconfi", "Transparência SP"):
        origem = "Consultas oficiais" if escolha == "TCE-SP e Siconfi" else escolha
        metodo = None
    else:
        origem, metodo = "Importar ou digitar dados", escolha
    ss.origem_ativa = origem
    arquivos = metodo == "CSV, Excel, JSON ou ZIP"
    independente = metodo is not None and not arquivos
    if origem == "Transparência SP":
        a = filtros
    elif independente:
        a, b, c = filtros.columns([2, 1, 1.5])
    else:
        a, b, orgao_col = filtros.columns([2, 1, 1.6])
        if arquivos:
            formato_col = filtros
    if admin:
        nome = a.selectbox("Município", list(MUNICIPIOS), index=list(MUNICIPIOS).index("Araçoiaba da Serra"), help="Digite o nome do município. O TCE-SP abrange 644 municípios, exceto a capital.")
    else:
        nome = user["municipio_nome"]
        a.text_input("Município", nome, disabled=True)
        if MUNICIPIOS.get(nome, {}).get("ibge") != user["municipio_ibge"]:
            st.error("Vínculo municipal inválido.")
            return
    ibge = MUNICIPIOS[nome]["ibge"]
    if origem == "Transparência SP":
        comunidade(nome, ibge)
        return
    ano = b.selectbox("Exercício", list(range(datetime.now().year, 2022, -1)))
    locais = ss.setdefault("movimentos", {}).setdefault((ibge, ano), {})
    if independente:
        fonte = "XML AUDESP" if metodo == "XML AUDESP" else "Manual"
        m = c.selectbox(
            "Mês de referência",
            list(range(1, 13)),
            index=ss.get("mes_ativo", datetime.now().month) - 1,
            format_func=lambda m: tcesp.MESES[m - 1].capitalize(),
        )
        ss.mes_ativo = m
        p = dict(
            ibge=ibge,
            mun_nome=nome,
            ano=ano,
            mes=m,
            origem=fonte,
            independente=True,
            selecao=ss.get("saldo_escolhido"),
            locais=locais,
        )
        k = selecionar_relatorio(True)

        def selecionados():
            return {
                label: x
                for label, x in locais.items()
                if x["mes"] == m and x["origem"] == fonte
            }

        titulo = (
            "Importar XML e gerenciar saldos"
            if fonte == "XML AUDESP"
            else "Incluir e gerenciar valores"
        )
        with st.expander(titulo, expanded=not selecionados()):
            entrada_execucao(p, f"{ibge}_{ano}_{m}_{fonte}")
        p["locais"] = {
            label: audesp.com_mensal(x, locais.values())
            for label, x in selecionados().items()
        }
        if k in ("rec", "des") or (
            isinstance(k, tuple) and k and set(k) <= {"rec", "des"}
        ):
            inicio = st.number_input("Mês inicial", 1, 12, 1, key="inicio_saldos")
            st.caption(
                "O mês de referência é o mês final. Informe sempre saldos desde janeiro. Para iniciar depois de janeiro, inclua também o saldo do mês anterior ao início. Para mostrar o movimento do mês final, inclua o saldo do mês anterior a ele."
            )
            if inicio > m:
                st.error(
                    "O mês inicial deve ser igual ou anterior ao mês de referência."
                )
                return
            if inicio > 1:
                for label, x in list(p["locais"].items()):
                    try:
                        p["locais"][label] = audesp.recorte(x, locais.values(), inicio)
                    except ValueError as exc:
                        del p["locais"][label]
                        st.warning(str(exc))
        if any(x.get("fontes") for x in p["locais"].values()):
            modo = st.selectbox(
                "Filtrar por",
                ["Todos os lançamentos", "Fonte de recurso"],
                key="criterio_local",
            )
            if modo in fr.CAMPOS:
                i = list(fr.CAMPOS).index(modo)
                ops = sorted(
                    {
                        x["fontes"][i]
                        for x in p["locais"].values()
                        if x.get("fontes") and x["fontes"][i]
                    }
                )
                if not ops:
                    st.info("Não há lançamentos com essa classificação.")
                    return
                cod = st.selectbox(modo, ops, key="codigo_local_" + modo)
                p["locais"] = {
                    label: x
                    for label, x in p["locais"].items()
                    if x.get("fontes") and x["fontes"][i] == cod
                }
        if p["locais"]:
            visualizar(p, k)
        return
    grupo = orgao_col.selectbox(
        "Abrangência do órgão público",
        ABRANGENCIAS,
        index=ABRANGENCIAS.index(ss.get("grupo_ativo", "Consolidado")),
        key="ambito_exec",
    )
    ss.grupo_ativo = grupo
    modo = formato_col.radio(
        "Formato do relatório",
        ["Gerencial", "Relatórios detalhados"] + ([] if arquivos else ["PDF auditado anual"]),
        horizontal=True,
        key="visao_oficial",
    )
    if modo == "PDF auditado anual":
        pdf_auditado_anual(nome, ibge, ano, grupo)
        return
    curto = modo == "Gerencial"
    criterio = None
    corte_mensal = None
    if curto:
        fonte_col, periodo_col, buscar_col = filtros.columns(
            [2, 1, 1.6], vertical_alignment="bottom"
        )
        criterio = fonte_col.selectbox(
            "Fonte de recurso",
            ["Todas as fontes", "Fonte de recurso"],
            key="fonte_gerencial",
            format_func=lambda x: (
                "Por código da fonte de recurso" if x == "Fonte de recurso" else x
            ),
        )
        if grupo == "Consolidado" and criterio == "Todas as fontes" and not arquivos:
            # Manter o seletor junto à tela mesmo em sessões com módulos antigos.
            hoje = datetime.now()
            padrao = 12 if ano < hoje.year else max(1, hoje.month - 1)
            anterior = ss.get("ate_mes")
            if ss.get("ano_corte") == ano and isinstance(anterior, int) and 1 <= anterior <= 12:
                padrao = anterior
            meses = ("Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
                     "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro")
            corte_mensal = periodo_col.selectbox(
                "Acumulado até", list(range(1, 13)), index=padrao - 1,
                format_func=lambda m: meses[m - 1], key=f"ger_mes_{ano}"
            )
            if corte_mensal % 2 == 0:
                gerencial.tela(nome, ibge, ano, MUNICIPIOS[nome]["slug"], periodo_col, buscar_col, corte_mensal, resumo_orgao)
                return
            if corte_mensal == 1:
                st.caption("Janeiro ainda não tem bimestre encerrado. A execução usa os movimentos do mês.")
            else:
                st.caption(f"Execução até {corte_mensal:02d}/{ano}. Referência bimestral até {corte_mensal-1:02d}/{ano}, quando disponível.")
        if criterio != "Todas as fontes":
            st.caption(
                "Escolha o código entre as fontes identificadas após a consulta ou importação."
            )
    k = ("rec", "des") if curto else selecionar_relatorio(False)
    if grupo != "Consolidado" and k in ("rec", "des"):
        st.caption(
            "Para importar movimentos, escolha CSV, Excel, JSON ou ZIP. A execução isolada não recebe valores do consolidado."
        )
    if (
        grupo != "Consolidado"
        and not isinstance(k, tuple)
        and k not in {"rec", "des", "emendas", *cenarios.TEMAS}
    ):
        st.caption(
            "Este demonstrativo oficial refere-se ao município ou Poder indicado, sem rateio por entidade."
        )
    if k in ("rreo", "rgf", "pessoal"):
        consulta_fiscal(nome, ibge, ano, k)
        return
    execucao = (
        k in ("rec", "des", "emendas")
        or isinstance(k, tuple)
        and bool(set(k) & {"rec", "des", "emendas"})
    )
    projecao = bool(cenarios.TEMAS.intersection(k if isinstance(k, tuple) else [k]))
    execucao = execucao or projecao
    isolado = False
    if execucao:
        c, d = (periodo_col, buscar_col) if curto else st.columns(2)
        inicio = 1 if corte_mensal else c.number_input(
            "Mês inicial", 1, 12, value=ss.get("de_mes", 1), step=1, key="de_exec"
        )
        fim = corte_mensal or d.number_input(
            "Mês final",
            1,
            12,
            value=ss.get(
                "ate_mes", datetime.now().month if ano == datetime.now().year else 12
            ),
            step=1,
            key="ate_exec",
        )
        isolado = grupo != "Consolidado"
        if (k == "emendas" or isinstance(k, tuple) and "emendas" in k) and inicio != 1:
            st.warning(
                "A planilha de emendas corresponde ao exercício desde janeiro. Selecione mês inicial 1 ou desmarque Emendas."
            )
            return
        if fim < inicio:
            st.error("O mês final deve ser igual ou posterior ao mês inicial.")
            return
        ss.ano_corte, ss.de_mes, ss.ate_mes = ano, inicio, fim
        bim = (fim + 1) // 2
        st.caption(
            f"Período de {tcesp.MESES[inicio - 1]} a {tcesp.MESES[fim - 1]} de {ano}."
        )
        if grupo == "Câmara" and curto:
            st.caption("A execução usa os registros da Câmara e os saldos do Legislativo na MSC. O RGF indica seu próprio período.")
        elif isolado:
            st.caption("Após a consulta, escolha o órgão nos registros do TCE-SP.")
    else:
        with st.expander("Alterar período"):
            bim = st.selectbox(
                "Período da consulta",
                list(BIMESTRES_LABEL),
                index=ss.get("bim_ativo", 5) - 1,
                format_func=lambda n: "Janeiro a " + tcesp.MESES[2 * n - 1],
                key="periodo_geral",
            )
        inicio, fim = 1, bim * 2
        st.caption(f"Dados de janeiro a {tcesp.MESES[fim - 1]} de {ano}")
    compativel = inicio == 1 and fim % 2 == 0
    if compativel:
        ss.bim_ativo = bim
    freq, per = "B", bim
    ctx = (
        f"{ibge} / {ano} / B{bim}"
        if compativel
        else f"{ibge} / {ano} / M{inicio}-{fim}"
    )
    if ss.get("ctx") != ctx:
        coleta.interromper()
        ss.pop("arquivo_atual", None)
        ss.pop("pdf_atual", None)
        ss.pop("pack", None)
        ss.pop("resumo_chave", None)
        ss.pop("retorno_fiscal", None)
        ss.ctx = ctx
    botao_consulta = buscar_col if corte_mensal else st
    if not arquivos and botao_consulta.button(
        (
            "Atualizar consulta"
            if ss.get("pack", {}).get("consultado")
            else "Consultar dados oficiais"
        ),
        type="primary",
        disabled="busca_portal" in ss,
    ):
        with st.spinner(
            "Consultando 12 competências do TCE-SP e verificando as bases disponíveis…"
        ):
            if "pack" in ss:
                if curto and fim >= 2:
                    ss.pack.pop("ref_gerencial", None)
                    f.consultar.clear(ibge, ano, fim // 2, "", "B")
                if compativel and not isolado:
                    f.consultar.clear(ibge, ano, bim, "", "B")
            ss.pop("rgf_lote", None)
            ss.pop(f"orc_msc_{ibge}_{ano}_{fim}", None)
            ss.pop(f"msc_{ibge}_{ano}_{fim}", None)
            import tce_aplicacoes
            tce_aplicacoes.consultar.clear(nome,MUNICIPIOS[nome]["slug"],ano,fim)
            base = {"ibge": ibge, "ano": ano, "fim": fim, "mun_nome": nome}
            coleta.iniciar(MUNICIPIOS[nome]["slug"], base, ss.get("pack", {}))
            novo = carregar(
                nome,
                ibge,
                ano,
                bim,
                freq,
                per,
                compativel
                and not curto
                and (
                    not isolado
                    or (grupo in ("Prefeitura", "Câmara") and isinstance(k, tuple))
                ),
            )
            if projecao and compativel and not isolado and fim < 12:
                try:
                    novo["historico_projecao"] = cenarios.historico(
                        {**novo, "fim": fim}
                    )
                except (requests.RequestException, ValueError, KeyError, TypeError):
                    novo["avisos"].append(
                        "Histórico anterior indisponível no Siconfi. Confira as premissas de projeção."
                    )
            if not curto and not isolado and novo["df_rreo"].empty and inicio == 1:
                for ref_bim in range(bim - 1, max(0, bim - 3), -1):
                    try:
                        dados_ref = f.consultar(ibge, ano, ref_bim, "", "B")
                    except (
                        requests.RequestException,
                        ValueError,
                        TypeError,
                        KeyError,
                    ):
                        break
                    if not dados_ref.empty:
                        novo["referencia_anterior"] = (ref_bim, dados_ref)
                        break
            novo.update(base)
            novo["consultado"] = True
            for key in (
                "quadros",
                "rcl_tce",
                "rcl_origem",
                "anexos",
                "caixa",
                "ipca",
                "locais",
                "preferida",
            ):
                if key in ss.get("pack", {}):
                    novo[key] = ss.pack[key]
            ss.pack = novo
            st.rerun()
    if "pack" not in ss:
        ss.pack = carregar(nome, ibge, ano, bim, freq, per, False)
    p = ss.pack
    p.update(inicio=inicio, fim=fim, perfil=grupo)
    p.pop("rubricas", None)
    base_gerencial = ss.get("base_gerencial")
    if (
        base_gerencial
        and base_gerencial[:3] == (ibge, ano, bim)
        and compativel
        and grupo == "Consolidado"
    ):
        p["rubricas"] = base_gerencial[3]
    if (
        grupo not in ("Prefeitura", "Consolidado")
        and p.get("preferida") == "Siconfi • RREO"
    ):
        p.pop("preferida", None)
    if "busca_portal" in ss:
        coleta.acompanhar()
    if ss.get("aviso_importacao"):
        st.success(ss.pop("aviso_importacao"))
    if arquivos:
        conjuntos(p, aberto=True)
    p.pop("orgao", None)
    p["locais"] = (
        {
            label: audesp.com_mensal(x, locais.values())
            for label, x in locais.items()
            if x["mes"] == fim and x["tipo"] == "Consolidado"
        }
        if execucao
        else {
            label: x
            for label, x in locais.items()
            if x["mes"] in (2 * bim - 1, 2 * bim)
        }
    )
    for msg in p["avisos"]:
        if not isolado:
            st.warning(msg)
    resultado = st.container()
    if execucao and inicio == 1 and not curto:
        orcamento.entrada(p)
    if p.get("consultado") and not curto:
        with st.expander("TCE-SP • 12 competências consultadas"):
            st.dataframe(historico.cobertura(p), hide_index=True)
            st.caption(
                "A janela móvel inclui o mês final e os 11 anteriores. Os valores orçamentários do relatório respeitam o período escolhido."
            )
            for aviso in p.get("falhas_csv", []):
                st.caption(aviso)
    with st.expander(
        "Importar e exportar dados", on_change="rerun", key="ferramentas_" + ctx
    ) as ferramentas:
        if ferramentas.open:
            if curto and inicio == 1:
                orcamento.entrada(p)
            if not arquivos:
                conjuntos(p)
            if not isolado:
                fontes(p, ctx)
    p = coleta.com_historico(p)
    if grupo == "Câmara" and (curto or projecao) and p.get("consultado") and not arquivos:
        # A MSC e o RGF identificam o Legislativo mesmo sem movimentos no TCE.
        p = matriz.carregar(p)
    if isolado:
        filtro = grupo if grupo in tcesp.CATEGORIAS else None
        atuais = tcesp.orgaos(p)
        todos = tcesp.orgaos(p, historico=True)
        sugeridos = [n for n in atuais if not filtro or tcesp.categoria(n)==filtro]
        ampliar = False
        if len(todos) > len(sugeridos):
            ampliar = resultado.checkbox(
                "Pesquisar todos os órgãos do município",
                key=f"ampliar_{ctx}_{grupo}",
                help="Inclui outras categorias e nomes do exercício anterior. A consulta mantém somente os lançamentos do órgão selecionado.",
            )
        orgaos = todos if ampliar else sugeridos
        orgao = None
        if orgaos:
            orgao = resultado.selectbox(
                "Órgão",
                orgaos,
                index=0 if len(orgaos) == 1 and not ampliar else None,
                placeholder="Selecione o órgão",
                key=f"orgao_{ctx}_{grupo}_{ampliar}",
            )
        if not orgaos and grupo == "Câmara" and p.get("consultado") and not arquivos and (curto or projecao):
            orgao = "Câmara Municipal de " + nome
            resultado.caption("Legislativo pelo código IBGE e Poder. Sem nome retornado pelo TCE-SP.")
        if not orgaos and grupo == "Prefeitura" and curto and p.get("consultado") and not arquivos:
            orgao = "Prefeitura Municipal de " + nome
            resultado.caption("Prefeitura pelo código IBGE e PO 10131 da MSC. Sem nome retornado pelo TCE-SP.")
        if not orgaos and projecao and not orgao:
            orgao = resultado.text_input(
                "Nome do órgão para a simulação", key="sim_orgao_" + ctx + grupo
            ).strip()
        if not orgao:
            if orgaos:
                resultado.info("Escolha o órgão para ver os valores isolados.")
            elif filtro and todos:
                resultado.warning(
                    f"Nenhum nome encontrado em {grupo} no período. Marque Pesquisar todos os órgãos do município."
                )
            elif "busca_portal" in ss:
                resultado.info(
                    "Aguardando a identificação do órgão nos dados do TCE-SP."
                )
            elif p.get("consultado"):
                resultado.warning(
                    "O TCE-SP não retornou registros para identificar os órgãos. Confira a situação dos meses abaixo ou importe a base municipal."
                )
            else:
                resultado.info(
                    "Consulte ou importe os dados do TCE-SP para listar os órgãos."
                )
            if p.get("consultado") or p["tcesp"].get("partes"):
                cobertura(p)
            return
        if ampliar and orgao in todos and orgao not in atuais:
            resultado.warning("Órgão localizado apenas no exercício anterior. Importe os movimentos do período selecionado.")
            return
        p = {**p, "orgao": orgao, "locais": {}, "perfil": tcesp.categoria(orgao)}
    if (
        (curto or projecao)
        and not arquivos
        and p.get("consultado")
        and "matriz" not in p
        and (not p.get("orgao") or tcesp.categoria(p["orgao"]) == "Câmara")
    ):
        p = matriz.carregar(p)
    with resultado:
        db.exibir_origem(p, p.get("df_rreo"), p.get("df_rgf_e"), p.get("df_rgf_l"))
        if (
            (isinstance(k, tuple) and bool(k) and set(k) <= {"rgf", "pessoal"})
            or p.get("consultado")
            or projecao
            or p["locais"]
            or p.get("quadros")
            or p["anexos"]
            or p.get("rcl_tce") is not None
            or p["tcesp"].get("partes")
        ):
            consulta = (
                filtrar_fonte(p, k, criterio)
                if execucao
                and {"rec", "des", "emendas", "prec", "pdes"}.intersection(
                    k if isinstance(k, tuple) else [k]
                )
                else p
            )
            if consulta is not None and projecao and consulta.get("filtro_fonte"):
                if inicio != 1:
                    st.warning("Para projetar por fonte, escolha janeiro como mês inicial.")
                    return
                consulta = matriz.selecao(consulta)
                taxa, _ = an.parametros(consulta)
                consulta = dict(consulta, taxa_cenario=taxa, simulacao="fonte")
            if consulta is not None and projecao and not consulta.get("filtro_fonte"):
                if inicio != 1 and not isinstance(k, tuple):
                    st.warning("Para projetar até 31/12, use janeiro como mês inicial.")
                    return
                if inicio == 1:
                    simulacao = cenarios.preparar(consulta)
                    if simulacao is None:
                        return
                    consulta = {**consulta, "simulacao": simulacao}
            if consulta is not None:
                if (
                    not curto
                    and p.get("consultado")
                    and (
                        isinstance(k, tuple) or p.get("referencia_anterior") is not None
                    )
                ):
                    historico.resumo(consulta)
                if curto:
                    if "busca_portal" not in ss:
                        corte = gerencial.recuperar_corte(consulta)
                        if not corte and gerencial.sem_execucao(consulta):
                            st.warning(gerencial.situacao_envio(consulta,0))
                            return
                        consulta = gerencial.ajustar_periodo(consulta,corte[0] if corte else None)
                        if corte and corte[0]%2==0:
                            retorno=gerencial.consultar(consulta["ibge"],consulta["ano"],corte[0]//2)
                            if corte[1] is not None:
                                retorno=(corte[1],*retorno[1:])
                            consulta["df_rreo"]=retorno[0]
                            return gerencial.exibir_consolidado(consulta,retorno)
                    resumo_orgao(matriz.selecao(consulta))
                else:
                    visualizar(consulta, k)
                if not curto and p.get("consultado") and execucao:
                    with st.expander("Movimentos mensais • 12 competências"):
                        tab = historico.movimentos(consulta)
                        if len(tab.columns) > 1:
                            st.dataframe(tab, hide_index=True)
                            st.caption(
                                "Movimentos recebidos do TCE-SP ou importados. Traço indica ausência de registro. Não some estágios diferentes da despesa."
                            )
                        else:
                            st.info(
                                "Sem movimentos mensais disponíveis para esta seleção."
                            )
        else:
            st.info(
                "Importe a base de movimentos para abrir o relatório."
                if arquivos
                else "Consulte os dados oficiais ou escolha outra origem de dados para gerar o relatório."
            )
    if p.get("consultado") or p["tcesp"].get("partes"):
        with st.expander("Conferir meses recebidos do TCE-SP"):
            cobertura(ss.pack)
    st.markdown(
        '<div class="vs-rodape">VS Santana Contabilidade LTDA • Relatórios de consulta e acompanhamento</div>',
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
