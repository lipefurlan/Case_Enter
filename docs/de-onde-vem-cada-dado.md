# De onde vem cada dado

Todo número da carta, da tela de revisão e do PDF sai de um arquivo de entrada ou de uma conta em Python. A IA não calcula nada: ela recebe a ficha pronta e o verificador rejeita qualquer número que não esteja nela.

Arquivos de cada cliente: `web-app/clients/<cliente>/data/`. Os originais do case estão em `data/`.

## Carteira do cliente

| Dado | De onde vem |
|---|---|
| Patrimônio total, total investido, saldo em caixa | Extrato da XP (`portfolio.txt`, página 1 do PDF do extrato) |
| Ações que o cliente tem (LREN3, MRFG3, ARZZ3, HAPV3), posição em R$ e quantidade | Extrato da XP, bloco "Ações" e detalhes de cada ação |
| Fundos, CDB e outros títulos, com posição em R$ | Extrato da XP, blocos "Fundos de Investimentos" e "Renda Fixa" |
| Vencimento do CDB C6 | Extrato da XP |
| Perfil de risco (Moderado) | Questionário de perfil (`risk_profile.txt`) |

## Alocação por classe (gráfico "Onde sua carteira está")

`engine/facts.py` soma as posições do extrato em quatro classes e divide pelo patrimônio total, com o caixa incluído:

- **Ações:** as ações do extrato, mais fundos com "FIA" no nome.
- **Renda fixa:** os títulos do extrato, mais fundos com "FIRF" no nome.
- **Multimercado:** os fundos com "FIM" no nome.
- **Caixa:** o saldo disponível.

A regra que separa os fundos pelo nome está em `engine/portfolio_parser.py`, na função `fund_class`.

O extrato da XP mostra a % sobre o total investido (ações 19,32%). O app mostra a % sobre o patrimônio com caixa e soma o fundo de ações (FIA) na classe de ações. Por isso o Albert aparece com 20,3% em ações.

A faixa-alvo do Moderado (renda fixa 40–50%, multimercado 15–25%, ações 15–20%, caixa até 5%) é um ponto de partida definido em `web-app/backend/data/market_snapshot.json`, não um número da XP.

## Resultado das ações no mês (gráfico "Quem mexeu nas suas ações")

- **Preço atual e preço do mês anterior:** CSV de preços (`profitability_calc.csv`).
- **Variação em %:** preço atual dividido pelo do mês anterior.
- **Ganho ou perda em R$:** quantidade do extrato vezes a diferença de preço.
- **HAPV3:** fica de fora porque o CSV mostra +76% no mês e o mercado subiu perto de 30%. O preço precisa ser validado.

## O que pode ser comprado

- As ações candidatas estão em `dividend_data.csv`, com `in_portfolio = no`: GGBR4, ABEV3, PETR4, VALE3, ITUB4, WEGE3, B3SA3 e BBAS3.
- O dividend yield de cada uma está no mesmo arquivo.
- Tesouro Selic e o CDB pós-fixado estão em `market_snapshot.json`.
- A IA só pode comprar dessa lista.

## Mercado

| Dado | Fonte (em `market_snapshot.json`) |
|---|---|
| CDI do período (1,0%) | Banco Central, série 12, de 07/04 a 06/05/2025 |
| Selic (14,25%) | Banco Central, série 432 |
| IPCA de abril (0,43%) | Banco Central, série 433 |
| Dólar (R$ 5,7375) | PTAX do Banco Central em 07/05/2025 |
| Resumo do cenário | Relatório macro da XP (`macro_analysis.txt`), resumido pela IA uma vez por mês |

## Contas feitas em Python

- **Quanto o caixa deixou de render:** caixa vezes o CDI do período.
- **Diferença das ações contra o CDI:** retorno das ações menos o CDI.
- **Quanto cada classe precisa mexer para entrar na faixa:** calculado em `engine/facts.py`.
- **Alocação depois das ordens:** calculada em `engine/verify.py`.
