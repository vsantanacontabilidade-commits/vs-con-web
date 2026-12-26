# VS Con • Gestão fiscal municipal

## Ativação

Use Python 3.12. Instale as dependências com `python -m pip install -r requirements.txt` e execute `streamlit run app.py`. Execute os testes com `python -m unittest`.

Antes de atualizar uma instalação existente, preserve uma cópia do banco e configure **VS_ADMIN_PASSWORD** no gerenciador de segredos do Streamlit ou no ambiente do servidor. Escolha uma senha exclusiva de pelo menos 15 caracteres. Nunca envie a senha ao GitHub. Reinicie o aplicativo. Na primeira execução, entre como **admin** e use **Alterar senha**. O segredo inicial só é usado quando falta um administrador ativo. Uma nova configuração do segredo não altera uma senha já migrada.

A migração revoga as credenciais administrativas legadas. Usuários externos no mesmo banco continuam cadastrados e seus hashes são atualizados no próximo acesso. Sem provisionamento válido, a entrada permanece suspensa. Cinco falhas bloqueiam a conta por 15 minutos. Após 30 minutos de inatividade a próxima interação exige novo login. Suspensões e alterações de senha invalidam as sessões na interação seguinte. A saída limpa os dados da sessão.

- **VS_ADMIN_TOTP** habilita o segundo fator opcional para o administrador. Configure o mesmo segredo Base32 no autenticador antes de ativar. Cada código vale uma vez.
- **DATABASE_URL** seleciona PostgreSQL. Use banco persistente com conexão protegida e cópias de segurança. Em banco vazio, a aplicação inicializa as tabelas. Trocar a conexão não transfere os usuários do SQLite.
- **VS_DB_PATH** indica um caminho SQLite persistente, se disponível. Sem essas opções, o arquivo local vs_con.db pode se perder quando a hospedagem for recriada, reativando o provisionamento inicial. Não use armazenamento temporário para cadastros em produção.

## Consultas e impressão

Escolha município, exercício, bimestre e periodicidade do RGF. Consulte os dados oficiais. O período do RGF é o último quadrimestre ou semestre completo até aquele bimestre no exercício. A periodicidade deve corresponder à adotada pelo ente. O painel informa ausências. O botão de atualização refaz as consultas. Em **Relatórios**, escolha o tema. **Impressão** mantém a seleção e prepara o PDF A4. Selecione o Poder no relatório de pessoal.

| Tema | Referência e método |
|---|---|
| Execução e resultado orçamentário | RREO 1. Receita realizada menos despesa liquidada nos bimestres 1 a 5 e empenhada no 6. O comparativo com empenhos aparece à parte. |
| Projeções | Acumulado dividido pelos meses encerrados e multiplicado por 12. A projeção de despesa usa empenhos. A financeira usa pagamentos. A estimativa não considera sazonalidade. |
| Fluxo financeiro | Receita realizada menos pagamentos do orçamento do exercício. O complemento opcional aceita saldo inicial e demais fluxos. Não apura superávit financeiro patrimonial. |
| Primário e nominal | RREO 6. Resultados, metas e componentes divulgados. |
| Saúde, educação e Fundeb | Síntese do RREO 14 quando disponível. Para detalhar 2026, use os modelos de entrada dos anexos 12 e 8 em **Fontes e importação**. |
| ETI | RREO 8, linha 15.2. Informe a linha publicada ou, para cálculo subsidiário, as linhas 6 e 12.2, inclusive RPNP sem caixa. A referência de 4% parte da linha 6. |
| Pessoal | RGF 1 por Poder, com evolução mensal, RCL ajustada e limites declarados. |
| RCL e restos a pagar | RREO 3 e 7. |

O PDF individual é uma adaptação para consulta. O Excel de 2026 preserva os quadros municipais da STN para os anexos 1, 6, 8 e 12 do RREO e 1 do RGF. Ele reúne o anexo de referência, inclusive quando dois temas usam o mesmo quadro. Projeções e fluxo financeiro são demonstrativos gerenciais. Verifique as lacunas e a aba **Conferir**, quando presente, antes de usar os dados. Os arquivos não substituem a publicação assinada do ente.

Os anexos complementares usam os modelos de entrada do próprio sistema. Transcreva apenas dados publicados, em reais e pontos percentuais, sem fórmulas. As importações permanecem na sessão e são descartadas na mudança de referência. O carregamento de XML, CSV e outras planilhas para conferência não alimenta os indicadores automaticamente.

## Fontes

- [MDF da STN](https://www.gov.br/tesouronacional/pt-br/contabilidade-e-custos/manuais/manual-de-demonstrativos-fiscais-mdf) e [15ª edição de 23/09/2026](https://sisweb.tesouro.gov.br/apex/cosis/manuais/mdf.v8). Os arquivos em modelos são recortes das Partes III e IV, com abas municipais selecionadas e ajustes de impressão. As linhas dos quadros complementares vêm das tabelas 8.3 e 12.2.
- [API Siconfi](https://apidatalake.tesouro.gov.br/docs/siconfi/) e [instruções do RREO de 2026](https://siconfi.tesouro.gov.br/siconfi/pages/public/arquivo/conteudo/2026_Regras_Gerais_e_Instrucoes_de_preenchimento_RREO.pdf).
