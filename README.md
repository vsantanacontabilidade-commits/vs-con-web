# VS Con • Gestão fiscal municipal

## Ativação

Use Python 3.12. Instale as dependências com `python -m pip install -r requirements.txt` e execute `streamlit run app.py`. Execute os testes com `python -m unittest`.

Antes de atualizar uma instalação existente, preserve uma cópia do banco e configure **VS_ADMIN_PASSWORD** no gerenciador de segredos do Streamlit ou no ambiente do servidor. Escolha uma senha exclusiva de pelo menos 8 caracteres. Nunca envie a senha ao GitHub. Reinicie o aplicativo. Na primeira execução, entre como **admin** e use **Alterar senha**. O segredo inicial só é usado quando falta um administrador ativo. Uma nova configuração do segredo não altera uma senha já migrada.

A migração revoga as credenciais administrativas legadas. Usuários externos no mesmo banco continuam cadastrados e seus hashes são atualizados no próximo acesso. Sem provisionamento válido, a entrada permanece suspensa. Cinco falhas bloqueiam a conta por 15 minutos. Após 30 minutos de inatividade a próxima interação exige novo login. Suspensões e alterações de senha invalidam as sessões na interação seguinte. A saída limpa os dados da sessão.

- **VS_ADMIN_TOTP** habilita o segundo fator opcional para o administrador. Configure o mesmo segredo Base32 no autenticador antes de ativar. Cada código vale uma vez.
- **DATABASE_URL** seleciona PostgreSQL. Use banco persistente com conexão protegida e cópias de segurança. Em banco vazio, a aplicação inicializa as tabelas. Trocar a conexão não transfere os usuários do SQLite.
- **VS_DB_PATH** indica um caminho SQLite persistente, se disponível. Sem essas opções, o arquivo local vs_con.db pode se perder quando a hospedagem for recriada, reativando o provisionamento inicial. Não use armazenamento temporário para cadastros em produção.

## Acesso pela tela inicial

Em **Cadastrar-se**, informe nome, usuário, município e senha. O administrador confere os dados em **Administração → Cadastros pendentes** e aprova ou recusa a solicitação. Apenas a aprovação libera o perfil externo para o município indicado. Um pedido nunca substitui uma conta existente.

Em **Alterar senha**, informe usuário, senha atual e a nova senha duas vezes. Se houver segundo fator administrativo, informe o código. A troca invalida as sessões anteriores. Volte a **Entrar**. A troca exige a senha atual e respeita o bloqueio de tentativas.

## Importar ou digitar dados

Escolha um arquivo de movimentos (CSV, Excel, JSON ou ZIP), um XML AUDESP ou a digitação de saldos. No Excel use uma única aba ou abas nomeadas Receitas, Despesas e RCL. Importe cada base separadamente. Confira os meses antes de emitir o documento.

Nas consultas oficiais, o sistema procura links diretos para arquivos municipais de receitas e despesas no portal do TCE-SP, tenta o CSV anual de receitas e consulta pela API os meses que faltam. O limite para o arquivo compactado é de 75 MB. As bases estaduais de despesas que excedem esse limite exigem um recorte municipal. A disponibilidade dos arquivos e dos meses depende do portal.

## Seleção de vários quadros

Em **Relatórios**, ative **Selecionar vários quadros**. Marque os temas individualmente, use **Marcar todos** ou **Limpar seleção**. A lista acompanha a origem escolhida.

Na consulta oficial, o relatório abre automaticamente com os dados disponíveis e a análise de cada quadro aplicável. Para dados inseridos manualmente, escolha **Gerar PDF da seleção** para visualizar e baixar um único PDF A4 na ordem do menu ou **Imprimir seleção**. A lista de quadros sem dados aparece antes da impressão. Se houver ausências, confira e use **Imprimir** para prosseguir com os disponíveis. Os quadros individuais mantêm a identificação da fonte, da competência e a numeração própria. Para o leiaute de anexo MDF em A3, use a seleção individual.

Se marcar pessoal ou RGF, confira a periodicidade e o Poder. O sistema consulta o último período completo até o fim do intervalo selecionado. O RREO e o RGF incluem todos os anexos disponíveis na respectiva declaração e podem repetir informações dos temas individuais.

## Consultas e impressão

O login solicita credenciais. O município e a abrangência ficam em Relatórios. Os usuários municipais continuam vinculados ao município autorizado. O sistema abre em **Relatórios**. Para ver os principais saldos em uma tabela, escolha **Resumo da execução orçamentária**. Escolha município e exercício. Em **Relatórios**, selecione o relatório desejado. Em **Execução da Receita** e **Execução da Despesa**, digite **Mês inicial** e **Mês final** de 1 a 12. Repita o número para um só mês. O consolidado soma os registros dos órgãos disponíveis, sem eliminar operações entre órgãos. Escolha **Prefeitura**, **Câmara**, **Autarquias**, **Institutos** ou **Outros órgãos**. Se houver mais de um resultado, selecione o órgão pelo nome. O agrupamento é uma sugestão baseada no nome publicado. **Isolado por nome** permite consultar a lista inteira, inclusive siglas. Na inclusão manual, informe a categoria e o código da entidade para os valores isolados. Os quadros de execução do TCE-SP mostram **No mês** para o mês final e **Acumulado** para o intervalo escolhido. Para comparar outubro com janeiro a outubro, use 1 e 10. Os eventos da despesa aparecem separados. Um traço indica ausência de registro. O RREO do Siconfi apresenta apenas o acumulado nesses quadros. A falta de meses é indicada na tela e no PDF. No lote por órgão ou fonte entram apenas a execução e as emendas compatíveis.

Para XML AUDESP e inclusão manual, escolha o mês final em **Mês de referência**. Na execução individual ou na seleção apenas de receita e despesa, informe o mês inicial. Se começar após janeiro, o sistema subtrai os saldos do mês anterior ao início, da mesma entidade, abrangência e origem. Para apurar o movimento do mês final, inclua também o saldo acumulado do mês imediatamente anterior ao final, exceto em janeiro. Nos demais relatórios, mantenha os períodos próprios de cada demonstrativo.

- **RREO • Relatório Resumido da Execução Orçamentária** solicita o bimestre.
- **RGF • Relatório de Gestão Fiscal** solicita o quadrimestre ou semestre e o Poder. **Despesa com Pessoal** usa esses mesmos parâmetros.
- Após consultar o RREO ou o RGF, escolha todos os anexos disponíveis ou apenas um. A cópia em PDF reúne os dados retornados pelo Siconfi. Os modelos municipais do MDF continuam nos relatórios individuais.
- A consulta geral não requisita o RGF. Para exportar a declaração do RGF em Excel, abra **Dados da declaração** no relatório correspondente.

Em **Consultar dados oficiais**, o sistema busca receitas e despesas mensais no Portal da Transparência Municipal do TCE-SP no intervalo escolhido. Em **Relatórios**, selecione **Execução da Receita** ou **Execução da Despesa** e escolha **TCE-SP** em **Fonte da execução**. Confira os meses recebidos em **Relatórios → Conferir meses recebidos do TCE-SP**. Mantenha a página aberta. O sistema busca o mês final e os 11 anteriores, atualiza a prévia conforme os retornos e preserva os meses recebidos. Em caso de limite do portal, aguarda o prazo informado e tenta até oito rodadas. Para outras falhas temporárias, tenta até três. Confira a cobertura antes de imprimir um relatório parcial. Ao importar um retorno do portal, confira o município e o exercício. As fontes permanecem separadas para evitar duplicidade.

Em **Relatórios**, as tabelas e os botões **Imprimir** e **Gerar e baixar PDF** aparecem antes do diagnóstico de cobertura. Somente no consolidado de janeiro até o fim de um bimestre, se a fonte selecionada for TCE-SP e não houver registros para o tema, o sistema exibe o RREO disponível para o mesmo período, com aviso e identificação da fonte no PDF. Em consulta parcial, apenas os registros recebidos do TCE-SP entram no relatório.

Ative **Visualizar PDF** no próprio relatório para conferir as páginas antes de imprimir.

| Tema | Referência e método |
|---|---|
| Execução e resultado orçamentário | RREO 1. Receita realizada menos despesa liquidada nos bimestres 1 a 5 e empenhada no 6. O comparativo com empenhos aparece à parte. |
| Projeções | Acumulado dividido pelos meses encerrados e multiplicado por 12. A projeção de despesa usa empenhos. A financeira usa pagamentos. A estimativa não considera sazonalidade. |
| Fluxo financeiro | Receita realizada menos pagamentos do orçamento do exercício. O complemento opcional aceita saldo inicial e demais fluxos. Não apura superávit financeiro patrimonial. |
| Primário e nominal | RREO 6. Resultados, metas e componentes divulgados. |
| Saúde, educação e Fundeb | Síntese do RREO 14 quando disponível. Para detalhar 2026, use os modelos de entrada dos anexos 12 e 8 em **Relatórios → Importar e exportar dados**. |
| ETI | RREO 8, linha 15.2. Informe a linha publicada ou, para cálculo subsidiário, as linhas 6 e 12.2, inclusive RPNP sem caixa. A referência de 4% parte da linha 6. |
| Pessoal | RGF 1 por Poder, com evolução mensal, RCL ajustada e limites declarados. |
| RCL e restos a pagar | RREO 3 e 7. |

O PDF individual é uma adaptação para consulta. Para 2026, **Formato do PDF → Anexo completo • MDF 15** apresenta as tabelas municipais em A3 paisagem. O Excel e o PDF seguem os quadros dos anexos 1, 3, 6, 7, 8 e 12 do RREO e 1 do RGF. O leiaute de impressão foi adaptado para a leitura com a marca VS. Os anexos 8 e 12 exigem os respectivos complementos. Ele reúne o anexo de referência, inclusive quando dois temas usam o mesmo quadro. Projeções e fluxo financeiro são demonstrativos gerenciais. Verifique as lacunas e a aba **Conferir**, quando presente, antes de usar os dados. Os arquivos não substituem a publicação assinada do ente.

Os anexos complementares usam os modelos de entrada do próprio sistema. Transcreva apenas dados publicados, em reais e pontos percentuais, sem fórmulas. As importações permanecem na sessão e são descartadas na mudança de referência. O carregamento de XML, CSV e outras planilhas para conferência não alimenta os indicadores automaticamente.

## Fontes

- [MDF da STN](https://www.gov.br/tesouronacional/pt-br/contabilidade-e-custos/manuais/manual-de-demonstrativos-fiscais-mdf) e [15ª edição de 23/09/2026](https://sisweb.tesouro.gov.br/apex/cosis/manuais/mdf.v8). Os arquivos em modelos são recortes das Partes III e IV, com abas municipais selecionadas e ajustes de impressão. As linhas dos quadros complementares vêm das tabelas 8.3 e 12.2.
- [API Siconfi](https://apidatalake.tesouro.gov.br/docs/siconfi/) e [instruções do RREO de 2026](https://siconfi.tesouro.gov.br/siconfi/pages/public/arquivo/conteudo/2026_Regras_Gerais_e_Instrucoes_de_preenchimento_RREO.pdf).

## Execução mensal

A tela inicial **Relatórios** reúne a execução, a importação e as fontes de dados. Em **Origem dos dados**, escolha **Importar ou digitar dados** e depois **XML AUDESP** ou **Digitar saldos**, selecione município, exercício e mês. O modo mensal não consulta o Siconfi ou o portal do TCE-SP. Para usar XML, selecione o arquivo e clique em **Validar e importar XML**. Confira os saldos e exporte para Excel antes de sair.

Em **Relatórios**, o modo mensal oferece execução da receita e da despesa, projeções de receita e despesa, resultado orçamentário, relatório e projeção financeira e resumo da execução mensal. Dados ausentes permanecem em branco ou com traço. Os demais temas dependem de detalhamento adicional e ficam em **Consultas oficiais**.

- **Inclusão manual** recebe a receita realizada líquida e as despesas empenhadas, liquidadas e pagas, acumuladas desde janeiro. Selecione o mês, indique se o dado é isolado ou consolidado e deixe em branco os valores desconhecidos.
- **XML do AUDESP** recebe o BalanceteContabilGeral por conta contábil. A leitura é experimental, com testes de estrutura e sem homologação do XSD de 2026. Não há acesso ao ambiente de remessa do TCE. Verifique o [leiaute do exercício](https://www.tce.sp.gov.br/audesp/documentacao/xsds-audesp-balancetes-2026) e o [plano de contas](https://www.tce.sp.gov.br/audesp/documentacao/plano-contas-2026).
- A rotina confere o descritor, saldos e movimentos de cada conta relevante, exige códigos de nove posições e evita somar contas sintéticas com as analíticas. Usa o saldo credor menos o devedor de 6212 e 6213 para receita líquida, 62213 para empenhos, 6221303 mais 6221304 para liquidações e 6221304 para pagamentos. Sem os saldos sintéticos necessários, o indicador fica indisponível. Confira lançamentos de encerramento e diferenças de escopo.
- Para comparar os saldos, alterne para **Consultas oficiais** e consulte o bimestre correspondente. A conferência com o Anexo 1 do RREO compara apenas o consolidado no mês final do bimestre. RREO e RGF continuam vindos do Siconfi. A importação não altera as declarações. Use **Relatórios → Importar e exportar dados** para exportar os saldos antes de mudar de contexto ou sair. A aplicação não arquiva as inclusões de forma permanente.

## Outras fontes abertas

Em **Origem dos dados → Transparência SP**, o sistema consulta a [API comunitária](https://transparenciasp.com.br/portal/api/cidades.php) e mostra a competência da própria cidade. A consulta usa o último acumulado publicado, com cache de uma hora. O botão de atualização renova a leitura. A fonte é independente dos XMLs e dos demonstrativos oficiais. O portal não fornece por essa rota os lançamentos individuais de cada mês. Os totais são apresentados sem somar os eventos.

Em **Relatórios → Consultas oficiais → Importar e exportar dados → Movimentos • CSV, Excel, JSON ou ZIP**, consulte o [catálogo do Tribunal](https://transparencia.tce.sp.gov.br/conjunto-de-dados). A busca direta de receitas anuais e RCL depende da publicação e do leiaute do arquivo. A importação aceita XLSX com aba única ou abas por tipo, lista JSON, CSV ou um ZIP com um CSV, de até 75 MB enviados. Para despesas, use um recorte completo por município e competência ou consulte a [API mensal](https://transparencia.tce.sp.gov.br/apis). O portal ainda indica 2014 a 2019 na documentação da API, embora haja respostas posteriores.

O CSV deve conter município, ano e mês. Receitas precisam ainda de órgão e vl_arrecadacao. Despesas exigem órgão, evento e vl_despesa. Para RCL use uma linha por competência com o campo rcl. A rotina reconhece variações desses cabeçalhos e filtra município e exercício. Meses já preenchidos não são somados novamente. A RCL mensal fica separada do Anexo 3 do RREO. A dívida ativa tem link para o catálogo, sem importação automática.


## Conferência dos dados

- **Atualizar consulta** tenta obter receitas e despesas do mês final e dos 11 anteriores, inclusive de outro exercício. O intervalo fiscal fica separado. Um limite de requisições pode interromper a busca. A carga de receitas tenta também o CSV anual do Tribunal para as lacunas. Despesas em massa exigem recorte municipal. Consulte o histórico mensal e os avisos. O Siconfi traz valores de encerramento de bimestre, sem atribuir o valor bimestral ao mês. Um RREO anterior é exibido separadamente, só como referência.
- Para importar movimentos, informe município, ano, mês, órgão e vl_arrecadacao ou evento e vl_despesa. Para separar fontes, use fonte_recurso ou fonte_stn. Preserve os códigos como texto. O código STN não é inferido do código municipal. A seleção de uma fonte exclui linhas sem identificação. Para substituir um mês, envie todos os movimentos daquela competência. Inclusão manual e saldos XML identificados são mantidos por entidade e par de fontes. A leitura do XML depende da estrutura reconhecida.
- Para **Lei 4.320/64**, selecione janeiro como início, baixe o modelo de conferência e preencha as abas necessárias até o mês final. Os comparativos dos Anexos 10 e 11 têm quadros complementares com os campos de execução. Não inclua subtotais ou consolidados junto às linhas por órgão. O arquivo deve corresponder ao município, exercício e competência da tela. No lote ele tem prioridade. Na seleção individual, escolha a planilha como origem da execução.
- Em **Emendas impositivas**, use uma linha por movimento. Relacione autor, emenda, objeto, beneficiário, fonte, processo, conta ou justificativa, pagamentos e documentos. O sistema recusa ID repetido no arquivo. Mantenha o original e os documentos em arquivo próprio. A conferência de sessão não mantém histórico de alterações nem publica em portal de transparência.
- **Saúde e ensino** usam as bases próprias dos anexos 12 e 8, com despesas computáveis após deduções. Confira eventual percentual local superior ao piso federal. **Fundeb** usa a receita total já com rendimentos e a despesa do exercício. Para os 70%, exclui VAAR e utiliza o valor após deduções da linha 15.1. Para **Pessoal**, use o RGF Anexo 1, a DTP e a RCL ajustada de 12 meses do respectivo Poder. A síntese do Anexo 14 é usada quando não há detalhamento. Não se recompõem bases dividindo por percentuais arredondados.

Referências de conferência: [Lei 4.320/64](https://www.planalto.gov.br/ccivil_03/leis/l4320.htm), [LRF](https://www.planalto.gov.br/ccivil_03/leis/lcp/lcp101.htm), [Constituição Federal](https://www.planalto.gov.br/ccivil_03/constituicao/constituicao.htm), [LC 141](https://www.planalto.gov.br/ccivil_03/leis/lcp/lcp141.htm), [Lei do Fundeb](https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2020/lei/l14113.htm) e [Manual de Emendas do TCE-SP](https://tce.sp.gov.br/sites/default/files/publicacoes/Manual_Emendas_Or%C3%A7ament%C3%A1rias_Impositivas%20Revisado.pdf). Os quadros são para conferência e dependem da integridade das bases e da revisão do responsável.


## Cenários até 31/12 e perfis de análise

Em Consultas oficiais, escolha a abrangência antes do relatório. Prefeitura e Consolidado oferecem os 21 quadros. Câmara, autarquias, institutos e demais órgãos oferecem 13. Ficam fora da lista ensino, Fundeb, ETI, restos a pagar, saúde, conferência com RREO, resumo da execução e RREO. Para reunir a análise, use **Selecionar vários quadros → Marcar todos**. O PDF identifica os demonstrativos municipais ou por Poder. Os quadros sem dados são listados à parte.

Para **Receita Projetada**, **Despesa Projetada** ou **Projeção Financeira**, comece em janeiro e escolha o mês de corte. Abra **Projeções até 31/12**. A consulta consolidada em fechamento bimestral tenta obter o RREO equivalente do ano anterior e o de dezembro. O histórico de receita é a diferença desses acumulados. O fator de empenho usa a diferença dos empenhos dividida pelo saldo de dotação do corte anterior. A taxa de correção começa em zero, editável. O arquivo Resultados traz a taxa já calculada e as premissas da aba municipal. Em Prefeitura, confirme que o arquivo corresponde ao órgão. Os valores manuais ou de planilha são da sessão.

Nos cenários I e III, some à arrecadação atual os meses restantes do ano anterior com a correção indicada e aplique o fator histórico ao saldo a empenhar. Nos cenários II e IV, use o orçamento de receita e todo o saldo de dotação. Geral e Tesouro são visões sobrepostas. O Tesouro considera a receita 01 e despesas 01 e 91. A liquidez desconta restos a pagar, liquidados em aberto, empenhos a liquidar e obrigações extraorçamentárias, soma receita futura e desconta novos empenhos e repasses pendentes. O resultado orçamentário antes dos repasses é distinto da liquidez. Ausências ficam sem cálculo. A projeção é gerencial.

## Gerencial do Executivo

Em Relatórios → Consultas oficiais, selecione o município e o fechamento desejado. A consulta gerencial usa o RREO do período e o último RGF do Executivo disponível até o mês escolhido, dentro do exercício. A data da despesa com pessoal é indicada no quadro. A execução e os mínimos de aplicação são municipais. Os restos a pagar são do Executivo. O quadro de pessoal distingue o Executivo, o Legislativo e o Município quando há bases compatíveis. O recorte por órgão, as importações e a seleção de anexos continuam disponíveis separadamente.

As duas primeiras páginas mostram os resultados do Anexo 14 e comparam o saldo orçamentário com o cálculo a partir do Anexo 1. Até outubro usa-se a despesa liquidada e, no encerramento, a empenhada. A projeção linear anualiza o acumulado por média simples, sem ajuste sazonal. Meses sem publicação, percentual ausente e saldo nulo são situações distintas. Os indicadores parciais não certificam o encerramento.

Para validar, compare previsão, dotação e estágios da execução com o Anexo 1, os restos do Executivo e os resultados com o Anexo 14 e a relação entre DTP e RCL ajustada com o Anexo 1 do RGF. Teste também o encerramento, valores ausentes e troca de município. Execute python -m unittest -q para os testes automatizados.

## Consulta por órgão e conferência fiscal

Em **Relatórios → Consultas oficiais → Abrangência • órgão público**, escolha o grupo ou o órgão por nome. Escolha **Gerencial** e use todas as fontes, fonte de recurso ou fonte STN. Após a consulta, escolha o órgão e o código disponíveis para recalcular o resumo. Para consultar uma fonte em todos os órgãos, escolha Consolidado e filtre pelo código. Os índices do município e do Poder são apresentados à parte. A projeção por média exige cobertura desde janeiro. Em Importar e exportar dados é possível complementar os dados por planilha desde janeiro. Confira a entidade identificada nos movimentos e os meses recebidos. Um grupo de entidades não representa automaticamente todo o Poder.

Em **Consolidado → Gerencial → Todas as fontes → Apurar com balancetes**, baixe o modelo CSV e informe os saldos acumulados de cada rubrica. Use o mesmo esquema para XLSX. Deixe em branco o que não conseguiu conferir. O leitor de PDF foi testado com o par Balancete da Receita por Fonte de Recursos e AGRREO de Araçoiaba da Serra em outubro de 2026. Outros leiautes e ajustes de dezembro podem exigir o modelo. Selecione **Consultar dados oficiais**. Confira os alertas antes de distribuir o relatório.

O resumo cruza saldos e anexos do Siconfi. A projeção gerencial usa a receita dos mesmos meses do ano anterior e corrige apenas a parcela futura. As referências parciais são gerenciais e dependem do período, do Poder e das deduções aplicáveis. A conferência documental dos limites, das fontes vinculadas e das emendas continua necessária.

## Relatório gerencial integrado

Em **Relatórios → Consolidado → Gerencial → Todas as fontes**, escolha o fechamento e clique em **Consultar dados oficiais**. A consulta traz os movimentos do TCE-SP em segundo plano, a RCL por competência e as declarações do Siconfi. O acompanhamento mensal cobre o exercício até o fechamento. Os onze meses anteriores ao mês selecionado são buscados para compor a janela móvel. Uma solicitação recusada por limite do portal volta à fila após o prazo de espera. A RCL de uma competência já abrange doze meses.

O seletor **PDF e impressão** oferece o relatório completo, cada seção e quadros individuais. O arquivo baixado e a impressão usam as mesmas páginas. Os totais fiscais dão preferência aos demonstrativos declarados, depois aos saldos complementares e, para a execução, aos movimentos com cobertura desde janeiro. Não se somam fontes alternativas. A diferença na conferência é o acumulado recebido menos o declarado. Verifique órgãos ausentes e operações intraorçamentárias mesmo quando houver registros em todos os meses.

**Apurar com balancetes** permite complementar rubricas de saúde, ensino, Fundeb, pessoal, dívida e resultados. Os dados do portal podem não identificar fonte, função ou subfunção da despesa. Nesses casos, importe a classificação no modelo de conferência do órgão. Nunca atribua um total municipal a uma fonte isolada.

**Duodécimos e suplementação** disponibiliza uma planilha por município, exercício e mês. Preencha os parâmetros e as abas necessárias sem alterar os títulos. Informe, mês a mês, o valor devido de acordo com a legislação local e a data em que se completou o repasse. O teto constitucional da Câmara é separado da autorização orçamentária. Os saldos devolvidos não reduzem o repasse bruto exibido.

Em **Alterações**, separe por ato, item e fonte. Use o tipo Suplementar LOA somente para parcelas computáveis na autorização geral. Confira a lei, a LDO, os decretos e eventuais exceções antes de marcar o registro como completo. Os percentuais de 80% e 90% são avisos internos. O simulador confronta a nova operação com o saldo da autorização e com o recurso informado. Uma projeção positiva de arrecadação não autoriza por si só abrir créditos. Verifique a vinculação por fonte, os comprometimentos, as deduções e os atos autorizadores.

Referências oficiais: [TCE-SP](https://transparencia.tce.sp.gov.br/apis), [bases abertas](https://transparencia.tce.sp.gov.br/conjunto-de-dados), [Constituição, arts. 29-A, 167 e 168](https://www.planalto.gov.br/ccivil_03/constituicao/constituicao.htm), [Lei 4.320/64, arts. 7 e 40 a 43](https://www.planalto.gov.br/ccivil_03/leis/l4320compilado.htm) e [MDF da STN](https://www.gov.br/tesouronacional/pt-br/contabilidade-e-custos/manuais/manual-de-demonstrativos-fiscais-mdf).

## Histórico fiscal e coleta automática

Em **Administração → Base fiscal e atualização automática**, confira os períodos gravados, acompanhe o retorno por município ou antecipe e pause a coleta. A primeira consulta oficial de execução inclui o município na agenda. Pausar a rotina preserva o histórico e mantém as consultas manuais disponíveis.

- O VS Con grava somente as respostas oficiais do TCE-SP, a RCL e os demonstrativos do Siconfi. Não incorpora à base comum planilhas, XML enviados pelo usuário ou ajustes digitados. A cópia de movimentos mantida no banco omite o nome e o identificador do fornecedor.
- A chave inclui IBGE, exercício, período e tipo de base, distinguindo Poder e periodicidade no RGF. Cada nova resposta válida substitui a anterior daquela competência. O registro não é uma trilha de todas as retificações. Uma falha ou resposta vazia preserva a última cópia. Os avisos identificam a recuperação.
- O agendador do aplicativo verifica a fila a cada minuto. Às 3h de Brasília, processa os 12 últimos meses encerrados, incluindo a virada de exercício. Tenta preencher lacunas e revisa os dois meses mais recentes diariamente e os outros a cada semana. Consulta RCL, último bimestre encerrado do RREO e último quadrimestre ou semestre encerrado do RGF de cada Poder. Datas de publicação podem variar.
- **Evolução mensal** permite comparar arrecadação e uma etapa da despesa de cada vez, por órgão e fonte. O acumulado é interrompido na primeira lacuna de cada série. A consulta usa os movimentos mensais e não distribui saldos anuais entre os meses.
- A rotina só roda enquanto o processo está ativo. Se o servidor dormir, tarefas vencidas serão retomadas na próxima inicialização. Para funcionar independentemente do site, programe a execução periódica de `python atualizacao.py` em um serviço ativo com o mesmo PostgreSQL e as dependências de requirements.txt. O comando processa apenas tarefas vencidas. A opção `VS_COLETA_AUTOMATICA=0` desliga apenas o agendador interno. A reserva no banco impede que dois processos iniciem a mesma tarefa durante a janela de duas horas.
- As tabelas fiscal_oficial e fiscal_coleta são criadas automaticamente. Use a conexão persistente já configurada e faça backup antes de trocar de servidor. A rotina não transfere dados entre bancos. Para operar em hospedagem temporária, use o PostgreSQL externo indicado em Ativação. Mantenha segredos fora do repositório.

## Parecer e carteira de clientes

Em **Relatórios → PDF e impressão → Parecer técnico • minuta**, confira a síntese, os alertas preventivos e a comparação com o mesmo intervalo do exercício anterior. A versão resumida destaca até três ocorrências. A minuta exige revisão contábil antes da emissão. Uma divergência entre bases exige conciliação e uma meta anual ainda não alcançada no período intermediário exige acompanhamento.

O consolidado compara os RREO do Siconfi. Na consulta por órgão ou fonte, o sistema usa os movimentos mensais com os mesmos filtros nos dois exercícios. Para completar a série anterior, use **Buscar meses pendentes**. Meses ausentes impedem a soma daquela série. A variação é nominal e só exibe percentual com base anterior positiva. O alerta de ritmo dos empenhos indica aumento percentual superior ao da arrecadação.

Em **Administração → Clientes e assinaturas**, o administrador pode cadastrar e editar contratos por município e órgão, definir vigência, mensalidade e situação, e associar um usuário externo do município. Vencimentos em até 30 dias são destacados. Os registros ficam em contratos_vs no banco configurado, com eventos na auditoria. O controle é interno, sem faturamento, cobrança ou alteração automática de acesso.

## Projeção e repasses à Câmara

Em **Relatórios → Gerencial**, consulte o município e abra **PDF e impressão**. O consolidado abre no resumo. **Projeção até 31/12** compara orçamento e arrecadação geral com a Fonte 01. O RREO do fim do exercício anterior menos o acumulado do período equivalente fornece os meses por realizar. A estimativa corrige apenas esses meses pela taxa do cenário. Para a Fonte 01 e os recortes, o sistema usa movimentos do mesmo filtro. Sem histórico futuro completo, a receita usa a média mensal do exercício quando há acumulado suficiente. O gerencial apresenta dois cenários independentes de novos empenhos, sem inflação na despesa. Multiplica-se a dotação atualizada dividida por 12 ou os empenhos acumulados divididos pelo número de meses executados pela quantidade de meses em aberto. O resultado de cada cenário é a receita projetada menos os empenhos realizados e os novos empenhos estimados. Os gráficos permitem alternar colunas, linhas e tabela, acumular movimentos e mostrar o saldo de uma etapa por vez.

A rotina diária atualiza os RREO de comparação, a MSC e, após completar a janela de 12 meses, busca até três competências anteriores de receitas por rodada. Depende de servidor ativo e disponibilidade das APIs. A base de desembolsos pode omitir fontes. Complete o orçamento, as despesas classificadas e os saldos financeiros em **Dados complementares e ajustes da projeção**. A margem antes de novos empenhos requer o mesmo perímetro de caixa, restos, compromissos, obrigações e repasses, sem duplicar transferências internas.

**Duodécimos da Câmara** usa os movimentos de crédito menos débito da conta 451120200, órgão 20231, na [MSC patrimonial do Siconfi](https://apidatalake.tesouro.gov.br/docs/siconfi/). A consulta automática guarda os resultados por competência, tenta novamente as lacunas e preserva registros anteriores identificados. A transferência financeira não é inferida dos empenhos ou pagamentos orçamentários do TCE-SP. O modelo de controles complementa datas, valores devidos, devoluções e folha. Havendo divergência, o valor informado prevalece para análise e o relatório conserva as duas origens para conciliação. O controle da Câmara abrange todas as fontes. Não comprova a data do repasse apenas com o valor da MSC.

## Conferência da execução mensal e das fontes

O gerencial consolidado abre com os movimentos mensais, as receitas identificadas e as despesas por função quando disponíveis. O total do período soma cada coluna completa, sem acumular a RCL móvel. Prioriza lançamentos do TCE-SP e complementa meses ausentes pela diferença entre saldos finais consecutivos da [MSC orçamentária](https://apidatalake.tesouro.gov.br/docs/siconfi/). Janeiro usa o saldo de janeiro. A receita líquida considera realização e deduções. Os empenhos incluem os quatro estágios 6221301 a 6221304, a liquidação considera 6221303 e 6221304 e o pagamento usa 6221304. A apuração mantém os sinais dos saldos. As etapas da despesa não devem ser somadas.

Em **PDF e impressão → Fontes STN**, confira os saldos acumulados de janeiro até o mês selecionado. A classe 5 informa o orçamento inicial e a classe 6, os saldos de execução. A dotação atualizada reúne créditos disponíveis, indisponíveis e empenhados. As diferenças de dotação e pagamento frente ao RREO aparecem no quadro. A classificação STN é independente da fonte local e não substitui o código do AUDESP. Quando há identificação compatível, o gerencial também permite filtrar pelo código STN. A MSC municipal não individualiza todas as entidades do Executivo. O filtro isolado mantém os registros do órgão, com uso do código 20231 apenas para Câmara.

A consulta de repasses busca o movimento patrimonial da Câmara e, após nova tentativa, usa a diferença de saldos de dois meses consecutivos da mesma conta para suprir lacunas. Meses sem cobertura permanecem pendentes. A coleta diária também guarda a MSC orçamentária por município, competência e classe.
