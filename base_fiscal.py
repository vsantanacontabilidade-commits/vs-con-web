"""Histórico de respostas oficiais por IBGE, competência e demonstrativo."""

import json
import logging
import time
import zlib
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
from acesso import banco
from municipios import MUNICIPIOS

SP = ZoneInfo("America/Sao_Paulo")
CIDADES = {v["ibge"]: (nome, v["slug"]) for nome, v in MUNICIPIOS.items()}
log = logging.getLogger(__name__)
TIPOS = ("receitas", "despesas")
COLUNAS = {
    "centavos",
    "orgao",
    "mes",
    "competencia",
    "evento",
    "nr_empenho",
    "dt_emissao_despesa",
    "vl_despesa",
    "vl_arrecadacao",
    "ds_alinea",
    "ds_subalinea",
    "ds_cd_aplicacao_fixo",
    "ds_fonte_recurso",
    "ds_fonte_recurso_codigo",
    "fonte_stn",
    "fonte_stn_codigo",
    "ds_elemento_despesa",
    "natureza_despesa",
    "ds_categoria_economica",
    "cd_natureza_despesa",
    "natureza_receita",
}


def data(ts):
    return (
        datetime.fromtimestamp(ts, SP).strftime("%d/%m/%Y %H:%M")
        if ts
        else "Ainda não executada"
    )


def inicializar():
    with banco() as sql:
        sql("""CREATE TABLE IF NOT EXISTS fiscal_oficial (
           ibge TEXT NOT NULL, ano INTEGER NOT NULL, periodo INTEGER NOT NULL,
           tipo TEXT NOT NULL, atualizado BIGINT NOT NULL, registros INTEGER NOT NULL,
           conteudo BYTEA NOT NULL, PRIMARY KEY(ibge,ano,periodo,tipo))""")
        sql("""CREATE TABLE IF NOT EXISTS fiscal_coleta (
           ibge TEXT PRIMARY KEY, ativo INTEGER NOT NULL DEFAULT 1,
           proxima BIGINT NOT NULL, ultima BIGINT, situacao TEXT,
           reserva BIGINT NOT NULL DEFAULT 0)""")


def agendar(ibge):
    if ibge not in CIDADES:
        return
    from datetime import timedelta

    amanha = (datetime.now(SP) + timedelta(days=1)).replace(
        hour=3, minute=0, second=0, microsecond=0
    )
    with banco() as sql:
        sql(
            "INSERT INTO fiscal_coleta(ibge,proxima) VALUES(?,?) ON CONFLICT(ibge) DO NOTHING",
            ibge,
            int(amanha.timestamp()),
        )


def gravar(ibge, ano, periodo, tipo, df, inicio=None):
    if ibge not in CIDADES or df is None or df.empty:
        return False
    if tipo in TIPOS:
        if (
            not {"competencia", "centavos", "orgao"}.issubset(df)
            or not df.competencia.eq(f"{periodo:02d}/{ano}").all()
            or df.centavos.isna().any()
            or (tipo == "despesas" and ("evento" not in df or df.evento.isna().any()))
        ):
            return False
        df = df[[k for k in df if k in COLUNAS]]
    elif tipo in ("msc5", "msc6"):
        if not 1 <= periodo <= 12 or not all(
            k in df and df[k].eq(v).all()
            for k, v in (
                ("ibge", ibge),
                ("ano", ano),
                ("mes", periodo),
                ("classe", int(tipo[-1])),
            )
        ):
            return False
        if not {
            "grupo",
            "poder",
            "fonte",
            "natureza",
            "funcao",
            "subfuncao",
            "inicial",
            "atualizada",
            "execucao",
            "liquidada",
            "paga",
        }.issubset(df):
            return False
    elif tipo in ("msc_liquidez_v1", "msc_liquidez_v2", "msc_liquidez_v3", "msc_liquidez_v4", "msc_liquidez_v5"):
        from msc_liquidez import validar
        try:
            validar(df, ibge, ano, periodo)
        except (KeyError, ValueError, TypeError, AttributeError):
            return False
    elif tipo == "msc_camara":
        if (
            len(df) != 1
            or set(df.columns) != {"ibge", "ano", "mes", "centavos"}
            or tuple(df.iloc[0][k] for k in ("ibge", "ano", "mes"))
            != (ibge, ano, periodo)
            or not 1 <= periodo <= 12
            or not pd.api.types.is_integer_dtype(df.centavos)
            or df.centavos.isna().any()
        ):
            return False
    elif tipo == "rcl":
        if (
            not df.iloc[:, 0].eq(f"{periodo:02d}/{ano}").all()
            or len(df) != 1
            or df.iloc[:, 1].isna().any()
        ):
            return False
    elif tipo == "rreo" or tipo.startswith("rgf_"):
        if not all(
            col in df and df[col].astype(str).eq(str(valor)).all()
            for col, valor in (
                ("cod_ibge", ibge),
                ("periodo", periodo),
                ("exercicio", ano),
            )
        ):
            return False
        if (
            not {"anexo", "valor", "cod_conta", "coluna"}.issubset(df)
            or not df.valor.notna().any()
        ):
            return False
        if tipo == "rreo" and (
            "periodicidade" not in df or not df.periodicidade.eq("B").all()
        ):
            return False
        if tipo.startswith("rgf_") and (
            not {"co_poder", "periodicidade"}.issubset(df)
            or not (df.co_poder.eq(tipo[-1]) & df.periodicidade.eq(tipo[-2])).all()
        ):
            return False
    else:
        return False
    blob = zlib.compress(
        df.to_json(
            orient="split", index=False, force_ascii=False, double_precision=15
        ).encode(),
        3,
    )
    with banco() as sql:
        sql(
            """INSERT INTO fiscal_oficial (ibge,ano,periodo,tipo,atualizado,registros,conteudo)
        VALUES(?,?,?,?,?,?,?) ON CONFLICT(ibge,ano,periodo,tipo) DO UPDATE SET
        atualizado=excluded.atualizado,registros=excluded.registros,conteudo=excluded.conteudo
        WHERE fiscal_oficial.atualizado<=excluded.atualizado""",
            ibge,
            int(ano),
            int(periodo),
            tipo,
            inicio or int(time.time()),
            len(df),
            blob,
        )
    return True


def salvar(*args):
    try:
        return gravar(*args)
    except Exception as exc:
        log.warning("Gravação fiscal indisponível (%s)", type(exc).__name__)
        return False


def carregar_lote(ibge, ano, inicio, fim, tipos):
    if ibge not in CIDADES:
        return {}
    retorno = {}
    try:
        with banco() as sql:
            placeholders = ",".join("?" for _ in tipos)
            registros = sql(
                f"""SELECT periodo,tipo,conteudo,atualizado,registros FROM fiscal_oficial
            WHERE ibge=? AND ano=? AND periodo BETWEEN ? AND ? AND tipo IN ({placeholders})""",
                ibge,
                ano,
                inicio,
                fim,
                *tipos,
            ).fetchall()
        for row in registros:
            try:
                dados = json.loads(zlib.decompress(row["conteudo"]))
                df = pd.DataFrame(dados["data"], columns=dados["columns"])
                if len(df) == row["registros"] and not df.empty:
                    df.attrs["oficial_em"] = row["atualizado"]
                    retorno[row["periodo"], row["tipo"]] = df
            except (zlib.error, ValueError, TypeError, KeyError):
                log.warning("Competência ilegível. Aguardando atualização fiscal.")
    except Exception as exc:
        log.warning("Leitura fiscal indisponível (%s)", type(exc).__name__)
    return retorno


def ler(ibge, ano, periodo, tipo):
    return carregar_lote(ibge, ano, periodo, periodo, (tipo,)).get((periodo, tipo))


def recente(df):
    return df is not None and time.time() - df.attrs.get("oficial_em", 0) < 86400


def consulta(ibge, ano, periodo, tipo, obter, forcar=False):
    anterior = ler(ibge, ano, periodo, tipo)
    if not forcar and recente(anterior):
        return anterior
    inicio = int(time.time())
    try:
        novo = obter()
    except Exception:
        if anterior is None:
            raise
        novo = None
    if novo is not None and not novo.empty:
        if ibge in CIDADES and not salvar(ibge, ano, periodo, tipo, novo, inicio):
            novo.attrs["sem_gravacao"] = True
        return novo
    if anterior is not None:
        anterior.attrs["reserva"] = True
        return anterior
    return novo


def rcl(ibge, ano, fim, obter, forcar=False):
    cache = carregar_lote(ibge, ano, 1, fim, ("rcl",))
    partes = {m: cache.get((m, "rcl")) for m in range(1, fim + 1)}
    falha = False
    inicio = int(time.time())
    anteriores = []
    if forcar or not all(map(recente, partes.values())):
        try:
            novos = obter()
        except Exception:
            if not any(v is not None for v in partes.values()):
                raise
            novos = pd.DataFrame()
        for m, antigo in partes.items():
            linha = (
                novos[novos.iloc[:, 0] == f"{m:02d}/{ano}"]
                if not novos.empty
                else novos
            )
            if not linha.empty and len(linha) == 1 and linha.iloc[:, 1].notna().all():
                if not salvar(ibge, ano, m, "rcl", linha, inicio):
                    falha = True
                partes[m] = linha
            elif antigo is not None:
                anteriores.append(antigo.attrs["oficial_em"])
    validos = [x for x in partes.values() if x is not None]
    if not validos:
        raise ValueError("RCL ausente")
    df = pd.concat(validos, ignore_index=True)
    if falha:
        df.attrs["sem_gravacao"] = True
    if anteriores:
        df.attrs.update(reserva=True, oficial_em=min(anteriores))
    return df


def janela(ibge, ano, fim):
    for y, a, b in [(ano, 1, fim), (ano - 1, fim + 1, 12)]:
        if a <= b:
            for chave, df in carregar_lote(ibge, y, a, b, TIPOS).items():
                yield y, chave, df


def aviso(*dfs):
    datas = [
        df.attrs["oficial_em"]
        for df in dfs
        if df is not None and df.attrs.get("reserva")
    ]
    if datas:
        return (
            "Atualização indisponível. Usando dados oficiais salvos a partir de "
            + data(min(datas))
            + " (Brasília)."
        )
    if any(df is not None and df.attrs.get("sem_gravacao") for df in dfs):
        return "Dados consultados sem gravação no histórico. Verifique a conexão com o banco."
    return ""


def exibir_origem(p, *dfs):
    import streamlit as st

    msg = aviso(*dfs)
    if msg:
        st.warning(msg)
    if p.get("sem_gravacao"):
        st.warning("Alguns meses foram consultados sem gravação no banco fiscal.")
    status = p.get("tcesp", {}).get("status", {})
    if any(str(v).startswith("Consulta anterior") for v in status.values()):
        st.warning(
            "A atualização de parte do TCE-SP falhou. Os meses recuperados do histórico estão identificados abaixo."
        )
    elif any(str(v).startswith("Histórico oficial") for v in status.values()):
        st.caption(
            "Consulta com competências do histórico oficial. Use Atualizar consulta para buscar revisões."
        )
    if status:
        with st.expander("Origem e atualização dos dados"):
            import tcesp

            st.dataframe(tcesp.situacao(p), hide_index=True)
            st.caption(
                "Horário de Brasília. O histórico compartilhado inclui somente consultas oficiais. Documentos enviados ficam na sessão."
            )
