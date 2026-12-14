"""API test against the local MongoDB, using a separate throw-away database."""
from __future__ import annotations

import io
import os

import pytest

os.environ["MONGO_DB"] = "vendor_verification_test"

from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from app import config  # noqa: E402

config.MONGO_DB = "vendor_verification_test"
from app import main, storage  # noqa: E402

storage.MONGO_DB = "vendor_verification_test"

from .test_verification import REAL_FILE  # noqa: E402


@pytest.fixture(scope="module")
def client():
    main.state["store"] = None
    try:
        s = storage.MongoStore(db_name="vendor_verification_test")
    except Exception:
        pytest.skip("MongoDB not running")
    main.state["store"] = s
    with TestClient(main.app) as c:
        yield c
    s.client.drop_database("vendor_verification_test")


@pytest.mark.skipif(not REAL_FILE.exists(), reason="real PO claims file not present")
def test_upload_and_read_back(client):
    r = client.get("/api/health")
    assert r.json()["status"] == "ok"

    with open(REAL_FILE, "rb") as fh:
        r = client.post("/api/runs", files=[("files", (REAL_FILE.name, fh, "application/octet-stream"))],
                        data={"settings": '{"max_extra_km_per_replacement": 50}'})
    assert r.status_code == 200, r.text
    run = r.json()
    rid = run["run_id"]
    assert run["summary"]["total_findings"] == 2
    assert run["settings"]["max_extra_km_per_replacement"] == 50

    assert any(x["run_id"] == rid for x in client.get("/api/runs").json())
    medium = client.get(f"/api/runs/{rid}/findings", params={"severity": "medium"}).json()
    assert [f["check"] for f in medium] == ["EXTRA_KM_ON_SEPARATE_PO"]
    assert client.get(f"/api/runs/{rid}/findings", params={"severity": "high"}).json() == []
    tables = client.get(f"/api/runs/{rid}/tables").json()
    assert len(tables["po_summary"]) == 5 and len(tables["po_line_items"]) == 17
    assert len(client.get(f"/api/runs/{rid}/records/po_lines").json()) == 17

    rep = client.get(f"/api/runs/{rid}/report")
    assert rep.status_code == 200
    wb = load_workbook(io.BytesIO(rep.content))
    assert {"Summary", "Findings", "PO Summary", "PO Line Items", "Invoices"} <= set(wb.sheetnames)

    assert client.delete(f"/api/runs/{rid}").status_code == 200
    assert client.get(f"/api/runs/{rid}").status_code == 404


def test_rejects_wrong_file_type(client):
    r = client.post("/api/runs", files=[("files", ("notes.txt", b"hello", "text/plain"))])
    assert r.status_code == 400
