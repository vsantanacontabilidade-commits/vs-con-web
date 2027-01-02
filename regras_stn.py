"""Critérios regionais aplicados exclusivamente a saldos STN já validados."""

from decimal import Decimal as D, ROUND_HALF_UP
from statistics import median

from ingestao_stn import soma

ZERO = D(0)
FUNDEB = {"1540", "1541", "1542", "1543", "1546"}
ANTERIORES = {"2540", "2541", "2542", "2543", "2546"}
NOMES = (
    "Ensino • MDE",
    "Fundeb • remuneração",
    "Saúde • ASPS",
    "Fundeb • execução",
    "ETI • Fundeb",
)


def perfil_regra(uf):
    return "TCE_SP" if uf.strip().upper() == "SP" else "STN_NACIONAL"


def moeda(v):
    return v.quantize(D(".01"), rounding=ROUND_HALF_UP) if v is not None else None


def diferenca(total, *valores):
    return None if None in (total, *valores) else total - sum(valores)


def indice(uso, base):
    return moeda(100 * uso / base) if uso is not None and base and base > 0 else None


def projetar(valor, mes, pares):
    if valor is None or valor < 0:
        return None, "Pendente"
    if mes == 12:
        return valor, "Encerrado"
    fatores = [
        fim / ate
        for ate, fim in pares
        if ate is not None and fim is not None and fim >= ate > 0
    ]
    if fatores and valor > 0:
        return moeda(valor * median(fatores)), f"Sazonal ({len(fatores)})"
    return moeda(valor * 12 / mes), "Média mensal"


def liquidez(v):
    if any(v[k] is None for k in ("disp", "emp", "liq", "pago", "proc", "nproc")):
        return None
    if not v["emp"] >= v["liq"] >= v["pago"] >= 0 or min(v["proc"], v["nproc"]) < 0:
        return None
    return v["disp"] - v["proc"] - v["nproc"] - v["emp"] + v["pago"]


def risco_fontes(orc, caixa):
    """Comparação individual. Não compensar déficit com saldo de outra FR."""
    if orc.empty or caixa.empty:
        return {}
    contas = {"emp": "62213", "pago": "6221304", "rp": ("6311", "6312", "6313", "6321")}
    grupos = {
        k: orc.loc[orc.conta.str.startswith(c)].groupby("fr").v.sum().to_dict()
        for k, c in contas.items()
    }
    saldos = caixa.groupby("fr").v.sum().to_dict()
    resultado = {}
    for fr in sorted(set(saldos) | set(grupos["emp"]) | set(grupos["rp"])):
        if fr == "Sem FR":
            continue
        abertos = (
            grupos["emp"].get(fr, ZERO)
            - grupos["pago"].get(fr, ZERO)
            + grupos["rp"].get(fr, ZERO)
        )
        resultado[fr] = diferenca(saldos.get(fr), abertos)
    return resultado


def cobertura_rpnp(orc, riscos):
    """Risco incremental após obrigações anteriores e liquidadas, sem duplicar inscrições."""
    saida = {}
    for fr, g in orc.groupby("fr"):
        candidatos = soma(g, ("6221301", "6221302"), ZERO)
        saldo = riscos.get(fr)
        if candidatos > 0:
            saida[fr] = None if saldo is None else min(candidatos, max(ZERO, -saldo))
    return saida


def julgamento(ente, riscos, ultimo_ano=None, cobertura=None):
    sp = perfil_regra(ente.uf) == "TCE_SP"
    negativos = [(k, v) for k, v in riscos.items() if v is not None and v < 0]
    pendentes = [k for k, v in riscos.items() if v is None]
    if ultimo_ano is None:
        ultimo_ano = (
            ente.ano % 4 == 0
        )  # ciclo regular dos mandatos municipais do Executivo
    art42 = (
        "Revisar obrigações assumidas desde maio e sua cobertura na transição."
        if ultimo_ano and ente.mes >= 5
        else "Fora dos dois últimos quadrimestres do mandato regular do Executivo."
    )
    lastro = "Monitorar as obrigações por destinação até o encerramento."
    if ente.mes == 12:
        if not riscos or pendentes:
            lastro = "Lastro inconclusivo. Há fontes sem posição de caixa."
        else:
            lastro = (
                "Confrontar inscrições com a disponibilidade líquida do RGF, Anexo 5."
            )
        if sp and cobertura:
            deficit = sum((x for x in cobertura.values() if x is not None), ZERO)
            sem_caixa = sum(x is None for x in cobertura.values())
            lastro = (
                f"RPNP potenciais sem cobertura em {sum(x is not None and x>0 for x in cobertura.values())} fontes. "
                f"Outras {sem_caixa} sem caixa identificado. Validar inscrições e expurgos no RGF."
            )
            if not deficit and not sem_caixa:
                lastro = "Sem insuficiência aparente para RPNP nas fontes avaliadas. Validar no RGF."
    return negativos, pendentes, art42, lastro


def aplicacoes(df, ano, mes, perfil):
    """Triagem. Não equivale às deduções e conciliações integrais dos anexos 8 e 12."""
    if df.empty:
        return {}, {}

    def total(mask):
        return sum(df.loc[mask, "v"], ZERO) if mask.any() else None

    ingresso = df.conta.str.startswith(("6212", "6213"))
    impostos = df.nr.str.startswith(
        ("111", "1711511", "171152", "172150", "172151", "172152")
    )
    # A retenção do Fundeb não reduz a base bruta de impostos.
    bruta = ingresso & ~df.conta.str.startswith("6213101")
    saude = total(bruta & impostos)
    ensino = total(bruta & (impostos | df.nr.str.startswith("1711512")))
    repasses = df.nr.str.startswith(("175150", "171550", "171551", "171552", "171553"))
    recebidos = (
        ingresso & df.fr.isin(FUNDEB) & (repasses | df.nr.str.startswith("1321"))
    )
    sem_vaar = df.fr.ne("1543") & ~df.nr.str.startswith("171552")
    fundo = total(recebidos) if (recebidos & repasses).any() else None
    folha = (
        total(recebidos & sem_vaar) if (recebidos & repasses & sem_vaar).any() else None
    )
    etapa = df.conta.str.startswith("62213" if mes == 12 else ("6221303", "6221304"))
    educ = etapa & df.funcao.eq("12")
    asps = etapa & df.funcao.eq("10") & df.fr.isin(["1500", "2500"])
    mde = educ & df.fr.isin(FUNDEB | ANTERIORES | {"1500", "2500"})
    fund = educ & df.fr.isin(FUNDEB)
    anteriores = df.fr.str.startswith("2")
    inativos = df.nd.str[4:6].isin(["01", "03"]) & df.nd.str.startswith("31")
    edu_ok = mde & ~anteriores & ~inativos & df["sub"].ne("306")
    saude_ok = asps & ~anteriores & ~inativos
    if perfil == "TCE_SP":
        # Controle conservador de finalidade, sem presumir glosa definitiva.
        edu_ok &= df.co.eq("1001") | df.fr.isin(FUNDEB)
        saude_ok &= df.co.eq("1002")
    pessoal = fund & sem_vaar & df.nd.str.startswith("31") & ~inativos
    marcado = pessoal & df.co.isin(["1070", "1072"])
    eti = fund & df.co.isin(["1071", "1072"])
    sub368 = fund & df["sub"].eq("368")
    valores = [
        (ensino, total(edu_ok)),
        (folha, total(marcado if marcado.any() else pessoal)),
        (saude, total(saude_ok)),
        (fundo, total(fund)),
        (fundo, total(eti if eti.any() else sub368)),
    ]
    memoria = {
        "MDE bruto": total(mde),
        "ASPS bruto": total(asps),
        "ETI marcada": total(eti),
        "Subfunção 368": total(sub368),
        "Pessoal 3.1": total(pessoal),
        "Fundeb anterior": total(educ & df.fr.isin(ANTERIORES)),
    }
    return dict(zip(NOMES[: 5 if ano >= 2026 else 4], valores)), memoria
