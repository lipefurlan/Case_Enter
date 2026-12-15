from pydantic import BaseModel


class ReportRequestVO(BaseModel):
    client_ids: list[str]
    # optional: per client, the indexes of the proposed orders the advisor approved
    approved: dict[str, list[int]] | None = None


class ReportResultVO(BaseModel):
    client_id: str
    client_name: str
    status: str               # "success" | "error"
    filename: str | None = None
    letter_text: str | None = None
    error: str | None = None
    orders: list[dict] | None = None
    plan_summary: str | None = None
    allocation_after: list[dict] | None = None
    warnings: list[str] | None = None
    stats: dict | None = None
    steps: list[dict] | None = None