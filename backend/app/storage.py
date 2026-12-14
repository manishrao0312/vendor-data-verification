"""MongoDB storage. Open MongoDB Compass on the same MONGO_URI to see the data.

Database   vendor_verification   (env MONGO_DB)
Collections
  runs        one document per verification run: files, settings, summary, sheet report
  findings    one document per discrepancy, tagged with run_id
  run_tables  result tables (po_summary, po_line_items, ...), split into parts of
              TABLE_PART_ROWS rows so no document reaches MongoDB's 16 MB limit
  records     the cleaned input rows, tagged with run_id and dataset
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from pymongo import ASCENDING, DESCENDING, MongoClient

from .config import MONGO_DB, MONGO_URI

TABLE_PART_ROWS = 2000


class MongoStore:
    def __init__(self, uri: str = MONGO_URI, db_name: str = MONGO_DB):
        self.client = MongoClient(uri, serverSelectionTimeoutMS=3000)
        self.client.admin.command("ping")  # raises immediately if MongoDB is not running
        self.db = self.client[db_name]
        self.db.runs.create_index([("created_at", DESCENDING)])
        self.db.findings.create_index([("run_id", ASCENDING), ("finding_no", ASCENDING)])
        self.db.findings.create_index([("run_id", ASCENDING), ("severity", ASCENDING)])
        self.db.findings.create_index([("run_id", ASCENDING), ("vendor_id", ASCENDING)])
        # Older versions kept one document per table with a unique (run_id, name) index.
        if "run_id_1_name_1" in self.db.run_tables.index_information():
            self.db.run_tables.drop_index("run_id_1_name_1")
        self.db.run_tables.create_index([("run_id", ASCENDING), ("name", ASCENDING), ("part", ASCENDING)],
                                        unique=True)
        self.db.records.create_index([("run_id", ASCENDING), ("dataset", ASCENDING)])

    def save_run(self, result: dict, files: list[str]) -> str:
        run_id = uuid.uuid4().hex[:12]
        self.db.runs.insert_one({
            "_id": run_id,
            "run_id": run_id,
            "created_at": datetime.now(timezone.utc),
            "files": files,
            "settings": result["settings"],
            "sheets": result["sheets"],
            "datasets": result["datasets"],
            "summary": result["summary"],
        })
        if result["findings"]:
            self.db.findings.insert_many([{**f, "run_id": run_id} for f in result["findings"]])
        for name, rows in result["tables"].items():
            parts = [rows[i:i + TABLE_PART_ROWS] for i in range(0, len(rows), TABLE_PART_ROWS)] or [[]]
            self.db.run_tables.insert_many([{"run_id": run_id, "name": name, "part": n, "rows": chunk}
                                            for n, chunk in enumerate(parts)])
        for dataset, rows in result["data"].items():
            if rows:
                self.db.records.insert_many([{**r, "run_id": run_id, "dataset": dataset} for r in rows])
        return run_id

    def list_runs(self, limit: int = 50) -> list[dict]:
        cur = self.db.runs.find({}, {"_id": 0, "run_id": 1, "created_at": 1, "files": 1,
                                     "summary.total_findings": 1, "summary.by_severity": 1}) \
            .sort("created_at", DESCENDING).limit(limit)
        return [_iso(d) for d in cur]

    def get_run(self, run_id: str) -> dict | None:
        doc = self.db.runs.find_one({"_id": run_id}, {"_id": 0})
        return _iso(doc) if doc else None

    def get_findings(self, run_id: str, severity=None, category=None, vendor_id=None, check=None) -> list[dict]:
        q: dict = {"run_id": run_id}
        for key, value in (("severity", severity), ("category", category),
                           ("vendor_id", vendor_id), ("check", check)):
            if value:
                q[key] = value
        return list(self.db.findings.find(q, {"_id": 0, "run_id": 0}).sort("finding_no", ASCENDING))

    def get_tables(self, run_id: str) -> dict[str, list]:
        tables: dict[str, list] = {}
        for d in self.db.run_tables.find({"run_id": run_id}, {"_id": 0}).sort([("name", 1), ("part", 1)]):
            tables.setdefault(d["name"], []).extend(d["rows"])
        return tables

    def get_records(self, run_id: str, dataset: str) -> list[dict]:
        return list(self.db.records.find({"run_id": run_id, "dataset": dataset},
                                         {"_id": 0, "run_id": 0, "dataset": 0}))

    def delete_run(self, run_id: str) -> bool:
        res = self.db.runs.delete_one({"_id": run_id})
        for c in (self.db.findings, self.db.run_tables, self.db.records):
            c.delete_many({"run_id": run_id})
        return res.deleted_count > 0


def _iso(doc: dict) -> dict:
    # MongoDB returns naive UTC datetimes; mark them as UTC so browsers convert to local time.
    if isinstance(doc.get("created_at"), datetime):
        doc["created_at"] = doc["created_at"].replace(tzinfo=timezone.utc).isoformat()
    return doc
