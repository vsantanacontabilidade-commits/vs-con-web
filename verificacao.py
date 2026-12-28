"""Conferência local no Gerencial, sem escrever nas séries oficiais."""

import json
import re
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo
from hashlib import sha256
import streamlit as st
import acesso
from conferencia import numero

TITULOS = ("Limites e aplicações", "Pessoal do Legislativo")
SELO = "Validada no cliente"


class Linhas(list):
    """Mantém os originais junto do quadro, inclusive em seções avulsas."""


def quantia(texto):
    s = texto.replace("R$", "").strip()
    if not re.fullmatch(r"-?(?:\d{1,15}|\d{1,3}(?:\.\d{3}){1,4})(?:,\d{1,2})?", s):
        raise ValueError("Use valores em reais, como 1.234,56.")
    return Decimal(s.replace(".", "").replace(",", "."))


def pct(x):
    return numero(x.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)) + "%"


def calcular(row, base, uso, confirmar=False):
    nome, b, u, ref, indice, status = row
    if confirmar:
        if indice == "—":
            raise ValueError(
                "Informe a base e o valor computado para apurar o percentual."
            )
        if not status.startswith("Divergência"):
            return list(row)
        base, uso = b, u
    if confirmar and "—" in (base, uso):
        razao = quantia(indice.rstrip("%"))
    else:
        den, num = quantia(base), quantia(uso)
        if den <= 0:
            raise ValueError("A base precisa ser maior que zero.")
        if num < 0 and nome != "Dívida consolidada líquida":
            raise ValueError("Confira o valor negativo.")
        razao = num * 100 / den
        b, u, indice = numero(den), numero(num), pct(razao)
    if "—" in ref:
        status = "Sem referência"
    else:
        limite = quantia(ref.split()[-1].rstrip("%"))
        if ref.startswith("Mín."):
            status = "Atende no período" if razao >= limite else "Abaixo do mínimo"
        elif razao > limite:
            status = "Acima do máximo"
        elif (
            nome.startswith("Pessoal")
            and "Município" not in nome
            and razao > limite * Decimal(".95")
        ):
            status = "Prudencial • art. 22"
        elif not nome.startswith(
            ("Antecipação", "Pessoal • Município")
        ) and razao > limite * Decimal(".9"):
            status = "Alerta • acima de 90%"
        else:
            status = "Dentro do limite"
    return [nome, b, u, ref, indice, status]


def chave(user, p):
    if not user or (
        user["perfil"] != "admin" and str(user.get("municipio_ibge")) != str(p["ibge"])
    ):
        raise PermissionError
    return json.dumps(
        [
            user["id"],
            p["ibge"],
            p["ano"],
            p["inicio"],
            p["fim"],
            p.get("orgao"),
            p.get("filtro_fonte"),
        ],
        ensure_ascii=False,
    )


def registros(user, p, event=None):
    escopo = chave(user, p)
    with acesso.banco() as sql:
        sql("""CREATE TABLE IF NOT EXISTS conferencias_vs (
            escopo TEXT NOT NULL, indicador TEXT NOT NULL, versao INTEGER NOT NULL,
            evento TEXT NOT NULL, PRIMARY KEY(escopo,indicador,versao))""")
        if event is not None:
            nome = event["original"][0]
            sql(
                "INSERT INTO conferencias_vs VALUES (?,?,?,?)",
                escopo,
                nome,
                event["versao"],
                json.dumps(event, ensure_ascii=False),
            )
            acesso.registrar(
                sql,
                user["id"],
                f"Conferência {p['ibge']} {p['fim']}/{p['ano']} • {nome} • {event['acao']}",
            )
        hist = {}
        for x in sql(
            "SELECT indicador,evento FROM conferencias_vs WHERE escopo=? ORDER BY versao DESC",
            escopo,
        ).fetchall():
            hist.setdefault(x["indicador"], []).append(json.loads(x["evento"]))
    return hist


def identidade(row, nota):
    ref = re.search(r"RGF (?:até )?\d{2}/\d{4}", nota)
    if row[3].startswith("Mín."):
        fonte = re.search(
            re.escape(row[0].split(" •")[0]) + r" no Siconfi ([\d.,]+)%", nota
        )
    else:
        fonte = (
            re.search(r"Pessoal declarado R\$ [\d.,]+", nota)
            if row[0] == "Pessoal • Executivo"
            else None
        )
    return [
        list(row),
        ref[0] if ref and row[3].startswith("Máx.") else "",
        fonte[0] if fonte else "",
    ]


def preparar(p, paginas):
    user = acesso.sessao(st.session_state.get("ticket"))
    if not user:
        return {}
    try:
        hist = registros(user, p)
    except Exception:
        st.warning("Conferências locais indisponíveis. Exibindo os valores de origem.")
        return {}
    aplicados = {}
    for pag in paginas:
        for i, (titulo, cols, rows, nota) in enumerate(pag):
            if not titulo.startswith(TITULOS) or not rows:
                continue
            novas = Linhas()
            novas.info = (p, user, hist, [list(r) for r in rows], nota)
            for row in rows:
                ultimo = hist.get(row[0], [None])[0]
                if (
                    ultimo
                    and ultimo["acao"] != "Desfazer"
                    and ultimo["origem"] == identidade(row, nota)
                ):
                    aplicados[row[0]] = ultimo
                    novas.append(ultimo["linha"][:])
                else:
                    novas.append(list(row))
            if aplicados:
                nota = (
                    nota.split(" Conciliar ")[0]
                    .split(" Saúde • diferença")[0]
                    .split(" Verificar vedações")[0]
                    .split(" Apurar recondução")[0]
                )
                nota += " Conferência local registrada. Valores oficiais preservados."
                if any(r[-1].startswith("Prudencial") for r in novas):
                    nota += " Verificar vedações do art. 22 da LRF."
                if any(
                    r[-1] == "Acima do máximo" and r[0].startswith("Pessoal")
                    for r in novas
                ):
                    nota += " Apurar recondução e prazos do art. 23 da LRF."
                for r in novas:
                    if r[0] == "Saúde • ASPS" and "—" not in r[1:3]:
                        saldo = quantia(r[2]) - quantia(r[1]) * Decimal("0.15")
                        nota += (
                            " Saúde • diferença para o piso de 15% de R$ "
                            + numero(saldo)
                            + "."
                        )
                for r in novas:
                    fonte = identidade(r, novas.info[-1])[2]
                    if fonte:
                        nota += " " + fonte + "."
            pessoal = {r[0]: r for r in novas if r[0].startswith("Pessoal")}
            if (
                any(
                    n in aplicados
                    and aplicados[n]["acao"] == "Informar dados do município"
                    for n in ["Pessoal • Executivo", "Pessoal • Legislativo"]
                )
                and "Pessoal • Município" in pessoal
            ):
                agregado = pessoal["Pessoal • Município"]
                poderes = [
                    pessoal.get("Pessoal • " + poder)
                    for poder in ("Executivo", "Legislativo")
                ]
                if (
                    all(r and "—" not in r[1:3] for r in poderes)
                    and poderes[0][1] == poderes[1][1]
                ):
                    soma = sum(quantia(r[2]) for r in poderes)
                    if agregado[0] not in aplicados:
                        agregado[:] = calcular(agregado, poderes[0][1], numero(soma))
                        nota += (
                            " Pessoal municipal recalculado com os valores dos Poderes."
                        )
                    elif agregado[2] != numero(soma) or agregado[1] != poderes[0][1]:
                        nota += " Pessoal municipal validado separadamente. Conferir diferença com os Poderes."
                else:
                    nota += " Conferir pessoal municipal separadamente. Bases dos Poderes distintas ou incompletas."
            pag[i] = (titulo, cols, novas, nota)
    calculadas = {
        r[0]: r
        for pag in paginas
        for t, c, rs, nt in pag
        if isinstance(rs, Linhas)
        for r in rs
    }
    for pag in paginas:
        for titulo, cols, rows, nota in pag:
            if titulo != "Memória dos percentuais":
                continue
            for r in rows:
                if r[0] in calculadas:
                    n, b, u, ref, indice, status = calculadas[r[0]]
                    r[:] = [
                        n,
                        (
                            f"{u} ÷ {b} × 100"
                            if "—" not in (u, b)
                            else "Percentual declarado"
                        ),
                        indice,
                        ref,
                        status,
                    ]
                elif r[0] == "ETI • execução da meta" and "ETI • Fundeb" in aplicados:
                    _, b, u, ref, *_ = aplicados["ETI • Fundeb"]["linha"]
                    if "—" not in (b, u) and "—" not in ref:
                        meta = (
                            quantia(b) * quantia(ref.split()[-1].rstrip("%")) / 100
                        ).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
                        if meta > 0:
                            r[1:] = [
                                f"{u} ÷ {numero(meta)} × 100",
                                pct(quantia(u) * 100 / meta),
                                "100% da meta",
                                (
                                    "Meta atingida"
                                    if quantia(u) >= meta
                                    else "A completar"
                                ),
                            ]
    return aplicados


def finalizar(paginas, aplicados, texto):
    if not aplicados:
        return
    for pag in paginas:
        for i, (t, c, rows, nota) in enumerate(pag):
            if not isinstance(rows, Linhas):
                continue
            for r in rows:
                r.append(SELO if r[0] in aplicados else "—")
            pag[i] = (t, [*c[:-1], "Avaliação", "Situação"], rows, nota)
    pos = next(
        (i for i, r in enumerate(texto[2]) if r[0] == "Recomendações"),
        len(texto[2]) - 2,
    )
    for nome, e in aplicados.items():
        ant = e["original"][4]
        atual = e["linha"][4]
        texto[2].insert(
            pos,
            [
                "Conferência local",
                f"{nome} • {SELO} em {e['data'][:10]}. Origem {ant}. Adotado {atual}. {e['linha'][5]}.",
            ],
        )
        pos += 1


def painel(rows):
    if not isinstance(rows, Linhas):
        return
    p, user, hist, originais, nota = rows.info
    key = "cv_" + sha256(chave(user, p).encode()).hexdigest()[:16]
    with st.expander("Conferir divergência e validar no cliente"):
        st.caption(
            f"{p['mun_nome']} • {p['inicio']:02d} a {p['fim']:02d}/{p['ano']} • {p.get('orgao') or 'Consolidado'} • {' '.join(p.get('filtro_fonte') or ['Todas as fontes'])}. A conferência vale para esta conta e seleção."
        )
        nomes = [r[0] for r in originais]
        first = next(
            (i for i, r in enumerate(originais) if r[-1].startswith("Divergência")), 0
        )
        nome = st.selectbox("Indicador para conferência", nomes, index=first, key=key)
        row = originais[nomes.index(nome)]
        origem = identidade(row, nota)
        eventos = hist.get(nome, [])
        anterior = eventos[0] if eventos else None
        versao = len(eventos) + 1
        k = key + str(versao) + sha256(str(origem).encode()).hexdigest()[:14]
        st.write(
            f"Origem • base {row[1]} · computado {row[2]} · apurado {row[4]} · {row[3]}"
        )
        if origem[1]:
            st.caption(origem[1])
        if origem[2]:
            st.write(origem[2])
            if "Siconfi" in origem[2] and row[4] != "—":
                dif = quantia(row[4][:-1]) - quantia(origem[2].split()[-1][:-1])
                st.write("Apurado menos Siconfi • " + numero(dif) + " p.p.")
        if anterior and anterior["acao"] != "Desfazer":
            if anterior["origem"] != origem:
                st.warning(
                    "Os dados de origem mudaram. A validação anterior ficou no histórico. Confira novamente."
                )
            else:
                st.success(SELO + " • " + anterior["nome"] + " • " + anterior["data"])
        ativo = (
            anterior and anterior["acao"] != "Desfazer" and anterior["origem"] == origem
        )
        municipal = ativo and anterior["acao"] == "Informar dados do município"
        opcoes = ["Confirmar os dados encontrados", "Informar dados do município"]
        if anterior and anterior["acao"] != "Desfazer":
            opcoes.append("Desfazer")
        escolha = st.radio(
            "Conferência",
            opcoes,
            index=int(bool(municipal) or row[4] == "—"),
            key=k + "op",
            horizontal=True,
        )
        b, u = row[1:3]
        if escolha == opcoes[1]:
            if municipal:
                b, u = anterior["linha"][1:3]
            c1, c2 = st.columns(2)
            b = c1.text_input(
                "Base do município (R$)", b if b != "—" else "", key=k + "b"
            )
            u = c2.text_input(
                "Valor computado pelo município (R$)",
                u if u != "—" else "",
                key=k + "u",
            )
        erro = False
        linha = row
        if escolha != "Desfazer":
            try:
                linha = calcular(row, b, u, escolha == opcoes[0])
                st.info("Após a conferência • " + linha[4] + " · " + linha[5])
                if escolha == opcoes[1] and "Siconfi" in origem[2]:
                    delta = quantia(linha[4][:-1]) - quantia(origem[2].split()[-1][:-1])
                    st.caption("Município menos Siconfi • " + numero(delta) + " p.p.")
            except ValueError as exc:
                erro = True
                st.caption(str(exc))
        obs = st.text_input(
            "Documento ou observação da conferência", max_chars=300, key=k + "obs"
        )
        if st.button(
            "Desfazer validação" if escolha == "Desfazer" else "Validar no cliente",
            key=k + "ok",
            disabled=erro,
            type="primary",
        ):
            atual = acesso.sessao(st.session_state.get("ticket"))
            if not atual or atual["id"] != user["id"]:
                st.stop()
            evento = dict(
                original=row,
                origem=origem,
                versao=versao,
                linha=linha,
                nome=user["nome"],
                acao=escolha,
                obs=obs,
                data=datetime.now(ZoneInfo("America/Sao_Paulo")).strftime(
                    "%d/%m/%Y %H:%M"
                ),
            )
            try:
                registros(atual, p, evento)
            except Exception:
                st.error(
                    "Não foi possível salvar a conferência. Atualize a página e confira o histórico."
                )
            else:
                st.rerun()
        if eventos:
            st.write("Histórico deste indicador")
            for e in eventos:
                st.text(
                    f"{e['data']} • {e['nome']} • {e['acao']}\nOrigem {e['original'][4]} • Base {e['linha'][1]} • Computado {e['linha'][2]} • Apurado {e['linha'][4]}\n{e['obs']}"
                )
