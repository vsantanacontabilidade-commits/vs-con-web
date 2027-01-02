"""Conferências aritméticas no recorte da Câmara. Sem inferência de infração legal."""
from decimal import Decimal, InvalidOperation
from resumo_vs import fmt, valor


class AuditoriaCamaraMunicipal:
    def __init__(self, dados, metadados):
        self.dados = dados
        self.metadados = metadados
        self.resultados = []

    def _registrar(self, area, item, status, detalhe):
        self.resultados.append(dict(area=area, item_verificado=item, status=status, detalhe=detalhe))

    def _comparar(self, area, item, esquerda, direita, igualdade=False):
        try:
            a, b = (Decimal(str(self.dados.get(k))) for k in (esquerda, direita))
            if not a.is_finite() or not b.is_finite():
                raise ValueError
            diferenca = (a - b).quantize(Decimal("0.01"))
        except (InvalidOperation, TypeError, ValueError):
            self._registrar(area, item, "DADO_INDISPONIVEL", "Faltam saldos válidos para a conferência.")
            return
        ok = diferenca == 0 if igualdade else diferenca >= 0
        self._registrar(area, item, "CONFORME" if ok else "ALERTA",
                        "Diferença aritmética de R$ " + fmt(diferenca) + ".")

    def conferir_contabilidade_e_patrimonio(self):
        for item, a, b in (
            ("Equilíbrio patrimonial", "total_ativo", "total_passivo_pl"),
            ("Conciliação bancária", "saldo_contabil_bancos", "saldo_extrato_bancario"),
            ("Integração patrimonial", "bens_moveis_contabil", "bens_moveis_inventario"),
        ):
            self._comparar("Contabilidade", item, a, b, igualdade=True)

    def conferir_gestao_orcamentaria_e_limites(self):
        self._comparar("Gestão orçamentária", "Dotação menos empenhos",
                       "dotacao_atualizada", "despesa_empenhada")
        self._comparar("Gestão financeira", "Caixa menos obrigações informadas",
                       "disponibilidade_caixa_bruta", "obrigacoes_financeiras_totais")


def conferir_quadros(p, qs):
    import tcesp
    if (not p.get("orgao") or tcesp.categoria(p["orgao"]) != "Câmara"
            or p.get("inicio") != 1 or p.get("filtro_fonte")):
        return []
    dados = {}
    for titulo, campos, linhas, nota in qs:
        if len(campos) != 2 or "Última MSC conjunta" in (nota or ""):
            continue
        r = {x[0]: valor(x[1]) for x in linhas if len(x) == 2}
        if titulo == "Base da projeção da despesa":
            dados.update(dotacao_atualizada=r.get("Dotação atualizada"),
                         despesa_empenhada=r.get("Empenhado até o período"))
        elif titulo == "Liquidez do período":
            caixa = r.get("(+) Disponibilidade financeira final")
            rp = r.get("(-) Restos a pagar em aberto")
            pagar = r.get("(-) Liquidados a pagar")
            liquidar = r.get("(-) Empenhados a liquidar")
            ajuste = r.get("(+/−) Ajuste extraorçamentário")
            if (None not in (caixa, rp, pagar, liquidar, ajuste, r.get("(=) Liquidez do período"))
                    and "Valor presumido" not in (nota or "")):
                dados.update(disponibilidade_caixa_bruta=caixa,
                             obrigacoes_financeiras_totais=rp + pagar + liquidar - ajuste)
    auditoria = AuditoriaCamaraMunicipal(dados, {"mes_referencia": p["fim"]})
    auditoria.conferir_gestao_orcamentaria_e_limites()
    return [{"Quadro": x["area"], "Verificação": x["item_verificado"],
             "Resultado": x["detalhe"], "Situação": x["status"]} for x in auditoria.resultados]
