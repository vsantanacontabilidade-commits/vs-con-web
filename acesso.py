"""Autenticação local ou PostgreSQL. O segredo inicial é consumido uma vez."""

import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import pyotp
import streamlit as st


def setting(key):
    if key in os.environ:
        return os.environ[key]
    try:
        return str(st.secrets.get(key, ""))
    except FileNotFoundError:
        return ""


@contextmanager
def banco():
    url = setting("DATABASE_URL")
    if url:
        import psycopg
        from psycopg.rows import dict_row

        con = psycopg.connect(url, row_factory=dict_row, connect_timeout=8)
    else:
        con = sqlite3.connect(
            setting("VS_DB_PATH") or Path(__file__).with_name("vs_con.db"), timeout=15
        )
        con.row_factory = sqlite3.Row
    try:

        def sql(q, *params):
            return con.execute(q.replace("?", "%s") if url else q, params)

        yield sql
        con.commit()
    finally:
        con.close()


def gerar(p, salt=None, n=600000):
    salt = salt or secrets.token_hex(16)
    return (
        salt
        + "$"
        + hashlib.pbkdf2_hmac("sha256", p.encode(), bytes.fromhex(salt), n).hex()
    )


def nova(p):
    return "v2$" + gerar(p)


def valida(p):
    return 15 <= len(p) <= 256 and bool(p.strip())


def confere(p, h):
    try:
        v2 = h.startswith("v2$")
        s = h.removeprefix("v2$")
        return hmac.compare_digest(
            gerar(p, s.split("$")[0], 600000 if v2 else 120000), s
        )
    except ValueError:
        return False


def registrar(sql, uid, evento):
    sql(
        "INSERT INTO auditoria VALUES (?,?,?)",
        datetime.now(timezone.utc).isoformat(),
        uid,
        evento,
    )


@st.cache_resource
def inicializar():
    with banco() as sql:
        pk = "SERIAL" if setting("DATABASE_URL") else "INTEGER"
        sql(f"""CREATE TABLE IF NOT EXISTS usuarios (id {pk} PRIMARY KEY, username TEXT UNIQUE NOT NULL,
        nome TEXT NOT NULL, senha_hash TEXT NOT NULL, perfil TEXT NOT NULL, municipio_nome TEXT,
        municipio_ibge TEXT, ativo INTEGER DEFAULT 1, criado_em TEXT NOT NULL)""")
        sql(
            "CREATE TABLE IF NOT EXISTS auditoria (momento TEXT, usuario INTEGER, evento TEXT)"
        )
        sql(
            "CREATE TABLE IF NOT EXISTS tentativas (uid INTEGER PRIMARY KEY, falhas INTEGER, ate BIGINT, otp BIGINT DEFAULT 0)"
        )
        sql(
            "CREATE TABLE IF NOT EXISTS versoes (uid INTEGER PRIMARY KEY, versao INTEGER DEFAULT 1)"
        )
        # A conta inicial antiga tem senha pública. Desabilitar até reprovisionar.
        for row in sql(
            "SELECT id,senha_hash FROM usuarios WHERE perfil='admin'"
        ).fetchall():
            if not row["senha_hash"].startswith("v2$"):
                sql(
                    "UPDATE usuarios SET ativo=0, senha_hash='revogada' WHERE id=?",
                    row["id"],
                )
        if not sql(
            "SELECT id FROM usuarios WHERE perfil='admin' AND ativo=1"
        ).fetchone():
            p = setting("VS_ADMIN_PASSWORD")
            if not valida(p):
                return False
            sql(
                """INSERT INTO usuarios(username,nome,senha_hash,perfil,ativo,criado_em) VALUES ('admin','Administrador',?,'admin',1,?)
               ON CONFLICT(username) DO UPDATE SET senha_hash=excluded.senha_hash,ativo=1,perfil='admin'""",
                nova(p),
                datetime.now().isoformat(),
            )
            registrar(sql, None, "Provisionamento administrativo")
    return True


def entrar(login, p, otp=""):
    with banco() as sql:
        row = sql(
            "SELECT * FROM usuarios WHERE lower(username)=? AND ativo=1",
            login.strip().lower(),
        ).fetchone()
        if not row:
            nova(p)
            return
        uid = row["id"]
        sql(
            "INSERT INTO tentativas(uid,falhas,ate) VALUES (?,0,0) ON CONFLICT(uid) DO NOTHING",
            uid,
        )
        sql("UPDATE tentativas SET falhas=falhas WHERE uid=?", uid)
        t = sql("SELECT * FROM tentativas WHERE uid=?", uid).fetchone()
        now = int(time.time())
        if t["ate"] > now:
            return
        key = setting("VS_ADMIN_TOTP") if row["perfil"] == "admin" else ""
        if not confere(p, row["senha_hash"]) or (
            key
            and (
                now // 30 <= t["otp"]
                or not pyotp.TOTP(key).verify(otp.strip(), for_time=now)
            )
        ):
            n = t["falhas"] + 1
            sql(
                "UPDATE tentativas SET falhas=?,ate=? WHERE uid=?",
                n % 5,
                now + 900 if n >= 5 else 0,
                uid,
            )
            registrar(sql, uid, "Bloqueio temporário" if n >= 5 else "Falha de acesso")
            return
        sql(
            "UPDATE tentativas SET falhas=0,ate=0,otp=? WHERE uid=?",
            now // 30 if key else 0,
            uid,
        )
        if not row["senha_hash"].startswith("v2$"):
            sql("UPDATE usuarios SET senha_hash=? WHERE id=?", nova(p), uid)
        sql("INSERT INTO versoes(uid) VALUES (?) ON CONFLICT(uid) DO NOTHING", uid)
        registrar(sql, uid, "Entrada")
        return (
            uid,
            sql("SELECT versao FROM versoes WHERE uid=?", uid).fetchone()["versao"],
            now,
        )


def sessao(ticket):
    if not ticket or time.time() - ticket[2] >= 1800:
        return
    with banco() as sql:
        r = sql(
            """SELECT id,nome,perfil,municipio_nome,municipio_ibge FROM usuarios JOIN versoes ON id=uid
        WHERE id=? AND versao=? AND ativo=1""",
            *ticket[:2],
        ).fetchone()
        if r:
            return dict(r)


def sair():
    st.session_state.clear()
    st.rerun()


def senha(user):
    st.caption(
        "Digite sua senha atual e confirme a nova senha. Ao salvar, entre novamente com a nova senha."
    )
    with st.form("senha", clear_on_submit=True):
        atual = st.text_input("Senha atual", type="password", max_chars=256)
        p = st.text_input(
            "Nova senha • mínimo de 15 caracteres", type="password", max_chars=256
        )
        repetir = st.text_input("Confirme a nova senha", type="password", max_chars=256)
        if st.form_submit_button("Salvar e sair"):
            if not valida(p) or p != repetir or p == atual:
                st.error("Informe uma senha diferente, válida e igual nos dois campos.")
                return
            uid = user["id"]
            with banco() as sql:
                if not confere(
                    atual,
                    sql("SELECT senha_hash FROM usuarios WHERE id=?", uid).fetchone()[
                        "senha_hash"
                    ],
                ):
                    st.error("Senha atual inválida.")
                    return
                sql("UPDATE usuarios SET senha_hash=? WHERE id=?", nova(p), uid)
                sql("UPDATE versoes SET versao=versao+1 WHERE uid=?", uid)
                registrar(sql, uid, "Alteração de senha")
            sair()


def administrar(user, municipios):
    if user["perfil"] != "admin":
        return
    with st.form("novo", clear_on_submit=True):
        a, b = st.columns(2)
        nome = a.text_input("Nome ou órgão").strip()
        login = b.text_input("Usuário").strip().lower()
        mun = a.selectbox("Município", list(municipios))
        p = b.text_input(
            "Senha inicial • mínimo de 15 caracteres", type="password", max_chars=256
        )
        if st.form_submit_button("Cadastrar usuário"):
            if not nome or not login or not valida(p):
                st.error("Confira os campos e o tamanho da senha.")
            else:
                with banco() as sql:
                    if sql(
                        "SELECT id FROM usuarios WHERE lower(username)=?", login
                    ).fetchone():
                        st.error("Esse nome de usuário já está em uso.")
                    else:
                        sql(
                            """INSERT INTO usuarios(username,nome,senha_hash,perfil,municipio_nome,municipio_ibge,ativo,criado_em)
                        VALUES (?,?,?,'externo',?,?,1,?)""",
                            login,
                            nome,
                            nova(p),
                            mun,
                            municipios[mun]["ibge"],
                            datetime.now().isoformat(),
                        )
                        registrar(sql, user["id"], "Cadastro de " + login)
                        st.success("Cadastro concluído.")
    with banco() as sql:
        rows = [
            dict(r)
            for r in sql(
                "SELECT id,username,nome,municipio_nome,ativo FROM usuarios WHERE perfil='externo' ORDER BY nome"
            ).fetchall()
        ]
        eventos = [
            dict(r)
            for r in sql(
                "SELECT * FROM auditoria ORDER BY momento DESC LIMIT 100"
            ).fetchall()
        ]
    if rows:
        st.dataframe(
            [
                {
                    "Código": r["id"],
                    "Usuário": r["username"],
                    "Nome": r["nome"],
                    "Município": r["municipio_nome"],
                    "Situação": "Ativo" if r["ativo"] else "Suspenso",
                }
                for r in rows
            ],
            hide_index=True,
        )
        row = st.selectbox(
            "Gerenciar acesso", rows, format_func=lambda r: r["username"]
        )
        if st.button("Suspender acesso" if row["ativo"] else "Reativar acesso"):
            with banco() as sql:
                sql(
                    "UPDATE usuarios SET ativo=? WHERE id=? AND perfil='externo'",
                    1 - row["ativo"],
                    row["id"],
                )
                sql("UPDATE versoes SET versao=versao+1 WHERE uid=?", row["id"])
                registrar(sql, user["id"], "Alteração de acesso de " + row["username"])
            st.rerun()
    with st.expander("Últimos eventos • UTC"):
        st.dataframe(
            [
                {
                    "Data e hora (UTC)": datetime.fromisoformat(e["momento"]).strftime(
                        "%d/%m/%Y %H:%M:%S"
                    ),
                    "Código do usuário": e["usuario"],
                    "Evento": e["evento"],
                }
                for e in eventos
            ],
            hide_index=True,
        )
