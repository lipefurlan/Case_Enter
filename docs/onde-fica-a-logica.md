# Onde fica a lógica de comprar e vender

A decisão é dividida em três camadas. **O Python define o que é permitido e confere o resultado. A IA escolhe dentro desses limites e explica o motivo. O Rivet mostra o mesmo fluxo em nós.**

## 1. Python: fatos, limites e verificação

**`web-app/backend/engine/facts.py`, função `build_facts`**

Lê a carteira e devolve a ficha do cliente. Nenhum número da ficha vem da IA.

- **Faixas do perfil.** As faixas vêm de `data/market_snapshot.json` (`moderate_targets_pct`). Para cada classe, o Python calcula quanto ela tem hoje, a faixa em R$ e quanto falta para entrar nela (`class_room`):

  ```python
  targets = snap["moderate_targets_pct"]
  lo, hi = targets[cls]
  "change_to_enter_band_brl": [lo/100*total - valor_hoje, hi/100*total - valor_hoje]
  ```

- **Alertas.** Disparam com caixa alto, título vencido, posição concentrada, ação que não paga dividendo, preço a validar e troca de ticker:

  ```python
  if s["dividend_class"] in ("no_dividend", "irregular") and profile.lower() == "moderado":
      alerts.append({"id": f"no_dividend:{ticker}", ...})
  ```

- **Limites (`fences`).** Definem o que pode ser comprado e até quanto. Só entram ações que pagam dividendo regular. Cada ação fica limitada a 5% do patrimônio, menos o que o cliente já tem dela:

  ```python
  max_stock = snap["rules"]["max_single_stock_pct"] / 100 * total   # 5%
  "max_buy_brl": max(0, max_stock - valor_atual_da_acao)
  ```

- **Meta por classe.** `_suggest_changes` calcula uma meta viável de R$ por classe. Por exemplo, para o Albert: renda fixa +56.466, ações -1.161, caixa -55.330.

**`web-app/backend/engine/verify.py`, função `verify_orders`**

Reprova o plano se encontrar qualquer um destes problemas:

- um ativo fora da lista de compra;
- uma compra acima de `max_buy_brl` ou uma venda maior que a posição;
- um caixa que ficaria negativo;
- uma classe que terminaria fora da faixa. O caixa pode ficar no máximo em 5% + 2 pontos.

**`web-app/backend/engine/fit.py`, função `fit_orders`**

É a última rede. Se a IA errar as contas três vezes, o Python mantém os ativos e os motivos que ela escolheu e ajusta só os valores.

## 2. Prompt: o julgamento da IA

**`web-app/backend/engine/prompts/recommend.md`**

- **O papel.** A IA pesa os alertas contra o perfil e o cenário e decide no máximo 6 ordens: comprar, vender ou revisar.
- **As 7 regras duras** (*Hard rules*). Só compra o que está na lista, respeita os máximos, não gasta mais do que o caixa mais as vendas, deixa cada classe na faixa, não inventa números e cita a evidência de cada ordem.
- **Como dimensionar** (*How to size*). A IA mira a meta por classe que o Python calculou.
- **O rascunho de contas.** Antes das ordens, a IA preenche o campo `sizing_plan` e soma as ordens de cada classe contra as metas. É isso que faz o plano passar na primeira tentativa.

**`web-app/backend/engine/pipeline.py`, função `recommend`**

1. Monta a mensagem com a ficha, os limites, o resumo do cenário e as metas por classe (`sizing_targets`).
2. Chama o gpt-4o-mini.
3. Passa o resultado pelo `verify_orders`.
4. Se reprovar, a próxima tentativa recebe quanto faltou em cada classe (`sizing_gaps`). São até 3 tentativas, e depois entra o `fit_orders`.

## 3. Rivet: o mesmo fluxo em nós

**Arquivo `XP Advisor Letter.rivet-project`, grafo `advisor_letter`**

| Nó | O que faz |
|---|---|
| **Load facts (Python)** | Chama `POST /api/rivet/facts`, que roda o `build_facts` e devolve a ficha, os alertas, os limites e as metas por classe |
| **Prompt - Recommendation** | Guarda o mesmo texto de `recommend.md` |
| **Chat - Recommendation** | O gpt-4o-mini decide as ordens |
| **Check orders (Python)** | Chama `POST /api/rivet/check`, que roda o `verify_orders` |
| **Any problem?** | Se o verificador reprovou, segue para a correção |
| **Prompt / Chat - Fix the orders** | A IA recebe os erros e corrige uma vez |
| **Final orders** | Ordens aprovadas ou corrigidas |
| **Prompt / Chat - Letter → Check letter numbers (Python)** | Escreve a carta e confere que todo número dela existe na ficha |

**Frase para a banca:** a IA nunca faz conta nem inventa número. O Python diz o que é permitido e confere o resultado, e a IA faz o julgamento e explica ao cliente.
