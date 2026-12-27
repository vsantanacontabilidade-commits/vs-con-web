"""Carteira comercial. A vigência não altera automaticamente permissões de acesso."""

from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import pandas as pd
import streamlit as st
import acesso
from base_fiscal import CIDADES, SP
from conferencia import numero


def autorizar(user):
    if not user or user.get("perfil") != "admin":
        raise PermissionError("Área administrativa.")


def inicializar():
    with acesso.banco() as sql:
        pk = "SERIAL" if acesso.setting("DATABASE_URL") else "INTEGER"
        sql(f"""CREATE TABLE IF NOT EXISTS contratos_vs (
          id {pk} PRIMARY KEY, cliente TEXT NOT NULL, ibge TEXT NOT NULL, orgao TEXT NOT NULL,
          plano TEXT NOT NULL, centavos BIGINT NOT NULL, inicio TEXT NOT NULL, fim TEXT NOT NULL,
          estado TEXT NOT NULL, responsavel INTEGER, revisao INTEGER NOT NULL DEFAULT 1,
          UNIQUE(ibge,cliente,orgao,inicio))""")


def listar(user):
    autorizar(user)
    with acesso.banco() as sql:
        return [dict(r) for r in sql("SELECT * FROM contratos_vs ORDER BY fim,cliente")]


def situacao(r, hoje):
    if r["estado"] != "Vigente":
        return r["estado"]
    if hoje < date.fromisoformat(r["inicio"]):
        return "A iniciar"
    dias = (date.fromisoformat(r["fim"]) - hoje).days
    if dias < 0:
        return "Vencida"
    return "Vence em até 30 dias" if dias <= 30 else "Ativa"


def salvar(
    user, cliente, ibge, orgao, plano, valor, inicio, fim, estado, uid=None, atual=None
):
    autorizar(user)
    cliente, orgao, plano = [x.strip() for x in (cliente, orgao, plano)]
    if (
        ibge not in CIDADES
        or not all((cliente, orgao, plano))
        or estado not in ("Vigente", "Suspensa", "Cancelada")
    ):
        raise ValueError("Confira o cliente, o município, o órgão e o plano.")
    if fim < inicio or not 0 <= valor <= 100000000:
        raise ValueError("Confira as datas e a mensalidade.")
    cents = int(
        (Decimal(str(valor)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    )
    dados = (
        cliente,
        ibge,
        orgao,
        plano,
        cents,
        inicio.isoformat(),
        fim.isoformat(),
        estado,
        uid,
    )
    with acesso.banco() as sql:
        if (
            uid is not None
            and not sql(
                "SELECT id FROM usuarios WHERE id=? AND municipio_ibge=? AND perfil='externo'",
                uid,
                ibge,
            ).fetchone()
        ):
            raise ValueError("Vincule um usuário do município escolhido.")
        if sql(
            "SELECT id FROM contratos_vs WHERE ibge=? AND cliente=? AND orgao=? AND inicio=? AND id<>?",
            ibge,
            cliente,
            orgao,
            inicio.isoformat(),
            atual["id"] if atual else -1,
        ).fetchone():
            raise ValueError(
                "Já existe um cadastro para essa data. Selecione-o para editar."
            )
        if atual:
            id_ = atual["id"]
            if (
                sql(
                    """UPDATE contratos_vs SET cliente=?,ibge=?,orgao=?,plano=?,centavos=?,inicio=?,fim=?,estado=?,responsavel=?,revisao=revisao+1 WHERE id=? AND revisao=?""",
                    *dados,
                    id_,
                    atual["revisao"],
                ).rowcount
                != 1
            ):
                raise ValueError(
                    "Registro alterado em outra sessão. Reabra o cadastro."
                )
        else:
            id_ = sql(
                "INSERT INTO contratos_vs(cliente,ibge,orgao,plano,centavos,inicio,fim,estado,responsavel) VALUES(?,?,?,?,?,?,?,?,?) RETURNING id",
                *dados,
            ).fetchone()["id"]
        acesso.registrar(sql, user["id"], f"Assinatura {id_} • {estado} • {ibge}")
    return id_


def painel(user):
    autorizar(user)
    inicializar()
    hoje = datetime.now(SP).date()
    registros = listar(user)
    if st.session_state.pop("contrato_salvo", False):
        st.success("Assinatura salva.")
    st.caption(
        "Controle interno de contratos. Alterações não geram cobranças nem bloqueiam usuários."
    )
    ativos = [
        r for r in registros if situacao(r, hoje) in ("Ativa", "Vence em até 30 dias")
    ]
    a, b, c = st.columns(3)
    a.metric("Assinaturas ativas", len(ativos))
    b.metric(
        "Vencem em até 30 dias",
        sum(situacao(r, hoje).startswith("Vence em") for r in ativos),
    )
    c.metric(
        "Mensalidade contratada",
        "R$ " + numero(sum(r["centavos"] for r in ativos) / 100),
    )
    if registros:
        tabela = pd.DataFrame(
            [
                [
                    r["cliente"],
                    CIDADES[r["ibge"]][0],
                    r["orgao"],
                    r["plano"],
                    numero(r["centavos"] / 100),
                    date.fromisoformat(r["fim"]).strftime("%d/%m/%Y"),
                    situacao(r, hoje),
                ]
                for r in registros
            ],
            columns=[
                "Cliente",
                "Município",
                "Órgão",
                "Plano",
                "Mensalidade (R$)",
                "Fim",
                "Situação",
            ],
        )
        st.dataframe(tabela, hide_index=True)
    itens = {r["id"]: r for r in registros}
    chave = st.selectbox(
        "Cadastro de assinatura",
        [None, *itens],
        format_func=lambda i: (
            "Nova assinatura"
            if i is None
            else f"{i} • {itens[i]['cliente']} • {itens[i]['orgao']}"
        ),
    )
    r = itens.get(chave, {})
    tag = f"contrato_{chave}_{r.get('revisao',0)}_{st.session_state.get('revcom',0)}"
    ibge = st.selectbox(
        "Município do contrato",
        list(CIDADES),
        format_func=lambda i: CIDADES[i][0],
        index=list(CIDADES).index(r["ibge"]) if r else 0,
        key=tag + "mun",
    )
    with acesso.banco() as sql:
        usuarios = {
            u["id"]: u["username"]
            for u in sql(
                "SELECT id,username FROM usuarios WHERE perfil='externo' AND municipio_ibge=?",
                ibge,
            )
        }
    ids = [None, *usuarios]
    with st.form(tag + ibge):
        a, b = st.columns(2)
        nome = a.text_input(
            "Cliente ou razão social", r.get("cliente", ""), max_chars=160
        )
        org = b.text_input("Órgão contratado", r.get("orgao", ""), max_chars=150)
        plano = a.text_input("Plano ou serviço", r.get("plano", ""), max_chars=100)
        valor = b.number_input(
            "Mensalidade (R$)",
            min_value=0.0,
            value=r.get("centavos", 0) / 100,
            format="%.2f",
        )
        inicio = a.date_input(
            "Início da vigência",
            date.fromisoformat(r["inicio"]) if r else hoje,
            format="DD/MM/YYYY",
        )
        fim = b.date_input(
            "Fim da vigência",
            date.fromisoformat(r["fim"]) if r else hoje + timedelta(days=364),
            format="DD/MM/YYYY",
        )
        estados = ["Vigente", "Suspensa", "Cancelada"]
        estado = a.selectbox(
            "Situação contratual",
            estados,
            index=estados.index(r.get("estado", "Vigente")),
        )
        uid = b.selectbox(
            "Usuário de referência",
            ids,
            index=ids.index(r.get("responsavel")) if r.get("responsavel") in ids else 0,
            format_func=lambda i: usuarios.get(i, "Sem vínculo"),
        )
        if st.form_submit_button("Salvar assinatura", type="primary"):
            try:
                salvar(user, nome, ibge, org, plano, valor, inicio, fim, estado, uid, r)
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.session_state.contrato_salvo = True
                st.session_state.revcom = st.session_state.get("revcom", 0) + 1
                st.rerun()
