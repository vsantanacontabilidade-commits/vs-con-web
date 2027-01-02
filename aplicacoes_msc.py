"""Triagem gerencial com saldos finais da MSC. Não substitui o RREO."""
from decimal import Decimal
import logging

import pandas as pd

from fontes_recurso import codigo_msc

LOG = logging.getLogger(__name__)
FUNDOS = {"1540", "1541", "1542", "1543", "1546"}
TRANSFERENCIAS = ("175150", "171550", "171551", "171552", "171553")


def apurar_aplicacoes_por_funcao_e_fonte(df_execucao, *, ano, mes):
    """Recebe a MSC já validada e recortada, em centavos. Ausência não vale zero."""
    if not 1 <= mes <= 12:
        raise ValueError("Competência inválida")
    df = df_execucao.copy()
    if not df.ano.eq(ano).all() or not df.mes.eq(mes).all() or df.ibge.nunique(dropna=False)!=1 or not df.classe.eq(6).all():
        raise ValueError("Recorte misto ou incompatível")
    fr = df.fonte.map(codigo_msc).str[:4]
    funcao = df.funcao.astype(str).str.zfill(2)
    natureza = df.natureza.astype(str)
    co = df.co.astype(str)
    desp = df.grupo.eq("des")
    etapa = "execucao" if mes == 12 else "liquidada"
    selecionada = desp & (df.etapa_msc.isin(["empenho","liquidacao"]) if mes == 12
                           else df.etapa_msc.eq("liquidacao"))
    if not selecionada.any():
        raise ValueError("Sem registros de execução na etapa solicitada")
    if (selecionada & df[etapa].ne(0) & (fr.eq("") | funcao.eq("00") |
            ~funcao.str.fullmatch(r"\d{2}") | ~natureza.str.fullmatch(r"\d{6,8}") |
            ~co.str.fullmatch(r"(?:\d{4})?"))).any():
        raise ValueError("Classificação incompleta da execução")
    def soma(mask, campo=etapa):
        serie = df.loc[mask, campo]
        if serie.empty:
            return None
        if serie.isna().any() or not pd.api.types.is_integer_dtype(serie):
            raise ValueError("Valor ausente ou fora do padrão de centavos")
        total = sum(map(int, serie))
        return Decimal(total)/100 if total >= 0 else None

    # A subfunção auxilia a revisão, mas não comprova a criação de matrículas.
    sub = df.subfuncao.astype(str).str.zfill(3)
    if (selecionada & funcao.isin(["10","12"]) & df[etapa].ne(0)
            & (~sub.str.fullmatch(r"\d{3}") | sub.eq("000"))).any():
        raise ValueError("Subfunção ausente")
    educ = selecionada & funcao.eq("12")
    fundo = educ & fr.isin(FUNDOS)
    pessoal = fundo & fr.ne("1543") & natureza.str.startswith("31") & co.isin(["1070","1072"])
    # As receitas retidas de impostos classificadas na mesma FR não são repasses do fundo.
    rec = df.grupo.eq("rec") & df.etapa_msc.eq("receita") & fr.isin(FUNDOS)
    principal = natureza.str.startswith(TRANSFERENCIAS)
    def base(excluir_vaar):
        mask = fr.isin(FUNDOS)
        if excluir_vaar:
            mask &= fr.ne("1543") & ~natureza.str.startswith("171552")
        if not (rec & principal & mask).any():
            return None
        if (rec & mask & df.execucao.ne(0) & ~natureza.str.fullmatch(r"\d{8}")).any():
            return None
        return soma(rec & mask & (principal | natureza.str.startswith("1321")), "execucao")

    total = base(False)
    dados = {
        "Saúde • ASPS": (None, soma(selecionada & funcao.eq("10") & fr.eq("1500") & co.eq("1002"))),
        "Ensino • MDE": (None, soma(educ & fr.eq("1500") & co.eq("1001"))),
        "Fundeb • remuneração": (base(True), soma(pessoal)),
        "Fundeb • execução": (total, soma(fundo)),
    }
    if ano >= 2026:
        dados["ETI • Fundeb"] = (total, soma(fundo & co.isin(["1071","1072"])))
    return dados


def estimativas(p):
    import msc_liquidez as msc
    if p.get("inicio") != 1 or p.get("filtro_fonte") or p.get("independente") or p.get("locais") or p.get("origem") in ("Manual","XML AUDESP"):
        return {}
    try:
        mes, ano = p["fim"], p["ano"]
        df = p.get("matriz", {}).get((mes, "msc6"))
        if p.get("orgao") and not msc.prefeitura(p):
            return {}
        if df is None and p.get("consultado") and not p.get("matriz"):
            from matriz import carregar_classe
            df=carregar_classe(str(p["ibge"]),ano,mes,6,mes)
        if df is None or df.empty:
            return {}
        for coluna, alvo in (("ibge",p["ibge"]),("ano",ano),("mes",mes),("classe",6)):
            if not df[coluna].astype(str).eq(str(alvo)).all():
                raise ValueError("Referência incompatível")
        if not df.poder.astype(str).str.fullmatch(r"[0-9]{5}").all():
            raise ValueError("Poder ausente")
        if p.get("orgao"):
            df = df.loc[df.poder.eq("10131")]
        return apurar_aplicacoes_por_funcao_e_fonte(df,ano=ano,mes=mes)
    except Exception:
        LOG.exception("Aplicações MSC IBGE=%s ano=%s mês=%s órgão=%s",p.get("ibge"),p.get("ano"),p.get("fim"),p.get("orgao"))
        return {}
