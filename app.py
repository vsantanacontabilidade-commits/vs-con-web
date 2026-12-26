"""
VS Con Web — Sistema de Inteligência Contábil e Gestão Fiscal Municipal
VS Santana Contabilidade LTDA
Fontes: API Pública do SICONFI (STN) — RREO (Anexos 01, 06, 08) e RGF — e TCESP/Audesp.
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
    page_title="VS Con — Inteligência Contábil e Fiscal",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "vs_con.db"
LOGO_CANDIDATES = [
    BASE_DIR / "Logo nova VS.JPG",
    BASE_DIR / "logo.png",
    BASE_DIR / "logo.jpg",
]

SICONFI_BASE = "https://apidatalake.tesouro.gov.br/ords/siconfi/tt"
HEADERS = {"User-Agent": "Mozilla/5.0 VS-Con-Web/3.0"}

MUNICIPIOS = {
    "Araçoiaba da Serra": {"ibge": "3502903", "slug": "aracoiaba-da-serra", "audesp": "6157"},
    "Capela do Alto": {"ibge": "3510302", "slug": "capela-do-alto", "audesp": "6307"},
    "Sorocaba": {"ibge": "3552205", "slug": "sorocaba", "audesp": "7145"},
    "Votorantim": {"ibge": "3557006", "slug": "votorantim", "audesp": "7241"},
    "Iperó": {"ibge": "3521002", "slug": "ipero", "audesp": "6517"},
    "Boituva": {"ibge": "3507001", "slug": "boituva", "audesp": "6239"},
    "Tatuí": {"ibge": "3554003", "slug": "tatui", "audesp": "7181"},
    "Itapetininga": {"ibge": "3522307", "slug": "itapetininga", "audesp": "6543"},
}

BIMESTRES_LABEL = {
    1: "1º Bimestre (Jan–Fev)",
    2: "2º Bimestre (Mar–Abr)",
    3: "3º Bimestre (Mai–Jun)",
    4: "4º Bimestre (Jul–Ago)",
    5: "5º Bimestre (Set–Out)",
    6: "6º Bimestre (Nov–Dez)",
}


def get_logo_path() -> Optional[Path]:
    for p in LOGO_CANDIDATES:
        if p.exists():
            return p
    return None


def brl(valor: Optional[float]) -> str:
    if valor is None:
        return "—"
    return f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def badge_resultado(valor: Optional[float]) -> str:
    if valor is None:
        return '<span class="vs-badge vs-cinza">Pendente</span>'
    if valor > 0:
        return '<span class="vs-badge vs-verde">Superávit</span>'
    if valor < 0:
        return '<span class="vs-badge vs-vermelho">Déficit</span>'
    return '<span class="vs-badge vs-azul">Equilibrado</span>'


# ---------------------------------------------------------------------------
# Segurança & Banco de Dados SQLite
# ---------------------------------------------------------------------------
def hash_password(password: str, salt: Optional[str] = None) -> str:
    if salt is None:
        salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 120_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, _ = stored_hash.split("$", 1)
        return hmac.compare_digest(hash_password(password, salt), stored_hash)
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
                municipio_ibge TEXT,
                ativo INTEGER NOT NULL DEFAULT 1,
                criado_em TEXT NOT NULL
            )
            """
        )
        cur = conn.execute("SELECT COUNT(*) FROM usuarios WHERE perfil = 'admin'")
        if cur.fetchone()[0] == 0:
            conn.execute(
                """
                INSERT INTO usuarios (username, nome, senha_hash, perfil, municipio_nome, municipio_ibge, ativo, criado_em)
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
        return pd.read_sql_query(
            """
            SELECT id, username AS Login, nome AS Nome, perfil AS Perfil,
                   municipio_nome AS Município, municipio_ibge AS IBGE,
                   CASE WHEN ativo = 1 THEN 'Ativo' ELSE 'Inativo' END AS Status
            FROM usuarios
            ORDER BY perfil ASC, nome ASC
            """,
            conn,
        )


def criar_usuario_externo(
    username: str, nome: str, senha: str, municipio_nome: str, municipio_ibge: str
) -> tuple[bool, str]:
    if not username or not nome or not senha or not municipio_ibge:
        return False, "Preencha todos os campos obrigatórios."
    try:
        with get_conn() as conn:
            conn.execute(
                """
                INSERT INTO usuarios (username, nome, senha_hash, perfil, municipio_nome, municipio_ibge, ativo, criado_em)
                VALUES (?, ?, ?, 'externo', ?, ?, 1, ?)
                """,
                (
                    username.strip().lower(),
                    nome.strip(),
                    hash_password(senha),
                    municipio_nome.strip(),
                    municipio_ibge.strip(),
                    datetime.now().isoformat(),
                ),
            )
            conn.commit()
        return True, f"Usuário '{username}' criado para {municipio_nome}."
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
# Coleta Oficial SICONFI (RREO e RGF) + IPCA (Banco Central)
# ---------------------------------------------------------------------------
@st.cache_data(ttl=3600, show_spinner=False)
def buscar_rreo(ibge: str, ano: int, bimestre: int) -> pd.DataFrame:
    url = f"{SICONFI_BASE}/rreo"
    params = {
        "an_exercicio": ano,
        "nr_periodo": bimestre,
        "co_tipo_demonstrativo": "RREO",
        "id_ente": ibge,
    }
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=30)
        if r.status_code == 200:
            items = r.json().get("items", [])
            return pd.DataFrame(items)
    except Exception:
        pass
    return pd.DataFrame()


@st.cache_data(ttl=3600, show_spinner=False)
def buscar_rgf(ibge: str, ano: int, quadrimestre: int, poder: str = "E") -> pd.DataFrame:
    url = f"{SICONFI_BASE}/rgf"
    params = {
        "an_exercicio": ano,
        "in_periodicidade": "Q",
        "nr_periodo": quadrimestre,
        "co_tipo_demonstrativo": "RGF",
        "co_poder": poder,
        "id_ente": ibge,
    }
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=30)
        if r.status_code == 200:
            items = r.json().get("items", [])
            return pd.DataFrame(items)
    except Exception:
        pass
    return pd.DataFrame()


@st.cache_data(ttl=3600, show_spinner=False)
def buscar_ipca_12m() -> Optional[float]:
    url = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.13522/dados/ultimos/1?formato=json"
    try:
        r = requests.get(url, timeout=15)
        if r.status_code == 200:
            dados = r.json()
            if dados:
                return float(dados[-1]["valor"])
    except Exception:
        pass
    return None


def regra_ipca_confiatta(ipca: Optional[float]) -> Optional[float]:
    if ipca is None:
        return None
    if ipca < 1.5:
        return 1.5
    if ipca <= 4.5:
        return 3.0
    return 4.5


def extrair_valor(df: pd.DataFrame, anexo: str, conta_contem: str, coluna_contem: str) -> Optional[float]:
    if df.empty:
        return None
    sub = df.copy()
    if anexo and "anexo" in sub.columns:
        sub = sub[sub["anexo"].astype(str).str.contains(anexo, case=False, na=False)]
    if conta_contem and "conta" in sub.columns:
        sub = sub[sub["conta"].astype(str).str.contains(conta_contem, case=False, na=False)]
    if coluna_contem and "coluna" in sub.columns:
        sub = sub[sub["coluna"].astype(str).str.contains(coluna_contem, case=False, na=False)]
    if sub.empty or "valor" not in sub.columns:
        return None
    return float(pd.to_numeric(sub["valor"], errors="coerce").dropna().iloc[0])


def extrair_rreo_resumo(df_rreo: pd.DataFrame) -> dict[str, Optional[float]]:
    rec_prev = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS RECEITAS", "PREVISÃO ATUALIZADA")
    rec_bim = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS RECEITAS", "No Bimestre")
    rec_acum = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS RECEITAS", "Até o Bimestre")

    desp_bim = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS DESPESAS", "DESPESAS EMPENHADAS NO BIMESTRE")
    desp_acum = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS DESPESAS", "DESPESAS EMPENHADAS ATÉ O BIMESTRE")

    res_orc_bim = (rec_bim - desp_bim) if (rec_bim is not None and desp_bim is not None) else None
    res_orc_acum = (rec_acum - desp_acum) if (rec_acum is not None and desp_acum is not None) else None

    prim_acima_acum = extrair_valor(df_rreo, "Anexo 06", "RESULTADO PRIMÁRIO - Acima da Linha", "Até o Bimestre")
    nom_acima_acum = extrair_valor(df_rreo, "Anexo 06", "RESULTADO NOMINAL - Acima da Linha", "Até o Bimestre")
    prim_abaixo_acum = extrair_valor(df_rreo, "Anexo 06", "RESULTADO PRIMÁRIO - Abaixo da Linha", "Até o Bimestre")
    nom_abaixo_acum = extrair_valor(df_rreo, "Anexo 06", "RESULTADO NOMINAL - Abaixo da Linha", "Até o Bimestre")

    return {
        "rec_prev": rec_prev,
        "rec_bim": rec_bim,
        "rec_acum": rec_acum,
        "desp_bim": desp_bim,
        "desp_acum": desp_acum,
        "res_orc_bim": res_orc_bim,
        "res_orc_acum": res_orc_acum,
        "prim_acima_acum": prim_acima_acum,
        "nom_acima_acum": nom_acima_acum,
        "prim_abaixo_acum": prim_abaixo_acum,
        "nom_abaixo_acum": nom_abaixo_acum,
    }


def gerar_excel_bytes(df_rreo: pd.DataFrame, df_rgf_e: pd.DataFrame, df_rgf_l: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        if not df_rreo.empty:
            df_rreo.to_excel(writer, sheet_name="RREO", index=False)
        if not df_rgf_e.empty:
            df_rgf_e.to_excel(writer, sheet_name="RGF_Executivo", index=False)
        if not df_rgf_l.empty:
            df_rgf_l.to_excel(writer, sheet_name="RGF_Legislativo", index=False)
    buf.seek(0)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Estilo Institucional VS Santana Contabilidade + Impressão A4 limpa
# ---------------------------------------------------------------------------
st.markdown(
    """
    <style>
      .vs-topbar {
        background: linear-gradient(135deg, #1b365d 0%, #244775 100%);
        color: #ffffff;
        padding: 18px 24px;
        border-radius: 12px;
        margin-bottom: 18px;
      }
      .vs-topbar h1 { margin: 0; font-size: 22px; font-weight: 700; color: #fff; }
      .vs-topbar p { margin: 4px 0 0; font-size: 13px; color: #cbd5e1; }
      .vs-section-title {
        font-size: 16px; font-weight: 700; color: #1b365d;
        border-bottom: 2px solid #1b365d; padding-bottom: 4px; margin: 18px 0 10px 0;
      }
      .vs-table {
        width: 100%; border-collapse: collapse; font-size: 14px; margin-bottom: 16px;
        background: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; overflow: hidden;
      }
      .vs-table th {
        background: #f1f5f9; color: #1b365d; text-align: left; padding: 10px 12px;
        font-weight: 700; border-bottom: 1px solid #cbd5e1;
      }
      .vs-table td {
        padding: 9px 12px; border-bottom: 1px solid #e2e8f0; color: #0f172a;
      }
      .vs-num { text-align: right; font-variant-numeric: tabular-nums; font-weight: 600; }
      .vs-badge {
        display: inline-block; padding: 3px 10px; border-radius: 999px;
        font-size: 12px; font-weight: 600;
      }
      .vs-verde { background: #dcfce7; color: #166534; }
      .vs-vermelho { background: #fee2e2; color: #991b1b; }
      .vs-azul { background: #dbeafe; color: #1e40af; }
      .vs-cinza { background: #f1f5f9; color: #475569; }
      @media print {
        [data-testid="stSidebar"], .stButton, .stSelectbox, .stDownloadButton { display: none !important; }
      }
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Tela de Login
# ---------------------------------------------------------------------------
def tela_login() -> None:
    logo_path = get_logo_path()
    _, col, _ = st.columns([1, 1.2, 1])
    with col:
        if logo_path:
            c1, c2, c3 = st.columns([1, 2, 1])
            with c2:
                st.image(str(logo_path), use_container_width=True)
        st.markdown(
            """
            <div class="vs-topbar" style="text-align:center;">
              <h1>VS Con — Acesso Online</h1>
              <p>VS Santana Contabilidade LTDA • Inteligência Contábil e Gestão Fiscal</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        with st.form("form_login"):
            username = st.text_input("Usuário (login)", placeholder="Ex: admin")
            password = st.text_input("Senha", type="password", placeholder="Digite sua senha")
            if st.form_submit_button("Entrar", use_container_width=True, type="primary"):
                user = autenticar(username, password)
                if user:
                    st.session_state["user"] = user
                    st.rerun()
                else:
                    st.error("Usuário ou senha inválidos, ou conta inativa.")
        st.caption("Primeiro acesso Admin: **`admin`** / **`admin123`**.")


# ---------------------------------------------------------------------------
# Aplicação Principal
# ---------------------------------------------------------------------------
def main() -> None:
    init_db()
    logo_path = get_logo_path()

    if "user" not in st.session_state:
        tela_login()
        return

    user = st.session_state["user"]
    is_admin = user["perfil"] == "admin"

    with st.sidebar:
        if logo_path:
            st.image(str(logo_path), use_container_width=True)
        st.markdown(f"### 👤 {user['nome']}")
        st.caption(f"Perfil: **{'Administrador' if is_admin else 'Usuário Externo'}**")
        st.divider()
        opcoes_menu = ["📊 Relatório Fiscal (SICONFI)", "👥 Gestão de Usuários", "🔐 Minha Senha"] if is_admin else ["📊 Relatório Fiscal (SICONFI)", "🔐 Minha Senha"]
        menu = st.radio("Navegação", opcoes_menu)
        st.divider()
        if st.button("Sair do sistema", use_container_width=True):
            del st.session_state["user"]
            st.rerun()

    if menu == "📊 Relatório Fiscal (SICONFI)":
        col1, col2, col3, col4 = st.columns([2, 1, 2, 1.2])
        with col1:
            if is_admin:
                mun_nome = st.selectbox("Município", list(MUNICIPIOS.keys()), index=0)
                mun_ibge = MUNICIPIOS[mun_nome]["ibge"]
            else:
                mun_nome = user["municipio_nome"]
                mun_ibge = user["municipio_ibge"]
                st.text_input("Município", value=mun_nome, disabled=True)
        with col2:
            ano = st.selectbox("Exercício", [2026, 2025, 2024, 2023], index=0)
        with col3:
            bimestre = st.selectbox(
                "Competência (RREO)",
                options=[1, 2, 3, 4, 5, 6],
                index=4,
                format_func=lambda b: BIMESTRES_LABEL[b],
            )
        with col4:
            st.write("")
            st.write("")
            carregar = st.button("🔄 Atualizar dados", type="primary", use_container_width=True)

        if carregar:
            with st.spinner(f"Buscando dados oficiais de {mun_nome} no SICONFI..."):
                quad = 1 if bimestre <= 2 else (2 if bimestre <= 4 else 3)
                df_rreo = buscar_rreo(mun_ibge, ano, bimestre)
                df_rgf_e = buscar_rgf(mun_ibge, ano, quad, "E")
                df_rgf_l = buscar_rgf(mun_ibge, ano, quad, "L")
                ipca_12m = buscar_ipca_12m()
                st.session_state["vs_con_data"] = {
                    "mun_nome": mun_nome,
                    "ano": ano,
                    "bimestre": bimestre,
                    "df_rreo": df_rreo,
                    "df_rgf_e": df_rgf_e,
                    "df_rgf_l": df_rgf_l,
                    "ipca_12m": ipca_12m,
                }

        pack = st.session_state.get("vs_con_data")
        if not pack:
            st.markdown(
                """
                <div class="vs-topbar">
                  <h1>VS Con — Inteligência Contábil e Gestão Fiscal</h1>
                  <p>VS Santana Contabilidade LTDA • Selecione o município, o exercício e a competência acima e clique em <b>Atualizar dados</b>.</p>
                </div>
                """,
                unsafe_allow_html=True,
            )
            return

        df_rreo = pack["df_rreo"]
        df_rgf_e = pack["df_rgf_e"]
        df_rgf_l = pack["df_rgf_l"]
        res = extrair_rreo_resumo(df_rreo)
        ipca = pack["ipca_12m"]
        taxa_proj = regra_ipca_confiatta(ipca)

        st.markdown(
            f"""
            <div class="vs-topbar">
              <h1>VS CON • {pack['mun_nome']} · RREO {BIMESTRES_LABEL[pack['bimestre']]} / {pack['ano']}</h1>
              <p>Resultados Fiscais, Orçamentários e Financeiros • Fonte: SICONFI / STN (Pressione Ctrl + P para imprimir em PDF)</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # Tabela 1: Acumulado no Exercício
        st.markdown(f'<div class="vs-section-title">Resultados Fiscais e Orçamentários — Acumulado ({pack["bimestre"]*2:02d} meses • R$)</div>', unsafe_allow_html=True)
        tabela_acum = f"""
        <table class="vs-table">
          <thead>
            <tr><th>Indicador</th><th class="vs-num">Valor (R$)</th><th>Situação</th></tr>
          </thead>
          <tbody>
            <tr><td>Receita prevista anual atualizada</td><td class="vs-num">{brl(res['rec_prev'])}</td><td><span class="vs-badge vs-azul">Informativo</span></td></tr>
            <tr><td>Receita realizada (acumulada)</td><td class="vs-num">{brl(res['rec_acum'])}</td><td><span class="vs-badge vs-azul">Informativo</span></td></tr>
            <tr><td>Despesa empenhada (acumulada)</td><td class="vs-num">{brl(res['desp_acum'])}</td><td><span class="vs-badge vs-azul">Informativo</span></td></tr>
            <tr><td>Resultado orçamentário por empenho</td><td class="vs-num">{brl(res['res_orc_acum'])}</td><td>{badge_resultado(res['res_orc_acum'])}</td></tr>
            <tr><td>Primário sem RPPS • acima da linha</td><td class="vs-num">{brl(res['prim_acima_acum'])}</td><td>{badge_resultado(res['prim_acima_acum'])}</td></tr>
            <tr><td>Nominal sem RPPS • acima da linha</td><td class="vs-num">{brl(res['nom_acima_acum'])}</td><td>{badge_resultado(res['nom_acima_acum'])}</td></tr>
            <tr><td>Primário sem RPPS • abaixo da linha</td><td class="vs-num">{brl(res['prim_abaixo_acum'])}</td><td>{badge_resultado(res['prim_abaixo_acum'])}</td></tr>
            <tr><td>Nominal sem RPPS • abaixo da linha</td><td class="vs-num">{brl(res['nom_abaixo_acum'])}</td><td>{badge_resultado(res['nom_abaixo_acum'])}</td></tr>
          </tbody>
        </table>
        """
        st.markdown(tabela_acum, unsafe_allow_html=True)

        # Tabela 2: Bimestre Isolado
        st.markdown(f'<div class="vs-section-title">Execução no Bimestre Isolado — {BIMESTRES_LABEL[pack["bimestre"]]} (R$)</div>', unsafe_allow_html=True)
        tabela_bim = f"""
        <table class="vs-table">
          <thead>
            <tr><th>Indicador</th><th class="vs-num">Valor (R$)</th><th>Situação</th></tr>
          </thead>
          <tbody>
            <tr><td>Receita realizada no bimestre</td><td class="vs-num">{brl(res['rec_bim'])}</td><td><span class="vs-badge vs-azul">Informativo</span></td></tr>
            <tr><td>Despesa empenhada no bimestre</td><td class="vs-num">{brl(res['desp_bim'])}</td><td><span class="vs-badge vs-azul">Informativo</span></td></tr>
            <tr><td>Resultado orçamentário no bimestre</td><td class="vs-num">{brl(res['res_orc_bim'])}</td><td>{badge_resultado(res['res_orc_bim'])}</td></tr>
          </tbody>
        </table>
        """
        st.markdown(tabela_bim, unsafe_allow_html=True)

        # Tabela 3: Parâmetro de Projeção IPCA (Metodologia Confiatta)
        st.markdown('<div class="vs-section-title">Parâmetro Gerencial de Projeção (IPCA / BCB Série 13522)</div>', unsafe_allow_html=True)
        st.markdown(
            f"""
            <table class="vs-table">
              <thead>
                <tr><th>IPCA acumulado 12m (BCB)</th><th class="vs-num">Correção Aplicável</th><th>Regra</th></tr>
              </thead>
              <tbody>
                <tr>
                  <td>{f'{ipca:.2f}%'.replace('.', ',') if ipca is not None else '—'}</td>
                  <td class="vs-num">{f'{taxa_proj:.2f}%'.replace('.', ',') if taxa_proj is not None else '—'}</td>
                  <td>Piso 1,5% • Meta 3,0% • Teto 4,5%</td>
                </tr>
              </tbody>
            </table>
            """,
            unsafe_allow_html=True,
        )

        st.download_button(
            label="📥 Baixar Base Bruta Completa SICONFI (.xlsx)",
            data=gerar_excel_bytes(df_rreo, df_rgf_e, df_rgf_l),
            file_name=f"VS_Con_{pack['mun_nome'].replace(' ', '_')}_{pack['ano']}_B{pack['bimestre']}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        with st.expander("🔎 Ver tabelas brutas retornadas pelo SICONFI (RREO / RGF)"):
            t1, t2, t3 = st.tabs(["RREO", "RGF Executivo", "RGF Legislativo"])
            with t1:
                st.dataframe(df_rreo, use_container_width=True)
            with t2:
                st.dataframe(df_rgf_e, use_container_width=True)
            with t3:
                st.dataframe(df_rgf_l, use_container_width=True)

    elif menu == "👥 Gestão de Usuários" and is_admin:
        st.subheader("Criar novo usuário externo")
        with st.form("form_novo_usuario", clear_on_submit=True):
            c1, c2 = st.columns(2)
            with c1:
                novo_nome = st.text_input("Nome completo / Órgão")
                novo_login = st.text_input("Login de acesso")
            with c2:
                nova_senha = st.text_input("Senha inicial", type="password")
                mun_escolhido = st.selectbox("Município permitido", list(MUNICIPIOS.keys()))
            if st.form_submit_button("Cadastrar usuário externo", type="primary"):
                ok, msg = criar_usuario_externo(
                    novo_login, novo_nome, nova_senha, mun_escolhido, MUNICIPIOS[mun_escolhido]["ibge"]
                )
                if ok:
                    st.success(msg)
                else:
                    st.error(msg)
        st.divider()
        st.dataframe(listar_usuarios().drop(columns=["id"], errors="ignore"), use_container_width=True)

    elif menu == "🔐 Minha Senha":
        st.subheader("Alterar minha senha de acesso")
        with st.form("form_senha"):
            s1 = st.text_input("Nova senha", type="password")
            s2 = st.text_input("Confirmar nova senha", type="password")
            if st.form_submit_button("Atualizar senha", type="primary"):
                if len(s1) < 6:
                    st.error("A senha deve ter pelo menos 6 caracteres.")
                elif s1 != s2:
                    st.error("As senhas não coincidem.")
                else:
                    alterar_senha(user["id"], s1)
                    st.success("Senha atualizada com sucesso!")


if __name__ == "__main__":
    main()
