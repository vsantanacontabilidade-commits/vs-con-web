"""Calendário e cobertura por ente, órgão, exercício e série. Sem acesso a banco."""

from dataclasses import dataclass
from enum import Enum
import re

MESES = (
    "Janeiro Fevereiro Março Abril Maio Junho Julho Agosto Setembro Outubro Novembro Dezembro"
).split()
TAG = "POTENCIAL CLIENTE – Pendência de Envio Detectada"


class Estado(str, Enum):
    PRESENTE = "Disponível"
    VAZIO = "Sem registro na consulta"
    FALHA = "Falha de consulta"
    AUSENTE = "Não consultado"
    CONFIRMADO = "Não envio confirmado documentalmente"
    INVALIDO = "Conteúdo inválido"


@dataclass(frozen=True)
class Escopo:
    ibge: str
    ano: int
    orgao: str = ""

    def __post_init__(self):
        if not isinstance(self.ibge, str) or not re.fullmatch(r"35[0-9]{5}", self.ibge):
            raise ValueError("Código IBGE paulista inválido")
        if type(self.ano) is not int or not 1900 <= self.ano <= 2026:
            raise ValueError("Use um exercício encerrado até 2026")
        if (
            not isinstance(self.orgao, str)
            or len(self.orgao) > 240
            or self.orgao.strip() != self.orgao
            or any(not c.isprintable() for c in self.orgao)
        ):
            raise ValueError("Identificação do órgão inválida")


@dataclass(frozen=True)
class Registro:
    escopo: Escopo
    serie: str
    mes: int
    estado: Estado
    evidencia: str = ""


@dataclass(frozen=True)
class Resultado:
    escopo: Escopo
    registros: tuple
    faltas: tuple
    ultimo: int
    continuo: int

    def periodo(self, mes):
        return (
            f"{MESES[mes-1]}/{self.escopo.ano}" if mes else "sem competência disponível"
        )

    @property
    def tag(self):
        if any(r.estado == Estado.CONFIRMADO for r in self.registros):
            return TAG
        return "POTENCIAL CLIENTE – Pendência a verificar" if self.faltas else ""

    @property
    def alerta(self):
        if not self.faltas:
            return f"Sequência de competências completa até {self.periodo(12)}."
        corte = (
            "Consolidado até a competência " + self.periodo(self.continuo)
            if self.continuo
            else "Sem período contínuo desde janeiro"
        )
        return (
            "DADO PARCIAL – "
            + corte
            + ". Competências ausentes: "
            + ", ".join(self.periodo(m) for m in self.faltas)
        )

    def resumo(self):
        linhas = [self.alerta]
        if self.faltas:
            linhas += [
                f"Última competência encontrada com todas as séries: {self.periodo(self.ultimo)}.",
                self.tag,
                "A ausência na consulta não comprova omissão de envio. "
                "A marcação comercial não é uma conclusão fiscal.",
            ]
        return linhas


def auditar(escopo, series, registros, intervalo=1):
    """intervalo 1 para movimentos, 2 para RREO, 4 ou 6 para RGF."""
    if (
        not isinstance(escopo, Escopo)
        or type(intervalo) is not int
        or intervalo not in (1, 2, 4, 6)
    ):
        raise ValueError("Calendário ou escopo inválido")
    if (
        not isinstance(series, (tuple, list))
        or not series
        or any(not isinstance(s, str) or not s.strip() for s in series)
        or len(set(series)) != len(series)
    ):
        raise ValueError("Séries inválidas")
    meses = range(intervalo, 13, intervalo)
    classificados = {}
    for r in registros:
        if (
            not isinstance(r, Registro)
            or r.escopo != escopo
            or r.serie not in series
            or type(r.mes) is not int
            or r.mes not in meses
            or not isinstance(r.estado, Estado)
        ):
            raise ValueError("Registro fora do escopo ou do calendário")
        if r.estado == Estado.CONFIRMADO and (
            not isinstance(r.evidencia, str)
            or not re.fullmatch(
                r"https://(?:[a-z0-9-]+\.)*(?:tce\.sp\.gov\.br|tesouro\.gov\.br|tesouro\.fazenda\.gov\.br)/[^\s?#]+",
                r.evidencia,
            )
        ):
            raise ValueError(
                "Informe referência pública oficial verificada, sem credenciais"
            )
        chave = (r.mes, r.serie)
        if chave in classificados:
            raise ValueError("Competência duplicada na mesma série")
        classificados[chave] = r
    linhas, faltas = [], []
    ultimo = continuo = 0
    for mes in meses:
        grupo = [
            classificados.get((mes, s), Registro(escopo, s, mes, Estado.AUSENTE))
            for s in series
        ]
        linhas.extend(grupo)
        if any(r.estado != Estado.PRESENTE for r in grupo):
            faltas.append(mes)
        else:
            ultimo = mes
            if not faltas:
                continuo = mes
    return Resultado(escopo, tuple(linhas), tuple(faltas), ultimo, continuo)
