# Short report: cartas mensais do assessor XP com IA

Case Enter, vaga de AI Deployment Associate. Solução que escreve a carta mensal do assessor XP para o cliente. Clientes de exemplo: Albert da Silva e Felipe Furlan, perfil Moderado, data-base 07/05/2025.

## 1. Os riscos de deixar a IA sozinha com os dados

Se o LLM recebe os arquivos brutos (extrato, perfil de risco, relatório macro, CSVs) e escreve a carta inteira, inclusive o que comprar e vender, aparecem estes problemas:

- **Números inventados.** Nada confere se um valor da carta existe nos dados.
- **Recomendações sem checagem.** Compras e vendas não são comparadas com o perfil de risco nem com os limites da carteira.
- **Sem revisão do assessor.** A carta sai direto, sem ninguém aprovar as ordens.

Os dados também têm armadilhas que o LLM sozinho não vê:

- **Cotas de fundos velhas.** Os 7 fundos têm cota de abril de 2024 e é fácil tratá-las como atuais.
- **CDB vencido.** O CDB C6 venceu em 05/09/2024 e ainda aparecia com R$ 40.478,75 na carteira.
- **Ticker trocado.** ARZZ3 hoje negocia como AZZA3, depois da fusão Arezzo&Co e Grupo Soma.
- **Caixa parado.** 19,3% do patrimônio (R$ 74.672,62) em caixa, contra um alvo de até 5%. No período, deixou de render cerca de R$ 746,73 de CDI.
- **Concentração.** O fundo Riza Lotus é cerca de 25% do patrimônio (limite usado: 20%).
- **Preço suspeito.** O CSV mostra HAPV3 com +76% no mês. O mercado subiu perto de 30% em abril de 2025, então o dado precisa ser validado antes de entrar na conta. (Acionista e InfoMoney, abril e maio de 2025)

## 2. Como a solução funciona

O princípio é simples: **o Python cuida dos fatos e dos limites, o LLM cuida do julgamento e do texto, e o Python confere o resultado.**

1. **Fatos e cercas em Python.** O código calcula a alocação contra as faixas do perfil, o resultado das ações no mês e o custo do caixa parado. Gera alertas com id (caixa alto, CDB vencido, cotas velhas, concentração, ticker trocado, preço a validar) e as cercas: o que pode ser comprado, até quanto, o que pode ser vendido e quanto cada classe pode se mexer.
2. **O LLM propõe ordens em JSON, dentro das cercas.** São até 6 ordens (comprar, vender ou revisar), cada uma com valor em R$, motivo e a evidência (id de alerta ou dado da ficha).
3. **Verificador em Python.** Ele rejeita ativo fora do universo, compra acima do teto, venda maior que a posição, compras acima do caixa, classe fora da faixa e ordem sem evidência. Quando rejeita, devolve ao LLM o erro exato e pede nova tentativa, até 3 vezes. Se ainda assim falhar, a carta sai com um aviso visível para o assessor.
4. **O assessor aprova antes da carta.** A tela mostra o plano do mês (ordens e alocação antes e depois). O assessor aprova todas ou só algumas, e só então a carta é escrita.
5. **A carta só usa números da ficha ou das ordens.** Cada R$ e cada % da carta é conferido. Se houver número desconhecido, o LLM refaz uma vez. Se persistir, entra no aviso.
6. **Resumo macro feito uma vez por mês.** O relatório macro é o mesmo para todos os clientes, então o resumo é gerado uma vez e reaproveitado.
7. **PDF para o cliente com dois gráficos simples:** onde a carteira está contra o alvo do perfil (hoje e depois das ordens) e quais ações ganharam ou perderam no mês.
8. **Operação.** Sobe com um comando (`docker compose up --build`). O botão "Novo cliente" recebe os 5 arquivos por upload. Custo de cerca de US$ 0,005 a 0,008 e 30 a 40 s por carta (plano mais carta) com gpt-4o-mini.

O efeito para o assessor: ele deixa de revisar um texto pronto procurando erro e passa a aprovar um plano curto, com o motivo de cada ordem à vista.

## 3. Limitações honestas

- **As faixas do Moderado são um ponto de partida.** Renda fixa 40–50%, multimercado 15–25%, ações 15–20%, caixa até 5%, limite de 5% por ação e de 20% por posição: defini esses números para esta prova de conceito. Não vêm da área de research da XP e precisam ser calibrados com assessores.
- **Preços precisam de fonte validada.** Hoje a regra só separa variações acima de 50% no mês.
- **Cotas de fundos desatualizadas.** Sem cota recente, a carta não informa o retorno dos fundos no mês.
- **Só o perfil Moderado foi testado.**
- **Os dois clientes de exemplo são quase iguais.** Felipe é o Albert com valores dobrados, criado para testar vários clientes. Falta testar carteiras realmente diferentes.

## 4. Próximos passos

1. **Grafo do Rivet como fonte única.** O grafo já chama o Python por nós HTTP Call (fatos e verificação) e usa nós de Chat para a recomendação e a carta; o próximo passo é a tela do assessor rodar o mesmo grafo.
2. **Feeds reais de preços e cotas** no lugar dos CSVs, com checagem de consistência.
3. **Mais perfis** (Conservador, Arrojado), com suas faixas e regras.
4. **Feedback do assessor nas regras.** Toda ordem recusada ou editada vira sinal para ajustar faixas e limites.
5. **Página interativa para o cliente**, além do PDF.
6. **Demo no Railway**, com a chave só como segredo do servidor.
7. **Métricas:** taxa de aprovação das ordens, edições do assessor, tentativas do verificador, custo e tempo por carta.
