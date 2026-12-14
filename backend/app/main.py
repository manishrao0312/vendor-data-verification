"""FastAPI backend.

Run:  uvicorn app.main:app --reload --port 8000     (from the backend folder)
Docs: http://localhost:8000/docs

Endpoints
  GET    /api/health                       MongoDB connection check
  GET    /api/settings                     default tolerances
  POST   /api/runs                         upload Excel/CSV file(s), verify, save to MongoDB
  GET    /api/runs                         list previous runs
  GET    /api/runs/{run_id}                run summary + sheet report
  GET    /api/runs/{run_id}/findings       discrepancies (filters: severity, category, vendor_id, check)
  GET    /api/runs/{run_id}/tables         all result tables
  GET    /api/runs/{run_id}/records/{ds}   cleaned input rows of one dataset
  GET    /api/runs/{run_id}/report         Excel report download
  DELETE /api/runs/{run_id}                delete a run and everything stored with it
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pymongo.errors import PyMongoError

from .config import CORS_ORIGINS, MONGO_URI, Settings
from .engine import run_verification
from .report import build_report
from .storage import MongoStore

ALLOWED = (".xlsx", ".xlsm", ".xls", ".csv")
state: dict = {"store": None, "error": None}


def store() -> MongoStore:
    """Connect lazily, so the API starts even if MongoDB is started later."""
    if state["store"] is None:
        try:
            state["store"] = MongoStore()
            state["error"] = None
        except PyMongoError as exc:
            state["error"] = str(exc)
            raise HTTPException(503, f"MongoDB is not reachable at {MONGO_URI}. Start the MongoDB "
                                     f"service (the one Compass connects to) and retry.") from exc
    return state["store"]


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        store()
    except HTTPException:
        pass  # reported by /api/health and on each request
    yield


app = FastAPI(title="Vendor Data Verification API", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])


@app.get("/api/health")
def health():
    try:
        store().client.admin.command("ping")
        return {"status": "ok", "mongodb": MONGO_URI}
    except (HTTPException, PyMongoError):
        state["store"] = None
        return {"status": "degraded", "mongodb": MONGO_URI, "error": state["error"] or "ping failed"}


@app.get("/api/settings")
def default_settings():
    return Settings().to_dict()


@app.post("/api/runs")
async def create_run(files: list[UploadFile] = File(...), settings: str | None = Form(None)):
    """Upload one or more workbooks. `settings` is an optional JSON object overriding tolerances."""
    cfg = Settings()
    if settings:
        try:
            overrides = json.loads(settings)
        except json.JSONDecodeError as exc:
            raise HTTPException(400, "settings must be a JSON object") from exc
        if not isinstance(overrides, dict):
            raise HTTPException(400, "settings must be a JSON object")
        for k, v in overrides.items():
            if not hasattr(cfg, k) or v is None or v == "":
                continue  # unknown key or blank box: keep the default
            try:
                setattr(cfg, k, bool(v) if isinstance(getattr(cfg, k), bool) else float(v))
            except (TypeError, ValueError) as exc:
                raise HTTPException(400, f"settings.{k} must be a number") from exc

    payload = []
    for f in files:
        if not f.filename.lower().endswith(ALLOWED):
            raise HTTPException(400, f"{f.filename}: only {', '.join(ALLOWED)} files are accepted")
        payload.append((f.filename, await f.read()))

    db = store()
    try:
        result = run_verification(payload, cfg)
    except Exception as exc:  # unreadable workbook, corrupt file, etc.
        raise HTTPException(422, f"Could not process the file(s): {exc}") from exc
    if not result["datasets"]:
        raise HTTPException(422, {"message": "No recognised sheets found. Check the column headers.",
                                  "sheets": result["sheets"]})
    run_id = db.save_run(result, [f for f, _ in payload])
    return db.get_run(run_id)


@app.get("/api/runs")
def list_runs():
    return store().list_runs()


def _run_or_404(run_id: str) -> dict:
    run = store().get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return run


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    return _run_or_404(run_id)


@app.get("/api/runs/{run_id}/findings")
def get_findings(run_id: str, severity: str | None = None, category: str | None = None,
                 vendor_id: str | None = None, check: str | None = None):
    _run_or_404(run_id)
    return store().get_findings(run_id, severity, category, vendor_id, check)


@app.get("/api/runs/{run_id}/tables")
def get_tables(run_id: str):
    _run_or_404(run_id)
    return store().get_tables(run_id)


@app.get("/api/runs/{run_id}/records/{dataset}")
def get_records(run_id: str, dataset: str):
    _run_or_404(run_id)
    return store().get_records(run_id, dataset)


@app.get("/api/runs/{run_id}/report")
def download_report(run_id: str):
    run = _run_or_404(run_id)
    db = store()
    content = build_report(run, db.get_findings(run_id), db.get_tables(run_id))
    return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="verification_{run_id}.xlsx"'})


@app.delete("/api/runs/{run_id}")
def delete_run(run_id: str):
    if not store().delete_run(run_id):
        raise HTTPException(404, "Run not found")
    return {"deleted": run_id}
