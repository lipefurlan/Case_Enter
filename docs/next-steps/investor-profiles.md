# Three investor profiles: where they go in the code and in the graph

Today the system treats every client as **Moderado**, because the case data only has clients with that profile. The system already reads the profile from the risk profile file (`parse_risk_profile` in `engine/facts.py`). What is missing is using that profile to pick the bands and the rules.

The whole change stays in Python and configuration. The LLM, the verifier and the Rivet graph stay the same, because they already receive the bands ready-made.

## What changes

### 1. Bands per profile (`web-app/backend/data/market_snapshot.json`)

Today there is a single block, `moderate_targets_pct`. It becomes one block per profile:

```json
"targets_pct": {
  "Conservador": {"renda_fixa": [60, 80], "multimercado": [5, 15],  "acoes": [0, 10],  "caixa": [0, 10]},
  "Moderado":    {"renda_fixa": [40, 50], "multimercado": [15, 25], "acoes": [15, 20], "caixa": [0, 5]},
  "Arrojado":    {"renda_fixa": [20, 35], "multimercado": [15, 30], "acoes": [30, 50], "caixa": [0, 5]}
}
```

The Conservador and Arrojado bands above are illustrative. In practice they would be set with XP's research team and calibrated with the advisors.

The rules per profile live in the same place:

| Rule | Conservador | Moderado | Arrojado |
|---|---|---|---|
| Maximum per stock | 2% | 5% | 10% |
| Only stocks with regular dividends | yes | yes | no |
| Products to buy | Tesouro Selic, CDB, LCI/LCA | + dividend stocks | + any stock, real estate funds |

### 2. Facts and fences (`engine/facts.py`)

- The line `targets = snap["moderate_targets_pct"]` becomes `snap["targets_pct"][profile]`.
- Today the `no_dividend` alert only fires when the profile is `moderado`. It would follow the profile's rule instead.
- Each stock's `max_buy_brl` uses the profile's per-stock maximum.
- `class_room` and `suggested_class_change_brl` do not change: they are computed from the bands, whatever they are.

### 3. PDF and screen labels

- `bo/report_bo.py`: the legend "Faixa verde: alvo do perfil Moderado" uses the client's profile.
- `public/app.js`: the legend "faixa alvo (Moderado)" uses the same profile.

### 4. What does not change

- **Prompts:** they already receive the profile in `client.risk_profile` and the bands in FENCES. Nothing in them says Moderado.
- **Verifier** (`verify.py`) and **resize** (`fit.py`): they read the bands from the facts sheet, so they work for any profile.
- **Rivet graph:** no new node. The profile is picked inside the **Load facts (Python)** node, and the nodes after it receive the right bands and stay the same.

## Where it goes in the graph

```
Client id → Load facts (Python) ← here: profile → that profile's bands and rules
              → Prompt/Chat - Recommendation   (same)
              → Check orders (Python)          (same, uses the bands from the facts)
              → Fix the orders → Letter → Check letter numbers   (same)
```

## How to test

1. Create one Conservador and one Arrojado test client from Albert's statement, changing only the risk profile.
2. Run the plan on all three and check that the orders push each portfolio toward its own profile's bands. The Arrojado client should keep or buy stocks, and the Conservador client should reduce them.
3. Run the verifier tests with bands from all three profiles.
