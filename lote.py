"""Seleção e emissão conjunta dos relatórios da origem ativa."""

import hashlib
import io
import pickle

import pypdfium2 as pdfium
import requests
import streamlit as st

import audesp
import cenarios
import dados_abertos
import fiscal
import orcamento
import previa
import tcesp
from impressao import imprimir

EXCLUSOES = {"educ", "fundeb", "eti", "rp", "saude", "aud", "resumo", "rreo"}


def opcoes_perfil(grupo):
    return {
        k: n
        for k, n in fiscal.REL.items()
        if grupo in ("Consolidado", "Prefeitura") or k not in EXCLUSOES
    }


def referencias(p):
    return (
        p.get("perfil") in ("Prefeitura", "Câmara")
        and p.get("inicio") == 1
        and p.get("fim", 1) % 2 == 0
        and not p.get("filtro_fonte")
    )


def selecionar(opcoes, grupo):
    if not st.toggle("Selecionar vários quadros", key="lote_" + grupo):
        return None
    if grupo.startswith("Consultas oficiais_"):
        st.caption(
            "Análise completa • use Marcar todos para selecionar os quadros do perfil. Demonstrativos fiscais municipais e por Poder mantêm a abrangência oficial."
        )
    prefixo = "quadro_" + grupo + "_"
    a, b = st.columns(2)
    todos = a.button("Marcar todos", key=prefixo + "todos", width="stretch")
    limpar = b.button("Limpar seleção", key=prefixo + "limpar", width="stretch")
    colunas = st.columns(2)
    marcados = []
    for i, (k, nome) in enumerate(opcoes.items()):
        chave = prefixo + k
        if todos or limpar:
            st.session_state[chave] = todos
        if colunas[i % 2].checkbox(nome, key=chave):
            marcados.append(k)
    st.caption(f"{len(marcados)} de {len(opcoes)} quadros selecionados")
    return tuple(marcados)


def juntar(documentos):
    buf = io.BytesIO()
    with previa._lock, pdfium.PdfDocument.new() as saida:
        for data in documentos:
            with pdfium.PdfDocument(data) as origem:
                saida.import_pages(origem)
        saida.save(buf)
    return buf.getvalue()


def gerar(
    p,
    keys,
    *,
    poder="E",
    fonte="Siconfi",
    rcl="Siconfi",
    local=None,
    comunidade=None,
    comparar=None,
):
    docs = []
    faltantes = []
    avisos = []
    restrito = (
        comunidade is None and not p.get("independente") and not tcesp.compativel(p)
    )
    if restrito:
        fonte = "TCE-SP"
    for k in keys:
        simulado = k in cenarios.TEMAS and p.get("simulacao")
        if (
            restrito
            and not simulado
            and k not in ("rec", "des", "emendas")
            and not (
                referencias(p)
                and (
                    k in ("rgf", "pessoal", "rcl")
                    or p["perfil"] == "Prefeitura"
                    and k not in cenarios.TEMAS
                )
            )
        ):
            faltantes.append(k)
            continue
        dados = p
        if simulado:
            r = cenarios.relatorio(p, k)
        elif comunidade is not None:
            r = dados_abertos.quadro(comunidade, k)
        elif p.get("independente"):
            dados = {**p, "local": local}
            r = audesp.quadro(local, p["ano"], k)
        elif k == "emendas" or (
            k in ("rec", "des") and k in p.get("quadros", {}) and p.get("inicio") == 1
        ):
            r = orcamento.relatorio(p, k)
        elif k == "aud":
            if not local:
                faltantes.append(k)
                continue
            dados = {**p, "local": local}
            r = comparar(p, local)
        elif k in ("rec", "des") and fonte == "TCE-SP":
            r = tcesp.relatorio(p, k)
            if not r[2] and not restrito and not p["df_rreo"].empty:
                r = fiscal.relatorio(p, k, poder)
                if r[2]:
                    avisos.append(
                        f"{fiscal.REL[k]} • sem registros no TCE-SP. Quadro do Siconfi identificado no PDF."
                    )
            if "parcial" in r[1].lower():
                avisos.append(f"{fiscal.REL[k]} • {r[1]}")
        elif k == "rcl" and rcl == "TCE-SP":
            r = (
                "TCE-SP • RCL mensal",
                p["rcl_origem"] + " • Valores mensais sem somar competências.",
                [("RCL mensal", p["rcl_tce"])],
            )
        else:
            r = fiscal.relatorio(p, k, poder)
            if restrito and referencias(p) and k not in ("pessoal", "rgf"):
                r = ("Consolidado municipal • " + r[0], *r[1:])
        if not r[2] or not any(df.iloc[:, 1:].notna().any().any() for _, df in r[2]):
            faltantes.append(k)
            continue
        docs.append(imprimir(dados, k, r))
    return (juntar(docs) if docs else None), faltantes, avisos


def emitir(p, keys, *, comunidade=None, comparar=None):
    if not keys:
        st.info("Marque os quadros desejados ou use Marcar todos.")
        return
    poder = "E"
    fonte = rcl = "Siconfi"
    local = None
    oficial = not p.get("independente")
    restrito = oficial and comunidade is None and not tcesp.compativel(p)
    if restrito:
        fonte = "TCE-SP"
        st.info(
            "O PDF identifica a abrangência dos quadros disponíveis. A execução isolada não é substituída por totais municipais."
        )
    if (
        not restrito
        and comunidade is None
        and (not oficial or "aud" in keys)
        and p.get("locais")
    ):
        opcoes = list(p["locais"])
        preferida = st.session_state.get("saldo_escolhido")
        escolha = st.selectbox(
            "Balancete ou lançamento" if not oficial else "Balancete para conferência",
            opcoes,
            index=opcoes.index(preferida) if preferida in opcoes else 0,
            key="saldo_lote",
        )
        local = p["locais"][escolha]
    if not oficial and comunidade is None and not local:
        st.info("Inclua os dados do mês em Relatórios antes de gerar o PDF.")
        return
    if oficial and p.get("quadros") and p.get("inicio") == 1:
        st.info(
            "Os quadros importados têm prioridade no lote. A origem abaixo se aplica apenas aos demais quadros de execução."
        )
    if (
        oficial
        and not restrito
        and {"rec", "des"}.intersection(keys) - set(p.get("quadros", {}))
    ):
        opcoes = ["Siconfi", "TCE-SP"]
        preferida = p.get("preferida")
        idx = int(
            preferida == "TCE-SP"
            or (
                not preferida
                and (
                    "busca_portal" in st.session_state
                    or any(
                        k in keys and not p["tcesp"][tipo].empty
                        for k, tipo in [("rec", "receitas"), ("des", "despesas")]
                    )
                )
            )
        )
        fonte = st.selectbox(
            "Fonte da execução da receita e da despesa", opcoes, index=idx
        )
        if fonte == "TCE-SP":
            st.caption(
                "A fonte selecionada vale para a execução da receita e da despesa. Os demais quadros mantêm suas próprias fontes."
            )
    if oficial and not restrito and "rcl" in keys and "rcl_tce" in p:
        rcl = st.selectbox("Fonte da RCL", ["TCE-SP", "Siconfi"])
    rgf = (
        oficial
        and (not restrito or referencias(p))
        and bool({"pessoal", "rgf"}.intersection(keys))
    )
    if rgf:
        a, b = st.columns(2)
        freq = a.selectbox(
            "Periodicidade do RGF",
            ["Q", "S"],
            format_func={"Q": "Quadrimestral", "S": "Semestral"}.get,
        )
        poder = b.selectbox(
            "Poder",
            ["L"]
            if p.get("perfil") == "Câmara"
            else ["E"]
            if p.get("perfil") == "Prefeitura"
            else ["E", "L"],
            format_func={"E": "Executivo", "L": "Legislativo"}.get,
        )
        per = p["bimestre"] // (2 if freq == "Q" else 3)
        p = {**p, "freq": freq, "periodo": per}
        if per:
            st.caption(
                f"Pessoal e RGF • {per}º "
                + ("quadrimestre" if freq == "Q" else "semestre")
                + f" de {p['ano']}"
            )
        else:
            st.warning(
                "Ainda não há período encerrado para a periodicidade do RGF escolhida."
            )
    if oficial and not restrito:
        st.caption(
            "O PDF reúne os quadros individuais em A4. RREO e RGF incluem todos os anexos disponíveis quando marcados."
        )
    # A chave também muda se uma importação substituir saldos no mesmo período.
    assinatura = hashlib.sha256(
        pickle.dumps((p, keys, poder, fonte, rcl, local, comunidade), protocol=5)
    ).hexdigest()
    ss = st.session_state
    automatico = oficial and (
        p.get("consultado") or bool(p.get("tcesp", {}).get("partes"))
    )
    a, b = st.columns(2)
    criar = automatico or a.button(
        "Gerar PDF da seleção", type="primary", width="stretch"
    )
    direto = False if automatico else b.button("Imprimir seleção", width="stretch")
    if (criar or direto) and ss.get("pdf_lote", (None,))[0] != assinatura:
        ss.pop("pdf_lote", None)
        with st.spinner("Preparando os quadros selecionados…"):
            falha = False
            if rgf and per:
                try:
                    chave = (p["ibge"], p["ano"], per, poder, freq)
                    if ss.get("rgf_lote", (None,))[0] != chave:
                        ss.rgf_lote = (chave, fiscal.consultar(*chave))
                    p["df_rgf_" + poder.lower()] = ss.rgf_lote[1]
                except (requests.RequestException, KeyError, ValueError, TypeError):
                    falha = True
            data, ausentes, avisos = gerar(
                p,
                keys,
                poder=poder,
                fonte=fonte,
                rcl=rcl,
                local=local,
                comunidade=comunidade,
                comparar=comparar,
            )
            if falha:
                avisos.append("Não foi possível consultar o RGF no Siconfi.")
            ss.pdf_lote = (assinatura, data, ausentes, avisos)
    if ss.get("pdf_lote", (None,))[0] != assinatura:
        return
    _, data, ausentes, avisos = ss.pdf_lote
    for msg in avisos:
        st.warning(msg)
    if ausentes and "busca_portal" not in ss:
        st.warning(
            "Sem dados para inclusão no PDF • "
            + ", ".join(
                fiscal.REL[k] if oficial or k != "aud" else "Resumo da execução mensal"
                for k in ausentes
            )
        )
    if not data:
        if automatico and "busca_portal" in ss:
            st.info("Aguardando os dados para abrir a prévia automaticamente.")
        return
    if automatico and "busca_portal" in ss:
        st.info(
            "Prévia em atualização. Os quadros serão completados à medida que os dados chegarem."
        )
    st.success(f"{len(keys) - len(ausentes)} de {len(keys)} quadros no PDF.")
    periodo = f"B{p['bimestre']}" if oficial else f"M{p['mes']:02d}"
    if oficial and "inicio" in p:
        periodo = f"M{p['inicio']:02d}_M{p['fim']:02d}"
        if p.get("orgao"):
            periodo += "_Isolado_" + dados_abertos.normal(p["orgao"])[:60]
    elif local:
        periodo = f"M{local.get('inicio', 1):02d}_M{local['mes']:02d}_{local['tipo']}"
    if p.get("filtro_fonte"):
        periodo += "_" + "_".join(p["filtro_fonte"]).replace(" ", "_")
    nome = f"VS_{p['ibge']}_{p['ano']}_{periodo}_Quadros.pdf"
    previa.exibir(data, nome, "Visualizar", imprimir_agora=direto and not ausentes)
    if direto and ausentes:
        st.info(
            "Confira os quadros ausentes e clique em Imprimir para imprimir os disponíveis."
        )
