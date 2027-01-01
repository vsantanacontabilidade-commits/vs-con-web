# Conferência do VS Con

Execute na raiz do projeto em ambiente separado, com as dependências de requirements.txt instaladas. Os testes não alteram o banco dos clientes.

```sh
python -m unittest discover
python validar_tela_vs.py --saida resultados --processos 4
python validar_vs.py --historico VS_Con_Precisao_Sazonal_2025.html --saida resultados --processos 4
python validar_vs.py --testar-filtros resultados/orgaos.csv --saida resultados --processos 4
python validar_vs.py --base dez25 --ano 2025 --bimestre 6 --buscar --saida resultados
python validar_vs.py --base out26 --ano 2026 --bimestre 5 --buscar --saida resultados
python validar_vs.py --base poderes --ano 2025 --bimestre 6 --rgf --buscar --saida resultados
python validar_vs.py --base poderes --ano 2026 --bimestre 5 --rgf --buscar --saida resultados
```

Use uma pasta de base nova para atualizar as consultas. Separe cada ano e bimestre do RREO. Sem --buscar o teste usa somente a cópia local. Separe também as saídas para preservar versões. Use --guardar-pdf para guardar os documentos. O validador lê o texto dos PDFs mesmo quando descartados. O teste de tela simula a sessão local e verifica seletores, sem testar autenticação ou publicação.

O histórico externo também pode ser CSV UTF-8 com campos municipio;orgao;ano;mes;r;d separados por ponto e vírgula. Informe os nomes do cadastro, receita arrecadada e empenho acumulados em centavos inteiros. Deixe em branco os valores indisponíveis. O teste cobre os órgãos e períodos presentes no arquivo. Compare esse cadastro com a relação oficial vigente antes de concluir pela cobertura integral. A simulação dos filtros usa lançamentos artificiais e não comprova saldos.

O RREO testa os totais municipais e os percentuais disponíveis do Anexo 14. O RGF testa pessoal e RCL ajustada por Poder. Verifique mês efetivo, ausências, divergências e erros em cada CSV. A competência do RGF pode ser anterior ao mês consultado pela própria periodicidade da declaração. Ausência de dados não comprova falta de envio. Falhas retornam código diferente de zero. Com --estrito as pendências de dados e os cortes anteriores também impedem a aprovação. Uma comparação textual de totais não substitui a conciliação dos balancetes individuais ou a revisão visual da diagramação.
