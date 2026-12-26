"""
VS Con Web — Plataforma de Inteligência Contábil e Gestão Fiscal Municipal
VS Santana Contabilidade LTDA — v7.0 (Executive SaaS UI)
Fontes integradas: SICONFI (STN — RREO/RGF) + API Pública TCE-SP (Despesas/Receitas)
"""

from __future__ import annotations

import hashlib
import hmac
import io
import os
import sqlite3
import xml.etree.ElementTree as ET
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
    page_title="VS Con — Inteligência Contábil e Gestão Fiscal",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "vs_con.db"
LOGO_CANDIDATES = [
    BASE_DIR / "Logo nova VS.JPG",
    BASE_DIR / "Logo nova VSJPG",
    BASE_DIR / "logo.png",
    BASE_DIR / "logo.jpg",
]

SICONFI_BASE = "https://apidatalake.tesouro.gov.br/ords/siconfi/tt"
TCESP_API_BASE = "https://transparencia.tce.sp.gov.br/api/json"
HEADERS = {"User-Agent": "Mozilla/5.0 VS-Con-Web/7.0"}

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

MAPA_COLUNAS_TCE = {
    "orgao": "Órgão",
    "mes": "Mês",
    "evento": "Evento",
    "nr_empenho": "Nº Empenho",
    "id_fornecedor": "CPF/CNPJ",
    "nm_fornecedor": "Fornecedor / Credor",
    "dt_emissao_despesa": "Data Emissão",
    "vl_despesa": "Valor (R$)",
    "competencia": "Competência",
    "ds_fonte_recurso": "Fonte de Recurso",
    "ds_cd_aplicacao_fixo": "Cód. Aplicação",
    "ds_modalidade_lic": "Modalidade",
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


def pct(valor: Optional[float]) -> str:
    if valor is None:
        return "—"
    return f"{valor:,.2f}%".replace(",", "X").replace(".", ",").replace("X", ".")


def selo(texto: str, cor: str) -> str:
    return f'<span class="vs-selo vs-{cor}">{texto}</span>'


def selo_resultado(valor: Optional[float]) -> str:
    if valor is None:
        return selo("Aguardando dados", "cinza")
    if valor > 0:
        return selo("Superávit", "verde")
    if valor < 0:
        return selo("Déficit", "vermelho")
    return selo("Equilibrado", "azul")


def formatar_tabela_tce(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    out = df.drop(columns=["valor_num"], errors="ignore").copy()
    if "vl_despesa" in out.columns:
        nums = pd.to_numeric(
            out["vl_despesa"].astype(str).str.replace(".", "", regex=False).str.replace(",", ".", regex=False),
            errors="coerce",
        )
        out["vl_despesa"] = nums.apply(lambda v: f"R$ {brl(v)}" if pd.notna(v) else "—")
    out = out.rename(columns={k: v for k, v in MAPA_COLUNAS_TCE.items() if k in out.columns})
    return out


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
            SELECT id, username AS Usuário, nome AS Nome,
                   CASE WHEN perfil = 'admin' THEN 'Administrador' ELSE 'Usuário Externo' END AS Perfil,
                   municipio_nome AS Município, municipio_ibge AS "Código IBGE",
                   CASE WHEN ativo = 1 THEN 'Ativo' ELSE 'Inativo' END AS Situação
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
        return True, f"Usuário '{username}' cadastrado com acesso exclusivo a {municipio_nome}."
    except sqlite3.IntegrityError:
        return False, f"O usuário '{username}' já está cadastrado."


def alterar_senha(user_id: int, nova_senha: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE usuarios SET senha_hash = ? WHERE id = ?",
            (hash_password(nova_senha), user_id),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Coleta SICONFI (RREO / RGF) + TCE-SP (API REST Mensal) + IPCA (BCB)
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
def buscar_rreo(ibge: str, ano: int, bimestre: int) -> pd.DataFrame:
    try:
        r = requests.get(
            f"{SICONFI_BASE}/rreo",
            params={"an_exercicio": ano, "nr_periodo": bimestre, "co_tipo_demonstrativo": "RREO", "id_ente": ibge},
            headers=HEADERS,
            timeout=30,
        )
        if r.status_code == 200:
            return pd.DataFrame(r.json().get("items", []))
    except Exception:
        pass
    return pd.DataFrame()


@st.cache_data(ttl=3600, show_spinner=False)
def buscar_rgf(ibge: str, ano: int, quadrimestre: int, poder: str = "E") -> pd.DataFrame:
    try:
        r = requests.get(
            f"{SICONFI_BASE}/rgf",
            params={
                "an_exercicio": ano,
                "in_periodicidade": "Q",
                "nr_periodo": quadrimestre,
                "co_tipo_demonstrativo": "RGF",
                "co_poder": poder,
                "id_ente": ibge,
            },
            headers=HEADERS,
            timeout=30,
        )
        if r.status_code == 200:
            return pd.DataFrame(r.json().get("items", []))
    except Exception:
        pass
    return pd.DataFrame()


@st.cache_data(ttl=3600, show_spinner=False)
def buscar_tcesp_periodo(slug: str, ano: int, mes_fim: int) -> dict[str, pd.DataFrame]:
    resultado: dict[str, pd.DataFrame] = {"despesas": pd.DataFrame(), "receitas": pd.DataFrame()}
    for tipo in ("despesas", "receitas"):
        partes = []
        for m in range(1, mes_fim + 1):
            url = f"{TCESP_API_BASE}/{tipo}/{slug}/{ano}/{m}"
            try:
                r = requests.get(url, headers=HEADERS, timeout=18)
                if r.status_code == 200:
                    dados = r.json()
                    if isinstance(dados, list) and dados:
                        df_m = pd.DataFrame(dados)
                        df_m["competencia"] = f"{m:02d}/{ano}"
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


@st.cache_data(ttl=3600, show_spinner=False)
def buscar_ipca_12m() -> Optional[float]:
    try:
        r = requests.get(
            "https://api.bcb.gov.br/dados/serie/bcdata.sgs.13522/dados/ultimos/1?formato=json",
            timeout=15,
        )
        if r.status_code == 200 and r.json():
            return float(r.json()[-1]["valor"])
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


def filtrar_despesas_tcesp(df_desp: pd.DataFrame, termos: list[str]) -> pd.DataFrame:
    if df_desp.empty:
        return pd.DataFrame()
    col_texto = [c for c in df_desp.columns if c not in ("valor_num", "vl_despesa")]
    if not col_texto:
        return pd.DataFrame()
    blob = df_desp[col_texto].astype(str).agg(" | ".join, axis=1).str.lower()
    mask = False
    for t in termos:
        mask = mask | blob.str.contains(t.lower(), na=False)
    return df_desp[mask].copy()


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
    vals = pd.to_numeric(sub["valor"], errors="coerce").dropna()
    return float(vals.iloc[0]) if not vals.empty else None


def extrair_todos_indicadores(df_rreo: pd.DataFrame, df_rgf_e: pd.DataFrame, df_rgf_l: pd.DataFrame) -> dict:
    rec_prev = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS RECEITAS", "PREVISÃO ATUALIZADA")
    rec_bim = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS RECEITAS", "No Bimestre")
    rec_acum = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS RECEITAS", "Até o Bimestre")
    desp_bim = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS DESPESAS", "DESPESAS EMPENHADAS NO BIMESTRE")
    desp_acum = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS DESPESAS", "DESPESAS EMPENHADAS ATÉ O BIMESTRE")
    desp_pagas_acum = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS DESPESAS", "DESPESAS PAGAS ATÉ O BIMESTRE")

    ensino_pct = extrair_valor(df_rreo, "Anexo 08", "MÍNIMO ANUAL DE 25%", "PERCENTUAL")
    if ensino_pct is None:
        ensino_pct = extrair_valor(df_rreo, "Anexo 08", "APLICAÇÃO EM MDE", "PERCENTUAL")
    fundeb_70 = extrair_valor(df_rreo, "Anexo 08", "70%", "PERCENTUAL")
    fundeb_total = extrair_valor(df_rreo, "Anexo 08", "TOTAL DAS DESPESAS COM FUNDEB", "Até o Bimestre")
    eti_pct = extrair_valor(df_rreo, "Anexo 08", "Tempo Integral", "PERCENTUAL")

    saude_pct = extrair_valor(df_rreo, "Anexo 12", "PERCENTUAL DE APLICAÇÃO EM AÇÕES E SERVIÇOS PÚBLICOS DE SAÚDE", "")
    if saude_pct is None:
        saude_pct = extrair_valor(df_rreo, "Anexo 12", "15%", "")

    pessoal_exec = extrair_valor(df_rgf_e, "Anexo 01", "DESPESA TOTAL COM PESSOAL - DTP", "% sobre a RCL Ajustada")
    pessoal_leg = extrair_valor(df_rgf_l, "Anexo 01", "DESPESA TOTAL COM PESSOAL - DTP", "% sobre a RCL Ajustada")
    pessoal_cons = (pessoal_exec + pessoal_leg) if (pessoal_exec is not None and pessoal_leg is not None) else None

    rp_proc = extrair_valor(df_rreo, "Anexo 07", "TOTAL", "RESTOS A PAGAR PROCESSADOS")
    rp_nao_proc = extrair_valor(df_rreo, "Anexo 07", "TOTAL", "RESTOS A PAGAR NÃO PROCESSADOS")

    res_orc_acum = (rec_acum - desp_acum) if (rec_acum is not None and desp_acum is not None) else None
    res_fin_exec = (rec_acum - desp_pagas_acum) if (rec_acum is not None and desp_pagas_acum is not None) else res_orc_acum

    return {
        "rec_prev": rec_prev,
        "rec_bim": rec_bim,
        "rec_acum": rec_acum,
        "desp_bim": desp_bim,
        "desp_acum": desp_acum,
        "desp_pagas_acum": desp_pagas_acum,
        "res_orc_bim": (rec_bim - desp_bim) if (rec_bim is not None and desp_bim is not None) else None,
        "res_orc_acum": res_orc_acum,
        "res_fin_exec": res_fin_exec,
        "prim_acima_acum": extrair_valor(df_rreo, "Anexo 06", "RESULTADO PRIMÁRIO - Acima da Linha", "Até o Bimestre"),
        "nom_acima_acum": extrair_valor(df_rreo, "Anexo 06", "RESULTADO NOMINAL - Acima da Linha", "Até o Bimestre"),
        "prim_abaixo_acum": extrair_valor(df_rreo, "Anexo 06", "RESULTADO PRIMÁRIO - Abaixo da Linha", "Até o Bimestre"),
        "nom_abaixo_acum": extrair_valor(df_rreo, "Anexo 06", "RESULTADO NOMINAL - Abaixo da Linha", "Até o Bimestre"),
        "saude_pct": saude_pct,
        "ensino_pct": ensino_pct,
        "fundeb_70": fundeb_70,
        "fundeb_total": fundeb_total,
        "eti_pct": eti_pct,
        "pessoal_exec": pessoal_exec,
        "pessoal_leg": pessoal_leg,
        "pessoal_cons": pessoal_cons,
        "rp_proc": rp_proc,
        "rp_nao_proc": rp_nao_proc,
    }


def ler_xml_audesp(conteudo_bytes: bytes, nome_arquivo: str) -> pd.DataFrame:
    linhas = []
    try:
        root = ET.fromstring(conteudo_bytes)
        for elem in root.iter():
            tag = elem.tag.split("}")[-1]
            filhos = list(elem)
            if filhos and any(f.text and f.text.strip() for f in filhos):
                registro = {"arquivo": nome_arquivo, "bloco": tag}
                tem_valor = False
                for f in filhos:
                    ftag = f.tag.split("}")[-1]
                    ftext = (f.text or "").strip()
                    if ftext:
                        registro[ftag] = ftext
                        tem_valor = True
                if tem_valor and len(registro) >= 3:
                    linhas.append(registro)
    except Exception as e:
        st.error(f"Erro ao interpretar o arquivo XML '{nome_arquivo}': {e}")
    return pd.DataFrame(linhas)


def gerar_excel_bytes(pack: dict) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for nome, df in (
            ("SICONFI_RREO", pack["df_rreo"]),
            ("SICONFI_RGF_Executivo", pack["df_rgf_e"]),
            ("SICONFI_RGF_Legislativo", pack["df_rgf_l"]),
            ("TCESP_Despesas", pack["tcesp"]["despesas"]),
            ("TCESP_Receitas", pack["tcesp"]["receitas"]),
        ):
            if not df.empty:
                df.to_excel(writer, sheet_name=nome, index=False)
    buf.seek(0)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Design System SaaS Executivo (v7.0 — VS Santana Contabilidade)
# ---------------------------------------------------------------------------
st.markdown(
    """
    <style>
      @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

      html, body, [class*="css"] {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
      }

      /* Remove topo e rodapé padrão do Streamlit para cara de SaaS próprio */
      #MainMenu, footer, [data-testid="stToolbar"] { visibility: hidden; height: 0; }
      header[data-testid="stHeader"] { background: transparent; height: 0.5rem; }

      .block-container {
        padding-top: 1.4rem !important;
        padding-bottom: 2.5rem !important;
        max-width: 1420px;
      }

      .stApp {
        background: #F1F5F9;
      }

      /* Barra lateral azul-marinho profunda */
      [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #0B1F3A 0%, #102A4C 100%) !important;
        border-right: 1px solid #1E3A5F;
      }
      [data-testid="stSidebar"] * {
        color: #E2E8F0 !important;
      }
      [data-testid="stSidebar"] [data-testid="stImage"] {
        background: #FFFFFF;
        padding: 12px 14px;
        border-radius: 12px;
        box-shadow: 0 4px 12px rgba(0,0,0,0.22);
        margin-bottom: 10px;
      }
      [data-testid="stSidebar"] hr {
        border-color: rgba(255,255,255,0.14) !important;
      }
      [data-testid="stSidebar"] .stButton > button {
        background: rgba(255,255,255,0.10) !important;
        border: 1px solid rgba(255,255,255,0.22) !important;
        color: #FFFFFF !important;
        border-radius: 8px !important;
        font-weight: 600 !important;
      }
      [data-testid="stSidebar"] .stButton > button:hover {
        background: rgba(255,255,255,0.20) !important;
        border-color: rgba(255,255,255,0.38) !important;
      }

      /* Botões primários na cor institucional (substitui o vermelho padrão) */
      div.stButton > button[kind="primary"],
      div.stFormSubmitButton > button[kind="primary"] {
        background: linear-gradient(135deg, #1B365D 0%, #264D82 100%) !important;
        color: #FFFFFF !important;
        border: none !important;
        border-radius: 8px !important;
        font-weight: 600 !important;
        letter-spacing: 0.01em;
        box-shadow: 0 4px 12px rgba(27, 54, 93, 0.25) !important;
        transition: all 0.15s ease !important;
      }
      div.stButton > button[kind="primary"]:hover,
      div.stFormSubmitButton > button[kind="primary"]:hover {
        background: linear-gradient(135deg, #0F2544 0%, #1B365D 100%) !important;
        transform: translateY(-1px);
      }

      /* Cartão de filtros */
      .vs-filtros-label {
        font-size: 11px;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: #64748B;
        font-weight: 700;
        margin-bottom: 4px;
      }

      /* Cabeçalho Executivo */
      .vs-cabecalho {
        background: linear-gradient(125deg, #0B1F3A 0%, #1B365D 60%, #264D82 100%);
        color: #FFFFFF;
        padding: 20px 26px;
        border-radius: 14px;
        margin-bottom: 18px;
        box-shadow: 0 8px 24px rgba(11, 31, 58, 0.16);
        display: flex;
        justify-content: space-between;
        align-items: center;
      }
      .vs-cabecalho h1 {
        margin: 0; font-size: 21px; font-weight: 700; letter-spacing: -0.02em; color: #FFFFFF;
      }
      .vs-cabecalho p {
        margin: 4px 0 0; font-size: 12.5px; color: #CBD5E1; font-weight: 400;
      }
      .vs-tag-topo {
        background: rgba(255, 255, 255, 0.14);
        border: 1px solid rgba(255, 255, 255, 0.25);
        padding: 6px 14px;
        border-radius: 999px;
        font-size: 11.5px;
        font-weight: 600;
        color: #F8FAFC;
        white-space: nowrap;
      }

      /* Cartões KPI */
      .vs-card-kpi {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-left: 5px solid #1B365D;
        border-radius: 12px;
        padding: 18px 22px;
        box-shadow: 0 3px 10px rgba(15, 23, 42, 0.04);
      }
      .vs-card-kpi.destaque-verde { border-left-color: #15803D; }
      .vs-card-kpi.destaque-azul { border-left-color: #0369A1; }
      .vs-card-kpi .rotulo {
        font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em;
        color: #64748B; font-weight: 700;
      }
      .vs-card-kpi .valor {
        font-size: 26px; font-weight: 800; color: #0B1F3A;
        margin-top: 6px; font-variant-numeric: tabular-nums; letter-spacing: -0.02em;
      }
      .vs-card-kpi .sub {
        font-size: 12px; color: #64748B; margin-top: 4px;
      }

      /* Títulos de seção */
      .vs-titulo-secao {
        font-size: 13px; font-weight: 700; color: #0B1F3A;
        text-transform: uppercase; letter-spacing: 0.05em;
        border-left: 4px solid #1B365D;
        padding: 4px 0 4px 10px;
        margin: 22px 0 10px 0;
      }

      /* Tabelas executivas */
      .vs-tabela {
        width: 100%; border-collapse: separate; border-spacing: 0;
        font-size: 13.5px; margin-bottom: 16px;
        background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; overflow: hidden;
        box-shadow: 0 2px 6px rgba(15, 23, 42, 0.03);
      }
      .vs-tabela th {
        background: #F8FAFC; color: #0B1F3A; text-align: left; padding: 12px 16px;
        font-weight: 700; font-size: 11.5px; text-transform: uppercase; letter-spacing: 0.04em;
        border-bottom: 1px solid #CBD5E1;
      }
      .vs-tabela td {
        padding: 11px 16px; border-bottom: 1px solid #F1F5F9; color: #1E293B;
      }
      .vs-tabela tbody tr:nth-child(even) { background-color: #FAFBFD; }
      .vs-tabela tbody tr:hover { background-color: #F1F5F9; }
      .vs-tabela tbody tr:last-child td { border-bottom: none; }
      .vs-num { text-align: right; font-variant-numeric: tabular-nums; font-weight: 600; color: #0B1F3A; }

      /* Selos de status */
      .vs-selo {
        display: inline-block; padding: 4px 11px; border-radius: 999px;
        font-size: 11.5px; font-weight: 600;
      }
      .vs-verde { background: #DCFCE7; color: #166534; }
      .vs-vermelho { background: #FEE2E2; color: #991B1B; }
      .vs-amarelo { background: #FEF9C3; color: #854D0E; }
      .vs-azul { background: #DBEAFE; color: #1E40AF; }
      .vs-cinza { background: #F1F5F9; color: #475569; }

      /* Abas em estilo SaaS pill */
      [data-baseweb="tab-list"] {
        gap: 6px;
        background: #FFFFFF;
        padding: 6px;
        border-radius: 10px;
        border: 1px solid #E2E8F0;
        box-shadow: 0 2px 6px rgba(15, 23, 42, 0.03);
      }
      [data-baseweb="tab"] {
        border-radius: 7px;
        padding: 8px 16px;
        font-weight: 600;
        font-size: 13px;
        color: #475569;
      }
      [data-baseweb="tab"][aria-selected="true"] {
        background: #1B365D !important;
        color: #FFFFFF !important;
      }
      [data-baseweb="tab-highlight"] { display: none !important; }

      .vs-rodape {
        margin-top: 30px; padding-top: 12px; border-top: 1px solid #CBD5E1;
        font-size: 11.5px; color: #64748B; text-align: center;
      }

      @media print {
        .stApp { background: #FFFFFF !important; }
        [data-testid="stSidebar"], .stButton, .stSelectbox, .stDownloadButton, [data-baseweb="tab-list"] {
          display: none !important;
        }
        .vs-cabecalho { box-shadow: none !important; }
      }
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Helpers HTML de Relatórios
# ---------------------------------------------------------------------------
def status_min(val: Optional[float], minimo: float) -> str:
    if val is None:
        return selo("Aguardando envio SICONFI", "cinza")
    return selo("Acima do mínimo", "verde") if val >= minimo else selo("Abaixo do mínimo", "vermelho")


def status_lrf(val: Optional[float], alerta: float, prudencial: float, maximo: float) -> str:
    if val is None:
        return selo("Aguardando envio SICONFI", "cinza")
    if val >= maximo:
        return selo("Acima do limite máximo", "vermelho")
    if val >= prudencial:
        return selo("Acima do prudencial", "vermelho")
    if val >= alerta:
        return selo("Em alerta", "amarelo")
    return selo("Abaixo do alerta", "verde")


def html_resultados(ind: dict, bimestre: int) -> str:
    return f"""
    <div class="vs-titulo-secao">Resultados Fiscais e Orçamentários — Acumulado ({bimestre*2:02d} meses • R$)</div>
    <table class="vs-tabela">
      <thead><tr><th>Indicador</th><th class="vs-num">Valor (R$)</th><th>Situação</th></tr></thead>
      <tbody>
        <tr><td>Receita prevista anual atualizada</td><td class="vs-num">{brl(ind['rec_prev'])}</td><td>{selo('Informativo', 'azul')}</td></tr>
        <tr><td>Receita realizada (acumulada)</td><td class="vs-num">{brl(ind['rec_acum'])}</td><td>{selo('Informativo', 'azul')}</td></tr>
        <tr><td>Despesa empenhada (acumulada)</td><td class="vs-num">{brl(ind['desp_acum'])}</td><td>{selo('Informativo', 'azul')}</td></tr>
        <tr><td>Despesa paga (acumulada)</td><td class="vs-num">{brl(ind['desp_pagas_acum'])}</td><td>{selo('Informativo', 'azul')}</td></tr>
        <tr><td><strong>Resultado orçamentário acumulado (por empenho)</strong></td><td class="vs-num"><strong>{brl(ind['res_orc_acum'])}</strong></td><td>{selo_resultado(ind['res_orc_acum'])}</td></tr>
        <tr><td><strong>Resultado financeiro da execução (receita − paga)</strong></td><td class="vs-num"><strong>{brl(ind['res_fin_exec'])}</strong></td><td>{selo_resultado(ind['res_fin_exec'])}</td></tr>
        <tr><td>Resultado primário sem RPPS • acima da linha</td><td class="vs-num">{brl(ind['prim_acima_acum'])}</td><td>{selo_resultado(ind['prim_acima_acum'])}</td></tr>
        <tr><td>Resultado nominal sem RPPS • acima da linha</td><td class="vs-num">{brl(ind['nom_acima_acum'])}</td><td>{selo_resultado(ind['nom_acima_acum'])}</td></tr>
        <tr><td>Resultado primário sem RPPS • abaixo da linha</td><td class="vs-num">{brl(ind['prim_abaixo_acum'])}</td><td>{selo_resultado(ind['prim_abaixo_acum'])}</td></tr>
        <tr><td>Resultado nominal sem RPPS • abaixo da linha</td><td class="vs-num">{brl(ind['nom_abaixo_acum'])}</td><td>{selo_resultado(ind['nom_abaixo_acum'])}</td></tr>
      </tbody>
    </table>
    <div class="vs-titulo-secao">Execução no Bimestre Isolado — {BIMESTRES_LABEL[bimestre]} (R$)</div>
    <table class="vs-tabela">
      <thead><tr><th>Indicador</th><th class="vs-num">Valor (R$)</th><th>Situação</th></tr></thead>
      <tbody>
        <tr><td>Receita realizada no bimestre</td><td class="vs-num">{brl(ind['rec_bim'])}</td><td>{selo('Informativo', 'azul')}</td></tr>
        <tr><td>Despesa empenhada no bimestre</td><td class="vs-num">{brl(ind['desp_bim'])}</td><td>{selo('Informativo', 'azul')}</td></tr>
        <tr><td>Resultado orçamentário no bimestre</td><td class="vs-num">{brl(ind['res_orc_bim'])}</td><td>{selo_resultado(ind['res_orc_bim'])}</td></tr>
      </tbody>
    </table>
    """


def html_saude(ind: dict, tot_tce_saude: float) -> str:
    return f"""
    <div class="vs-titulo-secao">Relatório Individual — Aplicação Constitucional em Saúde (ASPS)</div>
    <table class="vs-tabela">
      <thead><tr><th>Indicador</th><th class="vs-num">Parâmetro Legal</th><th class="vs-num">Apurado</th><th>Situação</th></tr></thead>
      <tbody>
        <tr><td>Percentual ASPS (SICONFI — RREO Anexo 12)</td><td class="vs-num">Mínimo 15,00%</td><td class="vs-num">{pct(ind['saude_pct'])}</td><td>{status_min(ind['saude_pct'], 15.0)}</td></tr>
        <tr><td>Despesas identificadas no TCE-SP (Saúde)</td><td class="vs-num">Conferência</td><td class="vs-num">R$ {brl(tot_tce_saude)}</td><td>{selo('Integrado TCE-SP', 'azul') if tot_tce_saude > 0 else selo('Sem retorno TCE', 'cinza')}</td></tr>
      </tbody>
    </table>
    """


def html_educacao(ind: dict, tot_tce_ensino: float) -> str:
    return f"""
    <div class="vs-titulo-secao">Relatório Individual — Educação (MDE) e Escola em Tempo Integral</div>
    <table class="vs-tabela">
      <thead><tr><th>Indicador</th><th class="vs-num">Parâmetro Legal</th><th class="vs-num">Apurado</th><th>Situação</th></tr></thead>
      <tbody>
        <tr><td>Ensino / MDE (SICONFI — RREO Anexo 08)</td><td class="vs-num">Mínimo 25,00%</td><td class="vs-num">{pct(ind['ensino_pct'])}</td><td>{status_min(ind['ensino_pct'], 25.0)}</td></tr>
        <tr><td>ETI — Escola em Tempo Integral</td><td class="vs-num">Mínimo 4,00% (a partir de 2026)</td><td class="vs-num">{pct(ind['eti_pct'])}</td><td>{status_min(ind['eti_pct'], 4.0)}</td></tr>
        <tr><td>Despesas identificadas no TCE-SP (Educação / Ensino)</td><td class="vs-num">Conferência</td><td class="vs-num">R$ {brl(tot_tce_ensino)}</td><td>{selo('Integrado TCE-SP', 'azul') if tot_tce_ensino > 0 else selo('Sem retorno TCE', 'cinza')}</td></tr>
      </tbody>
    </table>
    """


def html_fundeb(ind: dict, tot_tce_fundeb: float) -> str:
    return f"""
    <div class="vs-titulo-secao">Relatório Individual — FUNDEB</div>
    <table class="vs-tabela">
      <thead><tr><th>Indicador</th><th class="vs-num">Parâmetro Legal</th><th class="vs-num">Apurado</th><th>Situação</th></tr></thead>
      <tbody>
        <tr><td>FUNDEB — Remuneração dos Profissionais</td><td class="vs-num">Mínimo 70,00%</td><td class="vs-num">{pct(ind['fundeb_70'])}</td><td>{status_min(ind['fundeb_70'], 70.0)}</td></tr>
        <tr><td>FUNDEB — Despesa Total Acumulada</td><td class="vs-num">Mínimo 90,00% (anual)</td><td class="vs-num">{brl(ind['fundeb_total'])}</td><td>{selo('Acompanhar', 'azul') if ind['fundeb_total'] is not None else selo('Aguardando envio SICONFI', 'cinza')}</td></tr>
        <tr><td>Despesas identificadas no TCE-SP (FUNDEB)</td><td class="vs-num">Conferência</td><td class="vs-num">R$ {brl(tot_tce_fundeb)}</td><td>{selo('Integrado TCE-SP', 'azul') if tot_tce_fundeb > 0 else selo('Sem retorno TCE', 'cinza')}</td></tr>
      </tbody>
    </table>
    """


def html_pessoal(ind: dict, tot_tce_pessoal: float) -> str:
    return f"""
    <div class="vs-titulo-secao">Relatório Individual — Despesa Total com Pessoal (LRF)</div>
    <table class="vs-tabela">
      <thead><tr><th>Poder / Esfera</th><th class="vs-num">Alerta / Prudencial / Máximo</th><th class="vs-num">Apurado</th><th>Situação</th></tr></thead>
      <tbody>
        <tr><td>Poder Executivo (RGF Anexo 01)</td><td class="vs-num">48,60% / 51,30% / 54,00%</td><td class="vs-num">{pct(ind['pessoal_exec'])}</td><td>{status_lrf(ind['pessoal_exec'], 48.6, 51.3, 54.0)}</td></tr>
        <tr><td>Poder Legislativo (RGF Anexo 01)</td><td class="vs-num">5,40% / 5,70% / 6,00%</td><td class="vs-num">{pct(ind['pessoal_leg'])}</td><td>{status_lrf(ind['pessoal_leg'], 5.4, 5.7, 6.0)}</td></tr>
        <tr><td>Consolidado (Município)</td><td class="vs-num">54,00% / 57,00% / 60,00%</td><td class="vs-num">{pct(ind['pessoal_cons'])}</td><td>{status_lrf(ind['pessoal_cons'], 54.0, 57.0, 60.0)}</td></tr>
        <tr><td>Despesas identificadas no TCE-SP (Pessoal / Folha)</td><td class="vs-num">Conferência</td><td class="vs-num">R$ {brl(tot_tce_pessoal)}</td><td>{selo('Integrado TCE-SP', 'azul') if tot_tce_pessoal > 0 else selo('Sem retorno TCE', 'cinza')}</td></tr>
      </tbody>
    </table>
    """


# ---------------------------------------------------------------------------
# Tela de Login Executiva
# ---------------------------------------------------------------------------
def tela_login() -> None:
    logo_path = get_logo_path()
    _, col, _ = st.columns([1.2, 1.2, 1.2])
    with col:
        st.write("")
        st.write("")
        if logo_path:
            c1, c2, c3 = st.columns([1, 1.5, 1])
            with c2:
                st.image(str(logo_path), use_container_width=True)
        st.markdown(
            """
            <div class="vs-cabecalho" style="display:block; text-align:center;">
              <h1>VS Con — Acesso Seguro</h1>
              <p>VS Santana Contabilidade LTDA • Inteligência Contábil e Gestão Fiscal</p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        with st.form("form_login"):
            username = st.text_input("Usuário", placeholder="Digite seu usuário de acesso")
            password = st.text_input("Senha", type="password", placeholder="Digite sua senha")
            if st.form_submit_button("Entrar no sistema", use_container_width=True, type="primary"):
                user = autenticar(username, password)
                if user:
                    st.session_state["user"] = user
                    st.rerun()
                else:
                    st.error("Usuário ou senha inválidos, ou conta inativa.")
        st.caption("Acesso inicial administrativo: **`admin`** / **`admin123`**. Altere a senha após entrar.")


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
        st.markdown(f"### {user['nome']}")
        st.caption(f"Perfil: **{'Administrador' if is_admin else 'Usuário Externo'}**")
        st.divider()
        area_lateral = st.radio(
            "Menu Principal",
            ["Painel VS Con", "Administração"] if is_admin else ["Painel VS Con", "Alterar Senha"],
        )
        st.divider()
        if st.button("Encerrar sessão", use_container_width=True):
            del st.session_state["user"]
            st.rerun()

    # Área de Administração
    if area_lateral == "Administração" and is_admin:
        st.markdown(
            """
            <div class="vs-cabecalho">
              <div>
                <h1>Administração — Usuários e Segurança</h1>
                <p>VS Santana Contabilidade LTDA • Gestão de acessos municipais</p>
              </div>
              <div class="vs-tag-topo">Área Restrita</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        t_u, t_s = st.tabs(["Gestão de Usuários", "Alterar Minha Senha"])
        with t_u:
            with st.form("form_novo_usuario", clear_on_submit=True):
                c1, c2 = st.columns(2)
                with c1:
                    novo_nome = st.text_input("Nome completo ou órgão", placeholder="Ex: Secretaria de Finanças")
                    novo_login = st.text_input("Usuário de acesso", placeholder="Ex: aracoiaba.financas")
                with c2:
                    nova_senha = st.text_input("Senha inicial", type="password")
                    mun_escolhido = st.selectbox("Município autorizado", list(MUNICIPIOS.keys()))
                if st.form_submit_button("Cadastrar usuário externo", type="primary"):
                    ok, msg = criar_usuario_externo(
                        novo_login, novo_nome, nova_senha, mun_escolhido, MUNICIPIOS[mun_escolhido]["ibge"]
                    )
                    if ok:
                        st.success(msg)
                    else:
                        st.error(msg)
            st.dataframe(listar_usuarios().drop(columns=["id"], errors="ignore"), use_container_width=True)
        with t_s:
            with st.form("form_senha_admin"):
                s1 = st.text_input("Nova senha", type="password")
                s2 = st.text_input("Confirmar nova senha", type="password")
                if st.form_submit_button("Salvar nova senha", type="primary"):
                    if len(s1) >= 6 and s1 == s2:
                        alterar_senha(user["id"], s1)
                        st.success("Senha atualizada com sucesso.")
                    else:
                        st.error("As senhas devem coincidir e ter no mínimo 6 caracteres.")
        return

    if area_lateral == "Alterar Senha":
        with st.form("form_senha_ext"):
            s1 = st.text_input("Nova senha", type="password")
            s2 = st.text_input("Confirmar nova senha", type="password")
            if st.form_submit_button("Salvar nova senha", type="primary"):
                if len(s1) >= 6 and s1 == s2:
                    alterar_senha(user["id"], s1)
                    st.success("Senha atualizada com sucesso.")
                else:
                    st.error("As senhas devem coincidir e ter no mínimo 6 caracteres.")
        return

    # -----------------------------------------------------------------------
    # Cabeçalho Executivo + Barra de Filtros Globais
    # -----------------------------------------------------------------------
    st.markdown(
        """
        <div class="vs-cabecalho">
          <div>
            <h1>VS Con — Inteligência Contábil e Gestão Fiscal</h1>
            <p>VS Santana Contabilidade LTDA • Integração SICONFI (STN) e TCE-SP / Audesp</p>
          </div>
          <div class="vs-tag-topo">Edição Executiva v7.0</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    c1, c2, c3, c4 = st.columns([2, 1, 2, 1.5])
    with c1:
        if is_admin:
            mun_nome = st.selectbox("Município", list(MUNICIPIOS.keys()), index=0)
            mun_ibge = MUNICIPIOS[mun_nome]["ibge"]
            mun_slug = MUNICIPIOS[mun_nome]["slug"]
        else:
            mun_nome = user["municipio_nome"]
            mun_ibge = user["municipio_ibge"]
mun_slug = next((v["slug"] for v in MUNICIPIOS.values() if v["ibge"] == mun_ibge), "")
