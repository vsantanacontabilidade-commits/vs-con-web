"""Homologação opcional. Executar python validar_liquidez_real.py, sem acessar o banco do usuário."""
import os
import tempfile
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch


def executar():
    import base_fiscal as db
    import liquidez
    import msc_liquidez as msc
    from resumo_vs import valor

    db.inicializar()
    for ibge in ("3502903", "3510302"):
        p = dict(ibge=ibge, mun_nome=db.CIDADES[ibge][0], ano=2026,
                 inicio=1, fim=12, tcesp={})
        msc.atualizar(ibge, 2026)
        df, mes, aviso = msc.carregar(p)
        assert mes and not aviso, (ibge, aviso)
        copia = db.ler(ibge, 2026, mes, msc.TIPO)
        assert df.equals(copia)
        entradas = [("Consolidado", "", {}), ("Consolidado", "01 + 91", {})]
        for fim in {mes, 12}:
            quadros = liquidez.montar(dict(p, fim=fim), [], entradas)
            linhas = quadros[1][2]
            for col in (1, 2):
                disp, rp, pagar, liquidar, ajuste, atual = [valor(r[col]) for r in linhas]
                assert None not in (disp, rp, pagar, liquidar, atual), linhas
                assert ajuste == Decimal(0) and atual == disp - rp - pagar - liquidar
                print(ibge, mes, fim, quadros[1][1][col], disp, rp, atual)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as pasta:
        with patch.dict(os.environ, DATABASE_URL="", VS_DB_PATH=str(Path(pasta) / "teste.db")):
            executar()
