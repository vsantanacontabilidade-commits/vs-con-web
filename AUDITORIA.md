# VS Con | Auditoria de competências

Esta é uma entrada independente no mesmo projeto. Usa o cadastro de municípios, os clientes do TCE-SP e Siconfi e os geradores de PDF existentes. Não altera a tela principal, as tabelas nem os documentos anteriores. O novo relatório inclui uma abertura e um resumo. O corpo dos documentos gerados pelos módulos existentes é incorporado sem redesenho.

## Execução

Na raiz do projeto, com as dependências de requirements.txt instaladas, execute em uma pasta privada. Os códigos Q e S representam quadrimestre e semestre. Informe o regime efetivo de cada Poder. O exemplo usa Q nos dois Poderes.

```sh
python -m unittest discover
python relatorios_auditados.py 3502903 --ano 2026 --executivo Q --legislativo Q --saida resultado
python relatorios_auditados.py 3502903 --ano 2026 --orgao "CÂMARA MUNICIPAL DE ARAÇOIABA DA SERRA" --saida resultado
```

Use o nome oficial exato do órgão cadastrado na origem. A opção --planilha aceita o modelo XLSX do VS Con para emendas, correspondente ao corte mensal contínuo. Cada execução gera uma pasta nova contendo relatorio.pdf e manifesto.json. O manifesto final identifica os cortes, competências ausentes, resultados por documento e SHA-256 do PDF. Descarte pastas sem manifesto final. Não publique os arquivos de saída automaticamente.

O código de saída 0 indica emissão dos documentos previstos sem lacuna temporal. O código 2 indica relatório parcial. O código 1 indica falha técnica, inclusive quando os demais documentos puderam ser preservados. Um PDF de auditoria sem dados financeiros não conta como demonstrativo financeiro gerado.

## Regras

Cada exercício vai de janeiro a dezembro. O padrão é 2026. Para auditar outro exercício encerrado informe --ano. As séries mensais usam movimentos de receita e despesa, exceto a Câmara, para a qual se exige somente despesa. Uma resposta vazia pode representar ausência de movimentação. O teste não presume entrega nem atribui valor zero. Cada mês é verificado separadamente. O cliente do TCE-SP respeita as pausas indicadas pelo serviço. Repita a execução quando o serviço voltar.

RREO e RGF têm calendários próprios. A auditoria de uma declaração verifica a identificação, o período e a presença do Anexo 1. Outros anexos podem estar incompletos. Se faltar um período, cada série usa apenas o trecho contínuo desde o início do exercício. A última competência encontrada aparece separadamente. A comparação entre TCE-SP e RREO só é feita no mesmo corte e com os quatro totais. Os dados do município não são atribuídos automaticamente a autarquias, institutos ou Câmaras. A consulta municipal inclui os dois Poderes quando informada a periodicidade. Sem a frequência, os respectivos relatórios aparecem sem base suficiente.

A marca comercial automática de uma lacuna é “POTENCIAL CLIENTE – Pendência a verificar”. A marca “POTENCIAL CLIENTE – Pendência de Envio Detectada” exige um Registro com Estado.CONFIRMADO e uma referência oficial, conferida pelo responsável, vinculada à mesma competência. O módulo verifica o formato da referência. Não autentica o teor do documento nem infere inadimplência de HTTP 503, mês corrente, ausência de movimento ou prazo ainda em curso.

## Conexão em Python

```python
from auditoria_competencias import Escopo
from relatorios_auditados import gerar

pdf, manifesto = gerar(Escopo("3502903", 2026), periodicidades={"E":"Q","L":"Q"})
print(manifesto["parcial"])
```

O chamador deve autorizar o acesso ao município e ao órgão antes da execução. A entrada de linha de comando é destinada ao operador local, sem servidor web. A função emitir recebe resultados de auditar e funções internas confiáveis que devolvem bytes de PDF ou None quando a base é insuficiente. Não aceite funções ou PDFs arbitrários de terceiros. A operação registra um erro por gerador e mantém os demais documentos. A validação de estrutura e número de páginas não é certificação contábil.
