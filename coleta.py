"""Busca incremental por sessão. Somente a interface altera os dados exibidos."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from queue import SimpleQueue

import streamlit as st

import historico
import base_fiscal as db
import tcesp

_pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="portal")


def copia(base):
    return {k: dict(base.get(k, {})) for k in ("partes", "status")}


class Busca:
    def __init__(self, slug, p, reserva=None):
        self.reserva = reserva or {}
        self.inicio = int(time.time())
        self.gravar = db.CIDADES.get(p["ibge"]) == (p["mun_nome"], slug)
        self.sem_gravacao = False
        self.slug = slug
        self.chave = (p["ibge"], p["ano"], p["fim"])
        self.cancelar = threading.Event()
        self.fila = SimpleQueue()
        self.futuro = None
        self.tentativas = 0
        self.proxima = 0.0
        self.final = False
        self.falha = False
        self.publicado = 0.0
        self.alterado = False
        self.iniciar(p)

    def receber(self, ano, chave, df, msg):
        if (
            self.gravar
            and df is not None
            and not df.empty
            and not self.cancelar.is_set()
        ):
            if not db.salvar(self.chave[0], ano, chave[0], chave[1], df, self.inicio):
                self.sem_gravacao = True
        self.fila.put((ano, chave, df, msg))

    def iniciar(self, p):
        if self.final or self.cancelar.is_set() or self.futuro or self.aguardar() > 0:
            return
        self.tentativas += 1
        self.futuro = _pool.submit(
            historico.buscar,
            self.slug,
            p["mun_nome"],
            p["ano"],
            p["fim"],
            copia(p["tcesp"]),
            copia(p.get("anterior", {})),
            self.cancelar,
            self.receber,
            self.tentativas == 1,
            comparar_ano=True,
        )

    def aguardar(self):
        return max(0.0, self.proxima - time.monotonic(), tcesp.espera())

    def aplicar(self, p):
        if self.cancelar.is_set() or self.chave != (p["ibge"], p["ano"], p["fim"]):
            return False
        pronto = self.futuro is not None and self.futuro.done()
        while not self.fila.empty():
            ano, chave, df, msg = self.fila.get()
            base = p["tcesp"] if ano == p["ano"] else p["anterior"]
            if chave not in base["partes"]:
                if base["status"].get(chave) != msg:
                    self.alterado = True
                base["status"][chave] = msg
                if df is not None:
                    base["partes"][chave] = df
                    self.alterado = True
        if pronto:
            try:
                atual, anterior, avisos = self.futuro.result()
                if avisos or self.tentativas == 1:
                    p["falhas_csv"] = avisos
                for nome, base in (("tcesp", atual), ("anterior", anterior)):
                    for chave, msg in base.get("status", {}).items():
                        if chave not in p[nome]["partes"]:
                            p[nome]["status"][chave] = msg
                            if chave in base["partes"]:
                                p[nome]["partes"][chave] = base["partes"][chave]
                                self.alterado = True
            except Exception:
                self.falha = True
            self.futuro = None
            faltas = [
                msg
                for nome in ("tcesp", "anterior")
                for k, msg in p[nome]["status"].items()
                if k not in p[nome]["partes"]
            ]
            limite = any(
                "limite" in msg.lower() or "fila" in msg.lower() for msg in faltas
            )
            transitoria = any(
                any(
                    t in msg
                    for t in (
                        "HTTP 5",
                        "Tempo esgotado",
                        "Falha de conexão",
                        "HTTP 408",
                    )
                )
                for msg in faltas
            )
            self.final = (
                self.falha
                or not (limite or transitoria)
                or self.tentativas >= (8 if limite else 3)
            )
            if self.final:
                for nome in ("tcesp", "anterior"):
                    base = p[nome]
                    for chave, msg in list(base["status"].items()):
                        if chave in base["partes"]:
                            continue
                        if "fila" in msg.lower() or "limite" in msg.lower():
                            msg = "Sem retorno • limite do TCE-SP"
                        elif msg == "Aguardando consulta":
                            msg = "Sem retorno • consulta interrompida"
                        anterior = self.reserva.get(nome, {}).get(chave)
                        if anterior is not None:
                            base["partes"][chave] = anterior
                            quando = anterior.attrs.get("oficial_em")
                            msg = (
                                "Consulta anterior"
                                + (" de " + db.data(quando) if quando else "")
                                + " • atualização indisponível • "
                                + msg
                            )
                        base["status"][chave] = msg
            self.proxima = time.monotonic() + (
                max(5, tcesp.espera()) if limite else 20 * self.tentativas
            )
        elif not self.futuro:
            self.iniciar(p)
        if pronto or self.alterado and time.monotonic() - self.publicado >= 6:
            self.publicado = time.monotonic()
            self.alterado = False
            for nome, fim in (("tcesp", p["fim"]), ("anterior", 12)):
                b = p[nome]
                p[nome] = tcesp.montar(b["partes"], b["status"], fim)
            return True
        return False


def interromper():
    tarefa = st.session_state.pop("busca_portal", None)
    if tarefa:
        tarefa.cancelar.set()


def iniciar(slug, p, antigo):
    interromper()
    import msc_liquidez
    msc_liquidez.atualizar(p["ibge"], p["ano"])
    reserva = {}
    if antigo and any(antigo.get(k) != p.get(k) for k in ("ibge", "ano", "fim")):
        antigo = {}
    atualizar = bool(antigo.get("consultado"))
    if atualizar:
        for tipo in tcesp.TIPOS:
            historico.bases.arquivo_municipal.clear(slug, p["mun_nome"], p["ano"], tipo)
        historico.receitas_anuais.clear(p["ano"], p["mun_nome"])
    armazenados = {"tcesp": {}, "anterior": {}}
    if db.CIDADES.get(p["ibge"]) == (p["mun_nome"], slug):
        try:
            db.agendar(p["ibge"])
            armazenados["anterior"].update(db.carregar_lote(
                p["ibge"],p["ano"]-1,1,p["fim"],db.TIPOS))
            for ano, chave, df in db.janela(p["ibge"], p["ano"], p["fim"]):
                armazenados["tcesp" if ano == p["ano"] else "anterior"][chave] = df
        except Exception:
            st.warning(
                "Histórico fiscal indisponível. A consulta continuará pelos portais."
            )
    completos = (
        sum(len(antigo.get(n, {}).get("partes", {})) for n in ("tcesp", "anterior"))
        == 2 * (12 + p["fim"])
    )
    for nome, fim in (("tcesp", p["fim"]), ("anterior", 12)):
        b = copia(antigo.get(nome, {}))
        # Só refaça a janela inteira após uma consulta completa. Preserve as importações.
        if completos or any(
            v.startswith("Consulta anterior") for v in b["status"].values()
        ):
            reserva[nome] = {
                k: v
                for k, v in b["partes"].items()
                if completos or b["status"].get(k, "").startswith("Consulta anterior")
            }
            b["partes"] = {
                k: v
                for k, v in b["partes"].items()
                if k not in reserva[nome]
                or b["status"].get(k, "").startswith("Importado")
            }
            b["status"] = {k: v for k, v in b["status"].items() if k in b["partes"]}
        if atualizar and nome == "tcesp" and not completos:
            # Na série parcial, revalidar o mês mais recente de cada tipo.
            # Manter a cópia de segurança se o portal falhar.
            for tipo in tcesp.TIPOS:
                candidatas = [k for k in b["partes"] if k[1] == tipo and
                              not b["status"].get(k, "").startswith("Importado")]
                if candidatas:
                    chave = max(candidatas)
                    reserva.setdefault(nome, {})[chave] = b["partes"].pop(chave)
                    b["status"].pop(chave, None)
        for chave, df in armazenados[nome].items():
            if chave in b["partes"]:
                continue
            if db.recente(df) and not completos and chave not in reserva.get(nome, {}):
                b["partes"][chave] = df
                b["status"][chave] = "Histórico oficial • " + db.data(
                    df.attrs["oficial_em"]
                )
            else:
                reserva.setdefault(nome, {}).setdefault(chave, df)
        for m in range(1, fim + 1):
            for tipo in tcesp.TIPOS:
                if (m, tipo) not in b["partes"]:
                    b["status"][m, tipo] = "Aguardando consulta"
        p[nome] = tcesp.montar(b["partes"], b["status"], fim)
    p["falhas_csv"] = []
    if sum(len(p[n]["partes"]) for n in ("tcesp", "anterior")) < 2 * (12 + p["fim"]):
        st.session_state["busca_portal"] = Busca(slug, p, reserva)


@st.fragment(run_every=4)
def acompanhar():
    ss = st.session_state
    tarefa = ss.get("busca_portal")
    p = ss.get("pack")
    if tarefa is None or p is None:
        return
    atualizar = tarefa.aplicar(p)
    if tarefa.final:
        if tarefa.sem_gravacao:
            p["sem_gravacao"] = True
        if tarefa.falha:
            p["avisos"].append(
                "Falha na leitura do portal. Os registros disponíveis foram preservados."
            )
        ss.pop("busca_portal", None)
        st.rerun()
    if atualizar:
        st.rerun()
    recebidos = sum(len(p[n]["partes"]) for n in ("tcesp", "anterior"))
    esperados = 2 * (12 + p["fim"])
    segundos = int(tarefa.aguardar() + 0.99)
    situacao = (
        f"Retomada automática em {segundos} s"
        if segundos
        else "Buscando os meses restantes"
    )
    st.progress(
        min(1.0, recebidos / esperados),
        text=f"TCE-SP • {recebidos} de {esperados} retornos mensais • {situacao}",
    )


def com_historico(p):
    """Mostra a reserva sem incluí-la nas partes que o coletor já recebeu."""
    tarefa = st.session_state.get("busca_portal")
    if not tarefa or tarefa.chave != (p.get("ibge"), p.get("ano"), p.get("fim")):
        return p
    saida = dict(p)
    for nome, fim in (("tcesp", p["fim"]), ("anterior", 12)):
        b = copia(p.get(nome, {}))
        incluir = False
        for chave, df in tarefa.reserva.get(nome, {}).items():
            if chave in b["partes"]:
                continue
            b["partes"][chave] = df
            data = df.attrs.get("oficial_em")
            b["status"][chave] = (
                "Consulta anterior"
                + (" de " + db.data(data) if data else "")
                + " • em atualização"
            )
            incluir = True
        if incluir:
            saida[nome] = tcesp.montar(b["partes"], b["status"], fim)
    return saida
