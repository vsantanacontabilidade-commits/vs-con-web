"""VS Con Web — Plataforma de Inteligência Contábil e Gestão Fiscal Municipal."""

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
HEADERS = {"User-Agent": "Mozilla/5.0 VS-Con-Web/7.2"}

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

MENUS_OPCOES = [
    "Execução da Receita",
    "Execução da Despesa",
    "Resultado Primário",
    "Resultado Nominal",
    "Receita Projetada",
    "Despesa Projetada",
    "Relatório Financeiro",
    "Projeção Financeira",
    "Despesa com Pessoal",
    "Despesa com Ensino",
    "Despesa com o FUNDEB",
    "Despesa com ETI",
    "Receita Corrente Liquida",
    "Restos a Pagar",
]

MAPA_COLUNAS_TCE = {
    "orgao": "Órgão",
    "mes": "Mês",
    "evento": "Evento",
    "nr_empenho": "Nº Empenho",
    "id_fornecedor": "CPF/CNPJ",
    "nm_fornecedor": "Fornecedor / Credor",
    "dt_emissao_despesa": "Data Emissão",
    "vl_despesa": "Valor (R$)",
    "vl_arrecadacao": "Arrecadação (R$)",
    "competencia": "Competência",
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
    for col in ("vl_despesa", "vl_arrecadacao"):
        if col in out.columns:
            nums = pd.to_numeric(
                out[col].astype(str).str.replace(".", "", regex=False).str.replace(",", ".", regex=False),
                errors="coerce",
            )
            out[col] = nums.apply(lambda v: f"R$ {brl(v)}" if pd.notna(v) else "—")
    return out.rename(columns={k: v for k, v in MAPA_COLUNAS_TCE.items() if k in out.columns})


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
        if conn.execute("SELECT COUNT(*) FROM usuarios WHERE perfil = 'admin'").fetchone()[0] == 0:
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
            FROM usuarios ORDER BY perfil ASC, nome ASC
            """,
            conn,
        )


def criar_usuario_externo(username: str, nome: str, senha: str, municipio_nome: str, municipio_ibge: str) -> tuple[bool, str]:
    if not username or not nome or not senha or not municipio_ibge:
        return False, "Preencha todos os campos obrigatórios."
    try:
        with get_conn() as conn:
            conn.execute(
                """
                INSERT INTO usuarios (username, nome, senha_hash, perfil, municipio_nome, municipio_ibge, ativo, criado_em)
                VALUES (?, ?, ?, 'externo', ?, ?, 1, ?)
                """,
                (username.strip().lower(), nome.strip(), hash_password(senha), municipio_nome.strip(), municipio_ibge.strip(), datetime.now().isoformat()),
            )
            conn.commit()
        return True, f"Usuário '{username}' cadastrado."
    except sqlite3.IntegrityError:
        return False, f"O usuário '{username}' já está cadastrado."


def alterar_senha(user_id: int, nova_senha: str) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE usuarios SET senha_hash = ? WHERE id = ?", (hash_password(nova_senha), user_id))
        conn.commit()


def _normalizar_moeda(serie: pd.Series) -> pd.Series:
    return pd.to_numeric(
        serie.astype(str).str.strip().str.replace(".", "", regex=False).str.replace(",", ".", regex=False),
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
            params={"an_exercicio": ano, "in_periodicidade": "Q", "nr_periodo": quadrimestre, "co_tipo_demonstrativo": "RGF", "co_poder": poder, "id_ente": ibge},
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
            try:
                r = requests.get(f"{TCESP_API_BASE}/{tipo}/{slug}/{ano}/{m}", headers=HEADERS, timeout=18)
                if r.status_code == 200 and isinstance(r.json(), list) and r.json():
                    df_m = pd.DataFrame(r.json())
                    df_m["competencia"] = f"{m:02d}/{ano}"
                    partes.append(df_m)
            except Exception:
                continue
        if partes:
            df = pd.concat(partes, ignore_index=True)
            col = "vl_despesa" if "vl_despesa" in df.columns else ("vl_arrecadacao" if "vl_arrecadacao" in df.columns else None)
            df["valor_num"] = _normalizar_moeda(df[col]) if col else 0.0
            resultado[tipo] = df
    return resultado


@st.cache_data(ttl=3600, show_spinner=False)
def buscar_ipca_12m() -> Optional[float]:
    try:
        r = requests.get("https://api.bcb.gov.br/dados/serie/bcdata.sgs.13522/dados/ultimos/1?formato=json", timeout=15)
        if r.status_code == 200 and r.json():
            return float(r.json()[-1]["valor"])
    except Exception:
        pass
    return None


def regra_ipca_confiatta(ipca: Optional[float]) -> Optional[float]:
    if ipca is None:
        return None
    return 1.5 if ipca < 1.5 else (3.0 if ipca <= 4.5 else 4.5)


def filtrar_tcesp(df: pd.DataFrame, termos: list[str]) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame()
    cols = [c for c in df.columns if c not in ("valor_num", "vl_despesa", "vl_arrecadacao")]
    if not cols:
        return pd.DataFrame()
    blob = df[cols].astype(str).agg(" | ".join, axis=1).str.lower()
    mask = pd.Series(False, index=df.index)
    for t in termos:
        mask = mask | blob.str.contains(t.lower(), na=False)
    return df[mask].copy()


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
    desp_liq_acum = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS DESPESAS", "DESPESAS LIQUIDADAS ATÉ O BIMESTRE")
    desp_pagas_acum = extrair_valor(df_rreo, "Anexo 01", "TOTAL DAS DESPESAS", "DESPESAS PAGAS ATÉ O BIMESTRE")
    rcl_acum = extrair_valor(df_rreo, "Anexo 03", "RECEITA CORRENTE LÍQUIDA", "Até o Bimestre")
    if rcl_acum is None:
        rcl_acum = extrair_valor(df_rreo, "Anexo 03", "RECEITA CORRENTE LÍQUIDA", "")
    rp_proc = extrair_valor(df_rreo, "Anexo 07", "TOTAL", "PROCESSADOS")
    rp_nao_proc = extrair_valor(df_rreo, "Anexo 07", "TOTAL", "NÃO PROCESSADOS")
    ensino_pct = extrair_valor(df_rreo, "Anexo 08", "MÍNIMO ANUAL DE 25%", "PERCENTUAL") or extrair_valor(df_rreo, "Anexo 08", "APLICAÇÃO EM MDE", "PERCENTUAL")
    saude_pct = extrair_valor(df_rreo, "Anexo 12", "PERCENTUAL DE APLICAÇÃO EM AÇÕES E SERVIÇOS PÚBLICOS DE SAÚDE", "") or extrair_valor(df_rreo, "Anexo 12", "15%", "")
    pessoal_exec = extrair_valor(df_rgf_e, "Anexo 01", "DESPESA TOTAL COM PESSOAL - DTP", "% sobre a RCL Ajustada")
    pessoal_leg = extrair_valor(df_rgf_l, "Anexo 01", "DESPESA TOTAL COM PESSOAL - DTP", "% sobre a RCL Ajustada")
    res_orc_acum = (rec_acum - desp_acum) if (rec_acum is not None and desp_acum is not None) else None
    res_fin_exec = (rec_acum - desp_pagas_acum) if (rec_acum is not None and desp_pagas_acum is not None) else res_orc_acum
    return {
        "rec_prev": rec_prev,
        "rec_bim": rec_bim,
        "rec_acum": rec_acum,
        "desp_bim": desp_bim,
        "desp_acum": desp_acum,
        "desp_liq_acum": desp_liq_acum,
        "desp_pagas_acum": desp_pagas_acum,
        "rcl_acum": rcl_acum,
        "rp_proc": rp_proc,
        "rp_nao_proc": rp_nao_proc,
        "res_orc_bim": (rec_bim - desp_bim) if (rec_bim is not None and desp_bim is not None) else None,
        "res_orc_acum": res_orc_acum,
        "res_fin_exec": res_fin_exec,
        "prim_acima_acum": extrair_valor(df_rreo, "Anexo 06", "RESULTADO PRIMÁRIO - Acima da Linha", "Até o Bimestre"),
        "prim_abaixo_acum": extrair_valor(df_rreo, "Anexo 06", "RESULTADO PRIMÁRIO - Abaixo da Linha", "Até o Bimestre"),
        "nom_acima_acum": extrair_valor(df_rreo, "Anexo 06", "RESULTADO NOMINAL - Acima da Linha", "Até o Bimestre"),
        "nom_abaixo_acum": extrair_valor(df_rreo, "Anexo 06", "RESULTADO NOMINAL - Abaixo da Linha", "Até o Bimestre"),
        "saude_pct": saude_pct,
        "ensino_pct": ensino_pct,
        "fundeb_70": extrair_valor(df_rreo, "Anexo 08", "70%", "PERCENTUAL"),
        "fundeb_total": extrair_valor(df_rreo, "Anexo 08", "TOTAL DAS DESPESAS COM FUNDEB", "Até o Bimestre"),
        "eti_pct": extrair_valor(df_rreo, "Anexo 08", "Tempo Integral", "PERCENTUAL"),
        "pessoal_exec": pessoal_exec,
        "pessoal_leg": pessoal_leg,
        "pessoal_cons": (pessoal_exec + pessoal_leg) if (pessoal_exec is not None and pessoal_leg is not None) else None,
    }


def ler_xml_audesp(conteudo_bytes: bytes, nome_arquivo: str) -> pd.DataFrame:
    linhas = []
    try:
        root = ET.fromstring(conteudo_bytes)
        for elem in root.iter():
            filhos = list(elem)
            if filhos and any(f.text and f.text.strip() for f in filhos):
                reg = {"arquivo": nome_arquivo, "bloco": elem.tag.split("}")[-1]}
                for f in filhos:
                    if (f.text or "").strip():
                        reg[f.tag.split("}")[-1]] = f.text.strip()
                if len(reg) >= 3:
                    linhas.append(reg)
    except Exception as e:
        st.error(f"Erro ao ler XML '{nome_arquivo}': {e}")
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


st.markdown(
    """
    <style>
      #MainMenu, footer, [data-testid="stToolbar"] { visibility: hidden; height: 0; }
      .stApp { background: #F1F5F9; }
      [data-testid="stSidebar"] { background: linear-gradient(180deg, #0B1F3A 0%, #102A4C 100%) !important; }
      [data-testid="stSidebar"] * { color: #E2E8F0 !important; }
      [data-testid="stSidebar"] [data-testid="stImage"] { background: #FFF; padding: 10px; border-radius: 12px; }
      div.stButton > button[kind="primary"], div.stFormSubmitButton > button[kind="primary"] {
        background: linear-gradient(135deg, #1B365D 0%, #264D82 100%) !important; color: #FFF !important; border: none !important;
      }
      .vs-cabecalho {
        background: linear-gradient(125deg, #0B1F3A 0%, #1B365D 60%, #264D82 100%);
        color: #FFF; padding: 20px 26px; border-radius: 14px; margin-bottom: 18px;
        display: flex; justify-content: space-between; align-items: center;
      }
      .vs-cabecalho h1 { margin: 0; font-size: 21px; color: #FFF; }
      .vs-cabecalho p { margin: 4px 0 0; font-size: 12.5px; color: #CBD5E1; }
      .vs-tag-topo { background: rgba(255,255,255,0.14); padding: 6px 14px; border-radius: 999px; font-size: 11.5px; font-weight: 600; }
      .vs-card-kpi { background: #FFF; border: 1px solid #E2E8F0; border-left: 5px solid #1B365D; border-radius: 12px; padding: 18px 22px; }
      .vs-card-kpi .rotulo { font-size: 11px; text-transform: uppercase; color: #64748B; font-weight: 700; }
      .vs-card-kpi .valor { font-size: 25px; font-weight: 800; color: #0B1F3A; margin-top: 6px; }
      .vs-card-kpi .sub { font-size: 12px; color: #64748B; margin-top: 4px; }
      .vs-tabela { width: 100%; border-collapse: collapse; background: #FFF; border: 1px solid #E2E8F0; border-radius: 12px; overflow: hidden; margin-bottom: 16px; }
      .vs-tabela th { background: #F8FAFC; color: #0B1F3A; text-align: left; padding: 11px 14px; font-size: 11.5px; border-bottom: 1px solid #CBD5E1; }
      .vs-tabela td { padding: 10px 14px; border-bottom: 1px solid #F1F5F9; font-size: 13px; }
      .vs-num { text-align: right; font-variant-numeric: tabular-nums; font-weight: 600; }
      .vs-selo { display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 11.5px; font-weight: 600; }
      .vs-verde { background: #DCFCE7; color: #166534; }
      .vs-vermelho { background: #FEE2E2; color: #991B1B; }
      .vs-amarelo { background: #FEF9C3; color: #854D0E; }
      .vs-azul { background: #DBEAFE; color: #1E40AF; }
      .vs-cinza { background: #F1F5F9; color: #475569; }
      .vs-rodape { margin-top: 28px; padding-top: 12px; border-top: 1px solid #CBD5E1; font-size: 11.5px; color: #64748B; text-align: center; }
    </style>
    """,
    unsafe_allow_html=True,
)


def tela_login() -> None:
    logo_path = get_logo_path()
    _, col, _ = st.columns([1.2, 1.2, 1.2])
    with col:
        if logo_path:
            st.image(str(logo_path), use_container_width=True)
        st.markdown('<div class="vs-cabecalho" style="display:block;text-align:center;"><h1>VS Con — Acesso Seguro</h1><p>VS Santana Contabilidade LTDA</p></div>', unsafe_allow_html=True)
        with st.form("form_login"):
            u = st.text_input("Usuário")
            p = st.text_input("Senha", type="password")
            if st.form_submit_button("Entrar no sistema", use_container_width=True, type="primary"):
                user = autenticar(u, p)
                if user:
                    st.session_state["user"] = user
                    st.rerun()
                else:
                    st.error("Usuário ou senha inválidos.")


def render_menu_selecionado(menu_sel: str, ind: dict, df_desp: pd.DataFrame, df_rec: pd.DataFrame, ipca: Optional[float]) -> None:
    fator_proj = 1.0 + (regra_ipca_confiatta(ipca) or 3.0) / 100.0
    rec_base = float(ind["rec_acum"] if ind["rec_acum"] is not None else (df_rec["valor_num"].sum() if not df_rec.empty else 0.0))
    desp_base = float(ind["desp_acum"] if ind["desp_acum"] is not None else (df_desp["valor_num"].sum() if not df_desp.empty else 0.0))

    if menu_sel == "Execução da Receita":
        st.table(pd.DataFrame([
            {"Indicador": "Previsão atualizada anual", "Valor (R$)": brl(ind["rec_prev"])},
            {"Indicador": "Realizada no bimestre", "Valor (R$)": brl(ind["rec_bim"])},
            {"Indicador": "Realizada acumulada", "Valor (R$)": brl(ind["rec_acum"])},
            {"Indicador": "Arrecadação TCE-SP (somatório)", "Valor (R$)": brl(float(df_rec["valor_num"].sum()) if not df_rec.empty else 0.0)},
        ]))
        if not df_rec.empty:
            st.dataframe(formatar_tabela_tce(df_rec), use_container_width=True, hide_index=True)

    elif menu_sel == "Execução da Despesa":
        st.table(pd.DataFrame([
            {"Indicador": "Empenhada no bimestre", "Valor (R$)": brl(ind["desp_bim"])},
            {"Indicador": "Empenhada acumulada", "Valor (R$)": brl(ind["desp_acum"])},
            {"Indicador": "Liquidada acumulada", "Valor (R$)": brl(ind["desp_liq_acum"])},
            {"Indicador": "Paga acumulada", "Valor (R$)": brl(ind["desp_pagas_acum"])},
        ]))
        if not df_desp.empty:
            st.dataframe(formatar_tabela_tce(df_desp), use_container_width=True, hide_index=True)

    elif menu_sel == "Resultado Primário":
        st.table(pd.DataFrame([
            {"Indicador": "Acima da linha (sem RPPS)", "Valor (R$)": brl(ind["prim_acima_acum"]), "Situação": selo_resultado(ind["prim_acima_acum"])},
            {"Indicador": "Abaixo da linha (sem RPPS)", "Valor (R$)": brl(ind["prim_abaixo_acum"]), "Situação": selo_resultado(ind["prim_abaixo_acum"])},
        ]))

    elif menu_sel == "Resultado Nominal":
        st.table(pd.DataFrame([
            {"Indicador": "Acima da linha (sem RPPS)", "Valor (R$)": brl(ind["nom_acima_acum"]), "Situação": selo_resultado(ind["nom_acima_acum"])},
            {"Indicador": "Abaixo da linha (sem RPPS)", "Valor (R$)": brl(ind["nom_abaixo_acum"]), "Situação": selo_resultado(ind["nom_abaixo_acum"])},
        ]))

    elif menu_sel == "Receita Projetada":
        st.metric("Receita Projetada (IPCA/Regra)", f"R$ {brl(rec_base * fator_proj)}", delta=pct((fator_proj - 1.0) * 100))

    elif menu_sel == "Despesa Projetada":
        st.metric("Despesa Projetada (IPCA/Regra)", f"R$ {brl(desp_base * fator_proj)}", delta=pct((fator_proj - 1.0) * 100))

    elif menu_sel == "Relatório Financeiro":
        saldo_ant = st.number_input("Saldo financeiro anterior (R$)", value=0.0, format="%.2f", key="fin_ant")
        ing_ex = st.number_input("Entradas extraorçamentárias (R$)", value=0.0, format="%.2f", key="fin_ing")
        sai_ex = st.number_input("Saídas extraorçamentárias (R$)", value=0.0, format="%.2f", key="fin_sai")
        saldo_seg = saldo_ant + rec_base + ing_ex - desp_base - sai_ex
        st.metric("Saldo financeiro para o período seguinte (R$)", f"R$ {brl(saldo_seg)}")

    elif menu_sel == "Projeção Financeira":
        rec_p = rec_base * fator_proj
        desp_p = desp_base * fator_proj
        st.metric("Projeção financeira (Receita − Despesa projetadas)", f"R$ {brl(rec_p - desp_p)}")

    elif menu_sel == "Despesa com Pessoal":
        st.table(pd.DataFrame([
            {"Poder": "Executivo (% RCL Ajustada)", "Apurado": pct(ind["pessoal_exec"])},
            {"Poder": "Legislativo (% RCL Ajustada)", "Apurado": pct(ind["pessoal_leg"])},
            {"Poder": "Consolidado (% RCL Ajustada)", "Apurado": pct(ind["pessoal_cons"])},
        ]))
        df_p = filtrar_tcesp(df_desp, ["folha", "pessoal", "vencimento", "encargo", "rpps"])
        if not df_p.empty:
            st.dataframe(formatar_tabela_tce(df_p), use_container_width=True, hide_index=True)

    elif menu_sel == "Despesa com Ensino":
        st.metric("Aplicação MDE (mínimo 25%)", pct(ind["ensino_pct"]))
        df_e = filtrar_tcesp(df_desp, ["educação", "educacao", "ensino", "mde", "escola"])
        if not df_e.empty:
            st.dataframe(formatar_tabela_tce(df_e), use_container_width=True, hide_index=True)

    elif menu_sel == "Despesa com o FUNDEB":
        st.table(pd.DataFrame([
            {"Indicador": "Remuneração 70%", "Apurado": pct(ind["fundeb_70"])},
            {"Indicador": "Despesa total acumulada", "Apurado": brl(ind["fundeb_total"])},
        ]))
        df_f = filtrar_tcesp(df_desp, ["fundeb"])
        if not df_f.empty:
            st.dataframe(formatar_tabela_tce(df_f), use_container_width=True, hide_index=True)

    elif menu_sel == "Despesa com ETI":
        st.metric("Escola em Tempo Integral (ETI)", pct(ind["eti_pct"]))

    elif menu_sel == "Receita Corrente Liquida":
        st.metric("Receita Corrente Líquida (RCL)", f"R$ {brl(ind['rcl_acum'])}")

    elif menu_sel == "Restos a Pagar":
        st.table(pd.DataFrame([
            {"Tipo": "Processados", "Valor (R$)": brl(ind["rp_proc"])},
            {"Tipo": "Não processados", "Valor (R$)": brl(ind["rp_nao_proc"])},
        ]))


def main() -> None:
    init_db()
    if "user" not in st.session_state:
        tela_login()
        return

    user = st.session_state["user"]
    is_admin = user["perfil"] == "admin"
    logo_path = get_logo_path()

    with st.sidebar:
        if logo_path:
            st.image(str(logo_path), use_container_width=True)
        st.markdown(f"**{user['nome']}**")
        st.caption(f"Perfil: {'Administrador' if is_admin else 'Usuário Externo'}")
        st.divider()
        area = st.radio("Menu Principal", ["Painel VS Con", "Administração"] if is_admin else ["Painel VS Con", "Alterar Senha"])
        st.divider()
        if st.button("Encerrar sessão", use_container_width=True):
            del st.session_state["user"]
            st.rerun()

    if area == "Administração" and is_admin:
        st.markdown('<div class="vs-cabecalho"><div><h1>Administração</h1><p>Gestão de usuários</p></div><div class="vs-tag-topo">Restrito</div></div>', unsafe_allow_html=True)
        with st.form("form_novo_usuario", clear_on_submit=True):
            c1, c2 = st.columns(2)
            novo_nome = c1.text_input("Nome ou órgão")
            novo_login = c1.text_input("Usuário")
            nova_senha = c2.text_input("Senha inicial", type="password")
            mun_escolhido = c2.selectbox("Município", list(MUNICIPIOS.keys()))
            if st.form_submit_button("Cadastrar usuário", type="primary"):
                ok, msg = criar_usuario_externo(novo_login, novo_nome, nova_senha, mun_escolhido, MUNICIPIOS[mun_escolhido]["ibge"])
                st.success(msg) if ok else st.error(msg)
        st.dataframe(listar_usuarios().drop(columns=["id"], errors="ignore"), use_container_width=True, hide_index=True)
        return

    if area == "Alterar Senha":
        with st.form("form_senha_ext"):
            s1 = st.text_input("Nova senha", type="password")
            s2 = st.text_input("Confirmar senha", type="password")
            if st.form_submit_button("Salvar", type="primary"):
                if len(s1) >= 6 and s1 == s2:
                    alterar_senha(user["id"], s1)
                    st.success("Senha atualizada.")
                else:
                    st.error("As senhas devem coincidir e ter ao menos 6 caracteres.")
        return

    st.markdown('<div class="vs-cabecalho"><div><h1>VS Con — Inteligência Contábil e Gestão Fiscal</h1><p>SICONFI (STN) e TCE-SP / Audesp</p></div><div class="vs-tag-topo">v7.2</div></div>', unsafe_allow_html=True)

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
            st.text_input("Município autorizado", value=mun_nome, disabled=True)
    with c2:
        ano = st.selectbox("Exercício", [2026, 2025, 2024, 2023], index=0)
    with c3:
        bimestre = st.selectbox("Competência", [1, 2, 3, 4, 5, 6], index=4, format_func=lambda b: BIMESTRES_LABEL[b])
    with c4:
        st.write("")
        carregar = st.button("Atualizar Dados Oficiais", type="primary", use_container_width=True)

    if carregar:
        with st.spinner(f"Consultando {mun_nome}..."):
            quad = 1 if bimestre <= 2 else (2 if bimestre <= 4 else 3)
            st.session_state["vs_con_data"] = {
                "mun_nome": mun_nome,
                "ano": ano,
                "bimestre": bimestre,
                "df_rreo": buscar_rreo(mun_ibge, ano, bimestre),
                "df_rgf_e": buscar_rgf(mun_ibge, ano, quad, "E"),
                "df_rgf_l": buscar_rgf(mun_ibge, ano, quad, "L"),
                "tcesp": buscar_tcesp_periodo(mun_slug, ano, bimestre * 2) if mun_slug else {"despesas": pd.DataFrame(), "receitas": pd.DataFrame()},
                "ipca_12m": buscar_ipca_12m(),
            }

    pack = st.session_state.get("vs_con_data")
    aba_menus, aba_xml, aba_fontes, aba_imp = st.tabs(["Menus", "Entrada XML / TCE-SP", "Fontes e MSC", "Impressão e Exportação"])

    with aba_menus:
        if not pack:
            st.info("Selecione os filtros e clique em **Atualizar Dados Oficiais**.")
        else:
            ind = extrair_todos_indicadores(pack["df_rreo"], pack["df_rgf_e"], pack["df_rgf_l"])
            df_desp = pack["tcesp"]["despesas"]
            df_rec = pack["tcesp"]["receitas"]
            k1, k2 = st.columns(2)
            k1.markdown(f'<div class="vs-card-kpi"><div class="rotulo">Resultado Orçamentário Acumulado</div><div class="valor">R$ {brl(ind["res_orc_acum"])}</div><div class="sub">Receita realizada − Despesa empenhada</div></div>', unsafe_allow_html=True)
            k2.markdown(f'<div class="vs-card-kpi"><div class="rotulo">Resultado Financeiro da Execução</div><div class="valor">R$ {brl(ind["res_fin_exec"])}</div><div class="sub">Receita realizada − Despesa paga</div></div>', unsafe_allow_html=True)
            menu_sel = st.selectbox("Menus", MENUS_OPCOES)
            render_menu_selecionado(menu_sel, ind, df_desp, df_rec, pack["ipca_12m"])

    with aba_xml:
        arqs = st.file_uploader("Arquivos XML, CSV ou XLSX", type=["xml", "csv", "xlsx"], accept_multiple_files=True)
        if arqs:
            partes = [ler_xml_audesp(a.read(), a.name) if a.name.lower().endswith(".xml") else (pd.read_csv(a) if a.name.lower().endswith(".csv") else pd.read_excel(a)) for a in arqs]
            partes = [p for p in partes if not p.empty]
            if partes:
                st.session_state["dados_importados"] = pd.concat(partes, ignore_index=True)
        if "dados_importados" in st.session_state:
            st.dataframe(st.session_state["dados_importados"], use_container_width=True, hide_index=True)

    with aba_fontes:
        if pack and not pack["df_rreo"].empty:
            st.dataframe(pack["df_rreo"], use_container_width=True, hide_index=True)
        else:
            st.info("Carregue os dados oficiais para visualizar o RREO/MSC.")

    with aba_imp:
        if pack:
            st.download_button("Baixar Excel (.xlsx)", data=gerar_excel_bytes(pack), file_name=f"VS_Con_{pack['mun_nome']}_{pack['ano']}.xlsx")
        else:
            st.info("Carregue os dados oficiais para exportar.")

    st.markdown('<div class="vs-rodape">VS Santana Contabilidade LTDA • VS Con Web</div>', unsafe_allow_html=True)


if __name__ == "__main__":
    main()v
