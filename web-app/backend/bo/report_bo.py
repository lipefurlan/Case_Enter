import asyncio
import os
from datetime import datetime

from fpdf import FPDF

from dao.client_dao import ClientDAO
from engine import pipeline
from vo.client_vo import ClientVO
from vo.report_vo import ReportResultVO


OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "output")
HEADER_IMG = os.path.join(os.path.dirname(__file__), "..", "..", "public", "xp_header.png")


class ReportBO:
    def __init__(self, client_dao: ClientDAO):
        self.client_dao = client_dao
        self.plans: dict[str, dict] = {}   # last proposed plan per client, waiting for the advisor

    async def propose_plans(self, client_ids: list[str]) -> list[dict]:
        return await asyncio.gather(*[self._propose_single(cid) for cid in client_ids])

    async def _propose_single(self, client_id: str) -> dict:
        try:
            client = self.client_dao.get_client(client_id)
            files = self.client_dao.get_client_files(client_id)
            loop = asyncio.get_event_loop()
            plan = await loop.run_in_executor(None, pipeline.propose, client.model_dump(), files)
            self.plans[client_id] = plan
            return {"client_id": client_id, "client_name": client.name, "status": "success",
                    "facts": plan["facts"], "macro": plan["macro"],
                    "orders": plan["recommendation"]["orders"], "plan_summary": plan["recommendation"]["summary"],
                    "allocation_after": plan["allocation_after"],
                    "warnings": [f"Ordem fora das cercas: {e}" for e in plan["order_errors"]],
                    "steps": [{k: v for k, v in s.items() if k != "usage"} for s in plan["log"]],
                    "stats": plan["stats"]}
        except Exception as exc:
            print(f"[ERROR] Plan failed for {client_id}: {exc}")
            return {"client_id": client_id, "client_name": client_id, "status": "error", "error": str(exc)}

    async def generate_reports(self, client_ids: list[str], approved: dict[str, list[int]] | None = None) -> list[ReportResultVO]:
        tasks = [self._generate_single(cid, (approved or {}).get(cid)) for cid in client_ids]
        return await asyncio.gather(*tasks)

    async def _generate_single(self, client_id: str, approved: list[int] | None = None) -> ReportResultVO:
        try:
            client = self.client_dao.get_client(client_id)
            print(f"[BO] Generating report for: {client.name}")

            files = self.client_dao.get_client_files(client_id)
            files["advisor_name"] = client.advisor_name
            files["client_name"] = client.name
            print(f"[DAO] Files loaded for {client_id}: {list(files.keys())}")

            loop = asyncio.get_event_loop()
            plan = self.plans.pop(client_id, None)
            if plan is None:   # no reviewed plan: propose now (API use without the review step)
                print(f"[pipeline] No reviewed plan for {client.name}, proposing now...")
                plan = await loop.run_in_executor(None, pipeline.propose, client.model_dump(), files)
                approved = None
            print(f"[pipeline] Writing letter for {client.name} with orders {approved if approved is not None else 'all'}")
            result = await loop.run_in_executor(None, pipeline.write, plan, approved)
            letter_text = result["letter"]
            print(f"[pipeline] Letter generated ({len(letter_text)} chars), stats {result['stats']}")

            filename = self._export_pdf(letter_text, client, result["facts"], result["allocation_after"])
            print(f"[pdf] File saved: {filename}")

            return ReportResultVO(
                client_id=client_id,
                client_name=client.name,
                status="success",
                filename=filename,
                letter_text=letter_text,
                orders=result["recommendation"]["orders"],
                plan_summary=result["recommendation"]["summary"],
                allocation_after=result["allocation_after"],
                warnings=result["warnings"],
                stats=result["stats"],
                steps=[{k: v for k, v in s.items() if k != "usage"} for s in result["log"]],
            )
        except Exception as exc:
            print(f"[ERROR] Failed for {client_id}: {exc}")
            return ReportResultVO(
                client_id=client_id,
                client_name=client_id,
                status="error",
                error=str(exc),
            )

    @staticmethod
    def _safe(text: str) -> str:
        """Replace typographic Unicode chars with Latin-1 safe equivalents."""
        return (
            text
            .replace("—", "-")
            .replace("–", "-")
            .replace("“", '"')
            .replace("”", '"')
            .replace("‘", "'")
            .replace("’", "'")
            .replace("…", "...")
            .replace("•", "-")
            .replace("·", "*")
            .encode("latin-1", errors="replace").decode("latin-1")
        )

    def _export_pdf(self, letter_text: str, client: ClientVO, facts: dict | None = None,
                    alloc_after: list[dict] | None = None) -> str:
        os.makedirs(OUTPUT_DIR, exist_ok=True)

        advisor_name = self._safe(client.advisor_name)
        contact = f"Tel. {self._safe(client.advisor_phone)}  |  " if client.advisor_phone else ""

        class XPReport(FPDF):
            def header(self):
                img = os.path.abspath(HEADER_IMG)
                if os.path.isfile(img):
                    self.image(img, x=0, y=0, w=210)
                    self.ln(18)
                else:
                    self.set_font("Helvetica", "I", 9)
                    self.set_text_color(140, 140, 140)
                    try:
                        self.multi_cell(0, 8, "XP Investimentos | Relatorio Mensal de Investimentos", align="C")
                    except Exception as e:
                        print(f"[PDF] Header render error: {e}")
                    self.ln(3)

            def footer(self):
                self.set_y(-14)
                self.set_x(self.l_margin)
                self.set_font("Helvetica", "I", 9)
                self.set_text_color(140, 140, 140)
                try:
                    self.multi_cell(
                        0, 10,
                        f"Assessor: {advisor_name}  |  {contact}XP Investimentos - Confidencial",
                        align="C",
                    )
                except Exception as e:
                    print(f"[PDF] Footer render error: {e}")

        pdf = XPReport(orientation="P", unit="mm", format="A4")
        pdf.set_margins(25, 14, 25)
        pdf.set_auto_page_break(auto=True, margin=18)
        pdf.add_page()

        # Title
        pdf.set_font("Helvetica", "B", 16)
        pdf.set_text_color(0, 0, 0)
        try:
            pdf.multi_cell(0, 10, self._safe(f"Carta mensal - {client.name}"), align="C")
        except Exception as e:
            print(f"[PDF] Title render error: {e}")
        pdf.ln(5)

        pdf.ln(6)

        # Body
        pdf.set_text_color(30, 30, 30)
        pdf.set_font("Helvetica", "", 11)
        charts = {"stocks": bool(facts), "alloc": bool(facts and alloc_after)}

        def put(kind):
            if charts.get(kind):
                charts[kind] = False
                if kind == "stocks":
                    self._chart_stocks(pdf, facts)
                else:
                    self._chart_alloc(pdf, alloc_after)
                pdf.set_font("Helvetica", "", 11); pdf.set_text_color(30, 30, 30)

        for block in letter_text.split("\n\n"):
            block = block.strip()
            if not block:
                continue
            head = block.split("\n", 1)[0].strip().upper()
            # order: O CENÁRIO, SUA CARTEIRA NO MÊS (+ stocks chart), NOSSAS RECOMENDAÇÕES (+ allocation chart), PRÓXIMOS PASSOS
            if head.startswith("NOSSAS"):
                put("stocks")
            if head.startswith("PR") and "PASSOS" in head:
                put("stocks"); put("alloc")
            if head.startswith("UM ABRA"):
                put("stocks"); put("alloc")
            if "[Seu Nome]" in block or "[Seu Cargo]" in block or "[Nome da Empresa]" in block:
                continue
            pdf.set_x(pdf.l_margin)
            for line in block.split("\n"):
                line = line.strip()
                if not line:
                    continue
                if not line.replace("|", "").replace("-", "").replace(" ", "").replace("*", ""):
                    continue
                safe_line = self._safe(line)
                if not safe_line.strip():
                    continue
                words = safe_line.split(" ")
                broken = []
                for w in words:
                    if len(w) > 60:
                        broken.extend(w[i:i+60] for i in range(0, len(w), 60))
                    else:
                        broken.append(w)
                safe_line = " ".join(w for w in broken if w)
                if not safe_line.strip():
                    continue
                is_title = len(safe_line) < 40 and safe_line == safe_line.upper() and safe_line.strip(" -").isalpha() is False and not any(ch.isdigit() for ch in safe_line)
                if is_title:
                    if pdf.get_y() + 20 > pdf.h - pdf.b_margin:   # never leave a title alone at the bottom
                        pdf.add_page()
                    pdf.ln(1); pdf.set_font("Helvetica", "B", 11)
                try:
                    # the letter comes in markdown: **bold** becomes real bold, other markers are dropped
                    md = "**" in safe_line
                    if md:
                        safe_line = safe_line.replace("__", "")
                    else:
                        safe_line = safe_line.replace("*", "")
                    pdf.multi_cell(0, 6, safe_line, markdown=md)
                    if is_title:
                        pdf.set_font("Helvetica", "", 11)
                except Exception as e:
                    print(f"[PDF] Body render error on '{safe_line[:60]}': {e}")
                finally:
                    pdf.set_x(pdf.l_margin)
            pdf.ln(4)

        put("stocks"); put("alloc")

        filename = f"relatorio_{client.id}_{datetime.now().strftime('%Y%m')}.pdf"
        filepath = os.path.join(OUTPUT_DIR, filename)
        pdf.output(filepath)
        return filename

    # ------------------------------------------------------------------ charts for the client
    @staticmethod
    def _pct(v: float) -> str:
        return ("+" if v > 0 else "") + f"{v:.1f}%".replace(".", ",")

    @staticmethod
    def _brl(v: float) -> str:
        s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return ("-" if v < 0 else "") + "R$ " + s

    def _chart_title(self, pdf, t, sub, need):
        if pdf.get_y() + need > pdf.h - 20:
            pdf.add_page()
        else:
            pdf.ln(1)
        L, W = pdf.l_margin, pdf.w - pdf.l_margin - pdf.r_margin
        pdf.set_font("Helvetica", "B", 10.5); pdf.set_text_color(20, 20, 20)
        pdf.set_x(L); pdf.cell(W, 6, self._safe(t), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 8.5); pdf.set_text_color(110, 110, 110)
        pdf.set_x(L); pdf.multi_cell(W, 4.5, self._safe(sub), new_x="LMARGIN", new_y="NEXT"); pdf.ln(1.5)
        return L, W

    def _chart_alloc(self, pdf, alloc_after: list[dict]) -> None:
        """Where the portfolio is vs. the target of the profile, today and after the orders."""
        # 1) where the portfolio is vs. the target of the profile
        L, W = self._chart_title(pdf, "Onde sua carteira está e o alvo do seu perfil",
              "Faixa verde: alvo do perfil Moderado. Barra escura: hoje. Barra clara: depois das recomendações.",
              18 + len(alloc_after) * 11 + 10)
        lab_w, val_w = 42, 30
        bx, bw, scale = L + lab_w, W - lab_w - val_w, 60.0
        X = lambda v: bx + min(max(v, 0), scale) / scale * bw
        for a in alloc_after:
            y = pdf.get_y()
            pdf.set_font("Helvetica", "", 9); pdf.set_text_color(40, 40, 40)
            pdf.set_xy(L, y + 1.5); pdf.cell(lab_w, 5, self._safe(a["label"]))
            pdf.set_fill_color(244, 244, 244); pdf.rect(bx, y + 1, bw, 8, "F")
            lo, hi = a["target_pct"]
            pdf.set_fill_color(198, 232, 204); pdf.rect(X(lo), y + 1, max(X(hi) - X(lo), 0.8), 8, "F")
            pdf.set_fill_color(45, 45, 45); pdf.rect(bx, y + 2.2, X(a["pct_before"]) - bx, 2.6, "F")
            pdf.set_fill_color(150, 150, 150); pdf.rect(bx, y + 5.4, X(a["pct_after"]) - bx, 2.6, "F")
            pdf.set_xy(bx + bw + 2, y + 1.5); pdf.set_font("Helvetica", "", 8.5)
            pdf.cell(val_w - 2, 5, self._safe(f"de {a['pct_before']:.1f}% para {a['pct_after']:.1f}%".replace(".", ",")), align="R")
            pdf.set_y(y + 11)
        pdf.set_font("Helvetica", "", 7.5); pdf.set_text_color(130, 130, 130)
        for t in (0, 20, 40, 60):
            pdf.set_xy(X(t) - 5, pdf.get_y()); pdf.cell(10, 3.5, f"{t}%", align="C")
        pdf.ln(7)

    def _chart_stocks(self, pdf, facts: dict) -> None:
        """Which stocks made or lost money this month (same numbers as the letter)."""
        eq = facts["equities_month"]
        contrib = eq["contributions"]
        sub = (f"As ações que você tem na carteira e quanto cada uma variou no mês. "
               f"No total: {self._pct(eq['return_pct'])} ({self._brl(eq['pnl_brl'])}).")
        if eq.get("excluded_pending_price_validation"):
            sub += f" {', '.join(eq['excluded_pending_price_validation'])}: preço em validação, fica de fora."
        if not contrib:
            return
        L, W = self._chart_title(pdf, "Quem mexeu nas suas ações no mês", sub, 27 + len(contrib) * 7.5)
        m = max(abs(c["return_pct"]) for c in contrib) or 1
        lab_w, val_w = 22, 72
        mid = L + lab_w + (W - lab_w - val_w) / 2
        half = (W - lab_w - val_w) / 2 - 2
        cols = [("no mês", 0.25), ("ganho/perda", 0.375), ("valor aplicado", 0.375)]
        pdf.set_font("Helvetica", "", 7.5); pdf.set_text_color(130, 130, 130)
        pdf.set_x(L + W - val_w)
        for name, f in cols:
            pdf.cell(val_w * f, 4, self._safe(name), align="R")
        pdf.ln(4.5)
        for c in contrib:
            y = pdf.get_y()
            pdf.set_font("Helvetica", "", 9); pdf.set_text_color(40, 40, 40)
            pdf.set_xy(L, y + 0.8); pdf.cell(lab_w, 5, self._safe(c["ticker"]))
            w = abs(c["return_pct"]) / m * half
            if c["return_pct"] >= 0:
                pdf.set_fill_color(46, 160, 90); pdf.rect(mid, y + 1.5, max(w, 0.6), 4.5, "F")
            else:
                pdf.set_fill_color(214, 69, 65); pdf.rect(mid - w, y + 1.5, w, 4.5, "F")
            pdf.set_draw_color(180, 180, 180); pdf.line(mid, y, mid, y + 7.5)
            pdf.set_xy(L + W - val_w, y + 0.8); pdf.set_font("Helvetica", "", 8.5)
            pdf.set_font("Helvetica", "B", 9)
            pdf.cell(val_w * 0.25, 5, self._safe(self._pct(c["return_pct"])), align="R")
            pdf.set_font("Helvetica", "", 8.5); pdf.set_text_color(110, 110, 110)
            pdf.cell(val_w * 0.375, 5, self._safe(self._brl(c["pnl_brl"])), align="R")
            pdf.set_text_color(40, 40, 40)
            pdf.cell(val_w * 0.375, 5, self._safe(self._brl(c.get("value_brl") or 0)), align="R")
            pdf.set_y(y + 7.5)
        pdf.ln(4)
