"""Entrada independente para emissão auditada do VS Con. Nenhuma alteração no banco."""

import argparse
import hashlib
import io
import json
import logging
import os
import tempfile
from pathlib import Path
from threading import RLock
from xml.sax.saxutils import escape

import pandas as pd
import pypdfium2 as pdfium
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph
from reportlab.lib import colors

import fiscal
import gerencial
import impressao
import orcamento
from decimal import Decimal
import tcesp
from municipios import MUNICIPIOS
from auditoria_competencias import Escopo, Registro, Estado, auditar

LOG = logging.getLogger(__name__)
TRAVA = RLock()
CADASTRO = {v["ibge"]: (n, v["slug"]) for n, v in MUNICIPIOS.items()}


def falha(escopo, serie, mes, exc):
    # Os registros técnicos não incluem credenciais, payload ou texto da exceção.
    LOG.error(
        "IBGE=%s ano=%d serie=%s mes=%d falha=%s",
        escopo.ibge,
        escopo.ano,
        serie,
        mes,
        type(exc).__name__,
    )


def movimentos(escopo, obter=tcesp.mensal):
    _, slug = CADASTRO[escopo.ibge]
    series = (
        ("despesas",)
        if tcesp.categoria(escopo.orgao) == "Câmara"
        else tuple(tcesp.TIPOS)
    )
    linhas, partes = [], {}
    for mes in range(1, 13):
        for serie in series:
            estado = Estado.FALHA
            try:
                df, msg = obter(slug, escopo.ano, mes, serie)
                if df is None:
                    if msg and all(
                        s == "Sem lançamentos publicados" for s in msg.split(" / ")
                    ):
                        estado = Estado.VAZIO
                elif df.empty:
                    estado = Estado.VAZIO
                else:
                    if (
                        not df.competencia.eq(f"{mes:02d}/{escopo.ano}")
                        .fillna(False)
                        .all()
                        or df.orgao.isna().any()
                        or df.orgao.str.strip().eq("").any()
                        or df.centavos.isna().any()
                        or not pd.api.types.is_integer_dtype(df.centavos)
                        or pd.api.types.is_bool_dtype(df.centavos)
                    ):
                        raise ValueError("Movimentos inválidos")
                    if escopo.orgao:
                        df = df.loc[df.orgao.str.strip() == escopo.orgao]
                    if df.empty:
                        estado = Estado.VAZIO
                    elif (
                        serie == "despesas"
                        and gerencial.classificar(df).etapa.isna().any()
                    ):
                        estado = Estado.INVALIDO
                    else:
                        estado = Estado.PRESENTE
                        partes[mes, serie] = df.copy()
            except Exception as exc:
                falha(escopo, serie, mes, exc)
                estado = (
                    Estado.INVALIDO
                    if isinstance(
                        exc, (KeyError, ValueError, TypeError, AttributeError)
                    )
                    else Estado.FALHA
                )
            linhas.append(Registro(escopo, serie, mes, estado))
    resultado = auditar(escopo, series, linhas)
    seguras = {k: v for k, v in partes.items() if k[0] <= resultado.continuo}
    return resultado, tcesp.montar(seguras, {}, resultado.continuo)


def declaracoes(escopo, freq, poder="", obter=fiscal._obter):
    if (freq, poder) not in {("B", ""), ("Q", "E"), ("Q", "L"), ("S", "E"), ("S", "L")}:
        raise ValueError("Combinação de periodicidade e Poder inválida")
    if escopo.orgao:
        raise ValueError("Não atribua o consolidado a órgão isolado")
    passo = {"B": 2, "Q": 4, "S": 6}[freq]
    serie = "RGF " + poder if poder else "RREO"
    linhas, bases = [], {}
    for mes in range(passo, 13, passo):
        p = mes // passo
        try:
            df = obter(escopo.ibge, escopo.ano, p, poder, freq)
            if df.empty:
                estado = Estado.VAZIO
            else:
                df = fiscal.entidade_municipal(
                    df, escopo.ibge, escopo.ano, p, poder, freq
                )
                if fiscal.anexo(df, 1).empty:
                    raise ValueError("Sem Anexo 1 no escopo")
                bases[mes] = df
                estado = Estado.PRESENTE
        except Exception as exc:
            falha(escopo, serie, mes, exc)
            estado = (
                Estado.INVALIDO
                if isinstance(exc, (KeyError, ValueError, TypeError, AttributeError))
                else Estado.FALHA
            )
        linhas.append(Registro(escopo, serie, mes, estado))
    resultado = auditar(escopo, [serie], linhas, passo)
    return resultado, bases.get(resultado.continuo)


def pagina(titulo, linhas):
    from reportlab.platypus import Image, Table, TableStyle

    saida = io.BytesIO()
    doc = SimpleDocTemplate(
        saida,
        pagesize=A4,
        leftMargin=38,
        rightMargin=38,
        topMargin=36,
        bottomMargin=36,
        title=titulo,
    )
    logo = Image(str(Path(__file__).with_name("vs-branco.png")))
    logo.drawWidth = 53
    logo.drawHeight = 53 * logo.imageHeight / logo.imageWidth
    cabecalho = Table([[logo, "VS Con"]], colWidths=[74, 440])
    cabecalho.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#132E47")),
                ("TEXTCOLOR", (0, 0), (-1, -1), colors.white),
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 15),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 10),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    cabecalho.spaceAfter = 12
    blocos = [cabecalho]
    for i, t in enumerate([titulo.removeprefix("VS Con - "), *linhas]):
        destaque = t.startswith(("DADO PARCIAL", "POTENCIAL CLIENTE", "EMISSÃO"))
        estilo = ParagraphStyle(
            "vs",
            fontName="Helvetica-Bold" if destaque or not i else "Helvetica",
            fontSize=16 if not i else 11,
            leading=20 if not i else 14,
            spaceAfter=8,
            textColor=colors.HexColor("#81380B" if destaque else "#123353"),
            backColor=colors.HexColor("#FFF0D6") if destaque else None,
        )
        blocos.append(Paragraph(escape(t), estilo))
    doc.build(blocos)
    return saida.getvalue()


def unir(partes):
    with TRAVA, pdfium.PdfDocument.new() as doc:
        n = 0
        for dados in partes:
            if not isinstance(dados, bytes) or not dados.startswith(b"%PDF-"):
                raise ValueError("Formato de relatório inválido")
            with pdfium.PdfDocument(dados) as origem:
                if not len(origem):
                    raise ValueError("PDF vazio")
                n += len(origem)
                doc.import_pages(origem)
        saida = io.BytesIO()
        doc.save(saida)
        dados = saida.getvalue()
        with pdfium.PdfDocument(dados) as pronto:
            if not n or len(pronto) != n:
                raise ValueError("Quantidade incorreta de páginas")
        return dados


def emitir(auditorias, geradores):
    """Adaptador de geradores sem argumentos. Retorna PDF e manifesto, sem gravação."""
    if not auditorias or not geradores:
        raise ValueError("Informe auditorias e relatórios")
    e = auditorias[0].escopo
    if any(a.escopo != e for a in auditorias):
        raise ValueError("Não misture órgãos ou exercícios")
    rotulo = f"{CADASTRO[e.ibge][0]} - {e.orgao or 'Consolidado'} - {e.ano}"
    resumo, detalhes, pdfs, itens = [], [], [], []
    for a in auditorias:
        tipo = ", ".join(dict.fromkeys(r.serie for r in a.registros))
        tipo = {
            "RGF E": "RGF do Executivo",
            "RGF L": "RGF do Legislativo",
            "receitas, despesas": "Movimentos mensais de receita e despesa",
            "despesas": "Movimentos mensais de despesa",
        }.get(tipo, tipo)
        resumo.extend([tipo, a.alerta])
        if a.ultimo > a.continuo:
            resumo.append(
                f"Última competência localizada: {a.periodo(a.ultimo)}. A soma exclui os meses após a lacuna."
            )
        if a.faltas:
            estados = [r.estado for r in a.registros if r.estado != Estado.PRESENTE]
            resumo.append(
                "Registros por situação: "
                + ", ".join(
                    f"{e.value.lower()} ({estados.count(e)})"
                    for e in dict.fromkeys(estados)
                )
                + "."
            )
        for r in a.registros:
            if r.estado != Estado.PRESENTE:
                detalhes.append(
                    f"{a.periodo(r.mes)} - {r.serie} - {r.estado.value} {r.evidencia}".strip()
                )
    if detalhes:
        from auditoria_competencias import TAG

        resumo.extend(
            [
                next(
                    (a.tag for a in auditorias if a.tag == TAG),
                    next(a.tag for a in auditorias if a.tag),
                ),
                "A ausência na consulta não comprova falta de envio. Confirme os prazos e os protocolos antes de concluir.",
            ]
        )
    for chave, funcao in geradores.items():
        chave = chave.replace("•", "-").replace("·", "-")
        try:
            bruto = funcao()
            if bruto is None:
                situacao = "Sem base suficiente"
            else:
                pdfs.append(unir([bruto]))
                situacao = "Gerado"
        except Exception as exc:
            falha(e, chave, 0, exc)
            situacao = "Falha técnica de geração (" + type(exc).__name__ + ")"
        itens.append(dict(relatorio=chave, situacao=situacao))
    parcial = bool(detalhes) or len(pdfs) != len(itens)
    status = "EMISSÃO PARCIAL" if parcial else "Emissão concluída"
    resumo += [
        f"{status} - {len(pdfs)} de {len(itens)} documentos gerados.",
        "A cobertura temporal não atesta todos os valores ou limites fiscais.",
    ]
    pendentes = [
        x["relatorio"] + " - " + x["situacao"]
        for x in itens
        if x["situacao"] != "Gerado"
    ]
    pdf = unir(
        [
            pagina("VS Con - " + rotulo, resumo + pendentes + detalhes),
            *pdfs,
            pagina("VS Con - Resumo da auditoria", resumo + [rotulo] + pendentes),
        ]
    )
    manifesto = dict(
        ibge=e.ibge,
        ano=e.ano,
        orgao=e.orgao,
        parcial=parcial,
        relatorios=itens,
        sha256=hashlib.sha256(pdf).hexdigest(),
        auditorias=[],
    )
    for a in auditorias:
        manifesto["auditorias"].append(
            dict(
                corte=a.continuo,
                ultima=a.ultimo,
                ausentes=a.faltas,
                alerta=a.alerta,
                status=a.tag,
                registros=[
                    dict(
                        mes=r.mes,
                        serie=r.serie,
                        estado=r.estado.value,
                        evidencia=r.evidencia,
                    )
                    for r in a.registros
                ],
            )
        )
    return pdf, manifesto


def comparativo(p, pr):
    if not p["fim"] or p["fim"] != pr["fim"]:
        return None
    dados = fiscal.anexo(pr["df_rreo"], 1)
    totais = gerencial.recortar(p)[0]
    linhas = []
    for titulo, conta, coluna in (
        ("Receita arrecadada", "TotalReceitas", "ATÉ O BIMESTRE"),
        ("Empenhada", "TotalDespesas", "DESPESAS EMPENHADAS ATÉ O BIMESTRE"),
        ("Liquidada", "TotalDespesas", "DESPESAS LIQUIDADAS ATÉ O BIMESTRE"),
        ("Paga", "TotalDespesas", "DESPESAS PAGAS ATÉ O BIMESTRE"),
    ):
        valores = (
            dados.loc[
                dados.cod_conta.eq(conta) & dados.coluna.str.upper().eq(coluna), "valor"
            ]
            .dropna()
            .unique()
        )
        if len(valores) != 1 or totais.get(titulo) is None:
            return None
        tce, stn = Decimal(str(totais[titulo])), Decimal(str(valores[0]))
        linhas.append([titulo, float(tce), float(stn), float(tce - stn)])
    tabela = pd.DataFrame(linhas, columns=["Execução", "TCE-SP", "RREO", "Diferença"])
    rel = (
        "TCE-SP e RREO",
        "Diferenças de abrangência ou classificação exigem conciliação.",
        [("Valores acumulados no mesmo período", tabela)],
    )
    return impressao.imprimir(pr, "aud", rel)


def emendas(p, planilha):
    if not p["fim"] or planilha is None:
        return None
    if not isinstance(planilha, bytes) or len(planilha) > 30_000_000:
        raise ValueError("Arquivo inválido")
    local = dict(p, quadros=orcamento.ler(planilha, p))
    rel = orcamento.relatorio(local, "emendas")
    return impressao.imprimir(local, "emendas", rel) if rel[2] else None


def gerar(
    escopo,
    *,
    periodicidades=None,
    mensal=tcesp.mensal,
    oficial=fiscal._obter,
    extras=None,
    planilha=None,
):
    """Usa uma base separada por série. O mês isolado nunca vira um saldo anual."""
    if not isinstance(escopo, Escopo) or escopo.ibge not in CADASTRO:
        raise ValueError("Município fora do cadastro")
    periodicidades = {} if periodicidades is None else dict(periodicidades)
    if escopo.orgao and periodicidades:
        raise ValueError("RGF por Poder somente na emissão municipal")
    if any(
        k not in ("E", "L") or v not in ("S", "Q") for k, v in periodicidades.items()
    ):
        raise ValueError("Periodicidade de RGF inválida")
    nome = CADASTRO[escopo.ibge][0]
    a, base = movimentos(escopo, mensal)
    auditorias = [a]
    comum = dict(
        ibge=escopo.ibge,
        ano=escopo.ano,
        mun_nome=nome,
        inicio=1,
        orgao=escopo.orgao or None,
    )
    p = dict(
        comum, tcesp=base, quadros={}, fim=a.continuo, bimestre=(a.continuo + 1) // 2
    )

    def mensal_pdf(k):
        if not a.continuo:
            return None
        if k == "gerencial":
            pags = gerencial.analise_recorte(p)
            return (
                gerencial.pdf(nome, escopo.ano, p["bimestre"], pags, recorte=p)
                if pags
                else None
            )
        rel = tcesp.relatorio(p, k)
        return impressao.imprimir(p, k, rel) if rel[2] else None

    def fiscal_pdf(base_fiscal, k, poder):
        if not base_fiscal["fim"]:
            return None
        if k == "gerencial":
            b = base_fiscal["bimestre"]
            quadros = gerencial.quadros(
                base_fiscal["df_rreo"], pd.DataFrame(), b, None, ano=escopo.ano
            )
            return gerencial.pdf(nome, escopo.ano, b, quadros) if quadros else None
        rel = fiscal.relatorio(base_fiscal, k, poder)
        return impressao.imprimir(base_fiscal, k, rel) if rel[2] else None

    geradores = {
        "Gerencial mensal": lambda: mensal_pdf("gerencial"),
        "Despesa mensal": lambda: mensal_pdf("des"),
    }
    if tcesp.categoria(escopo.orgao) != "Câmara":
        geradores["Receita mensal"] = lambda: mensal_pdf("rec")
    if not escopo.orgao:
        r, d = declaracoes(escopo, "B", obter=oficial)
        auditorias.append(r)
        pr = dict(comum, df_rreo=d, fim=r.continuo, bimestre=r.continuo // 2)
        geradores[fiscal.REL["aud"]] = lambda: comparativo(p, pr)
        geradores["Gerencial do RREO"] = lambda: fiscal_pdf(pr, "gerencial", "E")
        for k, titulo in fiscal.REL.items():
            if k not in ("pessoal", "rgf", "aud", "emendas"):
                geradores[titulo] = lambda k=k: fiscal_pdf(pr, k, "E")
        for poder in ("E", "L"):
            for k in ("pessoal", "rgf"):
                geradores[fiscal.REL[k] + " - " + poder] = lambda: None
            if poder not in periodicidades:
                continue
            freq = periodicidades[poder]
            g, df = declaracoes(escopo, freq, poder, oficial)
            auditorias.append(g)
            pg = dict(
                comum,
                fim=g.continuo,
                bimestre=g.continuo // 2,
                df_rreo=pd.DataFrame(),
                periodo=g.continuo // (4 if freq == "Q" else 6),
                freq=freq,
            )
            pg["df_rgf_" + poder.lower()] = df
            for k in ("pessoal", "rgf"):
                geradores[fiscal.REL[k] + " - " + poder] = (
                    lambda k=k, pg=pg, poder=poder: fiscal_pdf(pg, k, poder)
                )
    for chave, funcao in (extras or {}).items():
        if (
            not callable(funcao)
            or chave in geradores
            or not isinstance(chave, str)
            or not chave.strip()
        ):
            raise ValueError("Gerador adicional inválido ou repetido")
        geradores[chave] = lambda funcao=funcao: funcao(p) if a.continuo else None
    if not escopo.orgao or planilha is not None:
        geradores.setdefault(fiscal.REL["emendas"], lambda: emendas(p, planilha))
    return emitir(auditorias, geradores)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("ibge")
    cli.add_argument("--ano", type=int, default=2026)
    cli.add_argument("--orgao", default="")
    cli.add_argument("--executivo", choices=("Q", "S"))
    cli.add_argument("--legislativo", choices=("Q", "S"))
    cli.add_argument("--planilha", type=Path)
    cli.add_argument("--saida", type=Path, required=True)
    args = cli.parse_args()
    e = Escopo(args.ibge, args.ano, args.orgao)
    freq = {k: v for k, v in (("E", args.executivo), ("L", args.legislativo)) if v}
    planilha = None
    if args.planilha:
        with args.planilha.open("rb") as ar:
            planilha = ar.read(30_000_001)
    pdf, manifesto = gerar(e, periodicidades=freq, planilha=planilha)
    args.saida.mkdir(parents=True, exist_ok=True)
    pasta = Path(tempfile.mkdtemp(prefix=f"VS_{e.ibge}_{e.ano}_", dir=args.saida))
    for arquivo, conteudo in (
        ("relatorio.pdf", pdf),
        (
            "manifesto.json",
            json.dumps(manifesto, ensure_ascii=False, indent=2).encode("utf-8"),
        ),
    ):
        with (pasta / (arquivo + ".tmp")).open("xb") as ar:
            ar.write(conteudo)
            ar.flush()
            os.fsync(ar.fileno())
        (pasta / (arquivo + ".tmp")).replace(pasta / arquivo)
    print(pasta)
    for a in manifesto["auditorias"]:
        print(a["alerta"])
    if any(i["situacao"].startswith("Falha") for i in manifesto["relatorios"]):
        return 1
    return 2 if manifesto["parcial"] else 0


if __name__ == "__main__":
    try:
        codigo = main()
    except Exception as exc:
        LOG.error(
            "Emissão interrompida. Verifique cadastro, permissões e arquivos. Tipo=%s",
            type(exc).__name__,
        )
        codigo = 1
    raise SystemExit(codigo)
