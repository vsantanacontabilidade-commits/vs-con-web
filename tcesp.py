"""Portal da Transparência Municipal do TCE-SP. Consulta por mês e por natureza."""

import json
import re
import threading
import time
import unicodedata
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime

import pandas as pd
import requests
from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException

import fontes_recurso as fr

BASE = "https://transparencia.tce.sp.gov.br"
TIPOS = {"receitas": "vl_arrecadacao", "despesas": "vl_despesa"}
MESES = "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()


def centavos(v):
    s = str(v).strip().replace("R$", "").strip()
    if "," in s:
        if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:\.\d{3})+),\d{1,2}", s):
            raise ValueError
        s = s.replace(".", "").replace(",", ".")
    elif isinstance(v, str) and re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+", s):
        s = s.replace(".", "")
    valor = Decimal(s) * 100
    if not valor.is_finite() or abs(valor) > 10**17 or valor != int(valor):
        raise ValueError
    return int(valor)


def decodificar(data, tipo, ano, mes, *, slug=None):
    campo = TIPOS[tipo]
    if data.lstrip().startswith(b"<"):
        raiz = ET.fromstring(data, forbid_dtd=True)
        if raiz.tag.lower().endswith("html"):
            raise ValueError
        linhas = []
        for no in raiz.iter():
            if any(el.tag.split("}")[-1] == campo for el in no):
                linhas.append({el.tag.split("}")[-1]: el.text or "" for el in no})
        if not linhas:
            raise ValueError
    else:
        linhas = json.loads(data)
        if isinstance(linhas, dict):
            linhas = next(
                (linhas[k] for k in (tipo, "data", "items", "dados") if k in linhas),
                None,
            )
    if not isinstance(linhas, list):
        raise ValueError
    if not linhas:
        return pd.DataFrame()
    if not all(isinstance(x, dict) for x in linhas):
        raise ValueError
    df = pd.DataFrame(linhas)
    if slug:
        from municipios import MUNICIPIOS
        def chave(nome):
            s = unicodedata.normalize("NFKD",str(nome).lower()).encode("ascii","ignore").decode()
            return re.sub("[^a-z0-9]","",s)
        cidades = {chave(slug)}
        cidades.update(chave(nome) for nome,info in MUNICIPIOS.items() if info["slug"]==slug)
        for coluna in ("municipio","nm_municipio","ds_municipio"):
            if coluna in df and not df[coluna].map(chave).isin(cidades).all():
                raise ValueError("Município do movimento diferente da consulta")
    if any(
        col in df and not df[col].astype(str).eq(str(ano)).all()
        for col in ("ano", "exercicio")
    ):
        raise ValueError
    if any(
        not isinstance(x, str) or not x.strip()
        for col in ("orgao", "evento")
        if col in df
        for x in df[col].dropna()
    ):
        raise ValueError
    if "orgao" in df and df.orgao.isna().any():
        raise ValueError("Movimento sem identificação do órgão.")
    if tipo == "despesas" and "evento" in df and df.evento.isna().any():
        raise ValueError
    for col in df.select_dtypes(include=["object", "string"]):
        if col != campo:
            df[col] = df[col].map(
                lambda v: "'" + v if isinstance(v, str) and v.startswith("=") else v
            )
    if not {"orgao", "mes", campo}.issubset(df) or (
        tipo == "despesas" and "evento" not in df
    ):
        raise ValueError
    aceitos = {str(mes), f"{mes:02d}", MESES[mes - 1], MESES[mes - 1].replace("ç", "c")}
    if not df.mes.astype(str).str.strip().str.lower().isin(aceitos).all():
        raise ValueError
    fr.normalizar(df)
    df["competencia"] = f"{mes:02d}/{ano}"
    df["centavos"] = df[campo].map(centavos)
    return df


# Uma fila compartilhada evita rajadas simultâneas de sessões no mesmo servidor.
_trava = threading.Lock()
_proxima = 0.0
_bloqueio = 0.0


def espera():
    return max(0.0, _bloqueio - time.monotonic())


def prazo(valor):
    try:
        if str(valor).strip().isdigit():
            return max(1, int(valor))
        return max(1, parsedate_to_datetime(str(valor)).timestamp() - time.time())
    except (TypeError, ValueError, OverflowError):
        return 60


def obter(url):
    global _proxima, _bloqueio
    with _trava:
        if espera():
            return None
        pausa = _proxima - time.monotonic()
        if pausa > 0:
            time.sleep(pausa)
        _proxima = time.monotonic() + 1.5
        r = requests.get(
            url,
            timeout=(8, 20),
            headers={"Accept": "application/json, application/xml, text/xml, */*"},
        )
        if r.status_code == 429:
            _bloqueio = time.monotonic() + prazo(r.headers.get("Retry-After"))
            return None
        return r


def mensal(slug, ano, mes, tipo, *, primeiro_xml=False):
    erros = []
    formatos = ("xml", "json") if primeiro_xml else ("json", "xml")
    for formato in formatos:
        try:
            r = obter(f"{BASE}/api/{formato}/{tipo}/{slug}/{ano}/{mes}")
            if r is None:
                return None, "Limite de consultas do TCE-SP"
            if r.status_code != 200:
                erros.append(f"HTTP {r.status_code}")
                continue
            df = decodificar(r.content, tipo, ano, mes, slug=slug)
            if df.empty:
                erros.append("Sem lançamentos publicados")
                continue
            return df, f"{len(df):,} registros".replace(",", ".")
        except requests.Timeout:
            erros.append("Tempo esgotado")
        except requests.RequestException:
            erros.append("Falha de conexão")
        except (
            ValueError,
            TypeError,
            InvalidOperation,
            ET.ParseError,
            DefusedXmlException,
            LookupError,
            OverflowError,
        ):
            erros.append("Formato ou competência incompatível")
    return None, " / ".join(dict.fromkeys(erros))


def intervalo(p):
    return range(
        p.get("inicio", 1), (p["fim"] if "fim" in p else 2 * p["bimestre"]) + 1
    )


def compativel(p):
    meses = intervalo(p)
    return (
        meses.start == 1
        and meses[-1] % 2 == 0
        and not p.get("orgao")
        and not p.get("filtro_fonte")
    )


def consultar(
    slug, ano, fim, anterior=None, *, primeiro=1, cancelar=None, progresso=None
):
    if not 1 <= primeiro <= fim <= 12:
        raise ValueError("Intervalo inválido")
    # Uma nova tentativa de pendências conserva os meses já carregados nesta sessão.
    partes = dict((anterior or {}).get("partes", {}))
    status = dict((anterior or {}).get("status", {}))
    partes = {k: v for k, v in partes.items() if primeiro <= k[0] <= fim}
    status = {k: v for k, v in status.items() if primeiro <= k[0] <= fim}
    # Intercale o início e o fim do período para não concentrar a primeira
    # tentativa nos dois meses mais recentes, que podem ainda não estar publicados.
    meses = sorted(range(primeiro, fim + 1), key=lambda m: min(m - primeiro, fim - m))
    jobs = [(m, t) for m in meses for t in TIPOS if (m, t) not in partes]
    jobs.sort(
        key=lambda j: status.get(j, "").startswith(("HTTP", "Tempo", "Falha", "Limite"))
    )
    for i, j in enumerate(jobs):
        if cancelar and cancelar.is_set():
            break
        if espera():
            for chave in jobs[i:]:
                status[chave] = "Na fila • limite do TCE-SP"
            break
        if status.get(j, "").startswith("Limite de consultas"):
            df, msg = mensal(slug, ano, *j, primeiro_xml=True)
        else:
            df, msg = mensal(slug, ano, *j)
        status[j] = msg
        if df is not None:
            partes[j] = df
        if progresso:
            progresso(ano, j, df, msg)
        if "Limite de consultas" in msg:
            for chave in jobs[i + 1 :]:
                status[chave] = "Na fila • limite do TCE-SP"
            break
    return montar(partes, status, fim)


def montar(partes, status, fim):
    saida = {"partes": partes, "status": status}
    for t in TIPOS:
        dfs = [partes[(m, t)] for m in range(1, fim + 1) if (m, t) in partes]
        saida[t] = pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame()
    return saida


def situacao(p):
    status = p["tcesp"].get("status", {})
    return pd.DataFrame(
        [
            {
                "Mês": f"{m:02d}/{p['ano']}",
                **{t.capitalize(): status.get((m, t), "Não consultado") for t in TIPOS},
            }
            for m in intervalo(p)
        ]
    )


CATEGORIAS = ("Prefeitura", "Câmara", "Autarquias", "Institutos", "Outros órgãos")


def categoria(nome):
    """Sugestão pelo nome publicado, sem alterar a identificação do órgão."""
    texto = (
        unicodedata.normalize("NFKD", nome.upper()).encode("ascii", "ignore").decode()
    )
    # A sigla é uma sugestão de categoria, nunca uma chave para somar entidades.
    texto = re.sub(r"\b([PC])\.\s*M\.?(?=\s|$)", r"\1M", texto)
    padroes = (
        ("Institutos", r"\b(?:INSTITUTO|INST|IPREM|IPREV|IPRES|IPSM|INPREV|PREVIM|IPRE[A-Z]+|[A-Z]+PREV)\b"),
        ("Autarquias", r"\b(?:AUTARQUIA|SAAE|SAE|SAEM|SAMAE|SAAEB|SEMAE|DAAE|DAE|SAEV|SAAET|SERVICO AUTONOMO|DEPARTAMENTO AUTONOMO)\b"),
        ("Outros órgãos", r"\b(?:FUNDO|FUNDACAO|EMPRESA PUBLICA|CONSORCIO|COMPANHIA)\b"),
        ("Câmara", r"\b(?:CAMARA|CAM|CM|LEGISLATIVO MUNICIPAL)\b"),
        ("Prefeitura", r"\b(?:PREFEITURA|PREF|PM|EXECUTIVO MUNICIPAL)\b"),
    )
    for grupo, padrao in padroes:
        if re.search(padrao, texto):
            return grupo
    return "Outros órgãos"


def orgaos(p, grupo=None, *, historico=False):
    """Lista entidades do recorte. O histórico só amplia o catálogo de nomes."""
    nomes = set()
    def incluir(serie):
        for nome in pd.Series(serie, dtype="object").dropna().unique():
            nome = str(nome).strip()
            if nome and nome.casefold() not in ("consolidado", "todos os órgãos"):
                nomes.add(nome)

    for tipo in TIPOS:
        incluir(movimentos(p, tipo).get("orgao", []))
    for tabela in (p.get("quadros") or {}).values():
        if isinstance(tabela, pd.DataFrame) and "Órgão" in tabela:
            incluir(tabela["Órgão"])
    if historico:
        for tipo in TIPOS:
            df = (p.get("anterior") or {}).get(tipo)
            if isinstance(df, pd.DataFrame) and {"orgao","competencia"} <= set(df):
                incluir(df.loc[df.competencia.str.endswith("/"+str(p["ano"]-1), na=False), "orgao"])
    return sorted((n for n in nomes if not grupo or categoria(n)==grupo), key=lambda n:(n.casefold(),n))


def movimentos(p, tipo):
    df = p["tcesp"].get(tipo, pd.DataFrame())
    if df.empty:
        return df
    periodos = [f"{m:02d}/{p['ano']}" for m in intervalo(p)]
    mask = df.competencia.isin(periodos)
    if p.get("orgao"):
        mask &= df.orgao.str.strip().eq(p["orgao"])
    return df.loc[mask]


def relatorio(p, k):
    tipo = "receitas" if k == "rec" else "despesas"
    df = movimentos(p, tipo)
    filtro = p.get("filtro_fonte")
    sem_codigo = 0
    if filtro:
        nome, codigo = filtro
        codigos = fr.codigos(df, fr.CAMPOS[nome])
        sem_codigo = int(codigos.eq("").sum())
        df = df.loc[codigos.eq(codigo)]
    isolado = p.get("orgao")
    ref = "TCE-SP • " + ("Isolado" if isolado else "Consolidado municipal")
    if filtro:
        ref += f" • {nome} {codigo}"
    if df.empty:
        return ref, "Sem lançamentos disponíveis para esta seleção.", []
    meses = intervalo(p)
    disponiveis = set(df.competencia)
    ausentes = [
        f"{m:02d}/{p['ano']}" for m in meses if f"{m:02d}/{p['ano']}" not in disponiveis
    ]
    nota = (
        f"Órgão • {isolado}. "
        if isolado
        else "Soma dos órgãos com registros publicados. "
    )
    nota += f"{len(disponiveis)} de {len(meses)} meses com registros. "
    if sem_codigo:
        nota += f"Consulta parcial. {sem_codigo} registros sem código de {nome.lower()} foram excluídos. "
    if ausentes:
        nota += "Consulta parcial. Sem registros em " + ", ".join(ausentes) + ". "
    status = [
        v
        for (m, t), v in p["tcesp"].get("status", {}).items()
        if t == tipo and m in meses
    ]
    anteriores = [
        f"{m:02d}/{p['ano']}"
        for (m, t), msg in p["tcesp"].get("status", {}).items()
        if t == tipo and m in meses and msg.startswith("Consulta anterior")
    ]
    if anteriores:
        nota += (
            "Atualização parcial. Valores da consulta anterior em "
            + ", ".join(sorted(anteriores))
            + ". "
        )
    if any(v.startswith("Importado") for v in status):
        if all(
            v.startswith("Importado")
            for (m, t), v in p["tcesp"]["status"].items()
            if t == tipo and m in meses and (m, t) in p["tcesp"]["partes"]
        ):
            ref = ref.replace("TCE-SP •", "Arquivo importado •")
        nota += "Inclui arquivos importados pelo usuário. "
    if any("Excel" in v for v in status):
        nota += "Inclui base Excel. "
    if any("CSV" in v for v in status):
        nota += "Inclui base CSV. "
    total = "Acumulado parcial" if ausentes or sem_codigo else "Acumulado do período"

    fim = f"{meses[-1]:02d}/{p['ano']}"
    mensal = df.loc[df.competencia.eq(fim)]
    col_mes = f"No mês • {fim} (R$)"
    col_acum = total + " (R$)"
    nota += "Traço indica falta de registro no mês. "

    def grupo(chave):
        a = df.groupby(chave, dropna=False, sort=False).centavos.sum()
        m = (
            mensal.groupby(chave, dropna=False, sort=False)
            .centavos.sum()
            .reindex(a.index)
        )
        rotulos = (
            [f"{o} • {e}" for o, e in a.index]
            if isinstance(chave, list)
            else a.index.astype(str)
        )
        return pd.DataFrame(
            {
                "Especificação": rotulos,
                col_acum: a.values / 100,
                col_mes: m.values / 100,
            }
        )

    if k == "rec":
        blocos = [
            (
                "Receita arrecadada",
                pd.DataFrame(
                    [
                        [
                            "Receita arrecadada",
                            int(df.centavos.sum()) / 100,
                            None if mensal.empty else int(mensal.centavos.sum()) / 100,
                        ]
                    ],
                    columns=["Especificação", col_acum, col_mes],
                ),
            )
        ]
        for col, nome in [("ds_fonte_recurso", "fonte"), ("ds_alinea", "alínea")]:
            if col in df:
                blocos.append(("Arrecadação acumulada por " + nome, grupo(col)))
        if not isolado:
            blocos.append(("Arrecadação acumulada por órgão", grupo("orgao")))
    else:
        nota += "Os eventos mantêm o sinal informado. Não some empenhos, liquidações e pagamentos."
        blocos = [(total + " por evento", grupo("evento"))]
        if not isolado:
            por_orgao = grupo(["orgao", "evento"])
            blocos.append(("Despesa por órgão e evento", por_orgao))
    from conferencia import numero

    if k == "rec":
        nota += f" A arrecadação dos meses recebidos soma R$ {numero(df.centavos.sum() / 100)}."
        if (
            not mensal.empty
            and not ausentes
            and not sem_codigo
            and len(meses) > 1
            and df.centavos.sum() > 0
        ):
            nota += f" O mês final representa {numero(mensal.centavos.sum() * 100 / df.centavos.sum())}% do acumulado."
    else:
        from gerencial import classificar
        classificados = classificar(df)
        pagos = classificados[classificados.etapa.eq("Paga")]
        if classificados.etapa.isna().any():
            nota += " Há eventos sem classificação. Confira os lançamentos antes de concluir."
        elif not pagos.empty:
            nota += f" Pagamentos líquidos de estornos no período somam R$ {numero(pagos.valor.sum() / 100)}."
    if "df_rreo" in p:
        extras = []
        if compativel(p):
            import fiscal

            extras, texto = fiscal.totais_execucao(p, k)
            nota += texto
        if extras:
            ref += " • RREO para conferência"
            nota += " O acumulado do RREO é independente dos movimentos do TCE-SP. Não some as duas bases."
            blocos = extras + blocos
        else:
            nota += " O movimento não comprova as dotações ou previsões. Use a planilha da Lei 4.320/64 para completar o quadro."
    return ref, nota, blocos
