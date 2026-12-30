"""Apuração acumulada por município. Rubricas líquidas, valores em reais."""

import io
import re
from zipfile import ZipFile

import pandas as pd
import pypdfium2 as pdfium
from previa import _lock
from conferencia import soma, diferenca, percentual
from tcesp import MESES, centavos

# Saldos em nível único. Nunca somar total e contas analíticas simultaneamente.
CONTAS = {
    "11100000": "Impostos próprios",
    "17115110": "FPM regular",
    "17115120": "FPM extraordinário",
    "17115200": "ITR",
    "17215000": "ICMS",
    "17215100": "IPVA",
    "17215200": "IPI exportação",
}
CAMPOS = [
    *CONTAS.values(),
    "Outras receitas elegíveis ASPS",
    "Outras receitas elegíveis MDE",
    "ASPS próprios",
    "Deduções ASPS",
    "Educação infantil",
    "Ensino fundamental",
    "Retenção Fundeb",
    "Deduções MDE",
    "Fundeb principal sem VAAR",
    "Rendimentos sem VAAR",
    "VAAR com rendimentos",
    "Profissionais sem VAAR",
    "Aplicação Fundeb",
    "ETI elegível",
]
TIPOS_RECEITA = ["Correntes", "De capital", "Total"]
ETAPAS = ["Prevista", "Atualizada", "Arrecadada"]
DESPESAS = [
    "Dotação fixada",
    "Dotação atualizada",
    "Empenhos líquidos",
    "Liquidações líquidas",
    "Pagamentos do exercício",
]
RPS = ["Inscrição", "Pagamento", "Cancelamento", "Saldo"]
CAMPOS += (
    [tipo + " - " + e for tipo in TIPOS_RECEITA for e in ETAPAS]
    + DESPESAS
    + [
        tipo + " - " + e
        for tipo in ("RP processados", "RP não processados")
        for e in RPS
    ]
    + [
        "Receitas primárias sem RPPS",
        "Despesas primárias pagas sem RPPS",
        "RPP primários pagos sem RPPS",
        "RPNP primários pagos sem RPPS",
        "DCL inicial sem RPPS",
        "DCL final sem RPPS",
        "DCL para limite",
        "RCL ajustada para dívida",
        "Garantias",
        "Operações de crédito",
        "Antecipação de receita",
        "RCL ajustada para pessoal",
        "Pessoal Executivo 12 meses",
        "Pessoal Legislativo 12 meses",
        "Saldo financeiro inicial",
        "Ingressos adicionais",
        "Saídas adicionais inclusive RP",
        "Receitas correntes brutas 12 meses",
        "Deduções da RCL 12 meses",
    ]
)
COLS = ["Município", "Ano", "Mês", "Rubrica", "Valor acumulado"]


def modelo(nome, ano, m, v=None):
    return (
        pd.DataFrame(
            [[nome, ano, m, k, (v or {}).get(k)] for k in CAMPOS], columns=COLS
        )
        .to_csv(index=False, sep=";", decimal=",")
        .encode("utf-8-sig")
    )


def tabela(data, nome, ano, m):
    if data.startswith(b"PK"):
        with ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > 30_000_000:
                raise ValueError
        df = pd.read_excel(io.BytesIO(data), dtype=str, keep_default_na=False)
    else:
        df = pd.read_csv(
            io.BytesIO(data),
            sep=";",
            dtype=str,
            keep_default_na=False,
            encoding="utf-8-sig",
        )
    if (
        list(df) != COLS
        or df.empty
        or df.Rubrica.duplicated().any()
        or not df.Rubrica.isin(CAMPOS).all()
    ):
        raise ValueError
    if not (
        df["Município"].eq(nome) & df.Ano.eq(str(ano)) & df["Mês"].eq(str(m))
    ).all():
        raise ValueError
    v = {k: centavos(x) / 100 for k, x in zip(df.Rubrica, df[COLS[-1]]) if x.strip()}
    if any(
        v.get(k, 0) < 0
        for k in (
            "Pessoal Legislativo 12 meses",
            "Pessoal Executivo 12 meses",
            "Garantias",
            "Operações de crédito",
            "Antecipação de receita",
            "ASPS próprios",
            "Aplicação Fundeb",
            "Profissionais sem VAAR",
        )
    ):
        raise ValueError
    if not v or any(
        v.get(k, 0) < 0 for k in ["Deduções ASPS", "Deduções MDE", "Retenção Fundeb"]
    ):
        raise ValueError
    return v


def linhas(data, nome, ano, m):
    with _lock, pdfium.PdfDocument(data) as doc:
        if len(doc) > 150:
            raise ValueError
        txt = []
        for pagina in doc:
            pagina_texto = pagina.get_textpage()
            try:
                txt.extend(pagina_texto.get_text_bounded().splitlines())
            finally:
                pagina_texto.close()
            pagina.close()
    texto = [" ".join(l.split()) for l in txt if l.strip()]
    if (
        not texto
        or texto[0].casefold() != (nome + " - Prefeitura Municipal").casefold()
    ):
        raise ValueError
    datas = {s.casefold() for s in texto if s.startswith("Período de Janeiro a ")}
    if datas != {f"período de janeiro a {MESES[m - 1]} de {ano}"}:
        raise ValueError
    return texto


def valores(l):
    return [centavos(x) / 100 for x in re.findall(r"(?<![\d.])-?[\d.]+,\d\d(?!\d)", l)]


def unica(rows, prefixo, n):
    op = [valores(l) for l in rows if l.startswith(prefixo) and len(valores(l)) == n]
    if len(op) != 1:
        raise ValueError
    return op[0]


def receitas(rows):
    if not any(l.startswith("Filtros Aplicados: Fonte de Recurso: 01 ") for l in rows):
        raise ValueError
    v = {}
    for code, nome in CONTAS.items():
        prefixo = ".".join([*code[:4], code[4:6], *code[6:]]) + " "
        v[nome] = unica(rows, prefixo, 7)[-2]
    return v


def despesas(rows, m):
    if m == 12:
        raise ValueError(
            "No encerramento, use as rubricas ajustadas com os restos a pagar e a disponibilidade por fonte."
        )
    v = {}
    i = rows.index("Aplicação dos Recursos Próprios em Saúde")
    j = rows.index("Aplicação dos Recursos Próprios em Ensino", i)
    saude = rows[i:j]
    ensino = rows[j : rows.index("Receitas do FUNDEB", j)]
    fund = rows[rows.index("Receitas do FUNDEB", j) :]
    v["_base_saude"] = unica(saude, "Total ", 2)[1]
    v["_base_educ"] = unica(ensino, "Total ", 2)[1]
    v["ASPS próprios"] = unica(saude, "DESP. TOTAL C/ REC. PRÓPRIOS", 8)[4]
    v["Deduções ASPS"] = unica(saude, "DEDUÇÕES ", 8)[4]
    if (
        diferenca(v["ASPS próprios"], v["Deduções ASPS"])
        != unica(saude, "DESPESA LÍQUIDA DA SAÚDE", 8)[4]
    ):
        raise ValueError
    for k, p in [
        ("Educação infantil", "EDUCAÇÃO INFANTIL "),
        ("Ensino fundamental", "ENSINO FUNDAMENTAL "),
        ("Retenção Fundeb", "RETENÇÕES AO FUNDEB "),
    ]:
        v[k] = unica(ensino, p, 8)[4]
    v["Deduções MDE"] = unica(
        ensino[ensino.index("DEDUÇÕES") + 1 : ensino.index("DESPESAS LIQUIDAS")],
        "TOTAL ",
        6,
    )[2]
    a = fund.index("Receitas do FUNDEB")
    b = next(
        i for i, r in enumerate(fund) if r.startswith("Total da Receita (I+II+III")
    )
    partes = [valores(l)[1] for l in fund[a:b] if len(valores(l)) == 2]
    if len(partes) != 10 or soma(*partes) != valores(fund[b])[-1]:
        raise ValueError
    v["Fundeb principal sem VAAR"] = soma(*[partes[i] for i in (0, 2, 4, 8)])
    v["Rendimentos sem VAAR"] = soma(*[partes[i] for i in (1, 3, 5, 9)])
    v["VAAR com rendimentos"] = soma(*partes[6:8])
    v["Profissionais sem VAAR"] = unica(
        fund, "Complementação da União VAAR (mín. 70%)", 6
    )[2]
    v["Aplicação Fundeb"] = unica(fund, "TOTAL (mín. 90%)", 6)[2]
    return v


def importar(arquivos, nome, ano, m):
    v = {}
    for arq in arquivos:
        data = arq.getvalue()
        if data.startswith(b"%PDF"):
            rows = linhas(data, nome, ano, m)
            partes = (
                receitas(rows)
                if "Balancete da Receita por Fonte de Recursos" in rows
                else despesas(rows, m)
            )
        else:
            partes = tabela(data, nome, ano, m)
        if v.keys() & partes.keys():
            raise ValueError(
                "Rubrica repetida entre arquivos. Use apenas uma origem para cada valor."
            )
        v.update(partes)
    if "_base_saude" in v:
        if not set(CONTAS.values()) <= v.keys():
            raise ValueError(
                "Inclua também o balancete da receita por fonte 01 para conferir a base."
            )
        comuns = soma(*[v[k] for k in CONTAS.values() if k != "FPM extraordinário"])
        if comuns != v.pop("_base_saude") or soma(
            comuns, v["FPM extraordinário"]
        ) != v.pop("_base_educ"):
            raise ValueError(
                "Bases municipais divergentes. Verifique transferências adicionais e deduções pelo modelo."
            )
        if v.get("Outras receitas elegíveis ASPS") or v.get(
            "Outras receitas elegíveis MDE"
        ):
            raise ValueError
        v["Outras receitas elegíveis ASPS"] = v["Outras receitas elegíveis MDE"] = 0.0
    return v


def calcular(v, ano):
    comuns = soma(*[v.get(k) for k in CONTAS.values() if k != "FPM extraordinário"])
    saude = soma(comuns, v.get("Outras receitas elegíveis ASPS"))
    ensino = soma(
        comuns, v.get("FPM extraordinário"), v.get("Outras receitas elegíveis MDE")
    )
    fund = soma(v.get("Fundeb principal sem VAAR"), v.get("Rendimentos sem VAAR"))
    total = soma(fund, v.get("VAAR com rendimentos"))
    mde = soma(
        v.get("Educação infantil"),
        v.get("Ensino fundamental"),
        v.get("Retenção Fundeb"),
    )
    dados = [
        ("Ensino • MDE", ensino, diferenca(mde, v.get("Deduções MDE")), 25),
        ("Fundeb • remuneração", fund, v.get("Profissionais sem VAAR"), 70),
        (
            "Saúde • ASPS",
            saude,
            diferenca(v.get("ASPS próprios"), v.get("Deduções ASPS")),
            15,
        ),
        ("Fundeb • execução", total, v.get("Aplicação Fundeb"), 90),
    ]
    if ano is not None and int(ano) >= 2026:
        dados.append(("ETI • Fundeb", total, v.get("ETI elegível"), 4 if int(ano)==2026 else 8))
    return {
        nome: (base, valor, percentual(valor, base), piso)
        for nome, base, valor, piso in dados
    }


def componentes_resultados(d):
    from fiscal import anexo, cel

    a = anexo(d, 6)
    receita = cel(a, "ReceitaPrimariaTotalExcetoFontesRPPS", "RECEITAS REALIZADAS.*")
    pagos = [
        cel(a, "DespesaPrimariaTotalExcetoFontesRPPS", c)
        for c in ("DESPESAS PAGAS.*", "RESTOS A PAGAR PROCESSADOS PAGOS.*", "PAGOS .*")
    ]
    inicial = cel(a, "DividaConsolidadaLiquida", "Em 31/12/.*")
    final = cel(a, "DividaConsolidadaLiquida", "Até o Bimestre.*")
    return [(receita, *pagos), (inicial, final)]


def resultados(d):
    return [diferenca(*valores) for valores in componentes_resultados(d)]


def limites_divida(rgf):
    from fiscal import anexo, cel

    a = anexo(rgf, 6)

    def ler(c):
        return cel(a, c + "DemonstrativoSimplificado", "VALOR.*")

    base = ler("ReceitaCorrenteLiquidaAjustadaParaCalculoDosLimitesDeEndividamento")
    for nome, c, t in [
        (
            "Dívida consolidada líquida",
            "DividaConsolidadaLiquida",
            "LimiteDefinidoPorResolucaoDoSenadoFederalDividaConsolidada",
        ),
        (
            "Garantias",
            "TotalDasGarantiasConcedidas",
            "LimiteDefinidoPorResolucaoDoSenadoFederalGarantias",
        ),
        (
            "Operações de crédito",
            "OperacoesDeCreditoInternasEExternas",
            "LimiteDefinidoPeloSenadoFederalParaOperacoesDeCreditoExternasEInternas",
        ),
        (
            "Antecipação de receita",
            "OperacoesDeCreditoPorAntecipacaoDaReceita",
            "LimiteDefinidoPeloSenadoFederalParaOperacoesDeCreditoPorAntecipacaoDaReceita",
        ),
    ]:
        yield nome, base, ler(c), ler(t)


def pessoal(g):
    from fiscal import cel

    total = 0
    for coluna in ("TOTAL .*", "INSCRITAS EM RESTOS.*"):
        valor = cel(g, "DespesaComPessoalLiquida", coluna)
        if valor is None:
            valor = diferenca(
                cel(g, "DespesaComPessoalBruta", coluna),
                cel(g, "DespesaComPessoalNaoComputada", coluna),
            )
        if valor is None:
            return None
        total = soma(total, valor)
    return total


def projetar(atual, historico, taxa, mes):
    """O histórico se refere apenas aos meses ainda não executados."""
    if mes == 12:
        return atual
    if None in (atual, historico, taxa):
        return None
    from decimal import Decimal, ROUND_HALF_UP
    futuro = Decimal(str(historico)) * (1 + Decimal(str(taxa)) / 100)
    return soma(atual, float(futuro.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)))


def encerramento_anterior(ibge, ano, b):
    from fiscal import consultar, conta, anexo, calc

    if b == 6:
        return (0.0, 0.0, 0.0)
    ate, final = [conta(anexo(consultar(ibge, ano - 1, k, "", "B"), 1)) for k in (b, 6)]
    return tuple(calc(x, y) for x, y in zip(final, ate))


def pessoal_adicional(leg, dtp, base, saldos=None):
    from fiscal import anexo, cel

    gl = anexo(leg, 1)
    bl = cel(gl, "ReceitaCorrenteLiquidaAjustada", "Valor")
    dl = pessoal(gl)
    if dl is None:
        dl = cel(gl, "DespesaComPessoalTotal", "Valor")
    if saldos and dl is None:
        dl = saldos.get("Pessoal Legislativo 12 meses")
        bl = saldos.get("RCL ajustada para pessoal")
    for nome, den, n, teto in [
        ("Legislativo", bl, dl, 6),
        ("Município", base if bl == base else None, soma(dtp, dl), 60),
    ]:
        indice = percentual(n, den)
        status = "Sem apuração"
        if indice is not None:
            status = "Dentro do limite"
            if indice > teto:
                status = "Acima do máximo"
            elif nome == "Legislativo" and indice > 0.95 * teto:
                status = "Prudencial • art. 22"
            elif nome == "Legislativo" and indice > 0.90 * teto:
                status = "Alerta • art. 59"
        yield nome, den, n, teto, indice, status
