"""
VS Con Web — Sistema de Inteligência Contábil e Gestão Fiscal Municipal
VS Santana Contabilidade LTDA
Organizado em abas: Painel Geral | Saúde, Ensino, FUNDEB, ETI & Pessoal |
Entrada XML/TCE-SP | Relatórios por Fonte/MSC | Central de Impressão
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
HEADERS = {"User-Agent": "Mozilla/5.0 VS-Con-Web/4.0"}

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


def pct(valor: Optional[float]) -> str:
    if valor is None:
        return "—"
    return f"{valor:,.2f}%".replace(",", "X").replace(".", ",").replace("X", ".")


def badge(texto: str, cor: str) -> str:
    return f'<span class="vs-badge vs-{cor}">{texto}</span>'


def badge_resultado(valor: Optional[float]) -> str:
    if valor is None:
        return badge("Pendente", "cinza")
    if valor > 0:
        return badge("Superávit", "verde")
    if valor < 0:
        return badge("Déficit", "vermelho")
    return badge("Equilibrado", "azul")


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


def alterar_senha(user_id: int, nova_senha: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE usuarios SET senha_hash = ? WHERE id = ?",
            (hash_password(nova_senha), user_id),
        )
        conn.commit()


# ---------------------------------------------------------------------------
# Coleta SICONFI (RREO / RGF) + IPCA (BCB) + Parser XML Audesp
# ---------------------------------------------------------------------------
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
    # Resultados (RREO 01 e 06)
    rec_prev = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS RECEITAS", "PREVISÃO ATUALIZADA")
    rec_bim = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS RECEITAS", "No Bimestre")
    rec_acum = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS RECEITAS", "Até o Bimestre")
    desp_bim = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS DESPESAS", "DESPESAS EMPENHADAS NO BIMESTRE")
    desp_acum = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS DESPESAS", "DESPESAS EMPENHADAS ATÉ O BIMESTRE")

    # Educação & FUNDEB (RREO 08)
    ensino_pct = extrair_valor(df_rreo, "Anexo 08", "MÍNIMO ANUAL DE 25%", "PERCENTUAL")
    if ensino_pct is None:
        ensino_pct = extrair_valor(df_rreo, "Anexo 08", "APLICAÇÃO EM MDE", "PERCENTUAL")
    fundeb_70 = extrair_valor(df_rreo, "Anexo 08", "70%", "PERCENTUAL")
    fundeb_total = extrair_valor(df_rreo, "Anexo 08", "TOTAL DAS DESPESAS COM FUNDEB", "Até o Bimestre")
    eti_pct = extrair_valor(df_rreo, "Anexo 08", "Tempo Integral", "PERCENTUAL")

    # Saúde (RREO 12)
    saude_pct = extrair_valor(df_rreo, "Anexo 12", "PERCENTUAL DE APLICAÇÃO EM AÇÕES E SERVIÇOS PÚBLICOS DE SAÚDE", "")
    if saude_pct is None:
        saude_pct = extrair_valor(df_rreo, "Anexo 12", "15%", "")

    # Pessoal (RGF Anexo 01)
    pessoal_exec = extrair_valor(df_rgf_e, "Anexo 01", "DESPESA TOTAL COM PESSOAL - DTP", "% sobre a RCL Ajustada")
    pessoal_leg = extrair_valor(df_rgf_l, "Anexo 01", "DESPESA TOTAL COM PESSOAL - DTP", "% sobre a RCL Ajustada")
    pessoal_cons = (pessoal_exec + pessoal_leg) if (pessoal_exec is not None and pessoal_leg is not None) else None

    # Restos a Pagar (RREO 07)
    rp_proc = extrair_valor(df_rreo, "Anexo 07", "TOTAL", "RESTOS A PAGAR PROCESSADOS")
    rp_nao_proc = extrair_valor(df_rreo, "Anexo 07", "TOTAL", "RESTOS A PAGAR NÃO PROCESSADOS")

    return {
        "rec_prev": rec_prev,
        "rec_bim": rec_bim,
        "rec_acum": rec_acum,
        "desp_bim": desp_bim,
        "desp_acum": desp_acum,
        "res_orc_bim": (rec_bim - desp_bim) if (rec_bim is not None and desp_bim is not None) else None,
        "res_orc_acum": (rec_acum - desp_acum) if (rec_acum is not None and desp_acum is not None) else None,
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
    """Extrai tags contábeis simples de qualquer XML Audesp/Fiorilli."""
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
        st.error(f"Erro ao ler XML '{nome_arquivo}': {e}")
    return pd.DataFrame(linhas)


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
# CSS Institucional VS Santana Contabilidade + Impressão A4 limpa
# ---------------------------------------------------------------------------
st.markdown(
    """
    <style>
      .vs-topbar {
        background: linear-gradient(135deg, #1b365d 0%, #244775 100%);
        color: #ffffff;
        padding: 18px 24px;
        border-radius: 12px;
        margin-bottom: 16px;
      }
      .vs-topbar h1 { margin: 0; font-size: 22px; font-weight: 700; color: #fff; }
      .vs-topbar p { margin: 4px 0 0; font-size: 13px; color: #cbd5e1; }
      .vs-section-title {
        font-size: 15px; font-weight: 700; color: #1b365d;
        border-bottom: 2px solid #1b365d; padding-bottom: 4px; margin: 16px 0 8px 0;
      }
      .vs-table {
        width: 100%; border-collapse: collapse; font-size: 13.5px; margin-bottom: 14px;
        background: #ffffff; border: 1px solid #e2e8f0;
      }
      .vs-table th {
        background: #f1f5f9; color: #1b365d; text-align: left; padding: 9px 12px;
        font-weight: 700; border-bottom: 1px solid #cbd5e1;
      }
      .vs-table td {
        padding: 8px 12px; border-bottom: 1px solid #e2e8f0; color: #0f172a;
      }
      .vs-num { text-align: right; font-variant-numeric: tabular-nums; font-weight: 600; }
      .vs-badge {
        display: inline-block; padding: 2px 10px; border-radius: 999px;
        font-size: 12px; font-weight: 600;
      }
      .vs-verde { background: #dcfce7; color: #166534; }
      .vs-vermelho { background: #fee2e2; color: #991b1b; }
      .vs-amarelo { background: #fef9c3; color: #854d0e; }
      .vs-azul { background: #dbeafe; color: #1e40af; }
      .vs-cinza { background: #f1f5f9; color: #475569; }
      @media print {
        [data-testid="stSidebar"], .stButton, .stSelectbox, .stDownloadButton, [data-baseweb="tab-list"] {
          display: none !important;
        }
      }
    </style>
    """,
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Blocos HTML Reutilizáveis (Painéis e Impressão)
# ---------------------------------------------------------------------------
def html_tabela_resultados(ind: dict, bimestre: int) -> str:
    return f"""
    <div class="vs-section-title">Resultados Fiscais e Orçamentários — Acumulado ({bimestre*2:02d} meses • R$)</div>
    <table class="vs-table">
      <thead><tr><th>Indicador</th><th class="vs-num">Valor (R$)</th><th>Situação</th></tr></thead>
      <tbody>
        <tr><td>Receita prevista anual atualizada</td><td class="vs-num">{brl(ind['rec_prev'])}</td><td>{badge('Informativo', 'azul')}</td></tr>
        <tr><td>Receita realizada (acumulada)</td><td class="vs-num">{brl(ind['rec_acum'])}</td><td>{badge('Informativo', 'azul')}</td></tr>
        <tr><td>Despesa empenhada (acumulada)</td><td class="vs-num">{brl(ind['desp_acum'])}</td><td>{badge('Informativo', 'azul')}</td></tr>
        <tr><td>Resultado orçamentário por empenho</td><td class="vs-num">{brl(ind['res_orc_acum'])}</td><td>{badge_resultado(ind['res_orc_acum'])}</td></tr>
        <tr><td>Primário sem RPPS • acima da linha</td><td class="vs-num">{brl(ind['prim_acima_acum'])}</td><td>{badge_resultado(ind['prim_acima_acum'])}</td></tr>
        <tr><td>Nominal sem RPPS • acima da linha</td><td class="vs-num">{brl(ind['nom_acima_acum'])}</td><td>{badge_resultado(ind['nom_acima_acum'])}</td></tr>
        <tr><td>Primário sem RPPS • abaixo da linha</td><td class="vs-num">{brl(ind['prim_abaixo_acum'])}</td><td>{badge_resultado(ind['prim_abaixo_acum'])}</td></tr>
        <tr><td>Nominal sem RPPS • abaixo da linha</td><td class="vs-num">{brl(ind['nom_abaixo_acum'])}</td><td>{badge_resultado(ind['nom_abaixo_acum'])}</td></tr>
      </tbody>
    </table>
    <div class="vs-section-title">Execução no Bimestre Isolado — {BIMESTRES_LABEL[bimestre]} (R$)</div>
    <table class="vs-table">
      <thead><tr><th>Indicador</th><th class="vs-num">Valor (R$)</th><th>Situação</th></tr></thead>
      <tbody>
        <tr><td>Receita realizada no bimestre</td><td class="vs-num">{brl(ind['rec_bim'])}</td><td>{badge('Informativo', 'azul')}</td></tr>
        <tr><td>Despesa empenhada no bimestre</td><td class="vs-num">{brl(ind['desp_bim'])}</td><td>{badge('Informativo', 'azul')}</td></tr>
        <tr><td>Resultado orçamentário no bimestre</td><td class="vs-num">{brl(ind['res_orc_bim'])}</td><td>{badge_resultado(ind['res_orc_bim'])}</td></tr>
      </tbody>
    </table>
    """


def html_tabela_constitucionais(ind: dict) -> str:
    def status_min(val: Optional[float], minimo: float) -> str:
        if val is None:
            return badge("Dados insuficientes", "cinza")
        return badge("Acima do mínimo", "verde") if val >= minimo else badge("Abaixo do mínimo", "vermelho")

    def status_lrf(val: Optional[float], alerta: float, prudencial: float, maximo: float) -> str:
        if val is None:
            return badge("Dados insuficientes", "cinza")
        if val >= maximo:
            return badge("Acima do limite máximo", "vermelho")
        if val >= prudencial:
            return badge("Acima do prudencial", "vermelho")
        if val >= alerta:
            return badge("Em alerta", "amarelo")
        return badge("Abaixo do alerta", "verde")

    return f"""
    <div class="vs-section-title">Saúde, Ensino, FUNDEB e ETI (Limites Constitucionais e Legais)</div>
    <table class="vs-table">
      <thead><tr><th>Indicador</th><th class="vs-num">Parâmetro Legal</th><th class="vs-num">Apurado</th><th>Situação</th></tr></thead>
      <tbody>
        <tr><td>Saúde (ASPS)</td><td class="vs-num">Mínimo 15,00%</td><td class="vs-num">{pct(ind['saude_pct'])}</td><td>{status_min(ind['saude_pct'], 15.0)}</td></tr>
        <tr><td>Ensino (MDE)</td><td class="vs-num">Mínimo 25,00%</td><td class="vs-num">{pct(ind['ensino_pct'])}</td><td>{status_min(ind['ensino_pct'], 25.0)}</td></tr>
        <tr><td>FUNDEB — Remuneração (Profissionais da Educação)</td><td class="vs-num">Mínimo 70,00%</td><td class="vs-num">{pct(ind['fundeb_70'])}</td><td>{status_min(ind['fundeb_70'], 70.0)}</td></tr>
        <tr><td>FUNDEB — Despesa Total Acumulada</td><td class="vs-num">Mínimo 90,00% (no exercício)</td><td class="vs-num">{brl(ind['fundeb_total'])}</td><td>{badge('Acompanhar', 'azul') if ind['fundeb_total'] is not None else badge('Dados insuficientes', 'cinza')}</td></tr>
        <tr><td>ETI — Escola em Tempo Integral</td><td class="vs-num">Mínimo 4,00% (a partir de 2026)</td><td class="vs-num">{pct(ind['eti_pct'])}</td><td>{status_min(ind['eti_pct'], 4.0)}</td></tr>
      </tbody>
    </table>

    <div class="vs-section-title">Despesa com Pessoal — Limites da LRF (% sobre a RCL Ajustada)</div>
    <table class="vs-table">
      <thead><tr><th>Poder / Esfera</th><th class="vs-num">Alerta / Prudencial / Máximo</th><th class="vs-num">Apurado</th><th>Situação</th></tr></thead>
      <tbody>
        <tr><td>Poder Executivo</td><td class="vs-num">48,60% / 51,30% / 54,00%</td><td class="vs-num">{pct(ind['pessoal_exec'])}</td><td>{status_lrf(ind['pessoal_exec'], 48.6, 51.3, 54.0)}</td></tr>
        <tr><td>Poder Legislativo</td><td class="vs-num">5,40% / 5,70% / 6,00%</td><td class="vs-num">{pct(ind['pessoal_leg'])}</td><td>{status_lrf(ind['pessoal_leg'], 5.4, 5.7, 6.0)}</td></tr>
        <tr><td>Consolidado (Município)</td><td class="vs-num">54,00% / 57,00% / 60,00%</td><td class="vs-num">{pct(ind['pessoal_cons'])}</td><td>{status_lrf(ind['pessoal_cons'], 54.0, 57.0, 60.0)}</td></tr>
      </tbody>
    </table>

    <div class="vs-section-title">Restos a Pagar e Obrigações (RREO Anexo 07)</div>
    <table class="vs-table">
      <thead><tr><th>Categoria</th><th class="vs-num">Valor (R$)</th><th>Observação</th></tr></thead>
      <tbody>
        <tr><td>Restos a Pagar Processados</td><td class="vs-num">{brl(ind['rp_proc'])}</td><td>Conferir cancelamentos e cobertura</td></tr>
        <tr><td>Restos a Pagar Não Processados</td><td class="vs-num">{brl(ind['rp_nao_proc'])}</td><td>Acompanhar liquidação</td></tr>
      </tbody>
    </table>
    """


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

    # Barra lateral: Logo + Conta + Administração
    with st.sidebar:
        if logo_path:
            st.image(str(logo_path), use_container_width=True)
        st.markdown(f"### 👤 {user['nome']}")
        st.caption(f"Perfil: **{'Administrador' if is_admin else 'Usuário Externo'}**")
        st.divider()
        area_lateral = st.radio(
            "Seção",
            ["Sistema VS Con", "Administração"] if is_admin else ["Sistema VS Con", "Minha Senha"],
        )
        st.divider()
        if st.button("Sair do sistema", use_container_width=True):
            del st.session_state["user"]
            st.rerun()

    # Área de Administração (separada do painel operacional)
    if area_lateral == "Administração" and is_admin:
        st.markdown('<div class="vs-topbar"><h1>Administração — Usuários e Segurança</h1><p>VS Santana Contabilidade LTDA</p></div>', unsafe_allow_html=True)
        t_u, t_s = st.tabs(["👥 Gestão de Usuários", "🔐 Minha Senha"])
        with t_u:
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
                    st.success(msg) if ok else st.error(msg)
            st.dataframe(listar_usuarios().drop(columns=["id"], errors="ignore"), use_container_width=True)
        with t_s:
            with st.form("form_senha_admin"):
                s1 = st.text_input("Nova senha", type="password")
                s2 = st.text_input("Confirmar nova senha", type="password")
                if st.form_submit_button("Atualizar senha", type="primary"):
                    if len(s1) >= 6 and s1 == s2:
                        alterar_senha(user["id"], s1)
                        st.success("Senha atualizada!")
                    else:
                        st.error("Verifique as senhas (mínimo 6 caracteres).")
        return

    if area_lateral == "Minha Senha":
        with st.form("form_senha_ext"):
            s1 = st.text_input("Nova senha", type="password")
            s2 = st.text_input("Confirmar nova senha", type="password")
            if st.form_submit_button("Atualizar senha", type="primary"):
                if len(s1) >= 6 and s1 == s2:
                    alterar_senha(user["id"], s1)
                    st.success("Senha atualizada!")
                else:
                    st.error("Verifique as senhas (mínimo 6 caracteres).")
        return

    # -----------------------------------------------------------------------
    # SISTEMA VS CON — Cabeçalho + Filtros Globais + ABAS
    # -----------------------------------------------------------------------
    st.markdown(
        """
        <div class="vs-topbar">
          <h1>VS Con — Inteligência Contábil e Gestão Fiscal Municipal</h1>
          <p>VS Santana Contabilidade LTDA • SICONFI (STN) & Audesp / TCE-SP</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    c1, c2, c3, c4 = st.columns([2, 1, 2, 1.3])
    with c1:
        if is_admin:
            mun_nome = st.selectbox("Município", list(MUNICIPIOS.keys()), index=0)
            mun_ibge = MUNICIPIOS[mun_nome]["ibge"]
        else:
            mun_nome = user["municipio_nome"]
            mun_ibge = user["municipio_ibge"]
            st.text_input("Município", value=mun_nome, disabled=True)
    with c2:
        ano = st.selectbox("Exercício", [2026, 2025, 2024, 2023], index=0)
    with c3:
        bimestre = st.selectbox(
            "Competência (RREO)",
            options=[1, 2, 3, 4, 5, 6],
            index=4,
            format_func=lambda b: BIMESTRES_LABEL[b],
        )
    with c4:
        st.write("")
        st.write("")
        carregar = st.button("🔄 Atualizar SICONFI", type="primary", use_container_width=True)

    if carregar:
        with st.spinner(f"Consultando RREO e RGF de {mun_nome} no SICONFI..."):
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

    # -----------------------------------------------------------------------
    # 5 ABAS PRINCIPAIS DO SISTEMA
    # -----------------------------------------------------------------------
    aba1, aba2, aba3, aba4, aba5 = st.tabs([
        "📊 Painel Geral & Resultados",
        "🏥 Saúde, Ensino, FUNDEB, ETI & Pessoal",
        "📥 Entrada XML / TCE-SP",
        "🗂️ Relatórios por Fonte / MSC",
        "🖨️ Impressão & Exportação",
    ])

    # ABA 1: Painel Geral & Resultados
    with aba1:
        if not pack:
            st.info("Clique em **🔄 Atualizar SICONFI** acima para carregar os dados oficiais de execução orçamentária e resultados fiscais.")
        else:
            ind = extrair_todos_indicadores(pack["df_rreo"], pack["df_rgf_e"], pack["df_rgf_l"])
            ipca = pack["ipca_12m"]
            taxa = regra_ipca_confiatta(ipca)
            st.markdown(html_tabela_resultados(ind, pack["bimestre"]), unsafe_allow_html=True)
            st.markdown(
                f"""
                <div class="vs-section-title">Parâmetro de Projeção (IPCA / BCB Série 13522)</div>
                <table class="vs-table">
                  <thead><tr><th>IPCA 12m (BCB)</th><th class="vs-num">Correção Aplicável</th><th>Regra Confiatta</th></tr></thead>
                  <tbody><tr><td>{pct(ipca)}</td><td class="vs-num">{pct(taxa)}</td><td>Piso 1,5% • Meta 3,0% • Teto 4,5%</td></tr></tbody>
                </table>
                """,
                unsafe_allow_html=True,
            )

    # ABA 2: Saúde, Ensino, FUNDEB, ETI & Pessoal
    with aba2:
        if not pack:
            st.info("Clique em **🔄 Atualizar SICONFI** acima para calcular os percentuais de Saúde, Ensino, FUNDEB, ETI e Pessoal.")
        else:
            ind = extrair_todos_indicadores(pack["df_rreo"], pack["df_rgf_e"], pack["df_rgf_l"])
            st.markdown(html_tabela_constitucionais(ind), unsafe_allow_html=True)

    # ABA 3: Entrada de Dados (XML Audesp / TCE-SP)
    with aba3:
        st.subheader("Importação de Arquivos XML Audesp / Relatórios TCE-SP")
        st.caption("Use esta aba para importar XMLs de Balancete, Receita, Despesa, Alertas ou CSVs exportados do portal do TCE-SP.")
        arquivos = st.file_uploader(
            "Envie um ou mais arquivos (XML, CSV ou XLSX)",
            type=["xml", "csv", "xlsx"],
            accept_multiple_files=True,
        )
        if arquivos:
            partes = []
            for arq in arquivos:
                nome = arq.name.lower()
                if nome.endswith(".xml"):
                    df_x = ler_xml_audesp(arq.read(), arq.name)
                elif nome.endswith(".csv"):
                    df_x = pd.read_csv(arq, sep=None, engine="python")
                else:
                    df_x = pd.read_excel(arq)
                if not df_x.empty:
                    partes.append(df_x)
                    st.success(f"Arquivo carregado: **{arq.name}** ({len(df_x)} registros)")
            if partes:
                df_imp = pd.concat(partes, ignore_index=True)
                st.session_state["dados_importados"] = df_imp
                st.dataframe(df_imp, use_container_width=True)
        elif "dados_importados" in st.session_state:
            st.dataframe(st.session_state["dados_importados"], use_container_width=True)

    # ABA 4: Relatórios por Fonte / MSC
    with aba4:
        st.subheader("Análise por Fonte de Recurso / MSC")
        df_imp = st.session_state.get("dados_importados")
        if df_imp is not None and not df_imp.empty:
            cols_fonte = [c for c in df_imp.columns if "fonte" in c.lower() or "recurso" in c.lower()]
            if cols_fonte:
                col_f = st.selectbox("Selecione a coluna de Fonte de Recurso", cols_fonte)
                fonte_sel = st.selectbox("Filtrar Fonte", ["Todas"] + sorted(df_imp[col_f].astype(str).unique().tolist()))
                df_f = df_imp if fonte_sel == "Todas" else df_imp[df_imp[col_f].astype(str) == fonte_sel]
                st.dataframe(df_f, use_container_width=True)
            else:
                st.info("Os arquivos importados na aba de Entrada não possuem coluna de 'fonte' identificada. Exibindo todos os dados:")
                st.dataframe(df_imp, use_container_width=True)
        elif pack and not pack["df_rreo"].empty:
            st.caption("Exibindo contas do RREO carregadas do SICONFI (filtre por anexo ou palavra-chave):")
            filtro = st.text_input("Buscar conta ou anexo (ex: Saúde, FUNDEB, Fonte, Pessoal)")
            df_v = pack["df_rreo"]
            if filtro:
                mask = df_v.apply(lambda r: filtro.lower() in str(r.values).lower(), axis=1)
                df_v = df_v[mask]
            st.dataframe(df_v, use_container_width=True)
        else:
            st.info("Atualize os dados do SICONFI ou envie uma planilha/CSV de MSC/Fonte na aba **Entrada XML / TCE-SP**.")

    # ABA 5: Central de Impressão & Exportação
    with aba5:
        st.subheader("Central de Impressão em A4 (Ctrl + P) e Exportação Excel")
        if not pack:
            st.info("Clique em **🔄 Atualizar SICONFI** acima para liberar os relatórios de impressão.")
        else:
            tipo_rel = st.selectbox(
                "Escolha o relatório para visualizar e imprimir:",
                [
                    "Relatório Completo Consolidado",
                    "Resultados Fiscais e Orçamentários",
                    "Saúde, Ensino, FUNDEB, ETI e Pessoal (LRF)",
                ],
            )
            ind = extrair_todos_indicadores(pack["df_rreo"], pack["df_rgf_e"], pack["df_rgf_l"])
            st.download_button(
                label="📥 Baixar Base Bruta Completa SICONFI (.xlsx)",
                data=gerar_excel_bytes(pack["df_rreo"], pack["df_rgf_e"], pack["df_rgf_l"]),
                file_name=f"VS_Con_{pack['mun_nome'].replace(' ', '_')}_{pack['ano']}_B{pack['bimestre']}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            st.caption("Pressione **`Ctrl + P`** no navegador para imprimir ou salvar em PDF apenas o relatório abaixo.")
            st.markdown(
                f"""
                <div class="vs-topbar">
                  <h1>VS CON • {pack['mun_nome']} · {BIMESTRES_LABEL[pack['bimestre']]} / {pack['ano']}</h1>
                  <p>{tipo_rel} • VS Santana Contabilidade LTDA</p>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if tipo_rel in ("Relatório Completo Consolidado", "Resultados Fiscais e Orçamentários"):
                st.markdown(html_tabela_resultados(ind, pack["bimestre"]), unsafe_allow_html=True)
            if tipo_rel in ("Relatório Completo Consolidado", "Saúde, Ensino, FUNDEB, ETI e Pessoal (LRF)"):
                st.markdown(html_tabela_constitucionais(ind), unsafe_allow_html=True)


if __name__ == "__main__":
    main()
