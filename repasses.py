"""Repasses recebidos pela Câmara. Conciliação independente da execução orçamentária."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import time
import pandas as pd
import requests
import streamlit as st
import base_fiscal as db
import fiscal
from analises import fmt
import controles

TIPO = "msc_camara"


def extrair(itens, ibge, ano, mes, tipo="period_change"):
    total = None
    for r in itens:
        if (
            str(r["cod_ibge"]),
            int(r["exercicio"]),
            int(r["mes_referencia"]),
            r["tipo_matriz"],
            r["tipo_valor"],
        ) != (str(ibge), ano, mes, "MSCC", tipo):
            raise ValueError("Referência da MSC incompatível.")
        if str(r["poder_orgao"]) != "20231" or str(r["conta_contabil"]) != "451120200":
            continue
        valor = Decimal(str(r["valor"]))
        if (
            not valor.is_finite()
            or valor < 0
            or valor * 100 != int(valor * 100)
            or r["natureza_conta"] not in ("C", "D")
        ):
            raise ValueError("Movimento da MSC inválido.")
        total = (total or 0) + int(valor * 100) * (
            1 if r["natureza_conta"] == "C" else -1
        )
    if total is not None:
        return pd.DataFrame([dict(ibge=str(ibge), ano=ano, mes=mes, centavos=total)])
    return pd.DataFrame()


def obter(ibge, ano, mes, tipo="period_change"):
    itens = []
    params = dict(
        id_ente=ibge,
        an_referencia=ano,
        me_referencia=mes,
        co_tipo_matriz="MSCC",
        classe_conta=4,
        id_tv=tipo,
    )
    for _ in range(10):
        resp = requests.get(
            fiscal.API + "msc_patrimonial", params=params, timeout=(6, 14)
        )
        resp.raise_for_status()
        d = resp.json()
        itens.extend(d["items"])
        if d["hasMore"] is False:
            return extrair(itens, ibge, ano, mes, tipo)
        if not d["items"]:
            break
        params["offset"] = len(itens)
    raise ValueError("MSC incompleta.")


def carregar(ibge, ano, fim, forcar=False):
    cache = db.carregar_lote(ibge, ano, 1, fim, (TIPO,))
    inicio = int(time.time())
    valores = {m: int(df.centavos.iloc[0]) / 100 for (m, _), df in cache.items()}
    pendentes = [
        m
        for m in range(1, fim + 1)
        if m not in valores
        or forcar
        or inicio - cache[m, TIPO].attrs["oficial_em"]
        > (72000 if m >= fim - 1 else 604800)
    ]

    def buscar(m):
        try:
            return obter(ibge, ano, m)
        except (
            requests.RequestException,
            TypeError,
            ValueError,
            KeyError,
            ArithmeticError,
        ):
            return pd.DataFrame()

    reservas = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for m, df in zip(pendentes, pool.map(buscar, pendentes)):
            if df.empty:
                if m in valores:
                    reservas.append(m)
                continue
            valores[m] = int(df.centavos.iloc[0]) / 100
            db.salvar(ibge, ano, m, TIPO, df, inicio)
    return valores, reservas


_tarefas = ThreadPoolExecutor(max_workers=2, thread_name_prefix="repasses")


def atualizar(ibge, ano, fim):
    valores, reservas = carregar(ibge, ano, fim)
    if len(valores) < fim:
        time.sleep(5)
        novos, reservas2 = carregar(ibge, ano, fim)
        valores.update(novos)
        reservas = list(set(reservas2) | set(reservas).difference(novos))
    faltam = set(range(1, fim + 1)) - set(valores)
    if faltam:

        def saldo(m):
            try:
                df = obter(ibge, ano, m, "ending_balance")
                if not df.empty:
                    return int(df.centavos.iloc[0])
            except (
                requests.RequestException,
                ValueError,
                ArithmeticError,
                TypeError,
                KeyError,
            ):
                pass

        meses = sorted((faltam | {m - 1 for m in faltam}) - {0})
        with ThreadPoolExecutor(max_workers=3) as pool:
            saldos = {0: 0, **dict(zip(meses, pool.map(saldo, meses)))}
        for m in faltam:
            if None not in (saldos[m], saldos[m - 1]):
                centavos = saldos[m] - saldos[m - 1]
                valores[m] = centavos / 100
                db.salvar(
                    ibge,
                    ano,
                    m,
                    TIPO,
                    pd.DataFrame([dict(ibge=ibge, ano=ano, mes=m, centavos=centavos)]),
                )
    return valores, reservas


@st.fragment(run_every=3)
def acompanhar(chave):
    job = st.session_state.get(chave)
    if not hasattr(job, "done"):
        return
    if not job.done():
        st.caption(
            "Consultando repasses à Câmara. O quadro será atualizado automaticamente."
        )
        return
    try:
        st.session_state[chave] = job.result()
    except Exception:
        st.session_state[chave] = ({}, [])
    st.rerun()


def relatorio(p, doc):
    ano, fim = p["ano"], p["fim"]
    chave = f"msc_{p['ibge']}_{ano}_{fim}"
    if chave not in st.session_state:
        st.session_state[chave] = _tarefas.submit(atualizar, p["ibge"], ano, fim)
    job = st.session_state[chave]
    if hasattr(job, "done"):
        acompanhar(chave)
        cache = db.carregar_lote(p["ibge"], ano, 1, fim, (TIPO,))
        valores = {m: int(df.centavos.iloc[0]) / 100 for (m, _), df in cache.items()}
        reservas = list(valores)
    else:
        valores, reservas = job
        if len(valores) < fim:
            st.caption(
                f"Câmara • {len(valores)} de {fim} meses na MSC. Meses ausentes permanecem pendentes."
            )
    if not valores and not doc.get("repasses") and hasattr(job, "done"):
        st.info(
            "Repasses em consulta. Aguarde a conclusão antes de emitir o PDF da Câmara."
        )
    from verificacao import repasses_locais
    local=repasses_locais(p,doc,valores)
    saida=quadros(local, ano, fim, valores, reservas)
    for r in saida[0][2][:-1]:
        if "Duodécimo • "+r[0] in p["_eventos_repasses"]:
            r[-1]="Validada no cliente" if r[-1]!="Divergência" else "Divergência • validada no cliente"
    return saida


def quadros(doc, ano, fim, valores, reservas=()):
    dados = doc.get("repasses") or [
        (i, None, None, None, None) for i in range(1, fim + 1)
    ]
    rep = []
    linhas = []
    for m, devido, informado, dt, dev in dados:
        oficial = valores.get(m)
        usado = informado if informado is not None else oficial
        rep.append((m, devido, usado, dt, dev))
        status = (
            "Divergência"
            if informado is not None
            and oficial is not None
            and round(informado - oficial, 2) != 0
            else (
                "Conferido"
                if oficial is not None and informado is not None
                else (
                    "Documento"
                    if informado is not None
                    else (
                        "Histórico"
                        if m in reservas
                        else "MSC" if oficial is not None else "Pendente"
                    )
                )
            )
        )
        linhas.append(
            [
                f"{m:02d}/{ano}",
                fmt(devido),
                fmt(oficial),
                fmt(informado),
                fmt(usado),
                status,
            ]
        )

    def soma(seq):
        return round(sum(seq), 2) if None not in seq else None

    linhas.append(
        [
            "Acumulado",
            fmt(soma([r[1] for r in rep])),
            fmt(soma([valores.get(r[0]) for r in rep])),
            fmt(soma([r[2] for r in dados])),
            fmt(soma([r[2] for r in rep])),
            "—",
        ]
    )
    nota = "Todas as fontes. Siconfi • MSC mensal, Legislativo 20231, repasses recebidos 4.5.1.1.2.02.00, créditos menos débitos ou diferença de saldos consecutivos na ausência do movimento. O documento informado prevalece sem somar as duas bases. A MSC não comprova o dia do repasse. Traço indica ausência."
    if reservas:
        nota += " Consulta anterior nos meses " + ", ".join(map(str, reservas)) + "."
    return [
        (
            "Duodécimos • Câmara Municipal",
            ["Mês", "Devido", "MSC", "Documento", "Considerado", "Origem / situação"],
            linhas,
            nota,
        ),
        controles.camara(dict(doc, repasses=rep), ano, fim),
    ]
