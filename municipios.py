"""Cadastro local. Slugs e nomes do TCE-SP, IBGE e SIAFI de municipios-brasileiros."""
import json
from pathlib import Path

# https://transparencia.tce.sp.gov.br/api/json/municipios
# https://github.com/kelvins/municipios-brasileiros/blob/main/csv/municipios.csv
# Florínea é a grafia do portal para Florínia. A capital não é atendida pelo TCE-SP.
MUNICIPIOS = {
    nome: {"ibge": ibge, "slug": slug, "audesp": siafi.lstrip("0")}
    for nome,ibge,slug,siafi in json.loads(
        Path(__file__).with_name("cidades_sp.json").read_text(encoding="utf-8")
    )
}
