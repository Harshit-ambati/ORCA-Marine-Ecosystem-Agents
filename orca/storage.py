"""Durable datasets and runs shared by API and worker processes."""

import json
import os
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Lock

DEFAULT_DB = Path(__file__).resolve().parent.parent / ".orca" / "orca.sqlite3"
RUN_LEASE_SECONDS = 900


class Store:
    def __init__(self, sqlite_path=DEFAULT_DB, database_url=None):
        self.sqlite_path = Path(sqlite_path)
        self.database_url = database_url
        self._initialized = False
        self._lock = Lock()

    @contextmanager
    def _connection(self):
        if self.database_url:
            import psycopg

            connection = psycopg.connect(self.database_url, connect_timeout=5)
        else:
            self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(self.sqlite_path, timeout=15)
        with closing(connection), connection:
            yield connection

    def _execute(self, conn, statement, params=()):
        if self.database_url:
            statement = statement.replace("?", "%s")
        return conn.execute(statement, params)

    @contextmanager
    def _db(self):
        with self._connection() as conn:
            with self._lock:
                if not self._initialized:
                    if self.database_url:
                        conn.execute("SELECT pg_advisory_xact_lock(744623128)")
                    conn.execute("""CREATE TABLE IF NOT EXISTS orca_datasets (
                        id TEXT PRIMARY KEY, rows_json TEXT NOT NULL)""")
                    conn.execute("""CREATE TABLE IF NOT EXISTS orca_runs (
                        id TEXT PRIMARY KEY, status TEXT NOT NULL, created_at BIGINT NOT NULL,
                        lease_until BIGINT, request_json TEXT, report_json TEXT, error TEXT)""")
                    conn.execute("""CREATE INDEX IF NOT EXISTS orca_run_queue
                        ON orca_runs(status, created_at, id)""")
                    conn.commit()
                    self._initialized = True
            yield conn

    def save_dataset(self, rows):
        identifier = uuid.uuid4().hex
        with self._db() as conn:
            self._execute(conn, "INSERT INTO orca_datasets VALUES (?, ?)",
                          (identifier, json.dumps(rows)))
        return identifier

    def dataset(self, identifier):
        with self._db() as conn:
            row = self._execute(conn, "SELECT rows_json FROM orca_datasets WHERE id = ?",
                                (identifier,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_report(self, report):
        identifier = uuid.uuid4().hex
        saved = {**report, "run_id": identifier}
        with self._db() as conn:
            self._execute(conn, """INSERT INTO orca_runs (id, status, created_at, report_json)
                VALUES (?, 'completed', ?, ?)""", (identifier, int(time.time()), json.dumps(saved)))
        return saved

    def enqueue(self, request):
        identifier = uuid.uuid4().hex
        with self._db() as conn:
            self._execute(conn, """INSERT INTO orca_runs (id, status, created_at, request_json)
                VALUES (?, 'queued', ?, ?)""", (identifier, int(time.time()), json.dumps(request)))
        return identifier

    def claim(self):
        with self._db() as conn:
            row = self._execute(conn, """UPDATE orca_runs SET status = 'running', lease_until = ?
                WHERE id = (SELECT id FROM orca_runs WHERE status = 'queued' ORDER BY created_at, id LIMIT 1)
                  AND status = 'queued' RETURNING id, request_json""",
                (int(time.time()) + RUN_LEASE_SECONDS,)).fetchone()
        return (row[0], json.loads(row[1])) if row else None

    def finish(self, identifier, *, report=None, error=None):
        with self._db() as conn:
            self._execute(conn, """UPDATE orca_runs SET status = ?, report_json = ?, error = ?,
                lease_until = NULL, request_json = NULL WHERE id = ? AND status = 'running' AND lease_until > ?""",
                ("failed" if error else "completed",
                 json.dumps({**report, "run_id": identifier}) if report is not None else None,
                 error, identifier, int(time.time())))

    def run(self, identifier):
        with self._db() as conn:
            self._execute(conn, """UPDATE orca_runs SET status = 'failed', request_json = NULL,
                lease_until = NULL, error = 'The worker did not finish in time. Submit a new investigation.'
                WHERE id = ? AND status = 'running' AND lease_until <= ?""",
                (identifier, int(time.time())))
            row = self._execute(conn, "SELECT status, report_json, error FROM orca_runs WHERE id = ?",
                                (identifier,)).fetchone()
        if row is None:
            return None
        status, report, error = row
        return {"id": identifier, "status": status,
                "report": json.loads(report) if report else None, "error": error}


store = Store(os.getenv("ORCA_SQLITE_PATH") or DEFAULT_DB, os.getenv("ORCA_DATABASE_URL"))
