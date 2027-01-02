"""MSC orçamentária. Saldos acumulados e movimentos de competências consecutivas."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import logging
import time
import requests
import streamlit as st
import pandas as pd
import base_fiscal as db
import fiscal
from analises import fmt
import tcesp

TIPOS = ("msc5", "msc6")
DIMS = ["poder", "fonte", "funcao", "subfuncao", "natureza"]
COLS = ["inicial", "atualizada", "execucao", "liquidada", "paga"]
FUNCOES = dict(
    zip(
        range(1, 29),
        "Legislativa|Judiciária|Essencial à Justiça|Administração|Defesa nacional|Segurança pública|Relações exteriores|Assistência social|Previdência social|Saúde|Trabalho|Educação|Cultura|Direitos da cidadania|Urbanismo|Habitação|Saneamento|Gestão ambiental|Ciência e tecnologia|Agricultura|Organização agrária|Indústria|Comércio e serviços|Comunicações|Energia|Transporte|Desporto e lazer|Encargos especiais".split(
            "|"
        ),
    )
)
FUNCOES[99] = "Reserva de contingência"


def extrair(itens, ibge, ano, mes, classe):
    linhas = []
    vistos = set()
    for r in itens:
        entrada = r.get("entrada_msc")
        if entrada is not None:
            if entrada in vistos:
                raise ValueError("Identificador repetido na MSC")
            vistos.add(entrada)
        if (
            str(r["cod_ibge"]),
            r["exercicio"],
            r["mes_referencia"],
            r["classe_conta"],
            r["tipo_matriz"],
            r["tipo_valor"],
        ) != (str(ibge), ano, mes, classe, "MSCC", "ending_balance"):
            raise ValueError("Referência incompatível")
        conta = str(r["conta_contabil"])
        if classe == 5:
            if not conta.startswith(("52111", "52112", "52211")):
                continue
        elif not conta.startswith(
            (
                "6211",
                "6212",
                "6213",
                "62211",
                "62212",
                "6221301",
                "6221302",
                "6221303",
                "6221304",
            )
        ):
            continue
        v = Decimal(str(r["valor"])) * 100
        if (
            not v.is_finite()
            or v < 0
            or v != int(v)
            or r["natureza_conta"] not in ("D", "C")
        ):
            raise ValueError("Saldo inválido")
        v = int(v) * (1 if r["natureza_conta"] == ("D" if classe == 5 else "C") else -1)
        rec = conta[1:3] == "21"
        fonte = str(r.get("fonte_recursos") or "")
        if len(fonte) == 4:
            fonte = fonte[0] + "." + fonte[1:]
        fun = str(r.get("funcao") or "").zfill(2)
        sub = str(r.get("subfuncao") or "").zfill(3)
        natureza = str(r.get("natureza_receita" if rec else "natureza_despesa") or "")
        exe = v if conta.startswith(("6212", "6213", "62213")) else 0
        liq = v if conta.startswith(("6221303", "6221304")) else 0
        pago = v if conta.startswith("6221304") else 0
        linhas.append(
            [
                "rec" if rec else "des",
                str(r.get("poder_orgao") or ""),
                fonte,
                fun,
                sub,
                natureza,
                str(r.get("complemento_fonte") or "").strip(),
                ("receita" if conta.startswith(("6212","6213")) else
                 "liquidacao" if conta.startswith(("6221303","6221304")) else
                 "empenho" if conta.startswith(("6221301","6221302")) else "orcamento"),
                v if classe == 5 else 0,
                v if classe == 6 else 0,
                exe,
                liq,
                pago,
            ]
        )
    if not linhas:
        return pd.DataFrame()
    cols = ["grupo", *DIMS, "co", "etapa_msc"]
    df = (
        pd.DataFrame(linhas, columns=cols + COLS)
        .groupby(cols, as_index=False)[COLS]
        .sum()
    )
    return df.assign(ibge=str(ibge), ano=ano, mes=mes, classe=classe)


def obter(ibge, ano, mes, classe):
    params = dict(
        id_ente=ibge,
        an_referencia=ano,
        me_referencia=mes,
        co_tipo_matriz="MSCC",
        classe_conta=classe,
        id_tv="ending_balance",
    )
    itens = []
    for _ in range(40):
        r = requests.get(
            fiscal.API + "msc_orcamentaria", params=params, timeout=(6, 25)
        )
        r.raise_for_status()
        d = r.json(parse_float=Decimal)
        if int(d.get("offset", 0)) != len(itens):
            raise ValueError("Página repetida")
        itens.extend(d["items"])
        if d["hasMore"] is False:
            return extrair(itens, ibge, ano, mes, classe)
        if not d["items"]:
            break
        params["offset"] = len(itens)
    raise ValueError("MSC incompleta")


def carregar_classe(ibge, ano, mes, classe, corte):
    def carregar(forcar=False):
        return db.consulta(ibge, ano, mes, "msc"+str(classe),
                           lambda: obter(ibge,ano,mes,classe), forcar=forcar)
    try:
        df=carregar()
        if (classe==6 and mes==corte and df is not None and not df.empty
                and not {"co","etapa_msc"}.issubset(df)):
            df=carregar(True)
        return df
    except Exception:
        logging.getLogger(__name__).exception("MSC IBGE=%s ano=%s mês=%s classe=%s",ibge,ano,mes,classe)
        return None


def atualizar(ibge, ano, fim, meses):
    def ler(chave):
        return carregar_classe(ibge,ano,*chave,fim)

    chaves = [(fim, 6), (fim, 5)] + [
        (m, 6) for m in sorted(set(meses), reverse=True) if 0 < m < fim
    ]
    with ThreadPoolExecutor(max_workers=3) as pool:
        return {
            (m, "msc" + str(c)): df
            for (m, c), df in zip(chaves, pool.map(ler, chaves))
            if df is not None and not df.empty
        }


_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="matriz")


@st.fragment(run_every=3)
def acompanhar(chave):
    job = st.session_state.get(chave)
    if not hasattr(job, "done"):
        return
    if job.done():
        try:
            st.session_state[chave] = job.result()
        except Exception:
            st.session_state[chave] = {}
        st.rerun()
    st.caption("Conferindo funções e competências na matriz do Siconfi…")


def carregar(p):
    ibge, ano, fim = p["ibge"], p["ano"], p["fim"]
    chave = f"orc_msc_{ibge}_{ano}_{fim}"
    if chave not in st.session_state:
        meses = range(1, fim + 1)
        st.session_state[chave] = _pool.submit(atualizar, ibge, ano, fim, meses)
    dados = st.session_state[chave]
    if hasattr(dados, "done"):
        acompanhar(chave)
        dados = db.carregar_lote(ibge, ano, 1, fim, TIPOS)
    return dict(p, matriz=dados)


def recorte(p, mes, classe=6):
    df = p.get("matriz", {}).get((mes, "msc" + str(classe)))
    if df is None or df.empty:
        return None
    for campo, esperado in (("ibge",p.get("ibge")),("ano",p.get("ano")),("mes",mes),("classe",classe)):
        if esperado is not None and campo in df and not df[campo].astype(str).eq(str(esperado)).all():
            return None
    if p.get("orgao"):
        if tcesp.categoria(p["orgao"]) != "Câmara":
            return None
        df = df[df.poder.eq("20231")]
    if p.get("filtro_fonte"):
        campo, cod = p["filtro_fonte"]
        if campo != "Fonte STN":
            return None
        df = df[df.fonte.eq(cod)]
    return df if len(df) else None


def totais(p, m):
    df = recorte(p, m)
    v = {}
    if df is None:
        return v
    for k, nomes in (
        ("rec", ["Receita arrecadada"]),
        ("des", ["Empenhada", "Liquidada", "Paga"]),
    ):
        tab = df[df.grupo.eq(k)]
        if len(tab):
            for col, n in zip(COLS[2:], nomes):
                v[n] = int(tab[col].sum())
    return v


def movimentos(p, m):
    atual = totais(p, m)
    if m == 1:
        return {k: v / 100 for k, v in atual.items()}
    ant = totais(p, m - 1)
    return {k: (v - ant[k]) / 100 for k, v in atual.items() if k in ant}


def quadros(p):
    if p.get("inicio", 1) != 1:
        return []
    fim = p["fim"]
    a, b = recorte(p, fim, 5), recorte(p, fim)
    if b is None:
        return []
    saida = []
    for k, campo, titulo in [
        ("des", "funcao", "Despesas por função"),
    ]:
        tab = b[b.grupo.eq(k)]
        if tab.empty:
            continue
        chave = [campo]
        cols = COLS[:3] if k == "rec" else COLS
        inic = a[a.grupo.eq(k)] if a is not None else None
        base = pd.concat([tab, inic], ignore_index=True).groupby(chave)[cols].sum()

        def valores(r):
            return [
                (
                    fmt(int(r[c]) / 100)
                    if c != "inicial" or inic is not None and len(inic)
                    else "—"
                )
                for c in cols
            ]

        linhas = []
        for cod, r in base.iterrows():
            rotulo = cod or "Sem classificação"
            if campo == "funcao" and cod.isdecimal():
                rotulo = cod + " • " + FUNCOES.get(int(cod), "Outras")
            linhas.append([rotulo, *valores(r)])
        linhas.append(["Total", *valores(base.sum())])
        nota = "Siconfi • MSC orçamentária acumulada. Classes 5 e 6. Classificação por função."
        if inic is None or inic.empty:
            nota += " Orçamento inicial indisponível."
        nota += " " + db.aviso(a, b)
        saida.append(
            (
                titulo,
                [
                    {
                        "fonte": "Fonte STN",
                        "funcao": "Função",
                    }[campo],
                    "Inicial",
                    "Atualizada",
                    *(
                        ["Arrecadada"]
                        if k == "rec"
                        else ["Empenhada", "Liquidada", "Paga"]
                    ),
                ],
                linhas,
                nota,
            )
        )
    return saida


def selecao(p):
    """Transforma os saldos da STN em linhas de conferência sob o mesmo filtro."""
    filtro = p.get("filtro_fonte")
    camara = tcesp.categoria(p.get("orgao") or "") == "Câmara"
    if p.get("inicio") != 1 or (filtro and filtro[0] != "Fonte STN") or (not filtro and not camara):
        return p
    import orcamento

    fim = p["fim"]
    df = recorte(p, fim)
    if df is None:
        return p
    ant = recorte(p, fim, 5)
    quadros = dict(p.get("quadros", {}))
    mensal = movimentos(p, fim)
    usados = []
    for k in ("rec", "des"):
        if camara and k == "rec":
            continue
        if k in quadros:
            existente = quadros[k]
            if p.get("orgao"):
                existente = existente[existente["Órgão"] == p["orgao"]]
            if filtro:
                existente = existente[existente[filtro[0]] == filtro[1]]
            if not existente.empty:
                continue
        tab = df[df.grupo.eq(k)]
        if tab.empty:
            continue
        ini = ant[ant.grupo.eq(k)] if ant is not None else None
        tab = pd.concat([tab, ini]).groupby(["natureza","fonte"], as_index=False)[COLS].sum()
        tabela = pd.DataFrame(
            {
                "Código": tab.natureza,
                "Fonte STN": tab.fonte,
                "Fonte de recurso": "",
                "Órgão": p.get("orgao") or "Consolidado",
            }
        )
        for campo, valor in zip(
            orcamento.CAMPOS[k],
            ["inicial", "atualizada", None, "execucao", "liquidada", "paga"],
        ):
            tabela[campo] = (
                tab[valor]
                if valor and (valor != "inicial" or ini is not None and not ini.empty)
                else None
            )
        quadros[k] = tabela
        usados.extend(["Receita arrecadada"] if k=="rec" else ["Empenhada","Liquidada","Paga"])
    return dict(p, quadros=quadros, msc_mensal={k:v for k,v in mensal.items() if k in usados}) if usados else p


def divergencias(p, d):
    """Confronta apenas saldos municipais do mesmo encerramento bimestral."""
    fim = p["fim"]
    if p.get("orgao") or p.get("filtro_fonte") or p.get("inicio", 1) != 1 or fim % 2:
        return []
    a = fiscal.anexo(d, 1)
    for col, valor in (("cod_ibge", p.get("ibge")), ("exercicio", p["ano"]), ("periodo", fim // 2)):
        if col in a and not a[col].astype(str).eq(str(valor)).all():
            return []
    df = recorte(p, fim)
    if df is None or a.empty:
        return []
    rec, emp, pago = fiscal.conta(a)
    linhas = []
    for grupo, nome, campo, declarado in [
        ("rec", "Receita arrecadada", "execucao", rec),
        ("des", "Dotação atualizada", "atualizada", fiscal.cel(a, "TotalDespesas", "DOTAÇÃO ATUALIZADA.*")),
        ("des", "Empenhos", "execucao", emp),
        ("des", "Liquidações", "liquidada", fiscal.liquidada(a)),
        ("des", "Pagamentos", "paga", pago),
    ]:
        serie = df.loc[df.grupo.eq(grupo), campo]
        if declarado is None or serie.empty or serie.isna().any():
            continue
        saldo = int(serie.sum()) / 100
        diferenca = fiscal.calc(saldo, declarado)
        if diferenca:
            if nome == "Dotação atualizada":
                reserva = fiscal.cel(a, "ReservaDoRPPS", "DOTAÇÃO ATUALIZADA.*")
                rpps = df.loc[df.grupo.eq("des") & df.poder.eq("10132") & df.funcao.eq("99")]
                if reserva == diferenca and not rpps.empty and int(rpps.atualizada.sum()) / 100 == reserva:
                    nome += " • reserva do RPPS"
            linhas.append([nome, fmt(saldo), fmt(declarado), fmt(diferenca)])
            if nome == "Pagamentos":
                detalhes = []
                for prefixo, codigo, rotulo in [
                    ("31", "PessoalEEncargosSociais", "Pessoal e encargos"),
                    ("32", "JurosEEncargosDaDivida", "Juros e encargos"),
                    ("33", "OutrasDespesasCorrentes", "Outras despesas correntes"),
                    ("44", "Investimentos", "Investimentos"),
                    ("45", "InversoesFinanceiras", "Inversões financeiras"),
                    ("46", "AmortizacaoDaDivida", "Amortização da dívida"),
                ]:
                    valor = fiscal.cel(a, codigo, "DESPESAS PAGAS ATÉ O BIMESTRE.*")
                    grupo_pago = df.loc[df.grupo.eq("des") & df.natureza.str.startswith(prefixo), "paga"]
                    if valor is None or grupo_pago.empty:
                        continue
                    soma = int(grupo_pago.sum()) / 100
                    delta = fiscal.calc(soma, valor)
                    if delta:
                        detalhes.append([rotulo, soma, valor, delta])
                if round(sum(x[-1] for x in detalhes), 2) == diferenca:
                    linhas.extend([f"Parcela • {label}", fmt(x), fmt(y), fmt(z)] for label,x,y,z in detalhes)
    return linhas


def complementar(p, d, paginas, titulos):
    visoes = quadros(p)
    if visoes:
        conferir = divergencias(p, d)
        if conferir:
            visoes.append((
                "Divergências entre MSC e RREO",
                ["Indicador", "MSC", "RREO", "MSC menos RREO"],
                conferir,
                "As parcelas detalham a diferença nos pagamentos. Não as some ao total. A indicação de reserva do RPPS identifica coincidência de valores na MSC e no RREO. Confira o escopo antes de concluir.",
            ))
        if paginas and any(
            q[0].startswith("Receitas identificadas") for q in paginas[0]
        ):
            indice = next(
                i
                for i, q in enumerate(paginas[0])
                if q[0].startswith("Receitas identificadas")
            )
            paginas[0][indice + 1 : indice + 1] = [
                q for q in visoes if q[0] == "Despesas por função"
            ]
            visoes = [q for q in visoes if q[0] != "Despesas por função"]
        if visoes:
            paginas.append(visoes)
            titulos.append("Conferência da execução")
