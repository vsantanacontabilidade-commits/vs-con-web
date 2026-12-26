"""Prévia paginada do mesmo arquivo PDF oferecido para download."""

import base64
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
    exibir(data, nome, acao)


def exibir(data, nome, acao, formato="A4", *, imprimir_agora=False):
    chave = hashlib.sha256(data).hexdigest()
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
            caption=f"Página {pagina} de {quantidade} • {formato} paisagem",
        )
    baixar, imprimir_col = st.columns(2)
    baixar.download_button(
        "Gerar e baixar PDF" if acao == "Consulta" else "Baixar PDF",
        data,
        file_name=nome,
        mime="application/pdf",
        type="primary",
        width="stretch",
        on_click="ignore",
    )
    if (
        imprimir_col.button("Imprimir", width="stretch", key="print_" + chave)
        or imprimir_agora
    ):
        with _lock, pdfium.PdfDocument(data) as doc:
            total = len(doc)
        if total > 10:
            # Evita converter dezenas de páginas em bitmaps de alta resolução.
            pdf64 = base64.b64encode(data).decode("ascii")
            st.caption("Se a impressão não abrir, baixe o PDF e use Ctrl + P.")
            st.html(
                """<script>
            (() => {
            const bytes=Uint8Array.from(atob('"""
                + pdf64
                + """'), c=>c.charCodeAt(0));
            const url=URL.createObjectURL(new Blob([bytes],{type:"application/pdf"}));
            const frame=document.createElement("iframe");
            frame.style.cssText="position:fixed;width:1px;height:1px;bottom:0;right:0;border:none";
            frame.onload=()=>setTimeout(()=>{frame.contentWindow.focus();frame.contentWindow.print()},500);
            frame.src=url;
            document.body.appendChild(frame);
            setTimeout(()=>{frame.remove();URL.revokeObjectURL(url)},300000);
            })();</script>""",
                unsafe_allow_javascript=True,
            )
            return
        paginas = [
            base64.b64encode(renderizar(data, i)[0]).decode("ascii")
            for i in range(total)
        ]
        st.caption("Se o navegador bloquear a impressão, baixe o PDF e use Ctrl + P.")
        st.html(
            """<script>
        (async () => {
          const frame = document.createElement("iframe");
          frame.title = "Impressão do relatório";
          frame.style.cssText = "position:fixed;width:1px;height:1px;bottom:0;right:0;border:none";
          document.body.appendChild(frame);
          const doc = frame.contentDocument;
          const style = doc.createElement("style");
          style.textContent = "@page{size:A4 landscape;margin:0}body{margin:0}img{display:block;width:100%;height:209mm;object-fit:contain;break-after:page}img:last-child{break-after:auto}";
          doc.head.appendChild(style);
          const pages = """.replace("A4 landscape", formato + " landscape").replace(
                "209mm", "296mm" if formato == "A3" else "209mm"
            )
            + str(paginas)
            + """;
          await Promise.all(pages.map(src => {
            const img = doc.createElement("img");
            img.src = "data:image/png;base64," + src;
            doc.body.appendChild(img);
            return img.decode();
          }));
          frame.contentWindow.onafterprint = () => setTimeout(()=>frame.remove(),500);
          setTimeout(()=>frame.remove(),300000);
          frame.contentWindow.focus();
          frame.contentWindow.print();
        })();
        </script>""",
            unsafe_allow_javascript=True,
        )
