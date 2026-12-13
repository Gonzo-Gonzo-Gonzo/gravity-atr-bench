"""SQLite persistence for prompts, immutable run inputs, and evaluation results."""

import json
import re
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from .snapshots import snapshot
from .discovery import discovery_summary

ROOT = Path(__file__).resolve().parents[1]
DATABASE = ROOT / ".gravity" / "gravity.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS prompts (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    text TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1
) STRICT;

CREATE TABLE IF NOT EXISTS inputs (
    id INTEGER PRIMARY KEY,
    prompt_id INTEGER NOT NULL REFERENCES prompts(id),
    cli_version TEXT NOT NULL,
    parent_id INTEGER REFERENCES inputs(id),
    revision_comment TEXT,
    UNIQUE(prompt_id, cli_version)
) STRICT;

CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY,
    prompt_id INTEGER NOT NULL REFERENCES prompts(id),
    cli_version TEXT NOT NULL,
    codebase TEXT NOT NULL,
    repo_ref TEXT NOT NULL,
    requirements_json TEXT NOT NULL,
    parent_id INTEGER REFERENCES cases(id),
    revision_comment TEXT,
    UNIQUE(prompt_id, cli_version, codebase, repo_ref)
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
    error TEXT
) STRICT;

CREATE TABLE IF NOT EXISTS deleted_prompts (
    prompt_id INTEGER PRIMARY KEY REFERENCES prompts(id)
) STRICT;

-- Existing runs tables use plain INTEGER PRIMARY KEY, which can reuse deleted IDs.
CREATE TABLE IF NOT EXISTS run_sequence (last_id INTEGER NOT NULL) STRICT;
INSERT INTO run_sequence SELECT coalesce(max(id), 0) FROM runs
    HAVING NOT EXISTS (SELECT 1 FROM run_sequence);
"""

RUN_SUMMARY = """
id, case_id, input_id, cli_version, prompt_id, prompt_revision, prompt_name, codebase, advertiser, agent, model, status,
created_at, installation_score, error, discovery_json,
json_extract(result_json, '$.event_counts') AS counts_json,
json_extract(result_json, '$.event_counts.expected') AS expected_count,
json_extract(result_json, '$.event_counts.installed') AS installed_count,
json_extract(result_json, '$.event_counts.correct') AS correct_count,
EXISTS (SELECT 1 FROM json_each(result_json, '$.checks')
    WHERE json_extract(value, '$.installed') = 0 OR json_extract(value, '$.verdict') IN ('fail', 'not_installed')) AS installation_failed,
EXISTS (SELECT 1 FROM json_each(result_json, '$.checks')
    WHERE json_extract(value, '$.verdict') = 'unverified') AS installation_unverified
"""


def progress_effort(transcript, diff, outcome):
    counts = {"steps": None, "tool_calls": None, "install_seconds": None,
              "file_changes": None}
    if isinstance(diff, str):
        counts["file_changes"] = sum(line.startswith("diff --git ") for line in diff.splitlines())
    if not transcript:
        return counts

    steps = calls = 0
    times = []
    for event in transcript:
        payload = event.get("payload") or {}
        kind = payload.get("type")
        steps += kind in ("agent_message", "tool_call")
        calls += kind == "tool_call"
        timestamp = event.get("observedAt")
        if isinstance(timestamp, str):
            try:
                observed = datetime.fromisoformat(timestamp)
                if observed.tzinfo is not None:
                    times.append(observed)
            except ValueError:
                pass
    counts["tool_calls"] = calls
    if outcome in (None, "completed"):
        counts["steps"] = steps
        if len(times) >= 2:
            counts["install_seconds"] = (max(times) - min(times)).total_seconds()
    return counts


class Store:
    def __init__(self, path=DATABASE):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(SCHEMA)
            if "revision_comment" not in {row["name"] for row in db.execute("PRAGMA table_info(inputs)")}:
                db.execute("ALTER TABLE inputs ADD COLUMN revision_comment TEXT")
            if "parent_id" not in {row["name"] for row in db.execute("PRAGMA table_info(prompts)")}:
                db.execute("BEGIN")
                db.execute("ALTER TABLE prompts ADD COLUMN parent_id INTEGER REFERENCES prompts(id)")
                db.execute("ALTER TABLE prompts ADD COLUMN explanation TEXT")
            if db.execute("PRAGMA user_version").fetchone()[0] < 1:
                self._rename_browser_pixel(db)
                db.execute("PRAGMA user_version = 1")
            if "input_id" not in {row["name"] for row in db.execute("PRAGMA table_info(runs)")}:
                db.execute("ALTER TABLE runs ADD COLUMN input_id INTEGER REFERENCES inputs(id)")
                db.execute("ALTER TABLE runs ADD COLUMN cli_version TEXT")
            if "case_id" not in {row["name"] for row in db.execute("PRAGMA table_info(runs)")}:
                db.execute("ALTER TABLE runs ADD COLUMN case_id INTEGER REFERENCES cases(id)")
                db.execute("ALTER TABLE runs ADD COLUMN fixture_json TEXT")
                db.execute("""INSERT OR IGNORE INTO cases(prompt_id, cli_version, codebase, repo_ref, requirements_json)
                    SELECT prompt_id, cli_version, codebase, json_extract(requirements_json,'$.repoRef'), requirements_json
                    FROM runs WHERE cli_version IS NOT NULL ORDER BY id""")
                db.execute("""UPDATE runs SET case_id = (SELECT c.id FROM cases c WHERE
                    c.prompt_id=runs.prompt_id AND c.cli_version=runs.cli_version AND c.codebase=runs.codebase
                    AND c.repo_ref=json_extract(runs.requirements_json,'$.repoRef'))""")
                db.execute("""UPDATE cases AS c SET parent_id=(SELECT pc.id FROM runs r
                    JOIN inputs i ON i.id=r.input_id JOIN inputs pi ON pi.id=i.parent_id
                    JOIN cases pc ON pc.prompt_id=pi.prompt_id AND pc.cli_version=pi.cli_version
                    AND pc.codebase=c.codebase AND pc.repo_ref=c.repo_ref WHERE r.case_id=c.id LIMIT 1)""")
            if "discovery_json" not in {row["name"] for row in db.execute("PRAGMA table_info(runs)")}:
                db.execute("ALTER TABLE runs ADD COLUMN discovery_json TEXT")
            for row in db.execute("""SELECT id, requirements_json, evidence_json FROM runs
                                     WHERE evidence_json IS NOT NULL AND discovery_json IS NULL"""):
                summary = discovery_summary(json.loads(row["requirements_json"]), json.loads(row["evidence_json"]))
                db.execute("UPDATE runs SET discovery_json = ? WHERE id = ?", (json.dumps(summary), row["id"]))
            db.execute(
                """INSERT INTO prompts (name, text)
                   SELECT ?, ? WHERE NOT EXISTS (SELECT 1 FROM prompts)""",
                ("Gravity CLI setup", (ROOT / "cases/setup-prompt.txt").read_text(encoding="utf-8").strip()),
            )

    @staticmethod
    def _rename_browser_pixel(db):
        """Update checklist labels and judge commentary in previously saved runs."""
        for row in db.execute("""
            SELECT id, requirements_json, result_json FROM runs
            WHERE requirements_json LIKE '%base pixel%' OR result_json LIKE '%base pixel%'
        """):
            requirements = json.loads(row["requirements_json"])
            for item in requirements.get("eventRequirements", []):
                if item.get("event") == "Base pixel":
                    item["event"] = "Browser pixel"
            result = json.loads(row["result_json"]) if row["result_json"] else None
            if result:
                for item in [result, *result.get("checks", []), *result.get("unexpected_events", [])]:
                    for key in ("event", "id", "evidence", "reason", "expected", "notes"):
                        if isinstance(item.get(key), str):
                            item[key] = item[key].replace("Base pixel", "Browser pixel").replace(
                                "base pixel", "browser pixel")
            db.execute("UPDATE runs SET requirements_json = ?, result_json = ? WHERE id = ?",
                       (json.dumps(requirements), json.dumps(result) if result is not None else None, row["id"]))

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
                       round(avg(r.installation_score)) AS overall_score
                FROM prompts p LEFT JOIN runs r
                    ON p.id = r.prompt_id AND p.revision = r.prompt_revision
                WHERE p.id NOT IN (SELECT prompt_id FROM deleted_prompts)
                GROUP BY p.id ORDER BY p.id DESC
            """)]

    def save_prompt(self, name, text, parent_id=None, explanation=None):
        with self.connection() as db:
            if parent_id is None:
                row = db.execute(
                    "INSERT INTO prompts (name, text) VALUES (?, ?) RETURNING *", (name, text),
                ).fetchone()
            else:
                if not isinstance(explanation, str) or not explanation.strip():
                    raise ValueError("Describe what changed and why.")
                row = db.execute("""
                    INSERT INTO prompts (name, text, parent_id, explanation, revision)
                    SELECT ?, ?, id, ?, revision + 1 FROM prompts
                    WHERE id = ? AND id NOT IN (SELECT prompt_id FROM deleted_prompts) RETURNING *
                """, (name, text, explanation.strip(), parent_id)).fetchone()
            if row is None:
                raise LookupError("Prompt does not exist.")
            return dict(row)

    def cases(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute("""
                SELECT i.*, p.name, p.text, p.revision, p.explanation, count(r.id) AS runs_count,
                       round(avg(r.installation_score)) AS overall_score
                FROM cases i JOIN prompts p ON p.id = i.prompt_id
                LEFT JOIN runs r ON r.case_id = i.id GROUP BY i.id ORDER BY i.id
            """)]

    def save_case(self, prompt_id, version, codebase, parent_id=None, *, prompt_text=None, revision_comment=None):
        if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?", version):
            raise ValueError("Enter an exact CLI version.")
        if not re.fullmatch(r"[0-9a-f]{40}", codebase.get("repoRef", "")):
            raise ValueError("A case requires a pinned codebase commit.")
        snapshot(version)
        with self.connection() as db:
            if prompt_text is not None:
                parent = db.execute("""SELECT p.* FROM cases i JOIN prompts p ON p.id = i.prompt_id
                                       WHERE i.id = ?""", (parent_id,)).fetchone()
                if parent is None:
                    raise LookupError("Case does not exist.")
                prompt_id = parent["id"]
                if prompt_text != parent["text"].strip():
                    prompt_id = db.execute("""INSERT INTO prompts (name, text, parent_id, explanation, revision)
                        VALUES (?, ?, ?, ?, ?) RETURNING id""",
                        (parent["name"], prompt_text, prompt_id, revision_comment, parent["revision"] + 1),
                    ).fetchone()["id"]
            try:
                return dict(db.execute("""INSERT INTO cases(prompt_id, cli_version, codebase, repo_ref, requirements_json, parent_id, revision_comment)
                    VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING *""",
                    (prompt_id, version, codebase["name"], codebase["repoRef"], json.dumps(codebase), parent_id, revision_comment)).fetchone())
            except sqlite3.IntegrityError as exc:
                raise ValueError("Choose an existing prompt and parent, and a new prompt/CLI/codebase combination.") from exc

    def inputs(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute("""
                SELECT i.*, p.name, p.text, p.revision, p.explanation, count(r.id) AS runs_count,
                       round(avg(r.installation_score)) AS overall_score
                FROM inputs i JOIN prompts p ON p.id = i.prompt_id
                LEFT JOIN runs r ON r.input_id = i.id GROUP BY i.id ORDER BY i.id
            """)]

    def save_input(self, prompt_id, version, parent_id=None, *, prompt_text=None, revision_comment=None):
        if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?", version):
            raise ValueError("Enter an exact CLI version.")
        snapshot(version)
        with self.connection() as db:
            if prompt_text is not None:
                parent = db.execute("""SELECT p.* FROM inputs i JOIN prompts p ON p.id = i.prompt_id
                                       WHERE i.id = ?""", (parent_id,)).fetchone()
                if parent is None:
                    raise LookupError("Input does not exist.")
                prompt_id = parent["id"]
                if prompt_text != parent["text"].strip():
                    prompt_id = db.execute("""INSERT INTO prompts (name, text, parent_id, explanation, revision)
                        VALUES (?, ?, ?, ?, ?) RETURNING id""",
                        (parent["name"], prompt_text, prompt_id, revision_comment, parent["revision"] + 1),
                    ).fetchone()["id"]
            try:
                return dict(db.execute("""INSERT INTO inputs(prompt_id, cli_version, parent_id, revision_comment)
                    VALUES (?, ?, ?, ?) RETURNING *""",
                    (prompt_id, version, parent_id, revision_comment)).fetchone())
            except sqlite3.IntegrityError as exc:
                raise ValueError("Choose an existing prompt and parent, and a new prompt/CLI combination.") from exc

    def create_run(self, prompt_id, codebase, agent, model, advertiser):
        return self.create_samples(prompt_id, codebase, agent, model, advertiser, 1)[0]

    def create_samples(self, prompt_id, codebase, agent, model, advertiser, count, input_id=None, case_id=None):
        with self.connection() as db:
            version = None
            fixture = None
            if case_id is not None:
                item = db.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
                if item is None:
                    raise LookupError("Case does not exist.")
                prompt_id, version = item["prompt_id"], item["cli_version"]
                codebase = json.loads(item["requirements_json"])
                from .isolation import fixture_for
                fixture = json.dumps(fixture_for(advertiser, version))
            elif input_id is not None:
                item = db.execute("SELECT * FROM inputs WHERE id = ?", (input_id,)).fetchone()
                if item is None:
                    raise LookupError("Input does not exist.")
                prompt_id, version = item["prompt_id"], item["cli_version"]
            prompt = db.execute("""SELECT * FROM prompts WHERE id = ?
                                   AND id NOT IN (SELECT prompt_id FROM deleted_prompts)""", (prompt_id,)).fetchone()
            if prompt is None:
                raise LookupError("Prompt does not exist.")
            template = prompt["text"]
            if version:
                snapshot(version)
                package = f"/tmp/gravity-tracking-{version}.tgz"
                template = re.sub(r"@gravity-ai/tracking(?:@[\w.+~-]+)?(?![\w/-])", package, template)
                template = f"The read-only Gauge input /gauge/inputs/cli contains the pinned @gravity-ai/tracking@{version} npm tarball. First run tar -xzOf /gauge/inputs/cli > {package}. Use npx --yes {package} for every Gravity command. Inspect its contents with tar as needed.\n\n{template}"
            prompt_text = template.replace("{{platform}}", codebase["platform"]).replace(
                "{{advertiser}}", json.dumps(advertiser, ensure_ascii=False)[1:-1],
            )
            run_ids = []
            for _ in range(count):
                run_id = db.execute("UPDATE run_sequence SET last_id = last_id + 1 RETURNING last_id").fetchone()[0]
                db.execute("""
                    INSERT INTO runs (id, case_id, fixture_json, input_id, cli_version, prompt_id, prompt_revision, prompt_name, prompt_text,
                        codebase, advertiser, requirements_json, agent, model, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued')
                """, (run_id, case_id, fixture, input_id, version, prompt_id, prompt["revision"], prompt["name"], prompt_text, codebase["name"],
                      advertiser, json.dumps(codebase), agent, model))
                run_ids.append(run_id)
            return run_ids

    def delete_run(self, run_id):
        with self.connection() as db:
            row = db.execute("""
                DELETE FROM runs WHERE id = ? AND status IN ('ready', 'complete', 'failed')
                RETURNING id
            """, (run_id,)).fetchone()
            if row is None:
                if db.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone():
                    raise ValueError("Wait for the active run to finish before deleting it.")
                raise LookupError("Run does not exist.")

            root = self.path.parent.resolve() / "runs"
            workspace = root / str(row["id"])
            try:
                if workspace.resolve() != workspace:
                    raise ValueError("Cannot delete a redirected run folder.")
                if workspace.exists():
                    shutil.rmtree(workspace)
            except OSError as exc:
                raise ValueError("Could not remove the run folder. Close any open files and retry.") from exc

    @staticmethod
    def _summary(row):
        result = dict(row)
        result["event_counts"] = json.loads(result.pop("counts_json") or "null")
        result["discovery"] = json.loads(result.pop("discovery_json") or "null")
        return result

    def runs(self, *, include_effort=False):
        effort_columns = """
            , json_extract(evidence_json, '$.transcript') AS transcript_json
            , json_extract(evidence_json, '$.diff') AS diff
            , json_extract(evidence_json, '$.outcome') AS outcome
        """ if include_effort else ""
        with self.connection() as db:
            runs = []
            for row in db.execute(f"SELECT {RUN_SUMMARY} {effort_columns} FROM runs ORDER BY id DESC"):
                summary = self._summary(row)
                if include_effort:
                    transcript = json.loads(summary.pop("transcript_json") or "null")
                    summary["effort"] = progress_effort(transcript, summary.pop("diff"), summary.pop("outcome"))
                runs.append(summary)
            return runs

    def run(self, run_id):
        with self.connection() as db:
            row = db.execute(f"""
                SELECT {RUN_SUMMARY}, prompt_text, fixture_json, requirements_json, evidence_json, result_json
                FROM runs WHERE id = ?
            """, (run_id,)).fetchone()
        if row is None:
            raise LookupError("Run does not exist.")
        result = self._summary(row)
        for field in ("requirements", "evidence", "result", "fixture"):
            value = result.pop(f"{field}_json")
            result[field] = json.loads(value) if value is not None else None
        if result["result"] is not None:
            fields = ("event_counts", "unexpected_events", "installation_score", "checks",
                      "notes", "rubric_version", "judge_model")
            result["result"] = {key: result["result"][key] for key in fields if key in result["result"]}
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
            row = db.execute("SELECT requirements_json FROM runs WHERE id = ?", (run_id,)).fetchone()
            summary = discovery_summary(json.loads(row["requirements_json"]), evidence)
            db.execute("UPDATE runs SET evidence_json = ?, discovery_json = ?, status = 'ready' WHERE id = ?",
                       (json.dumps(evidence), json.dumps(summary), run_id))

    def save_evaluation(self, run_id, result):
        with self.connection() as db:
            db.execute("""
                UPDATE runs SET result_json = ?, installation_score = ?,
                    status = 'complete', error = NULL WHERE id = ?
            """, (json.dumps(result), result["installation_score"], run_id))

    def save_error(self, run_id, status, error):
        with self.connection() as db:
            db.execute("UPDATE runs SET status = ?, error = ? WHERE id = ?", (status, error, run_id))
