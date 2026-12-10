"""SQLite persistence for prompts, immutable run inputs, and evaluation results."""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATABASE = ROOT / ".gravity" / "gravity.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS prompts (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    text TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1
) STRICT;

CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    prompt_id INTEGER NOT NULL REFERENCES prompts(id),
    prompt_revision INTEGER NOT NULL,
    prompt_name TEXT NOT NULL,
    prompt_text TEXT NOT NULL,
    codebase TEXT NOT NULL,
    advertiser TEXT NOT NULL,
    requirements_json TEXT NOT NULL CHECK (json_valid(requirements_json)),
    agent TEXT NOT NULL,
    model TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'queued', 'running', 'ready', 'evaluating', 'complete', 'failed'
    )),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    evidence_json TEXT CHECK (json_valid(evidence_json)),
    result_json TEXT CHECK (json_valid(result_json)),
    installation_score INTEGER CHECK (installation_score BETWEEN 0 AND 100),
    clarity_score INTEGER CHECK (clarity_score BETWEEN 0 AND 100),
    error TEXT
) STRICT;
"""

RUN_SUMMARY = """
id, prompt_id, prompt_revision, prompt_name, codebase, advertiser, agent, model, status,
created_at, installation_score, clarity_score, error,
EXISTS (SELECT 1 FROM json_each(result_json, '$.checks')
    WHERE json_extract(value, '$.verdict') = 'fail') AS installation_failed,
EXISTS (SELECT 1 FROM json_each(result_json, '$.checks')
    WHERE json_extract(value, '$.verdict') = 'unverified') AS installation_unverified
"""


class Store:
    def __init__(self, path=DATABASE):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)
            db.execute(
                """INSERT INTO prompts (name, text)
                   SELECT ?, ? WHERE NOT EXISTS (SELECT 1 FROM prompts)""",
                ("Gravity CLI setup", (ROOT / "cases/setup-prompt.txt").read_text(encoding="utf-8").strip()),
            )

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def recover_interrupted_jobs(self):
        with self.connection() as db:
            db.execute("""UPDATE runs SET status = CASE
                              WHEN result_json IS NOT NULL THEN 'complete'
                              WHEN evidence_json IS NOT NULL THEN 'ready'
                              ELSE 'failed' END,
                          error = 'The local application stopped before this job finished.'
                          WHERE status IN ('queued', 'running', 'evaluating')""")

    def prompts(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute("""
                SELECT p.*, count(r.id) AS runs_count,
                       round(avg(CASE WHEN r.installation_score IS NOT NULL AND r.clarity_score IS NOT NULL
                           THEN (r.installation_score + r.clarity_score) / 2.0 END)) AS overall_score
                FROM prompts p LEFT JOIN runs r
                    ON p.id = r.prompt_id AND p.revision = r.prompt_revision
                GROUP BY p.id ORDER BY p.id DESC
            """)]

    def save_prompt(self, name, text, prompt_id=None):
        with self.connection() as db:
            if prompt_id is None:
                row = db.execute(
                    "INSERT INTO prompts (name, text) VALUES (?, ?) RETURNING *", (name, text),
                ).fetchone()
            else:
                row = db.execute("""
                    UPDATE prompts SET name = ?, text = ?,
                        revision = revision + CASE WHEN text <> ? THEN 1 ELSE 0 END
                    WHERE id = ? RETURNING *
                """, (name, text, text, prompt_id)).fetchone()
            if row is None:
                raise LookupError("Prompt does not exist.")
            return dict(row)

    def create_run(self, prompt_id, codebase, agent, model, advertiser):
        with self.connection() as db:
            prompt = db.execute("SELECT * FROM prompts WHERE id = ?", (prompt_id,)).fetchone()
            if prompt is None:
                raise LookupError("Prompt does not exist.")
            prompt_text = prompt["text"].replace("{{platform}}", codebase["platform"]).replace(
                "{{advertiser}}", json.dumps(advertiser, ensure_ascii=False)[1:-1],
            )
            row = db.execute("""
                INSERT INTO runs (prompt_id, prompt_revision, prompt_name, prompt_text,
                    codebase, advertiser, requirements_json, agent, model, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued') RETURNING id
            """, (prompt_id, prompt["revision"], prompt["name"], prompt_text, codebase["name"],
                  advertiser, json.dumps(codebase), agent, model)).fetchone()
            return row["id"]

    def runs(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute(f"SELECT {RUN_SUMMARY} FROM runs ORDER BY id DESC")]

    def run(self, run_id):
        with self.connection() as db:
            row = db.execute(f"""
                SELECT {RUN_SUMMARY}, prompt_text, requirements_json, evidence_json, result_json
                FROM runs WHERE id = ?
            """, (run_id,)).fetchone()
        if row is None:
            raise LookupError("Run does not exist.")
        result = dict(row)
        for field in ("requirements", "evidence", "result"):
            value = result.pop(f"{field}_json")
            result[field] = json.loads(value) if value is not None else None
        return result

    def transition(self, run_id, allowed, status):
        with self.connection() as db:
            placeholders = ",".join("?" for _ in allowed)
            cursor = db.execute(
                f"UPDATE runs SET status = ?, error = NULL WHERE id = ? AND status IN ({placeholders})",
                (status, run_id, *allowed),
            )
            if cursor.rowcount != 1:
                raise ValueError("This job cannot start in its current state.")

    def save_evidence(self, run_id, evidence):
        with self.connection() as db:
            db.execute("UPDATE runs SET evidence_json = ?, status = 'ready' WHERE id = ?",
                       (json.dumps(evidence), run_id))

    def save_evaluation(self, run_id, result):
        with self.connection() as db:
            db.execute("""
                UPDATE runs SET result_json = ?, installation_score = ?, clarity_score = ?,
                    status = 'complete', error = NULL WHERE id = ?
            """, (json.dumps(result), result["installation_score"], result["clarity_score"], run_id))

    def save_error(self, run_id, status, error):
        with self.connection() as db:
            db.execute("UPDATE runs SET status = ?, error = ? WHERE id = ?", (status, error, run_id))
