"""Prévia paginada do mesmo arquivo PDF oferecido para download."""

import hashlib
import io
import threading

import pypdfium2 as pdfium
import streamlit as st

from impressao import imprimir

_lock = threading.Lock()


def renderizar(data, indice):
    with _lock, pdfium.PdfDocument(data) as pdf:
        pagina = pdf[indice]
        bitmap = pagina.render(scale=1.8)
        buf = io.BytesIO()
        bitmap.to_pil().save(buf, format="PNG")
        bitmap.close()
        pagina.close()
        return buf.getvalue(), len(pdf)


def opcoes(p, k, r, nome, acao):
    h = hashlib.sha256()
    for parte in [nome, p["mun_nome"], p["ibge"], *r[:2]]:
        h.update(parte.encode())
    for titulo, df in r[2]:
        h.update(titulo.encode())
        h.update(
            df.to_json(orient="split", force_ascii=False, double_precision=15).encode()
        )
    chave = h.hexdigest()
    if st.session_state.get("arquivo_atual") != chave:
        st.session_state.pdf_atual = imprimir(p, k, r)
        st.session_state.arquivo_atual = chave
    data = st.session_state.pdf_atual
    if acao == "Visualizar":
        with _lock, pdfium.PdfDocument(data) as doc:
            quantidade = len(doc)
        pagina = (
            st.selectbox(
                "Página",
                range(1, quantidade + 1),
                format_func=lambda n: f"{n} de {quantidade}",
                key="pagina_" + chave,
            )
            if quantidade > 1
            else 1
        )
        imagem, _ = renderizar(data, pagina - 1)
        st.image(
            imagem,
            width="stretch",
            caption=f"Página {pagina} de {quantidade} • A4 paisagem",
        )
    st.download_button(
        "Baixar PDF",
        data,
        file_name=nome,
        mime="application/pdf",
        type="primary",
        on_click="ignore",
    )
