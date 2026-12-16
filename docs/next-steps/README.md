# Next steps: roadmap beyond the proof of concept

The proof of concept covers one advisor, Moderado clients, case files as input and a PDF as output. This roadmap lists what comes next, grouped in phases. Each phase builds on the one before it.

| Phase | Goal | Items | Depends on |
|---|---|---|---|
| **1. Trust the output** | Every number and claim can be defended in front of a client | 1.1 Live market data · 1.2 Stricter check of the text · 1.3 Evals over many clients | — |
| **2. Serve every client** | Any risk profile and a wider product shelf | 2.1 Three investor profiles · 2.2 Wider buy universe · 2.3 Bands calibrated with advisors | Phase 1 (evals catch regressions) |
| **3. Run in production** | Many advisors, many clients, no laptop | 3.1 Hosted deploy · 3.2 Delivery after approval | Phases 1 and 2 |
| **4. Client experience** | The client sees more than a PDF | 4.1 Client page with login | Phase 3 |

## Phase 1. Trust the output

**1.1 Live market data.** Prices, fund quotes, CDI, Selic and the dollar come from market feeds on the letter date, instead of the CSVs and the fixed snapshot. Ticker renames (today a hand-kept list) come from the B3 corporate events feed. A consistency check flags moves like HAPV3's +76% before they reach the numbers.

**1.2 Stricter check of the text.** The verifier already rejects numbers that are not in the facts. The next layer also checks claims: for example, a stock under price validation described as performing well or badly, or an order reason that contradicts an alert.

**1.3 Evals over many clients.** A set of synthetic portfolios (conservative, moderate, aggressive, with lots of cash, concentrated, with matured bonds) runs on every prompt change. It measures the first-try pass rate, how often Python has to adjust the orders, the cost and the letter quality.

## Phase 2. Serve every client

**2.1 Three investor profiles.** Bands and rules for Conservador, Moderado and Arrojado, picked from the client's risk profile. The change stays in Python and configuration; the prompts, the verifier and the Rivet graph stay the same. Details: [investor-profiles.md](investor-profiles.md).

**2.2 Wider buy universe.** Funds, LCI/LCA and international assets, each with the profile rules it must meet.

**2.3 Bands calibrated with advisors.** The bands start from research. Every order the advisor removes or edits on the review screen becomes a signal to tune the bands, the per-stock cap and the rules of each profile.

## Phase 3. Run in production

**3.1 Hosted deploy.** Runs outside the laptop, on Railway or the client's cloud. It adds authentication for advisors, secrets in a vault and a queue to process many clients a month.

**3.2 Delivery after approval.** Once the advisor approves, the letter goes out by WhatsApp or e-mail with the PDF attached. The run log records what was sent and when.

## Phase 4. Client experience

**4.1 Client page with login.** The client opens their own page with the month's KPIs, the allocation against the profile and the letter, instead of only receiving a PDF. The advisor still approves before anything is published.
