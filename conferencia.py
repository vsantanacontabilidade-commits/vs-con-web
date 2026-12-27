"""Conferências independentes sobre saldos informados. Ausências nunca viram zero."""

import pandas as pd


def soma(*valores):
    if all(v is not None for v in valores):
        return round(sum(valores), 2)


def diferenca(total, *deducoes):
    s = soma(*deducoes)
    if total is not None and s is not None:
        return round(total - s, 2)


def percentual(n, d):
    if n is not None and d is not None and d > 0:
        return 100 * n / d


def numero(valor):
    return f"{valor:,.2f}".translate(str.maketrans(",.", ".,"))


def comparar(titulo, base, valor, limite, extras=(), maximo=False):
    pct = percentual(valor, base)
    meta = round(base * limite / 100, 2) if base is not None and base > 0 else None
    saldo = diferenca(meta, valor) if maximo else diferenca(valor, meta)
    linhas = [
        *extras,
        ("Base de cálculo", base),
        ("Limite máximo" if maximo else "Mínimo de referência", meta),
        ("Despesa computável", valor),
        ("Margem até o limite" if maximo else "Aplicado menos mínimo", saldo),
        ("Percentual apurado (%)", pct),
    ]
    if all(v is None for _, v in linhas):
        return [], ""
    bloco = (titulo, pd.DataFrame(linhas, columns=["Especificação", "Valor"]))
    if pct is None:
        return (
            [bloco],
            " Faltam valores computáveis ou uma base positiva para calcular o percentual.",
        )
    situacao = "acima" if pct > limite else "abaixo" if pct < limite else "no nível"
    return (
        [bloco],
        f" Apuração de {numero(pct)}%, {situacao} da referência de {numero(limite)}%. Confira os ajustes e o fechamento do período.",
    )


def aplicacao(k, v, b):
    if k == "saude":
        c = "J" if b == 6 else "L"
        base = v.get("K26", soma(v.get("K14"), v.get("K19")))
        aplicado = v.get(
            c + "59",
            diferenca(v.get(c + "55"), *[v.get(c + str(i)) for i in range(56, 59)]),
        )
        return comparar(
            "ASPS • piso federal • LC 141, art. 7º",
            base,
            aplicado,
            15,
            [("Impostos", v.get("K14")), ("Transferências elegíveis", v.get("K19"))],
        )
    if k == "educ":
        base = v.get("G29", soma(v.get("G14"), v.get("G19")))
        aplicado = v.get(
            "I144",
            diferenca(
                soma(v.get("I138"), v.get("I139")),
                *[v.get(f"I{i}") for i in range(140, 144)],
            ),
        )
        return comparar(
            "MDE • Constituição, art. 212",
            base,
            aplicado,
            25,
            [("Impostos", v.get("G14")), ("Transferências elegíveis", v.get("G19"))],
        )
    if k == "fundeb":
        origens = [
            v.get(f"G{i}", soma(*[v.get(f"G{j}") for j in range(i + 1, i + 4)]))
            for i in (40, 44, 48, 52)
        ]
        total = v.get("G39", soma(*origens))
        juros = soma(*[v.get(f"G{i}") for i in (42, 46, 50, 54)])
        base = diferenca(total, origens[-1])
        if base is None:
            base = soma(*origens[:3])
        uso = v.get("B89" if b == 6 else "D89")
        blocos, nota = comparar(
            "Fundeb • remuneração • Lei 14.113, art. 26",
            base,
            v.get("H102"),
            70,
            [
                ("Receitas do exercício com rendimentos", total),
                ("Rendimentos já incluídos", juros),
                ("VAAR excluído do indicador de 70%", origens[-1]),
                ("Despesas com recursos do exercício", uso),
                ("Execução sobre receitas do exercício (%)", percentual(uso, total)),
            ],
        )
        return blocos, nota
    return [], ""


def pessoal(df, poder, cel):
    valor = lambda c: cel(df, c, "Valor")
    dtp = valor("DespesaComPessoalTotal")
    rcl = valor("ReceitaCorrenteLiquidaAjustada")
    maximo = valor("LimiteMaximoDespesaComPessoalTotal")
    limite = percentual(maximo, rcl)
    return comparar(
        "Pessoal • 12 meses • RCL ajustada • LRF",
        rcl,
        dtp,
        round(limite, 4) if limite is not None else (54 if poder == "E" else 6),
        [
            ("RCL antes dos ajustes", valor("ReceitaCorrenteLiquidaLimiteLegal")),
            ("Limite de alerta", valor("LimiteDeAlertaDespesaComPessoalTotal")),
            ("Limite prudencial", valor("LimitePrudencialDespesaComPessoalTotal")),
        ],
        True,
    )
