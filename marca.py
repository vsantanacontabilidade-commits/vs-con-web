"""Identidade visual do VS Con."""

from pathlib import Path

from openpyxl.drawing.image import Image

LOGO = Path(__file__).with_name("vs-branco.png")


def marcar_planilha(aba, celula):
    logo = Image(str(LOGO))
    logo.width, logo.height = 76, 44
    aba.add_image(logo, celula)
    linha = aba.row_dimensions[aba[celula].row]
    linha.height = max(36, linha.height or 0)
