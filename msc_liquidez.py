"""Caixa e obrigações em centavos. Cada fotografia contém as duas classes da mesma MSC."""
from decimal import Decimal
import logging
import re
import time

import pandas as pd
import requests
import streamlit as st

import base_fiscal as db
import fiscal
import fontes_recurso as fr
from fontes_recurso import codigo_msc, fonte_msc, MAPA_ESTIMADO
import tcesp

LOG = logging.getLogger(__name__)
TIPO = "msc_liquidez_v5"
ALERTA = "DADO PARCIAL / PENDÊNCIA DE FONTE EXTERNA · Potencial Cliente — verificar."
GRUPOS = {
    "6212": "arrecadada", "6213": "arrecadada",
    "62211": "disponivel", "62212": "indisponivel",
    "111": "disp", "6221301": "liquidar", "6221302": "em_liquidacao",
    "6221303": "pagar", "6221304": "pago",
    "6311": "rp", "6312": "rp", "6313": "rp", "6321": "rp",
}


def buscar(ibge, ano, mes, classe):
    endpoint = {1: "msc_patrimonial", 6: "msc_orcamentaria"}[classe]
    params = dict(id_ente=ibge, an_referencia=ano, me_referencia=mes,
                  co_tipo_matriz="MSCC", classe_conta=classe, id_tv="ending_balance")
    vistos = set()
    for _ in range(80):
        resposta = requests.get(fiscal.API + endpoint, params=params, timeout=(6, 25))
        resposta.raise_for_status()
        pagina = resposta.json(parse_float=Decimal)
        itens = pagina["items"]
        if (not isinstance(itens, list) or pagina["offset"] != len(vistos)
                or pagina["count"] != len(itens)):
            raise ValueError("Paginação da MSC inválida")
        for r in itens:
            chave = r["entrada_msc"]
            if chave is None or chave in vistos:
                raise ValueError("Linha da MSC repetida ou sem identificação")
            vistos.add(chave)
            if (str(r["cod_ibge"]), r["exercicio"], r["mes_referencia"], r["classe_conta"],
                r["tipo_matriz"], r["tipo_valor"]) != (ibge, ano, mes, classe, "MSCC", "ending_balance"):
                raise ValueError("Referência divergente na MSC")
            conta = str(r["conta_contabil"]).replace(".", "")
            if not re.fullmatch(str(classe) + r"[0-9]{8}", conta):
                raise ValueError("Conta PCASP inválida")
            grupo = next((g for prefixo, g in GRUPOS.items() if conta.startswith(prefixo)), None)
            if not grupo:
                continue
            poder = str(r["poder_orgao"] or "")
            fonte = fonte_msc(r)
            valor = Decimal(str(r["valor"])) * 100
            if (not poder.isdigit() or r["natureza_conta"] not in ("C", "D")
                    or not valor.is_finite() or valor < 0 or valor != int(valor)):
                raise ValueError("Saldo da MSC inválido")
            if r["natureza_conta"] != ("D" if classe == 1 else "C"):
                valor = -valor
            yield poder, fonte, grupo, int(valor)
        if pagina["hasMore"] is False:
            return
        if not itens or pagina["hasMore"] is not True:
            break
        params["offset"] = len(vistos)
    raise ValueError("Consulta da MSC incompleta")


def obter(ibge, ano, mes):
    linhas = list(buscar(ibge, ano, mes, 1))
    if not linhas:
        return pd.DataFrame()
    despesas = list(buscar(ibge, ano, mes, 6))
    if not any(r[2] in ("liquidar", "em_liquidacao", "pagar", "pago") for r in despesas):
        return pd.DataFrame()
    df = pd.DataFrame(linhas + despesas, columns=["poder", "fonte", "grupo", "centavos"])
    return (df.groupby(["poder", "fonte", "grupo"], as_index=False).centavos.sum()
            .assign(ibge=ibge, ano=ano, mes=mes))


def validar(df, ibge, ano, mes):
    if (df.empty or not all(df[k].eq(v).all() for k, v in
                            (("ibge", ibge), ("ano", ano), ("mes", mes)))
            or not pd.api.types.is_integer_dtype(df.centavos)
            or df.isna().any().any() or df.duplicated(["poder", "fonte", "grupo"]).any()
            or not df.grupo.isin(GRUPOS.values()).all() or "disp" not in set(df.grupo)):
        raise ValueError("Base financeira incompatível")


def atualizar(ibge, ano):
    # O mesmo botão de consulta invalida só a fotografia deste ente/exercício.
    st.session_state.pop(f"{TIPO}_{ibge}_{ano}", None)
    st.session_state[f"{TIPO}_{ibge}_{ano}_forcar"] = True


def carregar(p):
    ibge, ano, fim = str(p["ibge"]), p["ano"], p["fim"]
    chave = f"{TIPO}_{ibge}_{ano}"
    cache = st.session_state.get(chave)
    if cache and cache[0] == fim and time.monotonic() - cache[1] < 300:
        return cache[2]
    forcar = st.session_state.pop(chave + "_forcar", False)
    resultado = (None, None, ALERTA)
    for mes in range(fim, 0, -1):
        try:
            def consultar():
                return obter(ibge, ano, mes)
            df = db.consulta(ibge, ano, mes, TIPO, consultar, forcar=forcar)
            if df is None or df.empty:
                LOG.warning("MSC sem saldos IBGE=%s ano=%s mês=%s", ibge, ano, mes)
                continue
            validar(df, ibge, ano, mes)
            aviso = ""
            if df.attrs.get("reserva"):
                LOG.warning("MSC em reserva IBGE=%s ano=%s mês=%s", ibge, ano, mes)
                aviso = ALERTA + " Última cópia válida."
            resultado = (df, mes, aviso)
            break
        except Exception:
            LOG.exception("Falha na MSC de liquidez IBGE=%s ano=%s mês=%s", ibge, ano, mes)
            # Não repetir uma falha de transporte para cada mês. Preservar a última base local.
            try:
                anteriores = db.carregar_lote(ibge, ano, 1, mes - 1, (TIPO,)) if mes > 1 else {}
                for ref in range(mes - 1, 0, -1):
                    salvo = anteriores.get((ref, TIPO))
                    if salvo is None:
                        continue
                    validar(salvo, ibge, ano, ref)
                    resultado = (salvo, ref, ALERTA + " Falha de consulta. Última cópia local.")
                    break
            except Exception:
                LOG.exception("Reserva MSC indisponível IBGE=%s ano=%s", ibge, ano)
            break
    st.session_state[chave] = (fim, time.monotonic(), resultado)
    return resultado


def prefeitura(p):
    """PO 10131. Só a Prefeitura da cidade selecionada ou a opção de caixa municipal."""
    import unicodedata
    cidade = db.CIDADES.get(str(p.get("ibge")))
    if not cidade:
        return False
    nome = cidade[0]
    if not p.get("orgao"):
        return p.get("mun_nome") == nome
    def chave(texto):
        texto = unicodedata.normalize("NFKD", texto.upper()).encode("ascii", "ignore").decode()
        return re.sub("[^A-Z0-9]", "", texto)
    return chave(p["orgao"]) in {
        prefixo + chave(nome) for prefixo in
        ("PREFEITURAMUNICIPALDE", "PREFEITURAMUNICIPAL", "PREFEITURADE", "PMDE", "PM")
    }


def por_orgao(df, p, escopo):
    if escopo == "Câmara":
        df = df.loc[df.poder == "20231"]
    elif escopo == "RPPS":
        df = df.loc[df.poder == "10132"]
    elif escopo == "Prefeitura" and prefeitura(p):
        df = df.loc[df.poder == "10131"]
    elif escopo != "Consolidado" or p.get("orgao"):
        return df.iloc[:0]
    return df


def despesas_estimadas(p):
    """Usar uma única MSC mensal e separar inclusive as linhas sem correspondência."""
    if p.get("filtro_fonte") or p.get("inicio", 1) != 1:
        return {}
    escopo = tcesp.categoria(p["orgao"]) if p.get("orgao") else "Consolidado"
    if not aplicavel(p, escopo):
        return {}
    df, mes, _ = carregar(p)
    if df is None or mes != p["fim"]:
        return {}
    validar(df, str(p["ibge"]), p["ano"], mes)
    df = por_orgao(df, p, escopo)
    df = df.loc[df.grupo.isin(["disponivel", "indisponivel", "liquidar",
                               "em_liquidacao", "pagar", "pago"])]
    if df.empty or "pago" not in set(df.grupo):
        return {}
    codigos = df.fonte.map(codigo_msc).str[:4].map(MAPA_ESTIMADO).fillna("Sem mapa")
    saida = {}
    tem_credito = "disponivel" in set(df.grupo)
    for codigo, bloco in df.groupby(codigos):
        v = {k: Decimal(int(x))/100 for k, x in bloco.groupby("grupo").centavos.sum().items()}
        pago = v.get("pago", Decimal(0))
        liq = pago + v.get("pagar", 0)
        emp = liq + v.get("liquidar", 0) + v.get("em_liquidacao", 0)
        dot = emp + v.get("disponivel", 0) + v.get("indisponivel", 0) if tem_credito else None
        chave = "Est. " + codigo if codigo != "Sem mapa" else codigo
        saida[chave] = [dot, emp, liq, pago]
    return saida


def recortar(df, p, escopo, tesouro):
    df = por_orgao(df, p, escopo)
    filtro = p.get("filtro_fonte")
    if filtro or tesouro:
        codigos = df.fonte.map(codigo_msc)
        sem_fonte = codigos.eq("") & df.centavos.ne(0)
        if sem_fonte.any():
            # Uma lacuna da receita não invalida a abertura do caixa ou da despesa.
            grupos = set(df.loc[sem_fonte, "grupo"])
            LOG.warning("MSC sem fonte IBGE=%s ano=%s órgão=%s grupos=%s",
                        p.get("ibge"), p.get("ano"), escopo, sorted(grupos))
            if grupos != {"arrecadada"}:
                return {}
            df = df.loc[df.grupo!="arrecadada"]
            codigos = df.fonte.map(codigo_msc)
        if filtro:
            campo, codigo = filtro
            alvo = codigo_msc(codigo)
            if campo != "Fonte STN" or not alvo:
                return {}
            if len(alvo) == 8 and codigos.eq(alvo[:4]).any():
                return {}  # uma fonte agregada não comprova seu detalhamento
            df = df.loc[codigos.str.startswith(alvo)]
        else:
            prefixos = codigos.str[:4]
            df = df.loc[prefixos.isin(fr.TESOURO_STN)]
    v = {k: Decimal(int(x))/100 for k, x in df.groupby("grupo").centavos.sum().items()}
    saida = {k: v[k] for k in ("disp", "rp", "arrecadada") if k in v}
    if "pago" in v:
        pago = v["pago"]
        liq = pago + v.get("pagar", 0)
        emp = liq + v.get("liquidar", 0) + v.get("em_liquidacao", 0)
        saida.update(emp=emp, liq=liq, pago=pago)
        if escopo in ("Prefeitura","Consolidado","Câmara") and "disponivel" in v:
            saida["dot"] = v["disponivel"] + v.get("indisponivel", 0) + emp
    return saida


def aplicavel(p, escopo):
    if (str(p.get("ibge")) not in db.CIDADES or p.get("inicio", 1) != 1
            or p.get("independente") or p.get("locais") or p.get("origem") in ("Manual", "XML AUDESP")):
        return False
    if p.get("filtro_fonte") and p["filtro_fonte"][0] != "Fonte STN":
        return False
    orgao = p.get("orgao")
    return ((escopo == "RPPS" and not orgao) or
            (escopo == "Prefeitura" and prefeitura(p)) or
            (escopo == "Consolidado" and not orgao) or
            (escopo == "Câmara" and orgao and tcesp.categoria(orgao) == "Câmara"))


def conferir_dotacao(df, p, mes):
    """Compara o município inteiro no mesmo bimestre, mesmo em relatório isolado."""
    if mes % 2:
        return []
    ausente = "Dotação municipal não conciliada com o RREO do bimestre."
    try:
        rreo = p.get("df_rreo")
        if rreo is not None and not rreo.empty:
            a = fiscal.anexo(rreo, 1)
            a = a.loc[a.cod_ibge.astype(str).eq(str(p["ibge"])) & a.exercicio.eq(p["ano"])
                      & a.periodo.eq(mes // 2) & a.periodicidade.eq("B")]
            totais = a.loc[a.cod_conta.eq("TotalDespesas") &
                           a.coluna.str.fullmatch("DOTAÇÃO ATUALIZADA.*", case=False, na=False), "valor"]
            grupos = ["disponivel", "indisponivel", "liquidar", "em_liquidacao", "pagar", "pago"]
            if len(totais) == 1 and {"disponivel", "pago"}.issubset(df.grupo):
                total = Decimal(str(totais.iloc[0]))
                municipal = Decimal(int(df.loc[df.grupo.isin(grupos), "centavos"].sum())) / 100
                if total.is_finite():
                    dif = abs(municipal - total)
                    if dif <= Decimal("0.01"):
                        return []
                    def brl(x):
                        return f"{x:,.2f}".translate(str.maketrans(".,", ",."))
                    msg = (f"Dotação municipal diverge em R$ {brl(dif)} "
                           f"(MSC R$ {brl(municipal)}, RREO R$ {brl(total)}). Conferir a projeção.")
                    LOG.warning("IBGE=%s %s/%s %s", p["ibge"], mes, p["ano"], msg)
                    return [msg]
        LOG.warning("IBGE=%s %s/%s %s", p["ibge"], mes, p["ano"], ausente)
    except Exception:
        LOG.exception("Conferência RREO IBGE=%s ano=%s mês=%s", p["ibge"], p["ano"], mes)
    return [ALERTA, ausente]


def execucao_local(p, codigo):
    from gerencial import recortar as detalhar
    cache = p.get("_execucao_local", {})
    if codigo not in cache:
        try:
            v, _, cobertura, _ = detalhar(dict(p, filtro_fonte=("Fonte de recurso", codigo)))
            cache[codigo] = (v, cobertura)
        except Exception:
            LOG.exception("Fonte local %s IBGE=%s ano=%s mês=%s", codigo, p["ibge"], p["ano"], p["fim"])
            cache[codigo] = ({}, set())
    return cache[codigo]


def conferir_fontes(p):
    """A coluna local só está completa se cada fonte tiver evidência de execução."""
    faltam = []
    for codigo in fr.TESOURO_LOCAL:
        v, cobertura = execucao_local(p, codigo)
        if not all(k in cobertura and v.get(k) is not None for k in ("Empenhada", "Liquidada", "Paga")):
            faltam.append(codigo)
    if faltam:
        msg = "Execução local sem confirmação por fonte: " + ", ".join(faltam) + "."
        LOG.warning("IBGE=%s %s/%s %s", p["ibge"], p["fim"], p["ano"], msg)
        return [ALERTA, msg]
    return []


def completar(p, escopo, fonte, dados, manual, foto):
    """Não combina fontes locais com a classificação nacional nem meses diferentes."""
    df, mes, aviso = foto
    notas = [aviso] if aviso else []
    if df is None:
        return notas, False
    if not mes or not 1 <= mes <= p["fim"]:
        LOG.error("Competência MSC fora do corte IBGE=%s ano=%s mês=%s", p["ibge"], p["ano"], mes)
        return notas + [ALERTA], False
    for campo, esperado in (("ibge", str(p["ibge"])), ("ano", p["ano"]), ("mes", mes)):
        if campo in df and not df[campo].eq(esperado).all():
            LOG.error("Base incompatível campo=%s IBGE=%s ano=%s mês=%s", campo, p["ibge"], p["ano"], mes)
            return notas + [ALERTA, "Base MSC incompatível com a consulta."], False
    if fonte and not p.get("filtro_fonte") and mes == p["fim"]:
        notas.extend(conferir_fontes(p))
    saldos = recortar(df, p, escopo, fonte)
    if (fonte and not saldos and not p.get("filtro_fonte") and mes>1
            and not any(v is not None for k,v in manual.items() if k!="inc" or v!=0)):
        # A presença de outras fontes no corte não comprova cobertura do Tesouro.
        limite = mes-1
        while limite>=1:
            anterior, ref, alerta = carregar(dict(p,fim=limite))
            if anterior is None or ref is None:
                break
            if not 1 <= ref <= limite:
                break
            limite = ref - 1
            validar(anterior, str(p["ibge"]), p["ano"], ref)
            candidato = recortar(anterior,p,escopo,True)
            if candidato:
                df,mes,saldos = anterior,ref,candidato
                if alerta:
                    notas.append(alerta)
                break
    if not saldos:
        LOG.warning("MSC sem saldo IBGE=%s ano=%s mês=%s escopo=%s fonte=%s PO presentes=%s",
                    p["ibge"], p["ano"], mes, escopo, fonte or p.get("filtro_fonte"),
                    sorted(set(df.poder.astype(str))))
        return notas + [ALERTA, f"Sem saldo MSC para o recorte de {escopo}."], False
    if escopo == "Prefeitura" and not fonte and mes == p["fim"]:
        if any(dados.get(k) is not None and k in saldos and
               Decimal(str(dados[k])).quantize(Decimal("0.01")) != saldos[k]
               for k in ("emp", "liq", "pago")):
            return notas + [ALERTA, "Execução do órgão diverge do PO 10131. MSC não combinada."], False
        notas.append("Prefeitura, PO 10131. Dotação da MSC pelos créditos 6.2.2.1, quando ausente.")
    if not fonte and not p.get("filtro_fonte"):
        notas.extend(conferir_dotacao(df, p, mes))
    anterior = mes != p["fim"]
    if anterior:
        notas.append(f"{ALERTA} Última MSC conjunta em {mes:02d}/{p['ano']}.")
        if any(v is not None for k, v in manual.items() if k != "inc" or v != 0):
            return notas, False
        # Todos os componentes da posição anterior vêm da mesma fotografia.
        dados.clear()
        dados["_mes_msc"] = mes
        notas.append("Liquidez na data da MSC. Sem projeção para o corte solicitado.")
    elif fonte:
        # Nunca trocar saldos informados por estimativas quando os dois divergem.
        comuns = ("dot","emp","liq","pago","disp","rp")
        if any(dados.get(k) is not None and k in saldos and
               Decimal(str(dados[k])).quantize(Decimal(".01")) != saldos[k] for k in comuns):
            LOG.warning("Tesouro local divergente IBGE=%s mês=%s",p["ibge"],mes)
            return notas + [ALERTA,"Tesouro local diverge da MSC. Saldos locais preservados."], False
        if all(dados.get(k) is not None for k in comuns):
            return notas, False
    if dados.get("rp") is not None and "rp" in saldos and Decimal(str(dados["rp"])) != saldos["rp"]:
        notas.append("Saldo de RP do quadro ou informado diverge da MSC. Conferir antes de utilizar.")
    for k, v in saldos.items():
        if k == "rp" and any(dados.get(x) is not None for x in ("proc", "nproc")):
            continue
        if dados.get(k) is None:
            dados[k] = v
    if not anterior:
        notas.append(f"MSC {mes:02d}/{p['ano']} · Caixa 1.1.1 e execução da classe 6.")
    if fonte:
        notas.append(ALERTA)
        notas.append("Tesouro estimado pela STN 1500 + 2500 e 1501 + 2501. Confirmar 01 e 91 no Audesp.")
    if (dados.get("disp") is None or
            (dados.get("rp") is None and (dados.get("proc") is None or dados.get("nproc") is None))):
        notas.append(ALERTA)
    return notas, bool(fonte)


def saldo_anexo7(p):
    """Linha III do consolidado, sem somar de novo as linhas por Poder."""
    df = p.get("df_rreo")
    if (p.get("orgao") or p.get("filtro_fonte") or p["fim"] % 2
            or df is None or df.empty):
        return None
    try:
        total = df.loc[
            df.cod_ibge.astype(str).eq(str(p["ibge"])) & df.exercicio.eq(p["ano"])
            & df.periodo.eq(p["fim"] // 2) & df.periodicidade.eq("B")
            & df.anexo.eq("RREO-Anexo 07") & df.cod_conta.eq("SaldoTotal")
            & df.conta.str.startswith("TOTAL (III)", na=False)
            & df.coluna.str.startswith("Saldo Total", na=False), "valor"]
        if len(total) == 1:
            x = Decimal(str(total.iloc[0]))
            if x.is_finite() and x >= 0 and x * 100 == int(x * 100):
                return x
    except Exception:
        LOG.exception("Anexo 7 incompatível IBGE=%s ano=%s mês=%s", p.get("ibge"), p["ano"], p["fim"])
    return None


def referencia_camara(df):
    """Créditos exclusivamente do Legislativo, para conferir o ritmo de repasses."""
    tabela = df.loc[(df.poder == "20231") & df.grupo.isin(
        ["disponivel", "indisponivel", "liquidar", "em_liquidacao", "pagar", "pago"])]
    if "pago" in set(tabela.grupo) and "disponivel" in set(tabela.grupo):
        return Decimal(int(tabela.centavos.sum())) / 100
