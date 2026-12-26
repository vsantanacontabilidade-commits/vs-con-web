"""
VS Con Web — Sistema Fiscal e Contábil Online (TCE-SP)
Com autenticação (login/senha), perfil Admin e gestão de usuários externos
restritos aos seus respectivos municípios.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd
import requests
import streamlit as st

# ---------------------------------------------------------------------------
# Configurações Gerais
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="VS Con — Painel Fiscal e Contábil",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

DB_PATH = Path(__file__).resolve().parent / "vs_con.db"
API_BASE_URL = "https://transparencia.tce.sp.gov.br/api/json"
HEADERS = {"User-Agent": "Mozilla/5.0 VS-Con-Web/2.0"}

# Municípios pré-cadastrados (o Admin pode informar qualquer outro slug)
MUNICIPIOS_SUGERIDOS = {
    "Capela do Alto": "capela-do-alto",
    "Araçoiaba da Serra": "aracoiaba-da-serra",
    "Sorocaba": "sorocaba",
    "Votorantim": "votorantim",
    "Iperó": "ipero",
    "Boituva": "boituva",
    "Tatuí": "tatui",
    "Itapetininga": "itapetininga",
}


# ---------------------------------------------------------------------------
# Segurança (Hash PBKDF2 com Salt) & Banco de Dados SQLite
# ---------------------------------------------------------------------------
def hash_password(password: str, salt: Optional[str] = None) -> str:
    if salt is None:
        salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), 120_000
    )
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, _ = stored_hash.split("$", 1)
        expected = hash_password(password, salt)
        return hmac.compare_digest(expected, stored_hash)
    except Exception:
        return False


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS usuarios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                nome TEXT NOT NULL,
                senha_hash TEXT NOT NULL,
                perfil TEXT NOT NULL CHECK(perfil IN ('admin', 'externo')),
                municipio_nome TEXT,
                municipio_slug TEXT,
                ativo INTEGER NOT NULL DEFAULT 1,
                criado_em TEXT NOT NULL
            )
            """
        )
        # Cria administrador padrão caso não exista nenhum admin
        cur = conn.execute("SELECT COUNT(*) FROM usuarios WHERE perfil = 'admin'")
        if cur.fetchone()[0] == 0:
            conn.execute(
                """
                INSERT INTO usuarios (username, nome, senha_hash, perfil, municipio_nome, municipio_slug, ativo, criado_em)
                VALUES (?, ?, ?, 'admin', 'Todos os Municípios', '*', 1, ?)
                """,
                ("admin", "Administrador VS Con", hash_password("admin123"), datetime.now().isoformat()),
            )
        conn.commit()


def autenticar(username: str, password: str) -> Optional[dict]:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM usuarios WHERE lower(username) = lower(?) AND ativo = 1",
            (username.strip(),),
        ).fetchone()
        if row and verify_password(password, row["senha_hash"]):
            return dict(row)
    return None


def listar_usuarios() -> pd.DataFrame:
    with get_conn() as conn:
        df = pd.read_sql_query(
            """
            SELECT id, username AS Login, nome AS Nome, perfil AS Perfil,
                   municipio_nome AS Município, municipio_slug AS Slug,
                   CASE WHEN ativo = 1 THEN 'Ativo' ELSE 'Inativo' END AS Status,
                   criado_em AS Criado_Em
            FROM usuarios
            ORDER BY perfil ASC, nome ASC
            """,
            conn,
        )
    return df


def criar_usuario_externo(
    username: str, nome: str, senha: str, municipio_nome: str, municipio_slug: str
) -> tuple[bool, str]:
    if not username or not nome or not senha or not municipio_slug:
        return False, "Preencha todos os campos obrigatórios."
    try:
        with get_conn() as conn:
            conn.execute(
                """
                INSERT INTO usuarios (username, nome, senha_hash, perfil, municipio_nome, municipio_slug, ativo, criado_em)
                VALUES (?, ?, ?, 'externo', ?, ?, 1, ?)
                """,
                (
                    username.strip().lower(),
                    nome.strip(),
                    hash_password(senha),
                    municipio_nome.strip(),
                    municipio_slug.strip().lower(),
                    datetime.now().isoformat(),
                ),
            )
            conn.commit()
        return True, f"Usuário '{username}' criado com acesso exclusivo a {municipio_nome}."
    except sqlite3.IntegrityError:
        return False, f"O login '{username}' já existe."


def alternar_status_usuario(user_id: int, ativo: bool) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE usuarios SET ativo = ? WHERE id = ?", (1 if ativo else 0, user_id))
        conn.commit()


def alterar_senha(user_id: int, nova_senha: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE usuarios SET senha_hash = ? WHERE id = ?",
            (hash_password(nova_senha), user_id),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Coleta TCE-SP (API REST Mensal com Cache)
# ---------------------------------------------------------------------------
def _normalizar_moeda(serie: pd.Series) -> pd.Series:
    return pd.to_numeric(
        serie.astype(str)
        .str.strip()
        .str.replace(".", "", regex=False)
        .str.replace(",", ".", regex=False),
        errors="coerce",
    ).fillna(0.0)


@st.cache_data(ttl=3600, show_spinner=False)
def consultar_tcesp_api(municipio_slug: str, exercicio: int, meses: tuple[int, ...]) -> dict[str, pd.DataFrame]:
    resultado: dict[str, pd.DataFrame] = {}
    for tipo in ("despesas", "receitas"):
        partes = []
        for m in meses:
            url = f"{API_BASE_URL}/{tipo}/{municipio_slug}/{exercicio}/{m}"
            try:
                r = requests.get(url, headers=HEADERS, timeout=20)
                if r.status_code == 200:
                    dados = r.json()
                    if isinstance(dados, list) and dados:
                        df_m = pd.DataFrame(dados)
                        df_m["mes_consulta"] = f"{m:02d}/{exercicio}"
                        partes.append(df_m)
            except Exception:
                continue
        if partes:
            df = pd.concat(partes, ignore_index=True)
            if "vl_despesa" in df.columns:
                df["valor_num"] = _normalizar_moeda(df["vl_despesa"])
            elif "vl_arrecadacao" in df.columns:
                df["valor_num"] = _normalizar_moeda(df["vl_arrecadacao"])
            else:
                df["valor_num"] = 0.0
            resultado[tipo] = df
    return resultado


def gerar_excel_bytes(dados: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for nome, df in dados.items():
            if not df.empty:
                df.to_excel(writer, sheet_name=nome.capitalize(), index=False)
    buf.seek(0)
    return buf.getvalue()


def format_brl(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ---------------------------------------------------------------------------
# Estilo Institucional
# ---------------------------------------------------------------------------
st.markdown(
    """
    <style>
      .vs-header {
        background: #064e3b;
        color: #ffffff;
        padding: 16px 22px;
        border-radius: 10px;
        margin-bottom: 18px;
      }
      .vs-header h1 { margin: 0; font-size: 22px; font-weight: 700; color: #fff; }
      .vs-header p { margin: 4px 0 0; font-size: 13px; color: #a7f3d0; }
      .vs-kpi {
        background: #ffffff;
        border: 1px solid #e2e8f0;
        border-left: 4px solid #047857;
        border-radius: 8px;
        padding: 14px 16px;
      }
      .vs-kpi .label { font-size: 11px; text-transform: uppercase; color: #64748b; font-weight: 600; }
      .vs-kpi .val { font-size: 22px; font-weight: 700; color: #0f172a; margin-top: 4px; }
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Tela de Login
# ---------------------------------------------------------------------------
def tela_login() -> None:
    _, col, _ = st.columns([1, 1.2, 1])
    with col:
        st.markdown(
            """
            <div class="vs-header" style="text-align:center; margin-top: 40px;">
              <h1>VS Con — Acesso Online</h1>
              <p>Portal Fiscal e Contábil • Consulta Municipal (TCE-SP)</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        with st.form("form_login"):
            username = st.text_input("Usuário (login)", placeholder="Ex: admin ou capela.prefeitura")
            password = st.text_input("Senha", type="password", placeholder="Digite sua senha")
            entrar = st.form_submit_button("Entrar", use_container_width=True, type="primary")
            if entrar:
                user = autenticar(username, password)
                if user:
                    st.session_state["user"] = user
                    st.rerun()
                else:
                    st.error("Usuário ou senha inválidos, ou conta inativa.")

        st.caption(
            "Primeiro acesso (Administrador): login **`admin`** / senha **`admin123`**. "
            "Altere essa senha imediatamente após entrar."
        )


# ---------------------------------------------------------------------------
# Aplicação Principal
# ---------------------------------------------------------------------------
def main() -> None:
    init_db()

    if "user" not in st.session_state:
        tela_login()
        return

    user = st.session_state["user"]
    is_admin = user["perfil"] == "admin"

    # Barra lateral
    with st.sidebar:
        st.markdown(f"### 👤 {user['nome']}")
        st.caption(f"Perfil: **{'Administrador' if is_admin else 'Usuário Externo'}**")
        if not is_admin:
            st.info(f"Município liberado:\n**{user['municipio_nome']}**")

        st.divider()
        if is_admin:
            menu = st.radio(
                "Navegação",
                ["📊 Painel Fiscal (TCE-SP)", "👥 Gestão de Usuários", "🔐 Minha Senha"],
            )
        else:
            menu = st.radio(
                "Navegação",
                ["📊 Painel Fiscal (TCE-SP)", "🔐 Minha Senha"],
            )

        st.divider()
        if st.button("Sair do sistema", use_container_width=True):
            del st.session_state["user"]
            st.rerun()

    # Cabeçalho
    st.markdown(
        """
        <div class="vs-header">
          <h1>VS Con — Painel Fiscal e Contábil (TCE-SP)</h1>
          <p>VS Santana Contabilidade LTDA • Consulta Online Segura por Município</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # -----------------------------------------------------------------------
    # Página 1: Painel Fiscal
    # -----------------------------------------------------------------------
    if menu == "📊 Painel Fiscal (TCE-SP)":
        col_f1, col_f2, col_f3 = st.columns([2, 1, 2])
        with col_f1:
            if is_admin:
                opcoes = list(MUNICIPIOS_SUGERIDOS.keys()) + ["Outro (informar slug)"]
                escolha = st.selectbox("Município", opcoes)
                if escolha == "Outro (informar slug)":
                    mun_nome = st.text_input("Nome do município", value="Capela do Alto")
                    mun_slug = st.text_input("Slug na API do TCE-SP", value="capela-do-alto")
                else:
                    mun_nome = escolha
                    mun_slug = MUNICIPIOS_SUGERIDOS[escolha]
            else:
                mun_nome = user["municipio_nome"]
                mun_slug = user["municipio_slug"]
                st.text_input("Município (acesso restrito)", value=mun_nome, disabled=True)

        with col_f2:
            exercicio = st.selectbox("Exercício", [2026, 2025, 2024, 2023], index=3)

        with col_f3:
            meses_sel = st.multiselect(
                "Meses",
                options=list(range(1, 13)),
                default=[1, 2, 3],
                format_func=lambda m: f"Mês {m:02d}",
            )

        buscar = st.button("🔄 Consultar dados no TCE-SP", type="primary")
        if buscar and meses_sel:
            with st.spinner(f"Consultando {mun_nome} ({exercicio}) no TCE-SP..."):
                st.session_state["dados_tcesp"] = consultar_tcesp_api(
                    mun_slug, exercicio, tuple(sorted(meses_sel))
                )
                st.session_state["dados_meta"] = f"{mun_nome} — {exercicio}"

        dados = st.session_state.get("dados_tcesp")
        if not dados:
            st.info(
                "Selecione o exercício e os meses acima e clique em **Consultar dados no TCE-SP** "
                "para carregar receitas e despesas oficiais."
            )
            return

        df_rec = dados.get("receitas", pd.DataFrame())
        df_desp = dados.get("despesas", pd.DataFrame())

        tot_rec = float(df_rec["valor_num"].sum()) if not df_rec.empty else 0.0
        tot_desp = float(df_desp["valor_num"].sum()) if not df_desp.empty else 0.0
        resultado = tot_rec - tot_desp
        execucao = (tot_desp / tot_rec * 100) if tot_rec > 0 else 0.0

        st.caption(f"Exibindo dados de: **{st.session_state.get('dados_meta', mun_nome)}**")

        k1, k2, k3, k4 = st.columns(4)
        k1.markdown(
            f'<div class="vs-kpi"><div class="label">Receita Arrecadada</div><div class="val">{format_brl(tot_rec)}</div></div>',
            unsafe_allow_html=True,
        )
        k2.markdown(
            f'<div class="vs-kpi"><div class="label">Despesa Registrada</div><div class="val">{format_brl(tot_desp)}</div></div>',
            unsafe_allow_html=True,
        )
        k3.markdown(
            f'<div class="vs-kpi"><div class="label">Resultado Orçamentário</div><div class="val">{format_brl(resultado)}</div></div>',
            unsafe_allow_html=True,
        )
        k4.markdown(
            f'<div class="vs-kpi"><div class="label">Execução (Desp. / Rec.)</div><div class="val">{execucao:.1f}%</div></div>',
            unsafe_allow_html=True,
        )

        st.write("")
        c_g1, c_g2 = st.columns(2)
        with c_g1:
            st.subheader("Receita vs. Despesa por Mês")
            meses_todos = sorted(
                set(
                    (df_rec["mes_consulta"].tolist() if not df_rec.empty else [])
                    + (df_desp["mes_consulta"].tolist() if not df_desp.empty else [])
                )
            )
            if meses_todos:
                rec_m = (
                    df_rec.groupby("mes_consulta")["valor_num"].sum()
                    if not df_rec.empty
                    else pd.Series(dtype=float)
                )
                desp_m = (
                    df_desp.groupby("mes_consulta")["valor_num"].sum()
                    if not df_desp.empty
                    else pd.Series(dtype=float)
                )
                chart_df = pd.DataFrame(
                    {
                        "Receita": [rec_m.get(m, 0.0) for m in meses_todos],
                        "Despesa": [desp_m.get(m, 0.0) for m in meses_todos],
                    },
                    index=meses_todos,
                )
                st.bar_chart(chart_df)

        with c_g2:
            st.subheader("Despesas por Fonte de Recurso")
            if not df_desp.empty and "ds_fonte_recurso" in df_desp.columns:
                fontes_df = (
                    df_desp.groupby("ds_fonte_recurso")["valor_num"]
                    .sum()
                    .sort_values(ascending=False)
                    .head(8)
                )
                st.bar_chart(fontes_df)
            else:
                st.caption("Sem detalhamento por fonte neste retorno.")

        st.download_button(
            label="📥 Baixar Relatório Completo (.xlsx)",
            data=gerar_excel_bytes(dados),
            file_name=f"VS_Con_{mun_slug}_{exercicio}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        tab_d, tab_r = st.tabs(["Despesas", "Receitas"])
        with tab_d:
            if not df_desp.empty:
                st.dataframe(df_desp.drop(columns=["valor_num"], errors="ignore"), use_container_width=True)
            else:
                st.info("Nenhuma despesa retornada para o período.")
        with tab_r:
            if not df_rec.empty:
                st.dataframe(df_rec.drop(columns=["valor_num"], errors="ignore"), use_container_width=True)
            else:
                st.info("Nenhuma receita retornada para o período.")

    # -----------------------------------------------------------------------
    # Página 2: Gestão de Usuários (Somente Admin)
    # -----------------------------------------------------------------------
    elif menu == "👥 Gestão de Usuários" and is_admin:
        st.subheader("Criar novo usuário externo")
        with st.form("form_novo_usuario", clear_on_submit=True):
            c1, c2 = st.columns(2)
            with c1:
                novo_nome = st.text_input("Nome completo / Órgão", placeholder="Ex: Secretaria de Finanças - Capela")
                novo_login = st.text_input("Login de acesso", placeholder="Ex: capela.financas")
            with c2:
                nova_senha = st.text_input("Senha inicial", type="password")
                op_mun = list(MUNICIPIOS_SUGERIDOS.keys()) + ["Outro município"]
                mun_escolhido = st.selectbox("Município permitido", op_mun)

            if mun_escolhido == "Outro município":
                m_nome_custom = st.text_input("Nome do outro município")
                m_slug_custom = st.text_input("Slug na API TCE-SP (ex: capela-do-alto)")
            else:
                m_nome_custom = mun_escolhido
                m_slug_custom = MUNICIPIOS_SUGERIDOS[mun_escolhido]

            salvar = st.form_submit_button("Cadastrar usuário externo", type="primary")
            if salvar:
                ok, msg = criar_usuario_externo(
                    novo_login, novo_nome, nova_senha, m_nome_custom, m_slug_custom
                )
                if ok:
                    st.success(msg)
                else:
                    st.error(msg)

        st.divider()
        st.subheader("Usuários cadastrados")
        df_users = listar_usuarios()
        st.dataframe(df_users.drop(columns=["id"], errors="ignore"), use_container_width=True)

        if not df_users.empty:
            externos = df_users[df_users["Perfil"] == "externo"]
            if not externos.empty:
                st.write("**Ativar / Desativar acesso externo:**")
                sel_id = st.selectbox(
                    "Selecione o usuário",
                    options=externos["id"].tolist(),
                    format_func=lambda i: f"{externos.loc[externos['id']==i, 'Login'].values[0]} ({externos.loc[externos['id']==i, 'Status'].values[0]})",
                )
                ca, cb = st.columns(2)
                if ca.button("Ativar usuário"):
                    alternar_status_usuario(int(sel_id), True)
                    st.rerun()
                if cb.button("Desativar usuário"):
                    alternar_status_usuario(int(sel_id), False)
                    st.rerun()

    # -----------------------------------------------------------------------
    # Página 3: Alterar Própria Senha
    # -----------------------------------------------------------------------
    elif menu == "🔐 Minha Senha":
        st.subheader("Alterar minha senha de acesso")
        with st.form("form_senha"):
            s1 = st.text_input("Nova senha", type="password")
            s2 = st.text_input("Confirmar nova senha", type="password")
            ok_btn = st.form_submit_button("Atualizar senha", type="primary")
            if ok_btn:
                if len(s1) < 6:
                    st.error("A senha deve ter pelo menos 6 caracteres.")
                elif s1 != s2:
                    st.error("As senhas não coincidem.")
                else:
                    alterar_senha(user["id"], s1)
                    st.success("Senha atualizada com sucesso!")


if __name__ == "__main__":
    main()
