# Três perfis de investidor: onde entram no código e no grafo

Hoje o sistema trata todo cliente como **Moderado**, porque os dados do case só trazem clientes desse perfil. O sistema já lê o perfil da ficha de risco (`parse_risk_profile` em `engine/facts.py`). O que falta é usar esse perfil para escolher as faixas e as regras.

A mudança fica toda no Python e na configuração. A IA, o verificador e o grafo do Rivet continuam iguais, porque já recebem as faixas prontas.

## O que muda

### 1. Faixas por perfil (`web-app/backend/data/market_snapshot.json`)

Hoje existe um bloco só, `moderate_targets_pct`. Ele passaria a ser um bloco por perfil:

```json
"targets_pct": {
  "Conservador": {"renda_fixa": [60, 80], "multimercado": [5, 15], "acoes": [0, 10],  "caixa": [0, 10]},
  "Moderado":    {"renda_fixa": [40, 50], "multimercado": [15, 25], "acoes": [15, 20], "caixa": [0, 5]},
  "Arrojado":    {"renda_fixa": [20, 35], "multimercado": [15, 30], "acoes": [30, 50], "caixa": [0, 5]}
}
```

As faixas de Conservador e Arrojado acima são ilustrativas. Na prática, seriam definidas com o research da XP e calibradas com os assessores.

As regras por perfil ficariam no mesmo lugar:

| Regra | Conservador | Moderado | Arrojado |
|---|---|---|---|
| Máximo por ação | 2% | 5% | 10% |
| Só ações com dividendo regular | sim | sim | não |
| Produtos de compra | Tesouro Selic, CDB, LCI/LCA | + ações com dividendo | + qualquer ação, FIIs |

### 2. Fatos e limites (`engine/facts.py`)

- Linha `targets = snap["moderate_targets_pct"]` passa a ser `snap["targets_pct"][profile]`.
- Hoje o alerta `no_dividend` só dispara quando o perfil é `moderado`. Ele passaria a seguir a regra do perfil.
- O `max_buy_brl` de cada ação passa a usar o máximo por ação do perfil.
- O `class_room` e o `suggested_class_change_brl` não mudam: são calculados a partir das faixas, sejam quais forem.

### 3. Textos do PDF e da tela

- `bo/report_bo.py`: a legenda "Faixa verde: alvo do perfil Moderado" passa a usar o perfil do cliente.
- `public/app.js`: a legenda "faixa alvo (Moderado)" passa a usar o mesmo perfil.

### 4. O que não muda

- **Prompts:** já recebem o perfil em `client.risk_profile` e as faixas nos FENCES. Não há nada de Moderado escrito neles.
- **Verificador** (`verify.py`) e **ajuste** (`fit.py`): leem as faixas da ficha, então funcionam para qualquer perfil.
- **Grafo do Rivet:** não ganha nenhum nó novo, porque a escolha do perfil acontece dentro do nó **Load facts (Python)**. Os nós seguintes recebem as faixas certas e seguem iguais.

## Onde fica no grafo

```
Client id → Load facts (Python) ← aqui: perfil → faixas e regras do perfil
              → Prompt/Chat - Recommendation   (igual)
              → Check orders (Python)          (igual, usa as faixas da ficha)
              → Fix the orders → Letter → Check letter numbers   (igual)
```

## Como testar

1. Criar um cliente de teste Conservador e outro Arrojado, a partir do extrato do Albert, mudando só a ficha de risco.
2. Rodar o plano nos três e conferir se as ordens empurram cada carteira para a faixa do seu perfil. O Arrojado deve manter ou comprar ações, e o Conservador deve reduzir.
3. Rodar os testes do verificador com faixas dos três perfis.

## Para a entrevista

> Hoje o sistema trata todo cliente como Moderado porque é o perfil dos dados do case. A arquitetura já separa as regras do julgamento: as faixas e os limites vêm do Python, e a IA só decide dentro deles. Então, para atender três perfis, basta trocar a configuração. Não precisa reescrever prompt nem mexer no grafo.
