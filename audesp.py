"""Balancete por conta contábil. Valores acumulados em reais, sem somar competências."""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

import pandas as pd
from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException

import fontes_recurso as fr

CAMPOS = (
    "Receita realizada líquida",
    "Despesa empenhada",
    "Despesa liquidada",
    "Despesa paga",
)
OPCOES = {
    "rec": 0,
    "des": 1,
    "prec": 0,
    "pdes": 1,
    "orc": None,
    "fin": None,
    "pfin": None,
}
TIPOS = {
    "BALANCETE-ISOLADO-CONTA-CONTABIL": "Isolado",
    "BALANCETE-CONJUNTO-CONTA-CONTABIL": "Conjunto",
    "BALANCETE-CONSOLIDADO-CONTA-CONTABIL": "Consolidado",
}


def numero(v):
    if not re.fullmatch(r"[+-]?\d{1,16}(?:\.\d{1,2})?", v):
        raise ValueError("Valor inválido no XML.")
    return Decimal(v)


def manual(txt):
    s = txt.strip().replace("R$", "").strip()
    if not s:
        return None
    if re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?", s):
        s = s.replace(".", "")
    try:
        return numero(s.replace(",", "."))
    except (ValueError, InvalidOperation):
        raise ValueError(
            "Use o formato 1.234,56. Deixe vazio o que não estiver disponível."
        ) from None


def raiz(data):
    if len(data) > 20_000_000:
        raise ValueError("Limite de 20 MB por balancete.")
    try:
        root = ET.fromstring(data, forbid_dtd=True)
    except (ET.ParseError, DefusedXmlException, LookupError, UnicodeError) as e:
        raise ValueError("O XML não pôde ser lido.") from e
    for el in root.iter():
        el.tag = el.tag.rsplit("}", 1)[-1]
    if root.tag != "BalanceteContabilGeral" or len(root.findall("Descritor")) != 1:
        raise ValueError(
            "Selecione o balancete por conta contábil (BalanceteContabilGeral)."
        )

    return root


def identificacao(item):
    def valor(tags):
        valores = {
            el.text.strip()
            for el in item.findall("CodigoContabil/*")
            if el.tag.lower() in tags and el.text and el.text.strip()
        }
        if len(valores) > 1:
            raise ValueError("Mais de um código de fonte no mesmo movimento.")
        return next(iter(valores), "")

    return fr.validar(
        valor(
            (
                "fonterecurso",
                "fontederecurso",
                "fonterecursos",
                "fonterecursoctb",
                "codigofonterecurso",
            )
        ),
        valor(("fontestn", "fonterecursostn", "codigofontestn")),
    )


def fontes_xml(data):
    return sorted(
        {identificacao(item) for item in raiz(data).findall("MovimentoMensal")}
    )


def ler(data, municipio, ano, bim=None, *, competencia=None, fontes=None):
    root = raiz(data)

    def campo(node, tag):
        if len(node.findall(tag)) != 1:
            raise ValueError("Campo ausente ou repetido no XML: " + tag)
        return node.findtext(tag).strip()

    d = root.find("Descritor")
    tipo = TIPOS.get(campo(d, "TipoDocumento"))
    if not tipo:
        raise ValueError(
            "Tipo incompatível. Use um balancete por conta contábil, sem contas correntes."
        )
    if campo(d, "Municipio").lstrip("0") != municipio or campo(
        d, "AnoExercicio"
    ) != str(ano):
        raise ValueError("Município ou exercício diferente da seleção.")
    mes = campo(d, "MesExercicio")
    if not mes.isdecimal() or not 1 <= int(mes) <= 12:
        raise ValueError("Mês inválido no balancete.")
    if competencia is not None and int(mes) != competencia:
        raise ValueError(f"O XML é do mês {int(mes):02d}. Confira o mês selecionado.")
    if bim is not None and int(mes) not in (2 * bim - 1, 2 * bim):
        raise ValueError("Selecione o bimestre que contém o mês do arquivo.")
    org = d.findtext("Entidade", "").strip()
    saldos = {}
    contas = []
    for item in root.findall("MovimentoMensal"):
        fonte_item = identificacao(item)
        if fontes is None and any(fonte_item):
            raise ValueError("Selecione a fonte identificada no XML.")
        if fontes is not None and fonte_item != fontes:
            continue
        codigo = campo(item, "CodigoContabil/ContaContabil").replace(".", "")
        if not re.fullmatch(r"\d{9}", codigo):
            raise ValueError("Código contábil fora do padrão de nove posições.")
        if not codigo.startswith(("6212", "6213", "62213")):
            continue
        ent = item.findtext("CodigoContabil/EntidadeCtb", org).strip()
        if not re.fullmatch("[0-9]{1,10}", ent):
            raise ValueError("Entidade contábil inválida.")
        if (ent, codigo) in saldos:
            raise ValueError("Conta repetida na mesma entidade. Verifique o balancete.")
        m = item.find("MovimentoContabil")
        if m is None or len(item.findall("MovimentoContabil")) != 1:
            raise ValueError("Movimento contábil incompatível.")

        def saldo(suf):
            valor = numero(campo(m, "Saldo" + suf))
            nat = campo(m, "Nat" + suf)
            if valor < 0 or (nat not in ("C", "D") and valor):
                raise ValueError("Saldo ou natureza inválida.")
            return valor if nat == "C" else -valor

        inicial = saldo("Inicial")
        final = saldo("Final")
        if (
            inicial
            + numero(campo(m, "MovimentoCredito"))
            - numero(campo(m, "MovimentoDebito"))
            != final
        ):
            raise ValueError("Saldo incompatível com os movimentos da conta " + codigo)
        saldos[ent, codigo] = final
        contas.append([ent, codigo, float(inicial), float(final)])
    entidades = sorted({e for e, _ in saldos})
    if not entidades:
        raise ValueError("Não há contas de execução reconhecidas.")
    if tipo == "Isolado" and len(entidades) != 1:
        raise ValueError("Mais de uma entidade no balancete isolado.")
    if len(entidades) > 1 and any(int(e) == 0 for e in entidades):
        raise ValueError("Arquivo mistura totais e entidades. Confira a abrangência.")

    def total(prefix):
        # Exige o próprio saldo sintético. A soma de detalhes pode ser incompleta.
        vals = [saldos.get((e, prefix.ljust(9, "0"))) for e in entidades]
        if all(v is not None for v in vals):
            return sum(vals)

    bruta = total("6212")
    ded = total("6213")
    emp = total("62213")
    lp = total("6221303")
    pago = total("6221304")
    net = bruta + ded if bruta is not None and ded is not None else None
    liq = lp + pago if lp is not None and pago is not None else None
    return dict(
        mes=int(mes),
        tipo=tipo,
        entidades=", ".join(entidades),
        origem="XML AUDESP",
        fontes=fontes if fontes and any(fontes) else None,
        valores=[net, emp, liq, pago],
        contas=pd.DataFrame(
            contas, columns=["Entidade", "Conta", "Inicial (C − D)", "Final (C − D)"]
        ),
    )


def recorte(x, saldos, inicio):
    if not 1 <= inicio <= x["mes"]:
        raise ValueError("Confira o mês inicial e o mês de referência.")
    if inicio == 1:
        return x
    anteriores = [
        v
        for v in saldos
        if v["mes"] == inicio - 1
        and all(
            v.get(c) == x.get(c)
            for c in ("tipo", "origem", "entidades", "grupo", "fontes")
        )
    ]
    if len(anteriores) != 1:
        raise ValueError(
            f"Para {descricao(x)}, inclua o saldo acumulado do mês {inicio - 1:02d} da mesma origem e abrangência."
        )
    valores = [
        a - b if a is not None and b is not None else None
        for a, b in zip(x["valores"], anteriores[0]["valores"])
    ]
    return {**x, "inicio": inicio, "valores": valores}


def com_mensal(x, saldos):
    try:
        mensal = recorte(x, saldos, x["mes"])["valores"]
    except ValueError:
        mensal = [None] * 4
    return {**x, "mensal": mensal}


def descricao(x):
    grupo = (" · " + x["grupo"]) if x.get("grupo") else ""
    if x.get("fontes"):
        grupo += " · " + fr.rotulo(x["fontes"])
    return f"{x['origem']} · {x['tipo']}{grupo} · mês {x['mes']:02d}" + (
        f" · entidade {x['entidades']}"
        if x.get("entidades") and len(x["entidades"]) < 22
        else ""
    )


def quadro(x, ano, k, oficiais=None):
    m = x["mes"]
    r, e, l, p = x["valores"]

    def dif(a, b):
        if a is not None and b is not None:
            return a - b

    def proj(a):
        if a is not None:
            return (a * 12 / m).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)

    def num(v):
        return None if v is None else float(v)

    nota = (
        "Saldos acumulados. Traço indica dado indisponível. Valores para conferência."
    )
    if k == "aud":
        rows = []
        for i, (campo, v) in enumerate(zip(CAMPOS, x["valores"])):
            linha = [campo, num(v)]
            if oficiais is not None:
                o = oficiais[i]
                linha.extend(
                    [o, num(dif(v, Decimal(str(o)) if o is not None else None))]
                )
            rows.append(linha)
        cols = ["Especificação", x["origem"]]
        if oficiais is not None:
            cols += ["RREO • Anexo 1", "Diferença vs. RREO"]

        return (
            descricao(x),
            nota,
            [("Execução orçamentária", pd.DataFrame(rows, columns=cols))],
        )
    if k == "rec":
        rows = [(CAMPOS[0], r)]
    elif k == "des":
        rows = list(zip(CAMPOS[1:], [e, l, p]))
    elif k == "orc":
        rows = [
            (CAMPOS[0], r),
            (CAMPOS[1], e),
            (CAMPOS[2], l),
            ("Resultado orçamentário", dif(r, e if m == 12 else l)),
            ("Receita menos empenhos", dif(r, e)),
        ]
        nota += " Base liquidada até novembro e empenhada no encerramento."
    elif k == "fin":
        rows = [
            (CAMPOS[0], r),
            (CAMPOS[3], p),
            ("Fluxo orçamentário do exercício", dif(r, p)),
        ]
    else:
        valor = {"prec": r, "pdes": e, "pfin": dif(r, p)}[k]
        rows = [
            ("Acumulado", valor),
            ("Média mensal", valor / m if valor is not None else None),
            ("Projeção anual", proj(valor)),
        ]
        nota += (
            " Projeção linear de 12 meses sobre "
            + {
                "prec": "receitas realizadas",
                "pdes": "despesas empenhadas",
                "pfin": "receitas menos pagamentos do exercício",
            }[k]
            + "."
        )
    blocos = []
    if any(v is not None for _, v in rows):
        blocos = [
            (
                f"Acumulado de {x.get('inicio', 1):02d}/{ano} a {m:02d}/{ano}",
                pd.DataFrame(
                    [(c, num(v)) for c, v in rows],
                    columns=["Especificação", "Valor (R$)"],
                ),
            )
        ]
    if blocos and k in ("rec", "des"):
        mensal = x.get("mensal", x["valores"] if m == 1 else [None] * 4)
        valores = mensal[:1] if k == "rec" else mensal[1:]
        tabela = blocos[0][1]
        tabela.rename(columns={"Valor (R$)": "Acumulado (R$)"}, inplace=True)
        tabela[f"No mês • {m:02d}/{ano} (R$)"] = [num(v) for v in valores]
        if m > 1 and any(v is None for v in valores):
            nota += " Para apurar o mês, informe os saldos do mês de referência e do anterior para a mesma entidade."
    return descricao(x), nota, blocos
