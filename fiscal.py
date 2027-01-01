import threading
import time
from decimal import ROUND_HALF_UP, Decimal

import pandas as pd
import requests
import streamlit as st

import conferencia as conf
import base_fiscal as db
from complementos import quadros

REL = {
    "rec": "Execução da Receita",
    "des": "Execução da Despesa",
    "emendas": "Emendas impositivas • Rastreabilidade",
    "pri": "Resultado Primário",
    "nom": "Resultado Nominal",
    "prec": "Receita Projetada",
    "pdes": "Despesa Projetada",
    "fin": "Relatório Financeiro",
    "pfin": "Projeção Financeira",
    "pessoal": "Despesa com Pessoal",
    "educ": "Despesa com Ensino",
    "fundeb": "Despesa com o FUNDEB",
    "eti": "Despesa com ETI",
    "rcl": "Receita Corrente Líquida",
    "rp": "Restos a Pagar",
    "saude": "Aplicação em Saúde",
    "orc": "Resultado da Execução Orçamentária",
    "aud": "Execução mensal e conferência com o RREO",
    "resumo": "Resumo da execução orçamentária",
    "rreo": "RREO • Relatório Resumido da Execução Orçamentária",
    "rgf": "RGF • Relatório de Gestão Fiscal",
}
MDF = "https://www.gov.br/tesouronacional/pt-br/contabilidade-e-custos/manuais/manual-de-demonstrativos-fiscais-mdf"
API = "https://apidatalake.tesouro.gov.br/ords/siconfi/tt/"


@st.cache_resource
def limite():
    return threading.Lock(), [0.0]


def entidade_municipal(df, ibge, ano, per, poder, freq):
    """O mesmo IBGE pode conter declarações de consórcios e da Prefeitura."""
    if df is None or df.empty:
        return pd.DataFrame()
    for campo, esperado in (("cod_ibge", ibge), ("exercicio", ano),
                            ("periodo", per), ("periodicidade", freq)):
        if campo not in df or not df[campo].astype(str).eq(str(esperado)).all():
            raise ValueError("Demonstrativo fora do período ou município solicitado")
    if poder and ("co_poder" not in df or not df.co_poder.fillna("").eq(poder).all()):
        raise ValueError("Poder divergente no RGF")
    if "instituicao" not in df:
        raise ValueError("Instituição não identificada")
    nomes = df.instituicao.fillna("").astype(str)
    def normalizar(nome):
        import unicodedata
        texto = unicodedata.normalize("NFKD", nome.casefold())
        return " ".join("".join(c for c in texto if not unicodedata.combining(c)).split())
    prefixos = ("camara ",) if poder == "L" else ("prefeitura ", "municipio de ", "municipio da ", "municipio do ")
    validos = {nome: normalizar(nome) for nome in nomes.unique()}
    validos = {k:v for k,v in validos.items() if v.startswith(prefixos)}
    if not validos:
        return df.iloc[:0].copy()
    if len(set(validos.values())) != 1:
        raise ValueError("Mais de uma instituição compatível no demonstrativo")
    mask = nomes.isin(validos)
    return df if mask.all() else df.loc[mask].copy()


class _SemCache(Exception):
    """Dados vazios ou de reserva precisam de nova verificação na próxima consulta."""


@st.cache_data(ttl=180, max_entries=48, show_spinner=False)
def _consulta_curta(ibge, ano, per, poder, freq, _forcar=False):
    tipo = ("rgf_" + freq + poder) if poder else "rreo"
    dados = db.consulta(
        ibge, ano, per, tipo, lambda: _obter(ibge, ano, per, poder, freq), _forcar
    )
    dados = entidade_municipal(dados, ibge, ano, per, poder, freq)
    if dados.empty or dados.attrs.get("reserva"):
        raise _SemCache(dados)
    return dados


def consultar_oficial(ibge, ano, per, poder="", freq="B", forcar=False):
    args = (str(ibge), ano, per, poder, freq)
    if forcar:
        _consulta_curta.clear(*args)
    try:
        return _consulta_curta(*args, _forcar=forcar)
    except _SemCache as exc:
        return exc.args[0]


def consultar(ibge, ano, per, poder="", freq="B"):
    # Os botões Atualizar invalidam a mesma chave usada pelos demais quadros.
    try:
        return _consulta_curta(str(ibge), ano, per, poder, freq, _forcar=True)
    except _SemCache as exc:
        return exc.args[0]


def _invalidar(ibge=None, ano=None, per=None, poder="", freq="B"):
    if ibge is None:
        _consulta_curta.clear()
    else:
        _consulta_curta.clear(str(ibge), ano, per, poder, freq)


consultar.clear = _invalidar


def _obter(ibge, ano, per, poder="", freq="B"):
    if poder and freq == "S":
        dados = _demonstrativo_oficial(ibge, ano, per, poder, freq, "RGF Simplificado")
        if not dados.empty:
            return dados
    dados = _demonstrativo_oficial(ibge, ano, per, poder, freq)
    if dados.empty and poder and freq == "Q":
        return _demonstrativo_oficial(ibge, ano, per, poder, freq, "RGF Simplificado")
    if dados.empty and not poder and freq=="B":
        return _demonstrativo_oficial(ibge, ano, per, poder, freq, "RREO Simplificado")
    return dados


def _demonstrativo_oficial(ibge, ano, per, poder, freq, modelo=None):
    tipo = "rgf" if poder else "rreo"
    params = dict(
        id_ente=ibge,
        an_exercicio=ano,
        nr_periodo=per,
        co_tipo_demonstrativo=modelo or tipo.upper(),
    )
    if poder:
        params.update(in_periodicidade=freq, co_poder=poder)
    rows = []
    for _ in range(50):
        for tentativa in range(2):
            lock, clock = limite()
            with lock:
                espera = clock[0] + 1.05 - time.monotonic()
                if espera > 12:
                    raise requests.HTTPError("Siconfi solicitou uma pausa nas consultas.")
                time.sleep(max(0, espera))
                clock[0] = time.monotonic()
            try:
                r = requests.get(API + tipo, params=params, timeout=(6, 32))
            except (requests.Timeout, requests.ConnectionError):
                if tentativa:
                    raise
                continue
            if r.status_code == 429:
                # Respeitar a pausa indicada para todas as sessões. Em esperas
                # longas, permitir que a consulta recupere a reserva disponível.
                from tcesp import prazo
                pausa = prazo(r.headers.get("Retry-After") or "4")
                with lock:
                    clock[0] = max(clock[0], time.monotonic() + pausa)
                if not tentativa and pausa <= 10:
                    continue
                break
            if r.status_code not in (502,503,504) or tentativa or r.headers.get("Retry-After"):
                break
        r.raise_for_status()
        data = r.json()
        if data.get("offset",params.get("offset",0)) != params.get("offset",0):
            raise ValueError("Página do Siconfi fora de sequência")
        part = data["items"]
        if not isinstance(part,list) or data.get("count",len(part)) != len(part):
            raise ValueError("Quantidade de registros incompatível no Siconfi")
        if not part and data.get("hasMore"):
            raise ValueError()
        for x in part:
            if (
                str(x["cod_ibge"]) != str(ibge)
                or int(x["exercicio"]) != ano
                or int(x["periodo"]) != per
                or x["periodicidade"] != freq
                or (poder and x["co_poder"] != poder)
            ):
                raise ValueError()
        rows.extend(part)
        if not data.get("hasMore"):
            break
        params["offset"] = len(rows)
    else:
        raise ValueError()
    df = entidade_municipal(pd.DataFrame(rows), ibge, ano, per, poder, freq)
    if not df.empty:
        df["valor"] = pd.to_numeric(df.valor, errors="raise")
        for c in ["anexo", "conta", "cod_conta", "coluna"]:
            df[c] = df[c].fillna("").map(lambda v: " ".join(str(v).split()))
    return df


def anexo(df, n):
    if df.empty:
        return pd.DataFrame(columns=["conta", "cod_conta", "coluna", "valor"])
    return df[df.anexo.str.contains(rf"(?i)anexo\s*0*{n}$")].copy()


def cel(df, code, col):
    r = (
        df.loc[
            df.cod_conta.eq(code) & df.coluna.str.fullmatch(col, case=False), "valor"
        ]
        .dropna()
        .unique()
    )
    return float(r[0]) if len(r) == 1 else None


def conta(a):
    return [
        cel(a, "TotalReceitas", r"Até o Bimestre( \(c\))?"),
        cel(a, "TotalDespesas", r"DESPESAS EMPENHADAS ATÉ O BIMESTRE( \(f\))?"),
        cel(a, "TotalDespesas", r"DESPESAS PAGAS ATÉ O BIMESTRE( \(j\))?"),
    ]


def liquidada(a):
    return cel(a, "TotalDespesas", r"DESPESAS LIQUIDADAS ATÉ O BIMESTRE( \(h\))?")


def calc(x, y):
    if x is not None and y is not None:
        return float(Decimal(str(x)) - Decimal(str(y)))


def tabela(df):
    if df.empty:
        return pd.DataFrame()
    keys = ["cod_conta", "conta"]
    work = df.copy()
    work["seq"] = work.groupby(keys + ["coluna"], sort=False).cumcount()
    return (
        work.pivot(index=keys + ["seq"], columns="coluna", values="valor")
        .reindex(
            index=pd.MultiIndex.from_frame(work[keys + ["seq"]].drop_duplicates()),
            columns=df.coluna.unique(),
        )
        .reset_index()
        .drop(columns=["cod_conta", "seq"])
        .rename(columns={"conta": "Especificação"})
    )


def proj(x, b):
    if pd.isna(x):
        return None
    return float(
        (Decimal(str(x)) * 6 / b).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    )


def relatorio(p, k, poder="E"):
    if k == "emendas":
        import orcamento

        return orcamento.relatorio(p, k)
    b = p["bimestre"]
    d = p["df_rreo"]
    if k in ("rreo", "rgf"):
        return demonstrativo(
            d if k == "rreo" else p["df_rgf_" + poder.lower()],
            None,
            "" if k == "rreo" else poder,
        )
    a = anexo(d, 1)
    rec, des, pag = conta(a)
    blocos = []
    ref = "RREO • Anexo 1 • Balanço orçamentário"
    nota = "Valores declarados no Siconfi. Somente linhas disponíveis. Traço indica ausência de informação."

    def add(title, df):
        if not df.empty and df.iloc[:, 1:].notna().any().any():
            blocos.append((title, df))

    def painel(title, rows):
        add(title, pd.DataFrame(rows, columns=["Especificação", "Até o bimestre (R$)"]))

    if k == "resumo":
        liq = liquidada(a)
        painel(
            "Execução acumulada",
            [
                ("Receita realizada", rec),
                ("Despesa empenhada", des),
                ("Despesa liquidada", liq),
                ("Despesa paga", pag),
                ("Resultado orçamentário", calc(rec, des if b == 6 else liq)),
                ("Fluxo financeiro orçamentário", calc(rec, pag)),
            ],
        )
        nota += (
            " Resultado sobre despesa "
            + ("empenhada." if b == 6 else "liquidada.")
            + " Fluxo financeiro sobre despesa paga."
        )
    elif k in ("rec", "des", "prec", "pdes"):
        receita = k.endswith("rec")
        mask = a.coluna.str.contains(
            r"^(?:PREVISÃO|No Bimestre|Até o Bimestre|%|SALDO \(a)", case=False
        )
        base = a[mask if receita else ~mask]
        if k in ("rec", "des"):
            base = base[
                base.coluna.str.contains(
                    "ATÉ O BIMESTRE|^PREVISÃO|^DOTAÇÃO", case=False
                )
            ].copy()
            base["coluna"] = base.coluna.str.replace(
                r"(?i)ATÉ O BIMESTRE.*",
                "ACUMULADO (R$)" if receita else "ACUMULADAS (R$)",
                regex=True,
            )
            ref = "Siconfi • Consolidado municipal • RREO, Anexo 1"
            nota += " O RREO informa o acumulado. Para ver também o mês, consulte o TCE-SP ou use saldos mensais do XML AUDESP ou da inclusão manual."
            orcado = cel(
                a,
                "TotalReceitas" if receita else "TotalDespesas",
                r"PREVISÃO ATUALIZADA.*" if receita else r"DOTAÇÃO ATUALIZADA.*",
            )
            taxa = conf.percentual(rec if receita else des, orcado)
            if taxa is not None:
                nota += (
                    f" Execução de {conf.numero(taxa)}% sobre o orçamento atualizado."
                )
        t = tabela(base)
        if not t.empty and k.startswith("p"):
            ref = "Estudo gerencial • Base no RREO, Anexo 1"
            nota = "Média mensal acumulada × 12. Base de despesa empenhada. Sem ajuste sazonal ou limitação à dotação. No 6º bimestre, valor realizado."
            busca = (
                ["PREVISÃO ATUALIZADA", "ATÉ O BIMESTRE"]
                if receita
                else ["DOTAÇÃO ATUALIZADA", "DESPESAS EMPENHADAS ATÉ"]
            )
            out = t[["Especificação"]].copy()
            for termo, n in zip(busca, ["Orçamento atualizado", "Acumulado"]):
                cols = [c for c in t if c.upper().startswith(termo)]
                out[n] = t[cols[0]] if len(cols) == 1 else None
            out["Média mensal"] = pd.to_numeric(out.Acumulado) / (2 * b)
            out["Projeção anual"] = out.Acumulado.map(lambda v: proj(v, b))
            out["Projeção menos orçamento"] = pd.to_numeric(
                out["Projeção anual"]
            ) - pd.to_numeric(out["Orçamento atualizado"])
            add("Estimativa de encerramento", out.dropna(subset=["Acumulado"]))
        else:
            add("Receitas orçamentárias" if receita else "Despesas orçamentárias", t)
    elif k in ("orc", "fin", "pfin"):
        if k == "pfin":
            ref = "Estudo gerencial • RREO, Anexo 1"
            nota = "Projeção linear para 12 meses das receitas realizadas e pagamentos orçamentários do exercício."
            rec, pag = proj(rec, b), proj(pag, b)
        if k == "orc":
            liq = liquidada(a)
            nota = "Anexo 1 • A apuração considera a despesa liquidada até o 5º bimestre e a empenhada no encerramento. A comparação com empenhos é apresentada à parte."
            painel(
                "Apuração orçamentária",
                [
                    ("Receitas realizadas (V)", rec),
                    ("Despesas empenhadas (XII)", des),
                    ("Despesas liquidadas (XII)", liq),
                    (
                        "Resultado orçamentário (V − XII)",
                        calc(rec, des if b == 6 else liq),
                    ),
                    ("Comparativo gerencial • receita menos empenhos", calc(rec, des)),
                ],
            )
        else:
            if k == "fin":
                ref = "Indicador gerencial • RREO, Anexo 1"
                nota = "Fluxo orçamentário do exercício. Exclui saldo inicial, restos a pagar e fluxos extraorçamentários. Não constitui superávit financeiro patrimonial."
            painel(
                "Fluxo orçamentário" if k == "fin" else "Estimativa anual",
                [
                    ("Receita realizada" if k == "fin" else "Receita projetada", rec),
                    ("Despesa paga" if k == "fin" else "Pagamento projetado", pag),
                    ("Resultado da execução", calc(rec, pag)),
                ],
            )
            if k == "pfin" and blocos:
                blocos[0][1].columns = ["Especificação", "Projeção anual (R$)"]
            if k == "fin" and p.get("caixa") and rec is not None and pag is not None:
                s, ent, sai = p["caixa"]
                painel(
                    "Conciliação complementar • valores informados",
                    [
                        ("Saldo inicial", s),
                        ("Outros ingressos", ent),
                        ("Outros pagamentos, inclusive RP", sai),
                        ("Saldo final estimado", s + rec - pag + ent - sai),
                    ],
                )
    elif k in ("pri", "nom"):
        ref = "RREO • Anexo 6 • Resultados primário e nominal"
        f = anexo(d, 6)
        col = f.coluna.str.upper()
        prim = k == "pri"
        sel = f.cod_conta.str.contains(
            "ResultadoPrimario" if prim else "ResultadoNominal", case=False
        )
        add("Resultados e meta fiscal da LDO", tabela(f[sel]))
        if blocos:
            if prim:
                add(
                    "Acima da linha • receitas primárias",
                    tabela(
                        f[
                            col.str.startswith(
                                ("PREVISÃO ATUALIZADA", "RECEITAS REALIZADAS")
                            )
                        ]
                    ),
                )
                add(
                    "Acima da linha • despesas e restos a pagar",
                    tabela(
                        f[
                            col.str.startswith(
                                ("DOTAÇÃO", "DESPESAS", "RESTOS", "LIQUIDADOS", "PAGOS")
                            )
                        ]
                    ),
                )
            else:
                add(
                    "Acima da linha • resultado primário e juros",
                    tabela(
                        f[
                            col.eq("VALOR INCORRIDO")
                            | f.cod_conta.eq("ResultadoPrimarioSemRPPSAcimaDaLinha")
                        ]
                    ),
                )
            add(
                "Abaixo da linha • dívida consolidada líquida",
                tabela(f[col.str.startswith(("EM 31", "ATÉ O BIMESTRE"))]),
            )
            add(
                "Ajustes metodológicos",
                tabela(f[col.eq("VALOR") & ~f.cod_conta.str.contains("Resultado")]),
            )
    elif k in ("educ", "saude", "fundeb", "eti"):
        n = 12 if k == "saude" else 8
        ref = f"RREO • Anexo {n} • " + ("ASPS" if n == 12 else "MDE")
        v = p.get("anexos", {}).get(n, {})
        if v:
            blocos = quadros(k, v, b)
            nota = "Complemento informado pelo usuário conforme o MDF 15. Somente linhas preenchidas."
            resumo, comentario = conf.aplicacao(k, v, b)
            blocos = resumo + blocos
            nota += comentario
            if k == "eti":
                nota += " Linha 15.2 • 4% da linha 6. Na ausência do indicador, usa a linha 12.2 liquidada (empenhada no encerramento), menos RPNP sem caixa."
        if not blocos and k != "eti":
            oficial = anexo(d, n)
            if not oficial.empty:
                add("Detalhamento publicado", tabela(oficial))
        if not blocos:
            f = anexo(d, 14)
            termo = {
                "educ": "manutenção e desenvolvimento do ensino",
                "saude": "serviços públicos de saúde",
                "fundeb": "fundeb",
                "eti": r"\bETI\b|tempo integral",
            }[k]
            add(
                "Indicadores divulgados • Anexo 14",
                tabela(f[f.conta.str.contains(termo, case=False)]),
            )
            ref = "RREO • Anexo 14 • Demonstrativo simplificado"
            nota = f"Síntese publicada. Para o detalhamento do Anexo {n}, use Relatórios → Importar e exportar dados."
            if blocos:
                t = blocos[0][1]
                pct = next((c for c in t if c.lower().startswith("% aplicado")), None)
                minimo = next((c for c in t if c.lower().startswith("% mínimo")), None)
                if not pct or t[pct].isna().any():
                    nota += " Percentual aplicado indisponível em uma ou mais linhas. O mínimo exigido não informa quanto foi aplicado."
                if pct and minimo:
                    for _, linha in t.dropna(subset=[pct, minimo]).iterrows():
                        nota += f" {linha.iloc[0]} • {conf.numero(linha[pct])}% aplicados, referência de {conf.numero(linha[minimo])}%."
        if p.get("rubricas") and not p.get("orgao"):
            import apuracao

            calculos = apuracao.calcular(p["rubricas"], p["ano"])
            indices = {"educ": [0], "fundeb": [1, 3], "saude": [2], "eti": [4]}[k]
            extras = []
            for i in indices:
                if i >= len(calculos):
                    continue
                titulo = list(calculos)[i]
                base, valor, pct, piso = calculos[titulo]
                if pct is None:
                    continue
                res, txt = conf.comparar(titulo, base, valor, piso)
                extras.extend(res)
                nota += txt
            if extras:
                ref = "Rubricas municipais • " + REL[k]
                nota = (
                    "Complemento calculado sobre rubricas municipais. Confira divergências com os valores publicados. "
                    + nota
                )
                blocos = extras + blocos
    elif k == "pessoal":
        ref = "RGF • Anexo 1 • " + ("Executivo" if poder == "E" else "Legislativo")
        f = anexo(p["df_rgf_" + poder.lower()], 1)
        legal = f.coluna.str.contains("^Valor$|% sobre", case=False)
        resumo, comentario = conf.pessoal(f, poder, cel)
        blocos.extend(resumo)
        nota += comentario
        add("Apuração do cumprimento do limite legal", tabela(f[legal]))
        add("Despesas executadas • últimos 12 meses", tabela(f[~legal]))
    else:
        n = 3 if k == "rcl" else 7
        ref = f"RREO • Anexo {n}"
        dados = anexo(d, n)
        if k == "rp":
            dados["cod_conta"] = "RP"
        add(REL[k], tabela(dados))
    if k in ("rec", "des") and blocos:
        extras, _ = totais_execucao(p, k)
        blocos = extras + blocos
    return ref, nota, blocos


def demonstrativo(df, selecionado, poder):
    partes = []
    if df.empty:
        return "Siconfi", "Sem declaração no período.", []
    if selecionado:
        df = df[df.anexo.eq(selecionado)]
    if "rotulo" not in df:
        df = df.assign(rotulo="Padrão")
    for anexo_nome, grupo in df.groupby("anexo", sort=True):
        for rotulo, linhas in grupo.groupby("rotulo", sort=False, dropna=False):
            titulo = str(anexo_nome)
            if pd.notna(rotulo) and rotulo not in ("", "Padrão"):
                titulo += " • " + str(rotulo)
            partes.append((titulo, tabela(linhas)))
    ref = "Siconfi • " + (
        {"E": "Poder Executivo", "L": "Poder Legislativo"}.get(poder, "Município")
    )
    return (
        ref,
        "Dados declarados disponíveis na consulta. Traço indica valor ausente. Os anexos não retornados pelo Siconfi não integram esta cópia.",
        partes,
    )


def totais_execucao(p, k):
    a = anexo(p["df_rreo"], 1)
    rec, emp, pago = conta(a)
    if k == "rec":
        valores = [
            cel(a, "TotalReceitas", "PREVISÃO INICIAL.*"),
            cel(a, "TotalReceitas", "PREVISÃO ATUALIZADA.*"),
            rec,
        ]
        colunas = ["Previsão inicial", "Previsão atualizada", "Arrecadado acumulado"]
    else:
        valores = [
            cel(a, "TotalDespesas", "DOTAÇÃO INICIAL.*"),
            cel(a, "TotalDespesas", "DOTAÇÃO ATUALIZADA.*"),
            emp,
            liquidada(a),
            pago,
        ]
        colunas = [
            "Dotação fixada",
            "Dotação atualizada",
            "Empenhado acumulado",
            "Liquidado acumulado",
            "Pago acumulado",
        ]
    if not any(x is not None for x in valores):
        return [], ""
    pct = conf.percentual(valores[2], valores[1])
    texto = (
        f" Execução de {conf.numero(pct)}% do orçamento atualizado no Siconfi."
        if pct is not None
        else ""
    )
    if None in valores:
        texto += " Faltam campos obrigatórios. Complete o modelo da Lei 4.320/64."
    return [
        (
            "Siconfi • RREO, Anexo 1 • Consolidado do exercício",
            pd.DataFrame([["Total", *valores]], columns=["Especificação", *colunas]),
        )
    ], texto
