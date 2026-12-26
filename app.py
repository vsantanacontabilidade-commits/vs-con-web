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
        bimestre = st.selectbox(
            "Competência (RREO / TCE-SP)",
            options=[1, 2, 3, 4, 5, 6],
            index=4,
            format_func=lambda b: BIMESTRES_LABEL[b],
        )
    with c4:
        st.write("")
        st.write("")
        carregar = st.button("Atualizar Dados Oficiais", type="primary", use_container_width=True)

    if carregar:
        with st.spinner(f"Consultando dados oficiais de {mun_nome} no SICONFI e no TCE-SP..."):
            quad = 1 if bimestre <= 2 else (2 if bimestre <= 4 else 3)
            df_rreo = buscar_rreo(mun_ibge, ano, bimestre)
            df_rgf_e = buscar_rgf(mun_ibge, ano, quad, "E")
            df_rgf_l = buscar_rgf(mun_ibge, ano, quad, "L")
            tcesp = buscar_tcesp_periodo(mun_slug, ano, bimestre * 2) if mun_slug else {"despesas": pd.DataFrame(), "receitas": pd.DataFrame()}
            ipca_12m = buscar_ipca_12m()
            st.session_state["vs_con_data"] = {
                "mun_nome": mun_nome,
                "ano": ano,
                "bimestre": bimestre,
                "df_rreo": df_rreo,
                "df_rgf_e": df_rgf_e,
                "df_rgf_l": df_rgf_l,
                "tcesp": tcesp,
                "ipca_12m": ipca_12m,
            }

    pack = st.session_state.get("vs_con_data")

    aba_rel, aba_xml, aba_fontes, aba_imp = st.tabs([
        "Relatórios",
        "Entrada XML / TCE-SP",
        "Fontes e MSC",
        "Impressão e Exportação",
    ])

    with aba_rel:
        if not pack:
            st.info("Selecione o município, o exercício e a competência acima e clique em **Atualizar Dados Oficiais** para carregar os demonstrativos.")
        else:
            ind = extrair_todos_indicadores(pack["df_rreo"], pack["df_rgf_e"], pack["df_rgf_l"])
            df_tce_desp = pack["tcesp"]["despesas"]
            df_tce_rec = pack["tcesp"]["receitas"]

            df_tce_saude = filtrar_despesas_tcesp(df_tce_desp, ["saúde", "saude", "asps", "fms", "hospital", "ubs", "sus"])
            df_tce_ensino = filtrar_despesas_tcesp(df_tce_desp, ["educação", "educacao", "ensino", "mde", "escola", "creche"])
            df_tce_fundeb = filtrar_despesas_tcesp(df_tce_desp, ["fundeb"])
            df_tce_pessoal = filtrar_despesas_tcesp(df_tce_desp, ["vencimento", "salário", "salario", "folha", "pessoal", "encargo", "fgts", "inss", "rpps"])

            tot_saude = float(df_tce_saude["valor_num"].sum()) if not df_tce_saude.empty else 0.0
            tot_ensino = float(df_tce_ensino["valor_num"].sum()) if not df_tce_ensino.empty else 0.0
            tot_fundeb = float(df_tce_fundeb["valor_num"].sum()) if not df_tce_fundeb.empty else 0.0
            tot_pessoal = float(df_tce_pessoal["valor_num"].sum()) if not df_tce_pessoal.empty else 0.0

            k1, k2 = st.columns(2)
            k1.markdown(
                f'<div class="vs-card-kpi destaque-azul"><div class="rotulo">Resultado Orçamentário Acumulado</div><div class="valor">R$ {brl(ind["res_orc_acum"])}</div><div class="sub">Receita realizada − Despesa empenhada ({pack["bimestre"]*2:02d} meses)</div></div>',
                unsafe_allow_html=True,
            )
            k2.markdown(
                f'<div class="vs-card-kpi destaque-verde"><div class="rotulo">Resultado Financeiro da Execução</div><div class="valor">R$ {brl(ind["res_fin_exec"])}</div><div class="sub">Receita realizada − Despesa paga ({pack["bimestre"]*2:02d} meses)</div></div>',
                unsafe_allow_html=True,
            )

            st.write("")
            relatorio_sel = st.selectbox(
                "Selecione o relatório desejado:",
                [
                    "Resultados Fiscais",
                    "Saúde (15%)",
                    "Educação (MDE 25%)",
                    "FUNDEB",
                    "Saldo Financeiro",
                    "Pessoal (LRF)",
                ],
            )

            if relatorio_sel == "Resultados Fiscais":
                ipca = pack["ipca_12m"]
                taxa = regra_ipca_confiatta(ipca)
                st.markdown(html_resultados(ind, pack["bimestre"]), unsafe_allow_html=True)
                st.markdown(
                    f"""
                    <div class="vs-titulo-secao">Parâmetro de Projeção (IPCA — Banco Central, Série 13522)</div>
                    <table class="vs-tabela">
                      <thead><tr><th>IPCA Acumulado 12 Meses</th><th class="vs-num">Correção Aplicável</th><th>Critério Técnico</th></tr></thead>
                      <tbody><tr><td>{pct(ipca)}</td><td class="vs-num">{pct(taxa)}</td><td>Piso 1,50% • Meta 3,00% • Teto 4,50%</td></tr></tbody>
                    </table>
                    """,
                    unsafe_allow_html=True,
                )

            elif relatorio_sel == "Saúde (15%)":
                st.markdown(html_saude(ind, tot_saude), unsafe_allow_html=True)
                if not df_tce_saude.empty:
                    st.caption("Detalhamento das despesas de Saúde obtidas na API do TCE-SP:")
                    st.dataframe(formatar_tabela_tce(df_tce_saude), use_container_width=True, hide_index=True)
                else:
                    st.info("Nenhuma despesa filtrada para Saúde retornada pela API do TCE-SP nesta competência.")

            elif relatorio_sel == "Educação (MDE 25%)":
                st.markdown(html_educacao(ind, tot_ensino), unsafe_allow_html=True)
                if not df_tce_ensino.empty:
                    st.caption("Detalhamento das despesas de Educação obtidas na API do TCE-SP:")
                    st.dataframe(formatar_tabela_tce(df_tce_ensino), use_container_width=True, hide_index=True)
                else:
                    st.info("Sem despesas de Educação retornadas pela API do TCE-SP.")

            elif relatorio_sel == "FUNDEB":
                st.markdown(html_fundeb(ind, tot_fundeb), unsafe_allow_html=True)
                if not df_tce_fundeb.empty:
                    st.caption("Detalhamento das despesas do FUNDEB obtidas na API do TCE-SP:")
                    st.dataframe(formatar_tabela_tce(df_tce_fundeb), use_container_width=True, hide_index=True)
                else:
                    st.info("Sem despesas do FUNDEB retornadas pela API do TCE-SP.")

            elif relatorio_sel == "Saldo Financeiro":
                st.markdown('<div class="vs-titulo-secao">Demonstração do Saldo Financeiro (Orçamentário e Extraorçamentário)</div>', unsafe_allow_html=True)
                st.caption(
                    "As entradas e saídas orçamentárias são preenchidas automaticamente com os dados do SICONFI/TCE-SP. "
                    "Informe o saldo anterior e os movimentos extraorçamentários para apurar o saldo para o período seguinte."
                )
                rec_orc_auto = float(ind["rec_acum"] if ind["rec_acum"] is not None else (df_tce_rec["valor_num"].sum() if not df_tce_rec.empty else 0.0))
                desp_orc_auto = float(ind["desp_acum"] if ind["desp_acum"] is not None else (df_tce_desp["valor_num"].sum() if not df_tce_desp.empty else 0.0))

                cf1, cf2, cf3 = st.columns(3)
                with cf1:
                    saldo_ant = st.number_input("Saldo Financeiro Anterior (R$)", value=0.0, format="%.2f")
                with cf2:
                    ingr_extra = st.number_input("Entradas Extraorçamentárias (R$)", value=0.0, format="%.2f")
                with cf3:
                    disp_extra = st.number_input("Saídas Extraorçamentárias (R$)", value=0.0, format="%.2f")

                saldo_final = saldo_ant + rec_orc_auto + ingr_extra - desp_orc_auto - disp_extra
                st.markdown(
                    f"""
                    <table class="vs-tabela">
                      <thead><tr><th>Componente do Balanço Financeiro</th><th class="vs-num">Valor (R$)</th><th>Origem</th></tr></thead>
                      <tbody>
                        <tr><td>Saldo Financeiro do Período Anterior</td><td class="vs-num">{brl(saldo_ant)}</td><td>{selo('Informado / XML', 'cinza')}</td></tr>
                        <tr><td>(+) Entradas Orçamentárias (Receita Arrecadada)</td><td class="vs-num">{brl(rec_orc_auto)}</td><td>{selo('SICONFI / TCE-SP', 'azul')}</td></tr>
                        <tr><td>(+) Entradas Extraorçamentárias (Consignações e Retenções)</td><td class="vs-num">{brl(ingr_extra)}</td><td>{selo('Informado / XML', 'cinza')}</td></tr>
                        <tr><td>(-) Saídas Orçamentárias (Despesa Registrada)</td><td class="vs-num">{brl(desp_orc_auto)}</td><td>{selo('SICONFI / TCE-SP', 'azul')}</td></tr>
                        <tr><td>(-) Saídas Extraorçamentárias (Pagamentos e Repasses)</td><td class="vs-num">{brl(disp_extra)}</td><td>{selo('Informado / XML', 'cinza')}</td></tr>
                        <tr><td><strong>(=) Saldo Financeiro para o Período Seguinte</strong></td><td class="vs-num"><strong>{brl(saldo_final)}</strong></td><td>{selo_resultado(saldo_final)}</td></tr>
                      </tbody>
                    </table>
                    """,
                    unsafe_allow_html=True,
                )

            elif relatorio_sel == "Pessoal (LRF)":
                st.markdown(html_pessoal(ind, tot_pessoal), unsafe_allow_html=True)
                if not df_tce_pessoal.empty:
                    st.caption("Detalhamento das despesas de Pessoal e Encargos obtidas na API do TCE-SP:")
                    st.dataframe(formatar_tabela_tce(df_tce_pessoal), use_container_width=True, hide_index=True)
                else:
                    st.info("Sem despesas de Pessoal retornadas pela API do TCE-SP.")

    with aba_xml:
        st.subheader("Importação de Arquivos XML Audesp e Relatórios do TCE-SP")
        st.caption("Envie balancetes XML (padrão Audesp/Fiorilli), planilhas Excel ou arquivos CSV para conferência e cruzamento.")
        arquivos = st.file_uploader(
            "Selecionar arquivos (XML, CSV ou XLSX)",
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
                    st.success(f"Arquivo importado: **{arq.name}** ({len(df_x)} registros).")
            if partes:
                df_imp = pd.concat(partes, ignore_index=True)
                st.session_state["dados_importados"] = df_imp
                st.dataframe(df_imp, use_container_width=True, hide_index=True)
        elif "dados_importados" in st.session_state:
            st.dataframe(st.session_state["dados_importados"], use_container_width=True, hide_index=True)

    with aba_fontes:
        st.subheader("Relatórios por Fonte de Recurso e Matriz de Saldos Contábeis (MSC)")
        df_imp = st.session_state.get("dados_importados")
        if df_imp is not None and not df_imp.empty:
            cols_fonte = [c for c in df_imp.columns if "fonte" in c.lower() or "recurso" in c.lower()]
            if cols_fonte:
                col_f = st.selectbox("Coluna de Fonte de Recurso", cols_fonte)
                fonte_sel = st.selectbox("Filtrar por Fonte", ["Todas"] + sorted(df_imp[col_f].astype(str).unique().tolist()))
                st.dataframe(df_imp if fonte_sel == "Todas" else df_imp[df_imp[col_f].astype(str) == fonte_sel], use_container_width=True, hide_index=True)
            else:
                st.dataframe(df_imp, use_container_width=True, hide_index=True)
        elif pack and not pack["df_rreo"].empty:
            filtro = st.text_input("Buscar conta ou anexo no RREO (ex.: Saúde, FUNDEB, Fonte, Pessoal)")
            df_v = pack["df_rreo"]
            if filtro:
                df_v = df_v[df_v.apply(lambda r: filtro.lower() in str(r.values).lower(), axis=1)]
            st.dataframe(df_v, use_container_width=True, hide_index=True)
        else:
            st.info("Atualize os dados oficiais acima ou importe um arquivo na aba **Entrada XML / TCE-SP**.")

    with aba_imp:
        if not pack:
            st.info("Atualize os dados oficiais acima para liberar os relatórios de impressão.")
        else:
            ind = extrair_todos_indicadores(pack["df_rreo"], pack["df_rgf_e"], pack["df_rgf_l"])
            df_tce_desp = pack["tcesp"]["despesas"]
            tot_saude = float(filtrar_despesas_tcesp(df_tce_desp, ["saúde", "saude", "asps", "fms", "hospital", "ubs", "sus"])["valor_num"].sum()) if not df_tce_desp.empty else 0.0
            tot_ensino = float(filtrar_despesas_tcesp(df_tce_desp, ["educação", "educacao", "ensino", "mde", "escola", "creche"])["valor_num"].sum()) if not df_tce_desp.empty else 0.0
            tot_fundeb = float(filtrar_despesas_tcesp(df_tce_desp, ["fundeb"])["valor_num"].sum()) if not df_tce_desp.empty else 0.0
            tot_pessoal = float(filtrar_despesas_tcesp(df_tce_desp, ["vencimento", "salário", "salario", "folha", "pessoal", "encargo", "fgts", "inss", "rpps"])["valor_num"].sum()) if not df_tce_desp.empty else 0.0

            st.subheader("Central de Impressão em A4 (Ctrl + P) e Exportação Excel")
            tipo_rel = st.selectbox(
                "Selecione o relatório para visualização e impressão:",
                [
                    "Relatório Consolidado Completo",
                    "Resultados Fiscais e Orçamentários",
                    "Saúde (15%)",
                    "Educação (MDE 25%)",
                    "FUNDEB",
                    "Despesa com Pessoal (LRF)",
                ],
            )
            st.download_button(
                label="Baixar Base Completa SICONFI + TCE-SP (.xlsx)",
                data=gerar_excel_bytes(pack),
                file_name=f"VS_Con_{pack['mun_nome'].replace(' ', '_')}_{pack['ano']}_B{pack['bimestre']}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            st.markdown(
                f"""
                <div class="vs-cabecalho">
                  <div>
                    <h1>VS CON • {pack["mun_nome"]} · {BIMESTRES_LABEL[pack["bimestre"]]} / {pack["ano"]}</h1>
                    <p>{tipo_rel} • VS Santana Contabilidade LTDA</p>
                  </div>
                  <div class="vs-tag-topo">Pronto para Impressão</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if tipo_rel in ("Relatório Consolidado Completo", "Resultados Fiscais e Orçamentários"):
                st.markdown(html_resultados(ind, pack["bimestre"]), unsafe_allow_html=True)
            if tipo_rel in ("Relatório Consolidado Completo", "Saúde (15%)"):
                st.markdown(html_saude(ind, tot_saude), unsafe_allow_html=True)
            if tipo_rel in ("Relatório Consolidado Completo", "Educação (MDE 25%)"):
                st.markdown(html_educacao(ind, tot_ensino), unsafe_allow_html=True)
            if tipo_rel in ("Relatório Consolidado Completo", "FUNDEB"):
                st.markdown(html_fundeb(ind, tot_fundeb), unsafe_allow_html=True)
            if tipo_rel in ("Relatório Consolidado Completo", "Despesa com Pessoal (LRF)"):
                st.markdown(html_pessoal(ind, tot_pessoal), unsafe_allow_html=True)

    st.markdown(
        """
        <div class="vs-rodape">
          VS Santana Contabilidade LTDA • VS Con Web v7.0 • Dados oficiais obtidos via SICONFI (STN) e Portal da Transparência do TCE-SP / Audesp.
        </div>
        """,
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
