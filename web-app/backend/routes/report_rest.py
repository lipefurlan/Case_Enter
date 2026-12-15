import os

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from bo.report_bo import ReportBO, OUTPUT_DIR
from dao.client_dao import ClientDAO
from vo.client_vo import ClientVO
from vo.report_vo import ReportRequestVO, ReportResultVO
from pydantic import BaseModel
from engine.facts import build_facts
from engine.verify import verify_orders, verify_letter_numbers, allocation_after


router = APIRouter(prefix="/api", tags=["reports"])

_dao = ClientDAO()
_bo = ReportBO(_dao)


@router.get("/clients", response_model=list[ClientVO])
async def list_clients():
    """Returns all clients available in the /clients folder."""
    return _dao.list_clients()


@router.post("/clients", response_model=ClientVO, status_code=201)
async def create_client(
    name: str = Form(...),
    email: str = Form(""),
    advisor_name: str = Form(...),
    advisor_phone: str = Form(""),
    files: list[UploadFile] = File(...),
):
    """Creates clients/<id>/metadata.json and clients/<id>/data/ with the 5 files, the same structure as the others."""
    uploads = {f.filename: await f.read() for f in files}
    matched, missing = _dao.match_files(uploads)
    if missing:
        raise HTTPException(status_code=422, detail="Faltam arquivos: " + ", ".join(missing))
    for fname, data in matched.items():
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(status_code=422, detail=f"{fname} precisa ser texto UTF-8.")
    try:
        return _dao.create_client(name.strip(), email.strip(), advisor_name.strip(), matched, advisor_phone.strip())
    except FileExistsError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.post("/plan")
async def propose_plans(body: ReportRequestVO):
    """
    Step 1 (advisor review): facts, fences and the orders the LLM proposes, already checked by the verifier.
    Nothing is written to the client yet.
    """
    if not body.client_ids:
        raise HTTPException(status_code=400, detail="Provide at least one client_id.")
    return await _bo.propose_plans(body.client_ids)


@router.post("/generate", response_model=list[ReportResultVO])
async def generate_reports(body: ReportRequestVO):
    """
    Step 2: writes the letter and the PDF from the reviewed plan. `approved` lists, per client,
    which proposed orders the advisor kept (omit to keep all). Without a plan, proposes one first.
    """
    if not body.client_ids:
        raise HTTPException(status_code=400, detail="Provide at least one client_id.")
    return await _bo.generate_reports(body.client_ids, body.approved)


@router.get("/facts/{client_id}")
async def get_facts(client_id: str):
    """Facts sheet computed in Python: numbers, alerts and fences. The Rivet graph can call this with an HTTP Call node."""
    try:
        client = _dao.get_client(client_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Client not found.")
    return build_facts(client.model_dump(), _dao.get_client_files(client_id))


class VerifyBody(BaseModel):
    client_id: str
    orders: list[dict]
    letter: str | None = None


@router.post("/verify")
async def verify(body: VerifyBody):
    """Checks LLM orders against the fences and, if given, the letter's numbers against the facts."""
    client = _dao.get_client(body.client_id)
    facts = build_facts(client.model_dump(), _dao.get_client_files(body.client_id), with_live=False)
    order_errors = verify_orders(facts, body.orders)
    numbers = verify_letter_numbers(body.letter, facts, body.orders) if body.letter else []
    return {"ok": not order_errors and not numbers, "order_errors": order_errors,
            "unknown_numbers": numbers, "allocation_after": allocation_after(facts, body.orders)}


@router.get("/download/{filename}")
async def download_report(filename: str):
    """Download the generated PDF report."""
    filepath = os.path.join(OUTPUT_DIR, filename)
    if not os.path.isfile(filepath):
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(
        path=filepath,
        filename=filename,
        media_type="application/pdf",
    )
