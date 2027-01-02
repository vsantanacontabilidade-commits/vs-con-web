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
        if status=="Estimativa MSC":
            raise ValueError("Informe os valores conferidos antes de validar a estimativa MSC.")
        if indice == "—":
            raise ValueError(
                "Informe a base e o valor computado para apurar o percentual."
            )
        if status!="Análise prejudicada" and not status.startswith("Divergência"):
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
                    if r[0] == "Saúde • ASPS" and r[5]!="Estimativa MSC" and "—" not in r[1:3]:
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
            if not isinstance(rows, Linhas) or not any(r[0] in aplicados for r in rows):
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
        if nome.startswith(("Duodécimo • ","Pagamento • ")):
            texto[2][pos][1]=f"{nome} • {SELO} em {e['data'][:10]}. Origem {ant}. Adotado R$ {atual}."
        if e.get("providencia"):
            texto[2][pos][1]+=" "+e["providencia"]+(" • prazo "+e["prazo"] if e.get("prazo") else "")
        pos += 1


def monetaria(nome, valor):
    return [nome,"—","—","—",valor,"Pendente" if valor=="—" else "A conferir"]


def montar(p,paginas,titulos):
    """Aplica correções mensais apenas à visão local. Mantém o quadro oficial por natureza."""
    user=acesso.sessao(st.session_state.get("ticket"))
    if not user:
        return {}
    try:
        hist=registros(user,p)
    except Exception:
        st.warning("Histórico local indisponível. Usando os dados de origem.")
        return {}
    indicadores=next((r for pg in paginas for _,_,r,_ in pg if isinstance(r,Linhas)),None)
    ficha=Linhas()
    campos=list(indicadores.info[3]) if indicadores is not None else []
    nota=indicadores.info[4] if indicadores is not None else ""
    aplicados={}
    for secao,pg in zip(titulos,paginas):
        if secao!="Despesas":
            continue
        for i,(titulo,cols,rows,rodape) in enumerate(pg):
            if not titulo.startswith("Movimentos mensais • despesas") or len(cols)!=4 or not rows or not rows[-1][0].startswith("Total"):
                continue
            novos=[list(r) for r in rows]
            for linha in novos[:-1]:
                nome="Pagamento • "+linha[0]
                campo=monetaria(nome,linha[3])
                campos.append(campo)
                ultimo=hist.get(nome,[None])[0]
                if ultimo and ultimo["acao"]!="Desfazer" and ultimo["origem"]==identidade(campo,nota):
                    linha[3]=ultimo["linha"][4]
                    aplicados[nome]=ultimo
            if aplicados:
                vals=[r[3] for r in novos[:-1]]
                novos[-1][3]=numero(sum(quantia(v) for v in vals)) if "—" not in vals else "—"
                pg[i]=(titulo,cols,novos,rodape+" Pagamentos com conferência local. O demonstrativo por natureza permanece como referência independente.")
    campos.extend(p.pop("_campos_repasses",[]))
    aplicados.update(p.pop("_eventos_repasses",{}))
    if campos:
        ficha.info=(p,user,hist,campos,nota)
        painel(ficha)
    return aplicados


def painel(rows):
    if not isinstance(rows, Linhas):
        return
    p, user, hist, originais, nota = rows.info
    key = "cv_" + sha256(chave(user, p).encode()).hexdigest()[:16]
    with st.expander("Conferência Técnica In Loco"):
        st.caption(
            f"{p['mun_nome']} • {p['inicio']:02d} a {p['fim']:02d}/{p['ano']} • {p.get('orgao') or 'Consolidado'} • {' '.join(p.get('filtro_fonte') or ['Todas as fontes'])}. A conferência vale para esta conta e seleção."
        )
        nomes = [r[0] for r in originais]
        def vigente(r):
            ultimo=hist.get(r[0],[None])[0]
            return ultimo if ultimo and ultimo["acao"]!="Desfazer" and ultimo["origem"]==identidade(r,nota) else None
        lista=[]
        for r in originais:
            ev=vigente(r)
            lista.append({"Indicador":r[0],"Origem":r[4],"Adotado":ev["linha"][4] if ev else r[4],
                          "Situação":SELO if ev else r[5],"Providência":ev.get("providencia","") if ev else "",
                          "Prazo":ev.get("prazo","") if ev else ""})
        st.dataframe(lista,hide_index=True,use_container_width=True)
        first = next(
            (i for i, r in enumerate(originais) if not vigente(r) and r[-1].startswith(("Divergência","Análise prejudicada","Sem apuração","Pendente"))), 0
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
        repasse=nome.startswith("Duodécimo • ")
        dinheiro=repasse or nome.startswith("Pagamento • ")
        data_repasse=None
        if repasse and escolha!="Desfazer":
            data_repasse=st.date_input("Data do crédito no extrato",value=None,format="DD/MM/YYYY",key=k+"credito")
        if dinheiro and escolha==opcoes[1]:
            u=st.text_input("Repasse recebido (R$)" if repasse else "Pagamento líquido no mês (R$)",anterior["linha"][4] if municipal else (row[4] if row[4]!="—" else ""),key=k+"vl")
        elif escolha == opcoes[1]:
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
                if dinheiro:
                    linha=list(row)
                    linha[4]=numero(quantia(u if escolha==opcoes[1] else row[4]))
                    if repasse and (quantia(linha[4])<0 or (data_repasse and data_repasse.strftime("%m/%Y")!=nome.split()[-1])):
                        raise ValueError("Confira o valor e o mês do crédito.")
                    linha[5]=SELO
                else:
                    linha = calcular(row, b, u, escolha == opcoes[0])
                st.info("Após a conferência • " + linha[4] + " · " + linha[5])
                if escolha == opcoes[1] and "Siconfi" in origem[2]:
                    delta = quantia(linha[4][:-1]) - quantia(origem[2].split()[-1][:-1])
                    st.caption("Município menos Siconfi • " + numero(delta) + " p.p.")
            except ValueError as exc:
                erro = True
                st.caption(str(exc))
        obs=st.text_input("Documento comprobatório • número, data ou referência",max_chars=300,key=k+"obs")
        motivo=st.text_area("Justificativa da alteração ou da conferência",max_chars=500,key=k+"mot")
        responsavel=st.text_input("Responsável pela conferência",value=user["nome"],max_chars=100,key=k+"tec")
        providencia=st.text_input("Providência recomendada",max_chars=250,key=k+"prov")
        prazo=st.date_input("Prazo para regularização",value=None,format="DD/MM/YYYY",key=k+"prazo")
        if escolha!="Desfazer":
            erro=erro or not obs.strip() or not responsavel.strip() or (escolha==opcoes[1] and not motivo.strip())
            st.caption("Identifique o documento e o responsável. Para alterar valores, registre a justificativa. O salvamento atualiza os cálculos e o parecer.")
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
                credito=data_repasse.isoformat() if data_repasse else None,
                obs=obs.strip(), justificativa=motivo.strip(), responsavel=responsavel.strip(),
                providencia=providencia.strip(), prazo=prazo.strftime("%d/%m/%Y") if prazo else "",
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

                st.text("Responsável • "+e.get("responsavel",e["nome"])+" | "+e.get("justificativa","")+" | "+e.get("providencia","")+" "+e.get("prazo",""))


def repasses_locais(p,doc,valores):
    """Não soma um crédito validado ao valor da MSC nem altera a base recebida."""
    from datetime import date
    p["_campos_repasses"]=[]
    p["_eventos_repasses"]={}
    user=acesso.sessao(st.session_state.get("ticket"))
    if not user:
        return doc
    try:
        hist=registros(user,p)
    except Exception:
        st.warning("Conferência de repasses indisponível. Exibindo a base de origem.")
        return doc
    dados=doc.get("repasses") or [(m,None,None,None,None) for m in range(1,p["fim"]+1)]
    linhas=[]
    for m,devido,v,dt,dev in dados:
        if p["inicio"]<=m<=p["fim"]:
            nome=f"Duodécimo • {m:02d}/{p['ano']}"
            base=v if v is not None else valores.get(m)
            campo=monetaria(nome,numero(base) if base is not None else "—")
            campo[1]=numero(valores[m]) if valores.get(m) is not None else "—"
            campo[2]=dt.isoformat() if dt else "—"
            p["_campos_repasses"].append(campo)
            ev=hist.get(nome,[None])[0]
            if ev and ev["acao"]!="Desfazer" and ev["origem"]==identidade(campo,""):
                v=float(quantia(ev["linha"][4]))
                if ev.get("credito"):
                    dt=date.fromisoformat(ev["credito"])
                p["_eventos_repasses"][nome]=ev
        linhas.append((m,devido,v,dt,dev))
    return dict(doc,repasses=linhas)
