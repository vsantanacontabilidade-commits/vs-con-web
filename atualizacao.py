"""Sincronização diária independente das sessões de consulta do VS Con."""

import logging
import threading
import time
from datetime import datetime, timedelta
import streamlit as st
import pandas as pd

import base_fiscal as db
import acesso
import historico
import fiscal
import dados_abertos
import repasses
import matriz
import tcesp

log = logging.getLogger(__name__)


def atualizar(ibge, hoje):
    nome, slug = db.CIDADES[ibge]
    corte = hoje.replace(day=1) - timedelta(days=1)
    ano, fim = corte.year, corte.month
    bases = {y: dict(partes={}, status={}) for y in (ano, ano - 1)}
    inicio = int(time.time())
    novos = set()
    for y, k, df in db.janela(ibge, ano, fim):
        # Revalidar os dois meses finais diariamente e os mais antigos semanalmente.
        idade = (ano - y) * 12 + fim - k[0]
        if inicio - df.attrs["oficial_em"] < (20 if idade < 2 else 168) * 3600:
            bases[y]["partes"][k] = df
            bases[y]["status"][k] = "Histórico fiscal"
            novos.add((y, k))

    def receber(y, k, df, msg):
        if df is not None and db.salvar(ibge, y, k[0], k[1], df, inicio):
            novos.add((y, k))

    try:
        historico.buscar(
            slug, nome, ano, fim, bases[ano], bases[ano - 1], progresso=receber
        )
    except Exception as exc:
        log.warning("Falha na rotina TCE-SP (%s)", type(exc).__name__)

    def periodo(tamanho):
        return (ano, fim // tamanho) if fim >= tamanho else (ano - 1, 12 // tamanho)

    def ler(tam, poder, freq):
        y, per = periodo(tam)
        try:
            df = fiscal.consultar_oficial(ibge, y, per, poder, freq, True)
            return (
                not df.empty
                and not df.attrs.get("reserva")
                and not df.attrs.get("sem_gravacao")
            )
        except Exception:
            return False

    rreo = ler(2, "", "B")
    y, per = periodo(2)
    for corte_ant in {per, 6}:
        try:
            fiscal.consultar_oficial(ibge, y - 1, corte_ant)
        except Exception:
            log.warning("RREO anterior indisponível para %s.", ibge)
    # A rotina diária completa o comparativo anterior gradualmente após a janela prioritária.
    if len(novos) == 24 and not tcesp.espera():
        recebidas = db.carregar_lote(ibge, ano - 1, 1, fim, ("receitas",))
        faltantes = [m for m in range(1, fim + 1) if (m, "receitas") not in recebidas]
        for m in faltantes[:3]:
            df, _ = tcesp.mensal(slug, ano - 1, m, "receitas")
            if df is None:
                break
            db.salvar(ibge, ano - 1, m, "receitas", df)

    rgf = [ler(4, poder, "Q") or ler(6, poder, "S") for poder in ("E", "L")]
    try:
        rcl = db.rcl(
            ibge, ano, fim, lambda: dados_abertos.consultar_rcl(nome, ano, fim), True
        )
        completa = (
            len(rcl) == fim
            and not rcl.attrs.get("reserva")
            and not rcl.attrs.get("sem_gravacao")
        )
    except Exception:
        completa = False
    try:
        recebidos, reservas = repasses.atualizar(ibge, ano, fim)
        msc = f"{len(recebidos)}/{fim} ({len(reservas)} em reserva)"
    except Exception:
        msc = "pendente"
    try:
        saldos = matriz.atualizar(ibge, ano, fim, range(1, fim + 1))
        cobertura = sum(tipo == "msc6" for mes, tipo in saldos)
    except Exception:
        cobertura = 0
    return f"Até {fim:02d}/{ano} • TCE-SP {len(novos)}/24 • RCL {'completa' if completa else 'pendente'} • RREO {'recebido' if rreo else 'pendente'} • RGF {sum(rgf)}/2 • Câmara {msc} • MSC orçamentária {cobertura}/{fim}"


def executar():
    agora = int(time.time())
    with acesso.banco() as sql:
        ids = [
            r["ibge"]
            for r in sql(
                "SELECT ibge FROM fiscal_coleta WHERE ativo=1 AND proxima<=? AND reserva<=? ORDER BY proxima,ibge",
                agora,
                agora,
            )
        ]
    for ibge in ids:
        if ibge not in db.CIDADES:
            continue
        inicio = int(time.time())
        trava = inicio + 7200
        with acesso.banco() as sql:
            if (
                sql(
                    "UPDATE fiscal_coleta SET reserva=? WHERE ibge=? AND ativo=1 AND reserva<=? AND proxima<=?",
                    trava,
                    ibge,
                    inicio,
                    inicio,
                ).rowcount
                != 1
            ):
                continue
        hoje = datetime.now(db.SP)
        try:
            resumo = atualizar(ibge, hoje)
            proxima = (hoje + timedelta(days=1)).replace(
                hour=3, minute=0, second=0, microsecond=0
            )
        except Exception as exc:
            log.warning("Atualização fiscal incompleta (%s)", type(exc).__name__)
            resumo = "Falha técnica. Nova tentativa em uma hora."
            proxima = hoje + timedelta(hours=1)
        with acesso.banco() as sql:
            sql(
                "UPDATE fiscal_coleta SET ultima=?,proxima=?,reserva=0,situacao=? WHERE ibge=? AND reserva=?",
                int(time.time()),
                int(proxima.timestamp()),
                resumo,
                ibge,
                trava,
            )


def rotina(parar):
    while not parar.is_set():
        try:
            executar()
        except Exception as exc:
            log.warning("Agendamento fiscal indisponível (%s)", type(exc).__name__)
        parar.wait(60)


@st.cache_resource(show_spinner=False, on_release=lambda evento: evento.set())
def iniciar():
    db.inicializar()
    parar = threading.Event()
    if acesso.setting("VS_COLETA_AUTOMATICA") != "0":
        threading.Thread(
            target=rotina, args=(parar,), name="vs-atualizacao", daemon=True
        ).start()
    return parar


def painel():
    with st.expander("Base fiscal e atualização automática"):
        st.caption(
            "A consulta oficial inclui o município na rotina das 3h de Brasília. A coleta considera os 12 últimos meses encerrados e retoma tarefas vencidas quando o serviço volta a funcionar."
        )
        if not acesso.setting("DATABASE_URL"):
            st.warning(
                "Banco local SQLite. Para preservar o histórico após a recriação do servidor, configure PostgreSQL ou um volume persistente."
            )
        if acesso.setting("VS_COLETA_AUTOMATICA") == "0":
            st.caption("Agendamento interno desativado. Execute a rotina externa.")
        with acesso.banco() as sql:
            config = {r["ibge"]: dict(r) for r in sql("SELECT * FROM fiscal_coleta")}
            contagem = {
                r["ibge"]: r["n"]
                for r in sql(
                    "SELECT ibge,COUNT(*) AS n FROM fiscal_oficial GROUP BY ibge"
                )
            }
        linhas = []
        for ibge, (nome, _) in db.CIDADES.items():
            row = config.get(ibge, {})
            ativa = row.get("ativo")
            linhas.append(
                [
                    nome,
                    (
                        "Em andamento"
                        if row.get("reserva", 0) > time.time()
                        else (
                            "Ativa"
                            if ativa
                            else "Pausada" if ativa == 0 else "Sem agenda"
                        )
                    ),
                    contagem.get(ibge, 0),
                    db.data(row.get("ultima")),
                    row.get("situacao") or "—",
                ]
            )
        st.dataframe(
            pd.DataFrame(
                linhas,
                columns=[
                    "Município",
                    "Rotina",
                    "Bases salvas",
                    "Última execução",
                    "Retorno",
                ],
            ),
            hide_index=True,
        )
        ibge = st.selectbox(
            "Gerenciar coleta", list(db.CIDADES), format_func=lambda i: db.CIDADES[i][0]
        )
        agendada = config.get(ibge, {}).get("ativo")
        a, b = st.columns(2)
        fila = a.button("Agendar atualização agora")
        alterar = b.button("Pausar rotina" if agendada else "Ativar rotina diária")
        if fila or alterar:
            db.agendar(ibge)
            with acesso.banco() as sql:
                if fila:
                    sql("UPDATE fiscal_coleta SET ativo=1,proxima=0 WHERE ibge=?", ibge)
                else:
                    sql(
                        "UPDATE fiscal_coleta SET ativo=? WHERE ibge=?",
                        int(not agendada),
                        ibge,
                    )
            st.rerun()
        with acesso.banco() as sql:
            rows = sql(
                "SELECT ano,periodo,tipo,atualizado,registros FROM fiscal_oficial WHERE ibge=? ORDER BY ano DESC,periodo DESC,tipo",
                ibge,
            ).fetchall()
        if rows:
            st.dataframe(
                pd.DataFrame(
                    [
                        [
                            r["ano"],
                            r["periodo"],
                            r["tipo"].upper(),
                            r["registros"],
                            db.data(r["atualizado"]),
                        ]
                        for r in rows
                    ],
                    columns=["Ano", "Período", "Base", "Registros", "Atualizada em"],
                ),
                hide_index=True,
            )


if __name__ == "__main__":
    db.inicializar()
    executar()
