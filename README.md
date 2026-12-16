# Case_Enter

Enter AI Deployment case: monthly client letters for XP advisors, written with AI.

[![Demo video, 1 min 38 s](docs/media/demo-preview.gif)](https://github.com/lipefurlan/Case_Enter/raw/main/docs/demo.mp4)

<sub>Silent preview of the demo. Click it to play the full video with narration (1 min 38 s, in Portuguese).</sub>

**Short report:** [docs/short-report.md](docs/short-report.md). **Where the logic lives:** [docs/onde-fica-a-logica.md](docs/onde-fica-a-logica.md).

---

Monthly client letters for XP advisors. Python computes the facts and the limits of each portfolio, the LLM decides the recommendations inside those limits, a verifier checks every order and every number, and the LLM writes the letter from the approved orders (GPT-4o-mini).

### How the recommendation works

Python (green) sets what is allowed and checks every result; the LLM (blue) only judges and writes; the advisor (orange) approves before any letter exists.

```mermaid
flowchart LR
    IN["Client files<br/>statement, risk profile, macro report,<br/>dividends and prices"] --> F["1. Facts and fences<br/>engine/facts.py<br/>allocation vs. profile, alerts,<br/>what can be bought or sold and up to how much,<br/>R$ each class must move"]
    F --> M["2. Macro summary<br/>prompts/macro.md<br/>5 sentences, once per month"]
    F --> R
    M --> R["3. Recommendation<br/>prompts/recommend.md<br/>per-class sums, then up to 6 orders<br/>with reason and evidence"]
    R --> V{"4. Verifier<br/>engine/verify.py<br/>assets, caps, cash,<br/>class bands"}
    V -- "rejected: R$ missing per class<br/>(up to 3 tries)" --> R
    V -- "still rejected" --> FIT["Resize amounts<br/>engine/fit.py"]
    FIT --> A
    V -- approved --> A(["Advisor review<br/>one tab per client,<br/>untick orders, approve"])
    A --> L["5. Letter<br/>prompts/letter.md<br/>PT-BR, 4 sections"]
    L --> N{"Numbers check<br/>every number must exist<br/>in facts or orders"}
    N -- "unknown number<br/>(1 retry)" --> L
    N -- ok --> P["6. PDF<br/>fpdf2, charts in the body"]

    classDef py fill:#e9f7ee,stroke:#2e9e5a,color:#111
    classDef ai fill:#e8f0fd,stroke:#2f6fd6,color:#111
    classDef human fill:#fdf3e4,stroke:#d98a1c,color:#111
    class F,V,FIT,N,P py
    class M,R,L ai
    class A human
```

Market data for the base date (07/05/2025: CDI of the period, Selic, PTAX, IPCA) lives in `web-app/backend/data/market_snapshot.json`, with sources. Each client costs under US$ 0.01 with gpt-4o-mini: ~10–15 s for the plan and ~10–15 s for the letter (measured 15/12/2026). In 6 test runs (3 per client) the plan passed the verifier on the first try every time.

If the LLM still misses the class bands after 3 tries, Python keeps the assets and reasons it chose and only resizes the amounts to land on `suggested_class_change_brl` (`engine/fit.py`); adjusted orders are marked "ajustado" on the review screen.

API endpoints: `GET /api/facts/{client_id}` (the facts sheet), `POST /api/plan` (steps 1–4, for the advisor to review), `POST /api/generate` (steps 5–6 from the approved orders) and `POST /api/verify` (checks a list of orders and, optionally, a letter). The Rivet graph can call them with HTTP Call nodes.

Steps 1–4 run on **"Propor plano"**; steps 5–6 only after the advisor approves the orders (see [How to use](#how-to-use)).

### What the AI receives

The recommendation call (`pipeline.recommend`) gets one user message with four blocks, all built by `engine/facts.py`. The LLM never does arithmetic: every number is already in the sheet.

Three of the four blocks (FACTS, FENCES, SIZING TARGETS) are computed in Python. Only MACRO is written by the LLM, and Python removes any number in it that is not in the facts.

1. **FACTS**: the facts sheet as JSON, without the fences and the data sources.
   - `client` and `dates` (name, advisor, risk profile, period 07/04 to 07/05/2025).
   - `totals`: patrimony, invested, cash and cash %.
   - `allocation`: each class (renda fixa, multimercado, ações, caixa) with R$, %, target band, status (`below` / `inside` / `above`) and how far it is from the band.
   - `equities_month`: month result of the stocks in R$ and %, weighted by the real quantities, vs. CDI, plus each stock's contribution.
   - `stocks`, `funds`, `bonds`: every position, with value, % of total, return since purchase, dividend class, quote date, maturity.
   - `market`: CDI of the period, Selic, IPCA, PTAX, and what the idle cash failed to earn at CDI.
   - `alerts`: what the code found. Each alert has an id the LLM must cite as evidence:

     | Alert id | When |
     |---|---|
     | `cash_high` | Cash above 5% of patrimony |
     | `concentration:<asset>` | One position above 20% of patrimony |
     | `matured:<bond>` | A bond past maturity still listed in the statement |
     | `stale_fund_quotes` | Fund quotes older than 60 days (their month return is not cited) |
     | `no_dividend:<ticker>` | Stock without regular dividends (Moderado asks for consolidated dividend payers) |
     | `price_check:<ticker>` | Month move above 50%: price to validate (see below) |
     | `ticker_change:<ticker>` | Ticker renamed: the statement still shows ARZZ3, which now trades as AZZA3 after the Arezzo&Co + Grupo Soma merger. Renames come from a fixed list in `data/market_snapshot.json` (`rules.ticker_changes`), kept by hand |

2. **FENCES**: what the LLM is allowed to do.
   - `buy_universe`: Tesouro Selic and CDB pós-fixado (no cap, limited only by cash) plus the stocks with regular dividends, each with `max_buy_brl` = 5% of patrimony minus what the client already holds of it.
   - `sellable_positions`: every position, with `max_sell_brl` = its current value.
   - `cash_available_brl`: buys cannot exceed cash plus the sells in the same plan.
   - `class_room`: for each class, the R$ change (`[min, max]`, negative = reduce) that lands it inside its band.
   - `rules`: the same limits in plain text.
   - `suggested_class_change_brl`: a feasible net R$ change per class that Python computed.
3. **MACRO**: the 5-sentence summary of the XP macro report.
4. **SIZING TARGETS**: the same per-class amounts in plain words (for example "renda_fixa: buy a net total of about R$ 56.466"), at the end of the message.

Trimmed example (Albert da Silva, from `GET /api/facts/albert-da-silva`):

```json
{
  "totals": {"patrimony_brl": 386858.82, "cash_brl": 74672.62, "cash_pct": 19.3},
  "allocation": [
    {"class": "renda_fixa", "pct": 35.4, "target_pct": [40, 50], "status": "below", "brl_to_reach_low": 17780.61},
    {"class": "caixa", "pct": 19.3, "target_pct": [0, 5], "status": "above", "brl_over_high": 55329.68}
  ],
  "equities_month": {"pnl_brl": -734.87, "return_pct": -1.34, "vs_cdi_pp": -2.34,
                     "excluded_pending_price_validation": ["HAPV3"]},
  "alerts": [
    {"id": "cash_high", "brl_above_target": 55329.68, "missed_cdi_brl": 746.73},
    {"id": "matured:CDB BANCO C6 CONSIGNADO S.A. - SET/2024", "brl": 40478.75},
    {"id": "price_check:HAPV3", "text": "HAPV3 variou 76,4% no mês segundo o CSV de preços, ..."}
  ],
  "fences": {
    "buy_universe": [
      {"asset": "Tesouro Selic", "asset_class": "renda_fixa", "max_buy_brl": null},
      {"asset": "VALE3", "asset_class": "acoes", "dividend_yield_pct": 6.97, "max_buy_brl": 19342.94}
    ],
    "sellable_positions": [{"asset": "MRFG3", "asset_class": "acoes", "max_sell_brl": 15432.89}],
    "cash_available_brl": 74672.62,
    "class_room": {
      "renda_fixa": {"change_to_enter_band_brl": [17780.61, 56466.49]},
      "caixa": {"change_to_enter_band_brl": [-74672.62, -55329.68]}
    }
  }
}
```

The letter call gets the same FACTS and MACRO plus only the orders the advisor approved.

### Allocation logic

Targets for the Moderado profile (`data/market_snapshot.json`, share of total patrimony, cash included):

| Class | Band |
|---|---|
| Renda fixa | 40–50% |
| Multimercado | 15–25% |
| Ações (stocks and equity funds) | 15–20% |
| Caixa | up to 5% |

Other limits: one stock at most 5% of patrimony, any single position at most 20%, fund quotes older than 60 days are stale.

After the LLM answers, `verify.py` applies the orders to the current allocation (a buy moves R$ from caixa to the asset's class, a sell the other way) and checks that every class ends inside its band. A class that is already outside (Albert: caixa at 19.3%, ações at 20.3%) is accepted if the orders move it toward the band. On failure the error says by how many R$ the class misses the band, and the LLM tries again.

> **These bands are a starting point chosen for the case, not official XP research.** They will be calibrated with advisor feedback.

### Data validation

The price CSV shows HAPV3 at +76% in the month, while the market moved about +30% in April 2025. So any month move above 50% becomes a `price_check:<ticker>` alert, and that stock is left out of the stocks' month result and out of the charts until the price is validated.

---

## How to use

The flow has two steps: the advisor approves the plan before any letter is written.

1. Open **http://localhost:8000**
2. Select one or more clients using the checkboxes
3. Click **"Propor plano"**: facts, LLM orders and verifier (~15 s per client)
4. Review screen, per client:
   - orders table (buy / sell / review, amount, reason) with the alert that triggered each order;
   - a checkbox per order: uncheck to drop it;
   - allocation chart, before and after the orders, with the target band;
   - **"O que a IA recebeu"** (collapsible): the alerts and limits the LLM saw.
5. Click **"Aprovar e escrever carta"**: the letter is written from the kept orders (dropped orders are re-checked by the verifier)
6. Read the letter, then **"Baixar PDF"**

The macro summary is generated once per month (cached in `web-app/output/macro_summary_cache.json`) and reused for every client.

Via API: `POST /api/plan` with `{"client_ids": [...]}`, then `POST /api/generate` with the same `client_ids` and, optionally, `"approved": {"<client_id>": [0, 2]}` (indexes of the orders to keep; omit to keep all).

### What the client receives

Only the **PDF**, at most 2 pages, with two small charts: **"Onde sua carteira está e o alvo do seu perfil"** (allocation vs. Moderado bands) and **"Quem mexeu nas suas ações no mês"** (each stock's R$ contribution). An interactive client page is a next step, not part of this delivery.

**Esconder processo** (top right) is on by default: the advisor sees only clients, plan, letter and runs. Turn it off to see the pipeline: each of the 4 inputs (Carteira, Perfil de risco, Análise macro, Dividendos e preços) shows the data actually loaded for the selected client, the steps light up as the run advances, and under the plan you see each verifier decision (rejected → retried → approved), tokens and cost. Useful for demos and debugging; not needed in daily use.

---

## Viewing the AI graph

> The Rivet graph runs the same flow as the web app: HTTP Call nodes fetch the facts (`/api/rivet/facts`) and check orders and letter (`/api/rivet/check`), Chat nodes write the recommendation and the letter with the prompts in `engine/prompts`. The web app runs this flow in Python (`engine/pipeline.py`).

To open and edit the AI pipeline visually:

1. Download **Rivet** at https://rivet.ironcladapp.com
2. Open the file `XP Advisor Letter.rivet-project`
3. Select the graph **`advisor_letter`** in the side panel

To run it from the command line (backend running on port 8000): `node web-app/rivet-runner/run_advisor_letter.js albert-da-silva`

---

## Deliverables

| File | Description |
|---|---|
| `docs/short-report.md` | Short report: risks, how the solution works, limitations and next steps |
| `relatorio_albert-da-silva.pdf` | Sample letter for Albert da Silva (generated 15/12/2026) |
| `relatorio_felipe-furlan.pdf` | Sample letter for Felipe Furlan (generated 15/12/2026) |

> **Note on sample clients:** Albert and Felipe share the same portfolio structure and risk profile — Felipe was created to validate multi-client support. The difference is that Felipe's total assets and invested amounts are doubled, simulating a higher-volume client.

---

## Quick start (Docker, recommended)

Only [Docker Desktop](https://www.docker.com/products/docker-desktop/) is needed: no Python or Node on your machine.

```bash
git clone https://github.com/lipefurlan/Case_Enter.git
cd Case_Enter
cp web-app/backend/.env.example web-app/backend/.env   # then put your OPENAI_API_KEY in it
docker compose up --build
```

Open **http://localhost:8000**, pick the clients, click **Propor plano**, review the orders (one tab per client) and click **Aprovar e escrever carta** (or **Aprovar todos** for several clients). The `.env` file stays on your machine and is never committed.

To stop: `docker compose down`.

---

## Running without Docker

### Prerequisites

| Tool | Min version | Download |
|---|---|---|
| Python | 3.11+ | https://python.org/downloads |
| Node.js | 18+ | https://nodejs.org |
| Git | any | https://git-scm.com |

> On Windows 11, you can install all three via **winget**:
> ```bash
> winget install Git.Git
> winget install Python.Python.3.11
> winget install OpenJS.NodeJS
> ```

You will also need an **OpenAI API key** (the project uses GPT-4o-mini to generate the letters).

---

### Installation

### 1. Clone the repository

```bash
git clone https://github.com/lipefurlan/Case_Enter.git
cd Case_Enter
```

### 2. Install Python dependencies

```bash
pip install -r web-app/backend/requirements.txt
```

### 3. Install Node.js dependencies (Rivet runner)

```bash
cd web-app/rivet-runner && npm install && cd ../..
```

### 4. Configure the OpenAI key

```bash
cp web-app/backend/.env.example web-app/backend/.env
```

Open `.env` and replace with your actual key:

```
OPENAI_API_KEY=sk-proj-your-key-here
```

> The `.env` file is never pushed to GitHub (listed in `.gitignore`). The `.env.example` serves as a template for anyone cloning the project.

---

### Running the project

```bash
cd web-app/backend
python -m uvicorn main:app --reload --port 8000
```

Open your browser at: **http://localhost:8000**

---

## Demo online (Railway)

The repo has a `Dockerfile` that runs FastAPI and the Rivet runner (Node) together. On Railway:

1. **New Project → Deploy from GitHub repo →** `lipefurlan/Case_Enter`. Railway finds the `Dockerfile` on its own.
2. Under **Variables**, create:
   - `OPENAI_API_KEY`: the key (kept only as a server secret, never in the repo).
   - `DEMO_PASSWORD`: password asked when the page opens (any user name, only the password counts).
   - `MAX_GENERATIONS_PER_DAY`: letters allowed per day, for example `30`.
3. Under **Settings → Networking**, click **Generate Domain** (or attach your own domain).

Without `DEMO_PASSWORD` and `MAX_GENERATIONS_PER_DAY`, the app runs open and without a limit, as it does locally.

---

## API Documentation (Swagger)

Access **http://localhost:8000/docs** to view and test all endpoints interactively.

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/clients` | List all available clients |
| `POST` | `/api/clients` | Create a client from the uploaded files |
| `GET` | `/api/facts/{client_id}` | Facts sheet, alerts and fences (Python) |
| `POST` | `/api/plan` | Propose the plan (facts, orders, verifier) for selected clients |
| `POST` | `/api/generate` | Write letters and PDFs; optional `approved` per client |
| `POST` | `/api/verify` | Check a list of orders and, optionally, a letter |
| `GET` | `/api/download/{filename}` | Download the generated PDF |
| `POST` | `/api/rivet/facts`, `/api/rivet/check` | Used by the Rivet graph's HTTP Call nodes |

---

## Adding new clients

**From the app:** click **+ Novo cliente**, type name, e-mail and advisor, and drag the 5 files into the box. Names don't need to match exactly: `extrato_maria.txt` is recognized as `portfolio.txt`, `dividendos.csv` as `dividend_data.csv`, and so on; the box shows which ones are still missing. The app creates `web-app/clients/<id>/metadata.json` and `data/` with the files, the same structure below (`POST /api/clients`). With Docker, the `clients` folder is mounted as a volume, so new clients stay on disk.

**By hand:** create a folder under `web-app/clients/` with the client's name (no spaces) and add the following files:

```
web-app/clients/
└── joao-ferreira/
    ├── metadata.json              ← basic client info
    └── data/
        ├── portfolio.txt          ← portfolio statement (exported from XP)
        ├── risk_profile.txt       ← risk profile
        ├── macro_analysis.txt     ← monthly macro analysis
        ├── dividend_data.csv      ← dividend yield data
        └── profitability_calc.csv ← current and last month prices
```

**`metadata.json` format:**
```json
{
  "name": "Joao Ferreira",
  "email": "joao.ferreira@email.com",
  "advisor_name": "Antonio Bicudo"
}
```

The client will appear automatically in the interface on next load.

---

## Architecture

```
Case_Enter/
├── XP Advisor Letter.rivet-project # AI graph (open in Rivet desktop)
├── docs/                           # short report, demo video, guides, next-steps roadmap
├── web-app/
│   ├── backend/                    # Python API (FastAPI)
│   │   ├── main.py                 # Entry point
│   │   ├── engine/                 # facts, LLM calls, verifier, prompts
│   │   │   ├── portfolio_parser.py # statement text -> positions
│   │   │   ├── facts.py            # facts, alerts and fences
│   │   │   ├── verify.py           # order and number checks
│   │   │   ├── fit.py              # last-resort resize of order amounts
│   │   │   ├── pipeline.py         # facts -> macro -> recommend -> verify -> letter
│   │   │   └── prompts/            # recommend.md, macro.md, letter.md
│   │   ├── data/market_snapshot.json  # CDI, Selic, PTAX, IPCA for the base date
│   │   ├── routes/
│   │   │   ├── report_rest.py      # REST endpoints
│   │   │   └── rivet_rest.py       # endpoints for the Rivet graph
│   │   ├── bo/
│   │   │   └── report_bo.py        # Business logic + PDF export
│   │   ├── dao/
│   │   │   └── client_dao.py       # Client data access
│   │   └── vo/
│   │       ├── client_vo.py        # Client model
│   │       └── report_vo.py        # Report result model
│   ├── rivet-runner/
│   │   └── run_advisor_letter.js   # Runs the Rivet graph (Node.js)
│   ├── public/                     # Frontend (HTML + CSS + JS)
│   └── clients/                    # Client data folders
│       ├── albert-da-silva/
│       └── felipe-furlan/
```

### Report generation flow

```
Web Interface
    ├─▶ POST /api/plan                                   # step 1: plan for the advisor to review
    │       └─▶ engine.pipeline.propose()
    │               ├─▶ facts.build_facts()              # Python: facts + fences + sizing targets
    │               ├─▶ LLM macro summary (cached per month)
    │               ├─▶ LLM recommendation (JSON) ◀─┐
    │               ├─▶ verify.verify_orders() ─────┘ retry with per-class gaps (up to 3)
    │               └─▶ fit.fit_orders()                 # only if still rejected
    └─▶ POST /api/generate  (approved orders)            # step 2: letter
            └─▶ engine.pipeline.write()
                    ├─▶ LLM letter → verify numbers (1 retry)
                    └─▶ fpdf2 → saves .pdf
            └─▶ GET /api/download/{filename}
```

---

## Troubleshooting

**`OPENAI_API_KEY` not found**
> Check that `web-app/backend/.env` exists and has the key (with Docker, restart with `docker compose up --build`).

**Port 8000 already in use**
> Change the port: `python -m uvicorn main:app --port 8001`

**`node` not found**
> Verify Node.js is installed and in PATH: `node --version`

**Rivet run returned an empty letter**
> In Rivet, check that the final Chat node (letter) has **"Use as graph partial output"** enabled in settings (⚙️), and that the backend is running on port 8000.

---

## Next steps

What I would build with more time, in order of impact. The phased roadmap, with dependencies and details, is in [docs/next-steps/](docs/next-steps/README.md).

1. **Client page with login.** The client opens their own page with the month's KPIs, the allocation against the profile and the letter, instead of only a PDF. The advisor keeps approving before anything is published.
2. **Delivery after approval.** Once the advisor approves, the letter goes out by WhatsApp or e-mail with the PDF, and the run log records what was sent and when.
3. **Live market data.** Prices, fund quotes, CDI, Selic and the dollar come from market feeds on the letter date instead of the CSVs and the fixed snapshot. A consistency check flags moves like HAPV3's +76% before they reach the numbers.
4. **Stricter check of the text.** The verifier already rejects numbers that are not in the facts. The next layer checks claims too, for example a stock under price validation described as performing well or badly, or a reason that contradicts an alert.
5. **Evals over many clients.** A set of synthetic portfolios (conservative, moderate, aggressive, with lots of cash, concentrated, with matured bonds) run on every prompt change, measuring first-try pass rate, Python adjustments, cost and letter quality.
6. **Bands calibrated with advisors.** The Moderado bands are a starting point. Every order the advisor removes or edits on the review screen becomes a signal to tune the bands, the stock cap and the rules per profile.
7. **More profiles and products.** Conservador and Arrojado with their own bands, and a wider buy universe (funds, LCI/LCA, international).
8. **Hosted deploy.** Run it outside the laptop (Railway or the client's cloud) with authentication for advisors, secrets in a vault and a queue for many clients a month.
