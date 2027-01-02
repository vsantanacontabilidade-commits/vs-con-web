"""Mesmo relatório para o Streamlit e o PDF. Sem consulta a balancetes locais."""

import logging
from decimal import Decimal as D
from itertools import zip_longest

import pandas as pd

import fiscal
from ingestao_stn import recorte, saldos, soma
from regras_stn import (
    ZERO,
    NOMES,
    cobertura_rpnp,
    aplicacoes,
    diferenca,
    indice,
    julgamento,
    liquidez,
    moeda,
    perfil_regra,
    projetar,
    risco_fontes,
)
from resumo_vs import fmt, valor

LOG = logging.getLogger(__name__)
ALERTA = "DADO PARCIAL / PENDÊNCIA DE FONTE EXTERNA · Potencial Cliente"
TITULOS = [
    "Execução orçamentária",
    "Receitas por fonte",
    "Despesas por fonte",
    "Resultado financeiro",
    "Projeções até 31/12",
    "Limites e aplicações",
    "Projeção sazonal",
    "Parecer técnico",
]
LIVRE = "Recursos próprios livres"
NOTA = "Recursos próprios livres = STN 1500 + 1501 + 2500 + 2501. O subtotal já integra o total."
AUSENTE = "Não identificado"


def br(x):
    if x is None:
        return AUSENTE
    try:
        numero = D(str(x))
        return fmt(moeda(numero)) if numero.is_finite() else AUSENTE
    except (ArithmeticError, ValueError):
        LOG.exception("Valor monetário inválido")
        return AUSENTE


def pct(x):
    return br(x) + "%" if x is not None else AUSENTE


def tabela(titulo, cols, rows, nota=""):
    return (
        titulo,
        cols,
        rows or [["Sem registros"] + ["Pendente"] * (len(cols) - 1)],
        nota,
    )


def par(linhas, cols):
    meio = (len(linhas) + 1) // 2
    if meio < 10:
        return cols, linhas
    return cols * 2, [
        a + b
        for a, b in zip_longest(
            linhas[:meio], linhas[meio:], fillvalue=[""] * len(cols)
        )
    ]


def alerta_sp(e, po):
    if e.uf != "SP" or po not in (None, "10131", "20231"):
        return []
    try:
        import parecer_vs as pv

        indice_sdg = pv.indice_sdg()
        saida = {}
        for m, (sdg, _) in pv.PUBLICACOES.get(e.ano, {}).items():
            if m > e.mes:
                continue
            for cod, org in [("10131", "Prefeitura"), ("20231", "Câmara")]:
                if po and po != cod:
                    continue
                achado = indice_sdg.get((e.ano, m), {}).get((e.ibge, org))
                if achado:
                    proc, incisos = achado
                    for inciso in incisos:
                        if inciso in ("I", "II", "III", "IV", "V", "VI"):
                            saida.setdefault((org, proc, inciso), []).append(
                                f"{m:02} (SDG {sdg})"
                            )
        return [
            [org, proc, inc, ", ".join(itens)]
            for (org, proc, inc), itens in saida.items()
        ]
    except Exception:
        LOG.exception("Índice de alertas indisponível IBGE=%s ano=%s", e.ibge, e.ano)
        return []


def indicadores(d, perfil):
    import gerencial

    e = d.ente
    m = e.mes
    orc = recorte(d, e.ano, m)
    calc, mem = aplicacoes(orc, e.ano, m, perfil)
    vazio = pd.DataFrame()
    r = d.demonstrativos.get("RREO", vazio) if m % 2 == 0 else vazio
    rgf = []
    publicados = {}
    try:
        q = gerencial.quadros(
            r,
            d.demonstrativos.get("E", vazio),
            max(1, m // 2),
            f"{m-m%4:02}/{e.ano}" if m >= 4 else None,
            ano=e.ano,
            leg=d.demonstrativos.get("L", vazio),
        )[1][0]
        for row in q[2]:
            if row[0] in NOMES:
                publicados[row[0]] = row
            elif row[0] in (
                "Pessoal • Executivo",
                "Pessoal • Legislativo",
                "Dívida consolidada líquida",
            ):
                rgf.append(
                    row[:5] + [f"{m-m%4:02}/{e.ano}" if m >= 4 else "Sem quadrimestre"]
                )
    except Exception:
        LOG.exception("Demonstrativos incompatíveis %s", e)
        d.falhas.append("Limites dos demonstrativos")
    taxas = [25, 70, 15, 90] + ([4 if e.ano == 2026 else 8] if e.ano >= 2026 else [])
    linhas = []
    series = []
    for nome, taxa in zip(NOMES, taxas):
        b, u = calc.get(nome, (None, None))
        row = publicados.get(nome)
        origem = "MSC estimada"
        if nome == NOMES[4]:
            origem = (
                "MSC • CO 1071/72"
                if mem.get("ETI marcada") is not None
                else "Triagem 368"
            )
        pc = indice(u, b)
        if row and "Diverg" in row[-1]:
            origem = "Conciliar RREO"
            d.falhas.append(nome)
        elif row and row[4] != "—":
            pc = valor(row[4])
            if valor(row[2]) is not None:
                u = valor(row[2])
                origem = "RREO 14"
            else:
                origem = "RREO + MSC"
            if valor(row[1]) is not None:
                b = valor(row[1])
            elif b is None and u and pc and pc > 0:
                b = moeda(100 * u / pc)
                origem = "RREO • base estim."
            elif b and u is not None and indice(u, b) != pc:
                origem = "RREO • conciliar"
                d.falhas.append("Base " + nome)
        elif row and row[2] != "—":
            u = valor(row[2])
            b = valor(row[1]) if row[1] != "—" else b
            pc = indice(u, b)
            origem = "RREO + MSC"
        elif row and row[1] != "—":
            b = valor(row[1])
            pc = indice(u, b)
        if pc is None or u is None or not b:
            d.falhas.append(nome)
            origem = "Pendente"
        linhas.append([nome, br(b), br(u), str(taxa) + "%", pct(pc), origem])
        series.append((nome, b, u, taxa))
    return linhas, rgf, series, mem


def montar(d, po=None, fonte=None):
    e = d.ente
    m, y = e.mes, e.ano
    perfil = perfil_regra(e.uf)

    def foto(a, n, f=None, c=6):
        return recorte(d, a, n, c, po, f)

    orc = foto(y, m, fonte)
    caixa = foto(y, m, fonte, 1)
    if orc.empty or caixa.empty:
        d.falhas.append("Registro ausente no recorte")
    visoes = [(fonte or "Todas as fontes", fonte)]
    if fonte is None:
        visoes.append((LIVRE, "Livres"))
    resumo = [saldos(foto(y, m, f), foto(y, m, f, 1)) for _, f in visoes]
    geral = resumo[0]
    for (nome, _), v in zip(visoes, resumo):
        if liquidez(v) is None:
            d.falhas.append("Liquidez de " + nome)
    col = ["Composição"] + [n for n, _ in visoes]

    def comparativo(pares):
        return [[n, *[br(fn(v)) for v in resumo]] for n, fn in pares]

    mensais = []
    ant = dict.fromkeys(("rec", "emp", "liq", "pago"), ZERO)
    for n in range(1, m + 1):
        atual = saldos(foto(y, n, fonte), pd.DataFrame())
        mov = [diferenca(atual[k], ant[k]) for k in ("rec", "emp", "liq", "pago")]
        mensais.append([f"{n:02}/{y}", *map(br, mov), br(diferenca(mov[0], mov[1]))])
        ant = atual
    mensais.append(
        [
            "Total no corte",
            *[br(geral[k]) for k in ("rec", "emp", "liq", "pago")],
            br(diferenca(geral["rec"], geral["emp"])),
        ]
    )
    p1 = [
        tabela(
            "Movimentos mensais",
            [
                "Mês",
                "Receita líquida",
                "Empenhado",
                "Liquidado",
                "Pago",
                "Receita - empenho",
            ],
            mensais,
            "MSC orçamentária. Movimentos pela variação de saldos consecutivos. O acumulado vem diretamente da competência de corte.",
        ),
        tabela(
            "Resultados da Execução",
            col,
            comparativo(
                [
                    ("Receita menos empenhos", lambda v: diferenca(v["rec"], v["emp"])),
                    (
                        "Receita menos liquidações",
                        lambda v: diferenca(v["rec"], v["liq"]),
                    ),
                    (
                        "Receita menos pagamentos",
                        lambda v: diferenca(v["rec"], v["pago"]),
                    ),
                ]
            ),
            NOTA,
        ),
    ]
    receitas = []
    for fr, g in orc.loc[orc.conta.str.startswith(("6212", "6213"))].groupby("fr"):
        bruto = soma(g, "6212", ZERO)
        ded = -soma(g, "6213", ZERO)
        receitas.append([fr, br(bruto), br(ded), br(bruto - ded)])
    cols, linhas = par(receitas, ["STN", "Bruta", "Deduções", "Líquida"])
    p2 = [
        tabela(
            "Arrecadação acumulada",
            cols,
            linhas,
            "Contas 6212 e 6213. Deduções pelo sinal contábil. " + NOTA,
        ),
        tabela(
            "Receita por grupo",
            col,
            comparativo([("Realizada líquida", lambda v: v["rec"])]),
        ),
    ]
    despesas = []
    for fr, g in orc.loc[orc.conta.str.startswith("6221")].groupby("fr"):
        despesas.append(
            [
                fr,
                *[
                    br(soma(g, p, ZERO))
                    for p in ("6221", "62213", ("6221303", "6221304"), "6221304")
                ],
            ]
        )
    cols, linhas = par(despesas, ["STN", "Dotação", "Empenho", "Liquidação", "Pago"])
    p3 = [
        tabela(
            f"Despesa por fonte • {y}",
            cols,
            linhas,
            "MSC classe 6. Dotação = créditos disponíveis, indisponíveis e utilizados. Pagamentos do exercício sem RP. Zeros indicam ausência de movimento no grupo retornado. "
            + NOTA,
        )
    ]
    pares = [
        ("Dotação atualizada", lambda v: v["dot"]),
        ("Empenhado até o período", lambda v: v["emp"]),
        ("(+) Disponibilidade financeira final", lambda v: v["disp"]),
        (
            "(-) Restos a pagar em aberto",
            lambda v: None if v["proc"] is None else v["proc"] + v["nproc"],
        ),
        ("(-) Liquidados a pagar", lambda v: diferenca(v["liq"], v["pago"])),
        ("(-) Empenhados a liquidar", lambda v: diferenca(v["emp"], v["liq"])),
        ("(+/-) Ajuste extraorçamentário", lambda v: ZERO),
        ("(=) Liquidez do período", liquidez),
    ]
    rp = []
    for fr, g in orc.loc[
        orc.conta.str.startswith(("6311", "6312", "6313", "6321"))
    ].groupby("fr"):
        proc = soma(g, "6321", ZERO)
        nproc = soma(g, ("6311", "6312", "6313"), ZERO)
        if proc or nproc:
            rp.append([fr, br(proc), br(nproc), br(proc + nproc)])
    cols, linhas = par(rp, ["STN", "Processado", "Não proc.", "Total"])
    p4 = [
        tabela(
            "Liquidez do período",
            col,
            comparativo(pares),
            "Caixa bruto 111. Ajuste extraorçamentário presumido em R$ 0,00 por falta de abertura. Não comprova disponibilidade líquida legal. "
            + NOTA,
        ),
        tabela(
            "Restos a pagar por fonte",
            cols,
            linhas,
            "Saldos em aberto das contas 6311, 6312, 6313 e 6321. Pagamentos e cancelamentos excluídos.",
        ),
    ]
    hist = []
    for a in range(y - 1, max(2021, y - 4), -1) if m < 12 else ():
        hist.append([(a, n, foto(a, n)) for n in (m, 12)])
    fluxos = []
    for (_, fr), v in zip(visoes, resumo):
        hist_v = [
            [saldos(foto(a, n, fr), pd.DataFrame()) for a, n, _ in par_ano]
            for par_ano in hist
        ]

        def proj(k):
            return projetar(v[k], m, [(a[k], b[k]) for a, b in hist_v])

        rec, origem = proj("rec")
        emp, metodo = proj("emp")
        resto = diferenca(rec, v["rec"])
        novos = diferenca(emp, v["emp"])
        media = moeda(v["emp"] * (12 - m) / m) if v["emp"] is not None else None
        integral = diferenca(v["dot"], v["emp"]) if m < 12 else ZERO
        if integral is not None and integral < 0:
            integral = None

        def fim(x):
            return diferenca(liquidez(v), -resto if resto is not None else None, x)

        fluxos.append(
            [
                br(rec),
                br(emp),
                br(resto),
                br(novos),
                br(fim(novos)),
                br(media),
                br(fim(media)),
                br(integral),
                br(fim(integral)),
                origem,
                metodo,
            ]
        )
    rotulos = [
        "Receita anual estimada",
        "Empenho anual estimado",
        "(+) Receitas dos meses restantes",
        "(-) Empenhos sazonais restantes",
        "(=) Liquidez projetada • sazonal",
        "(-) Novos empenhos • média mensal",
        "(=) Liquidez projetada • média",
        "(-) Saldo integral de dotação",
        "(=) Liquidez projetada • dotação",
        "Método da receita",
        "Método dos empenhos",
    ]
    p5 = [
        tabela(
            "Projeções financeiras",
            col,
            [[n, *vs] for n, vs in zip(rotulos, zip(*fluxos))],
            "Liquidez atual mais receita restante menos novos empenhos de cada cenário. Mediana das razões entre dezembro e o corte nos três anos anteriores. Sem par comparável, usa-se a média mensal. "
            + (
                "Recorte sem estimativa de transferências financeiras futuras. Conferir os repasses antes de decidir."
                if po or fonte
                else "Repasses internos eliminados no consolidado."
            ),
        )
    ]
    if not po and not fonte and "RREO" in d.demonstrativos:
        try:
            import apuracao
            from msc_liquidez import saldo_anexo7

            r = d.demonstrativos["RREO"]
            anexo = fiscal.anexo(r, 1)
            arrec, empenho, pago = fiscal.conta(anexo)
            dot = fiscal.cel(anexo, "TotalDespesas", "DOTAÇÃO ATUALIZADA.*")
            rp_r = saldo_anexo7(dict(ibge=e.ibge, ano=y, fim=m - m % 2, df_rreo=r))
            v = saldos(foto(y, m - m % 2), pd.DataFrame())
            rp_m = None if v["proc"] is None else v["proc"] + v["nproc"]
            conciliacao = []
            for nome, x, z in [
                ("Arrecadação", v["rec"], arrec),
                ("Dotação", v["dot"], dot),
                ("Empenhado", v["emp"], empenho),
                ("Liquidado", v["liq"], fiscal.liquidada(anexo)),
                ("Pago", v["pago"], pago),
                ("Restos a pagar", rp_m, rp_r),
            ]:
                dif = diferenca(x, None if z is None else D(str(z)))
                conciliacao.append([nome, br(x), br(z), br(dif)])
            prim, nom = apuracao.resultados(r)
            p5.append(
                tabela(
                    f"Conciliação no {m//2}º bimestre",
                    ["Item", "MSC", "RREO", "MSC - RREO"],
                    conciliacao,
                    f"Anexos 1 e 7. Diferenças exigem conferência. Anexo 6 sem RPPS • resultado primário {br(prim)} e nominal {br(nom)}.",
                )
            )
        except Exception:
            LOG.exception("Conciliação %s", e)
            d.falhas.append("Conciliação do RREO")
    return finalizar(
        d, po, perfil, orc, caixa, visoes, resumo, hist, [p1, p2, p3, p4, p5]
    )


def finalizar(d, po, perfil, orc, caixa, visoes, resumo, hist, paginas):
    e = d.ente
    m = e.mes
    try:
        linhas, rgf, series, mem = indicadores(d, perfil)
    except Exception:
        LOG.exception("Aplicações IBGE=%s corte=%s", e.ibge, m)
        linhas, rgf, series, mem = [], [], [], {}
        d.falhas.append("Aplicações")
    p6 = [
        tabela(
            "Limites e aplicações municipais",
            ["Indicador", "Base", "Computado", "Referência", "Apurado", "Origem"],
            linhas,
            "RREO 14 para valores e percentuais disponíveis no corte. Bases estimadas pela MSC quando ausentes. Impostos brutos e transferências, sem FPM extraordinário na Saúde. Percentuais publicados prevalecem sobre o recálculo. "
            + (
                "MSC por empenhos no encerramento."
                if m == 12
                else "MSC por liquidações acumuladas."
            )
            + " Triagem por função, subfunção, natureza, fonte e códigos de acompanhamento. Não certifica o cumprimento anual.",
        ),
        tabela(
            "Gestão fiscal por Poder",
            [
                "Indicador",
                "RCL ajustada",
                "Computado",
                "Referência",
                "Apurado",
                "Corte RGF",
            ],
            rgf,
            "RGF quadrimestral. Cada Poder mantém sua própria base declarada. Limites municipais não são rateados por órgão ou fonte.",
        ),
    ]
    bases = []
    for dados_ano in hist:
        try:
            bases.append([aplicacoes(df, a, n, perfil)[0] for a, n, df in dados_ano])
        except Exception:
            LOG.exception("Histórico de aplicações %s", e)
            d.falhas.append("Histórico de aplicações")
    simulacao = []
    for nome, b, u, taxa in series:

        def projetado(v, pos):
            k = NOMES[3] if nome == NOMES[4] and pos == 0 else nome
            pares = [(x[k][pos], z[k][pos]) for x, z in bases if k in x and k in z]
            return projetar(v, m, pares)

        base, met = projetado(b, 0)
        gasto, met2 = projetado(u, 1)
        minimo = moeda(base * taxa / 100) if base is not None else None
        falta = max(ZERO, minimo - gasto) if None not in (minimo, gasto) else None
        simulacao.append(
            [
                nome,
                br(base),
                br(gasto),
                pct(indice(gasto, base)),
                br(minimo),
                br(falta),
                met + " / " + met2,
            ]
        )
    p7 = [
        tabela(
            "Aplicações estimadas até dezembro",
            [
                "Indicador",
                "Base anual",
                "Aplicação",
                "Índice",
                "Meta em reais",
                "Adicional",
                "Base / gasto",
            ],
            simulacao,
            "Projeção independente de base e despesa. Sazonal (n) indica quantos anos foram usados. Na ausência de uma série comparável, aplica-se a média mensal. As diferenças não são aditivas.",
        ),
        tabela(
            "Memória da triagem da MSC",
            ["Componente", "Valor", "Critério"],
            [
                [
                    "Ensino antes dos filtros",
                    br(mem.get("MDE bruto")),
                    "Função 12 • 1500, 2500 e Fundeb",
                ],
                [
                    "Saúde antes dos filtros",
                    br(mem.get("ASPS bruto")),
                    "Função 10 • 1500 e 2500",
                ],
                [
                    "Remuneração antes dos marcadores",
                    br(mem.get("Pessoal 3.1")),
                    "Natureza 3.1, sem VAAR e inativos",
                ],
                [
                    "Tempo integral com marcador",
                    br(mem.get("ETI marcada")),
                    "Fundeb • CO 1071 ou 1072",
                ],
                [
                    "Educação básica • triagem",
                    br(mem.get("Subfunção 368")),
                    "Subfunção 368 não comprova ETI",
                ],
            ],
            "MDE e ASPS excluem exercícios anteriores e inativos identificados. No perfil paulista, conferem-se CO 1001 e 1002. Fundeb 70% considera CO 1070 e 1072 quando disponíveis. Sem registro, não se presume aplicação zero.",
        ),
    ]
    riscos = risco_fontes(orc, caixa)
    cobertura = cobertura_rpnp(orc, riscos) if m == 12 and perfil == "TCE_SP" else {}
    neg, pend, art, lastro = julgamento(e, riscos, cobertura=cobertura)
    saldo = liquidez(resumo[0])
    livres = liquidez(resumo[-1])
    parecer = [
        [
            "Posição financeira",
            (
                ("Insuficiência" if saldo is not None and saldo < 0 else "Saldo")
                + " no recorte de R$ "
                + br(saldo)
                + "."
                if saldo is not None
                else "Saldos insuficientes para apurar a liquidez."
            ),
        ],
        [
            "Fontes com saldo negativo",
            str(len(neg))
            + " fontes. "
            + (
                "Maiores insuficiências em "
                + ", ".join(
                    k + " (R$ " + br(-v) + ")"
                    for k, v in sorted(neg, key=lambda t: t[1])[:4]
                )
                + "."
                if neg
                else "Conferir a cobertura das obrigações."
            ),
        ],
        [
            "Recursos livres",
            (
                "Saldo gerencial de R$ " + br(livres) + "."
                if len(visoes) > 1 and livres is not None
                else "Respeitar o recorte selecionado."
            ),
        ],
        ["Restos a pagar", lastro],
        ["Art. 42 da LRF", art],
        [
            "Providência",
            "Conciliar as disponibilidades e obrigações de cada fonte antes de assumir compromissos.",
        ],
    ]
    if pend:
        parecer.append(
            [
                "Caixa não identificado",
                f"{len(pend)} fontes sem abertura de caixa. Não se presumiu saldo zero.",
            ]
        )
    if any(x[-1] == "Pendente" for x in linhas):
        parecer.append(
            [
                "Limites a verificar",
                ", ".join(x[0] for x in linhas if x[-1] == "Pendente")
                + ". Solicitar memória de cálculo e documentação.",
            ]
        )
    p8 = [
        tabela(
            "Parecer técnico • " + perfil,
            ["Tema", "Análise"],
            parecer,
            "A posição é gerencial. Déficit por fonte exige conciliação e não comprova infração. O art. 42 exige verificar datas das obrigações, encargos e caixa do mandato. O calendário considera o ciclo municipal regular.",
        )
    ]
    if perfil == "TCE_SP":
        alertas = alerta_sp(e, po)
        p8.append(
            tabela(
                "Alertas da LRF • art. 59, § 1º",
                ["Órgão", "Processo", "Inciso", "Mês e comunicado"],
                alertas,
                "TCE-SP • índice dos comunicados disponíveis. A ocorrência não comprova pendência atual. Ausência no índice não equivale a certidão negativa.",
            )
        )
    else:
        p8.append(
            tabela(
                "Critério nacional",
                ["Referência", "Análise"],
                [
                    [
                        "MDF/STN",
                        "Conferir os anexos 8 e 12 do RREO e o demonstrativo de disponibilidade de caixa do RGF.",
                    ]
                ],
            )
        )
    if d.falhas:
        t, c, r, n = paginas[0][0]
        paginas[0][0] = (
            t,
            c,
            r,
            n + " " + ALERTA + ". " + ", ".join(dict.fromkeys(d.falhas))[:200] + ".",
        )
    return paginas + [p6, p7, p8]


def contexto(d, po=None, fonte=None):
    e = d.ente
    nome = {"10131": "Prefeitura", "20231": "Câmara", "10132": "RPPS"}.get(po, po)
    return dict(
        ibge=e.ibge,
        ano=e.ano,
        fim=e.mes,
        inicio=1,
        uf=e.uf,
        orgao=nome,
        filtro_fonte=("STN", fonte) if fonte else None,
        exclusivo_stn=True,
    )


def pdf(d, paginas, po=None, fonte=None):
    import gerencial

    e = d.ente
    return gerencial.pdf(
        e.nome,
        e.ano,
        e.mes // 2,
        paginas,
        recorte=contexto(d, po, fonte),
        secoes=TITULOS,
    )


def tela(nome, ibge, ano, grupo, filtros):
    import streamlit as st
    from datetime import date
    from ingestao_stn import Ente, ingerir

    selecao, periodo, botao = filtros.columns([2, 1, 1.6], vertical_alignment="bottom")
    meses = "Janeiro Fevereiro Março Abril Maio Junho Julho Agosto Setembro Outubro Novembro Dezembro".split()
    hoje = date.today()
    padrao = 12 if ano < hoje.year else max(1, hoje.month - 1)
    mes = periodo.selectbox(
        "Acumulado até",
        list(range(1, 13)),
        index=padrao - 1,
        format_func=lambda n: meses[n - 1],
        key=f"stn_mes_{ano}",
    )
    e = Ente(str(ibge), nome, ano, mes)
    chave = "gerencial_stn_dados"
    dados = st.session_state.get(chave)
    ativo = dados is not None and dados.ente == e
    if botao.button(
        "Atualizar consulta" if ativo else "Consultar dados oficiais",
        type="primary",
        width="stretch",
        key="stn_consultar",
    ):
        with st.spinner("Consultando MSC, RREO e RGF do Siconfi…"):
            novo = ingerir(e, atualizar=ativo)
            if ativo and (
                dados.matrizes.keys() - novo.matrizes.keys()
                or dados.demonstrativos.keys() - novo.demonstrativos.keys()
            ):
                from dataclasses import replace

                dados = replace(
                    dados,
                    falhas=[
                        *dados.falhas,
                        "Atualização incompleta. Mantida a consulta anterior do mesmo corte.",
                    ],
                )
            else:
                dados = novo
            st.session_state[chave] = dados
            ativo = True
    if not ativo:
        selecao.selectbox("Fonte de recurso", ["Todas as fontes"], disabled=True)
        return
    base = recorte(dados, ano, mes)
    poderes = sorted(base.po.unique())
    mapa = {
        "Consolidado": None,
        "Prefeitura": "10131",
        "Câmara": "20231",
        "Institutos": "10132",
    }
    if grupo in mapa:
        po = mapa[grupo]
    else:
        if grupo in ("Autarquias", "Outros órgãos"):
            poderes = [p for p in poderes if p not in mapa.values()]
        if not poderes:
            st.warning(ALERTA + " • Poder não identificado na MSC.")
            return
        st.caption(
            "O Siconfi agrupa órgãos por Poder. O código não individualiza entidades agregadas."
        )
        po = st.selectbox(
            "Poder / órgão na MSC",
            poderes,
            index=None,
            key=f"stn_po_{ibge}_{ano}_{mes}_{grupo}",
        )
        if not po:
            return
    if po and po not in poderes:
        st.warning(
            ALERTA
            + " • Não há saldo desse Poder na competência. O consolidado não foi usado."
        )
        return
    frs = set(recorte(dados, ano, mes, 6, po).fr) | set(
        recorte(dados, ano, mes, 1, po).fr
    )
    escolha = selecao.selectbox(
        "Fonte de recurso",
        ["Todas as fontes", "Livres", *sorted(frs)],
        format_func=lambda x: LIVRE if x == "Livres" else x,
        key=f"stn_fr_{ibge}_{ano}_{mes}_{po}",
    )
    fonte = None if escolha == "Todas as fontes" else escolha
    from dataclasses import replace

    d = replace(dados, falhas=list(dados.falhas))
    paginas = montar(d, po, fonte)
    if d.falhas:
        st.warning(ALERTA + " • " + ", ".join(dict.fromkeys(d.falhas)))
    st.caption(
        f"{nome} / {e.uf} • {mes:02}/{ano} • {perfil_regra(e.uf)} • Siconfi / STN"
    )
    st.download_button(
        "Gerar PDF gerencial",
        pdf(d, paginas, po, fonte),
        file_name=f"VS_Gerencial_{ibge}_{ano}_{mes:02}_{po or 'geral'}_{fonte or 'todas'}.pdf",
        mime="application/pdf",
        on_click="ignore",
        type="primary",
    )
    for tab, pg in zip(st.tabs(TITULOS), paginas):
        with tab:
            for titulo, cols, rows, nota in pg:
                st.subheader(titulo)
                if len(set(cols)) < len(cols):
                    meio = len(cols) // 2
                    rows = [r[:meio] for r in rows] + [
                        r[meio:] for r in rows if r[meio]
                    ]
                    cols = cols[:meio]
                st.dataframe(
                    pd.DataFrame(rows, columns=cols), hide_index=True, width="stretch"
                )
                if nota:
                    st.caption(nota)
