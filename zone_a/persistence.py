"""Persistence layer for Zone A."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Protocol

from .models import EventRecord, StartupRecord


class ZoneAStore(Protocol):
    def save_startup(self, record: StartupRecord) -> None:
        ...

    def get_by_website(self, website: str) -> StartupRecord | None:
        ...

    def emit(self, startup_id: str, event_type: str, detail: dict) -> None:
        ...

    def list_events(self, startup_id: str | None = None, limit: int = 200) -> list[EventRecord]:
        ...

    def list_startups(self, limit: int = 50) -> list[StartupRecord]:
        ...


class InMemoryZoneAStore:
    """Simple in-memory source of truth for startup records and events."""

    def __init__(self) -> None:
        self.startups: dict[str, StartupRecord] = {}
        self.events: list[EventRecord] = []
        self.website_index: dict[str, str] = {}

    def save_startup(self, record: StartupRecord) -> None:
        self.startups[record.startup_id] = record
        self.website_index[record.website] = record.startup_id

    def get_by_website(self, website: str) -> StartupRecord | None:
        startup_id = self.website_index.get(website)
        if startup_id is None:
            return None
        return self.startups[startup_id]

    def emit(self, startup_id: str, event_type: str, detail: dict) -> None:
        self.events.append(EventRecord(startup_id=startup_id, event_type=event_type, detail=detail))

    def list_events(self, startup_id: str | None = None, limit: int = 200) -> list[EventRecord]:
        if startup_id is None:
            return self.events[-limit:]
        return [event for event in self.events if event.startup_id == startup_id][-limit:]

    def list_startups(self, limit: int = 50) -> list[StartupRecord]:
        return list(self.startups.values())[-limit:]


class SQLiteZoneAStore:
    """SQLite-backed source of truth for dashboard and local testing."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        self._init_db()

    def save_startup(self, record: StartupRecord) -> None:
        payload_json = json.dumps(record.to_dict(), ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO startups (
                    startup_id, website, name, source, state, output_status, confidence, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(startup_id) DO UPDATE SET
                    website=excluded.website,
                    name=excluded.name,
                    source=excluded.source,
                    state=excluded.state,
                    output_status=excluded.output_status,
                    confidence=excluded.confidence,
                    payload_json=excluded.payload_json,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (
                    record.startup_id,
                    record.website,
                    record.name,
                    record.source,
                    record.state.value,
                    record.output_status.value if record.output_status else None,
                    record.confidence,
                    payload_json,
                ),
            )
            conn.execute("DELETE FROM startup_review_tasks WHERE startup_id = ?", (record.startup_id,))
            conn.execute("DELETE FROM startup_documents WHERE startup_id = ?", (record.startup_id,))
            conn.execute("DELETE FROM founder_feedback_drafts WHERE startup_id = ?", (record.startup_id,))

            for task in record.review_tasks:
                conn.execute(
                    """
                    INSERT INTO startup_review_tasks (
                        startup_id, level, step, reason, payload_json
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        record.startup_id,
                        task.level.value,
                        task.step,
                        task.reason,
                        json.dumps(task.payload, ensure_ascii=False),
                    ),
                )

            for document in record.documents:
                conn.execute(
                    """
                    INSERT INTO startup_documents (
                        startup_id, kind, title, source_url, content
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        record.startup_id,
                        document.kind,
                        document.title,
                        document.source_url,
                        document.content,
                    ),
                )

            if record.founder_feedback_draft:
                conn.execute(
                    """
                    INSERT INTO founder_feedback_drafts (
                        startup_id, draft_text, output_status
                    ) VALUES (?, ?, ?)
                    """,
                    (
                        record.startup_id,
                        record.founder_feedback_draft,
                        record.output_status.value if record.output_status else None,
                    ),
                )

    def get_by_website(self, website: str) -> StartupRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM startups WHERE website = ?",
                (website,),
            ).fetchone()
        if row is None:
            return None
        return StartupRecord.from_dict(json.loads(row["payload_json"]))

    def emit(self, startup_id: str, event_type: str, detail: dict) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO startup_events (startup_id, event_type, detail_json)
                VALUES (?, ?, ?)
                """,
                (startup_id, event_type, json.dumps(detail, ensure_ascii=False)),
            )

    def list_events(self, startup_id: str | None = None, limit: int = 200) -> list[EventRecord]:
        query = """
            SELECT startup_id, event_type, detail_json
            FROM startup_events
        """
        params: tuple = ()
        if startup_id is not None:
            query += " WHERE startup_id = ?"
            params = (startup_id,)
        query += " ORDER BY id DESC LIMIT ?"
        params = (*params, limit)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        events = [
            EventRecord(startup_id=row["startup_id"], event_type=row["event_type"], detail=json.loads(row["detail_json"]))
            for row in rows
        ]
        return list(reversed(events))

    def list_startups(self, limit: int = 50) -> list[StartupRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM startups ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [StartupRecord.from_dict(json.loads(row["payload_json"])) for row in rows]

    def _init_db(self) -> None:
        db_file = Path(self.db_path)
        if db_file.parent != Path("."):
            db_file.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS startups (
                    startup_id TEXT PRIMARY KEY,
                    website TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    source TEXT NOT NULL,
                    state TEXT NOT NULL,
                    output_status TEXT,
                    confidence REAL NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS startup_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    startup_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS startup_review_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    startup_id TEXT NOT NULL,
                    level TEXT NOT NULL,
                    step TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS startup_documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    startup_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    source_url TEXT,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS founder_feedback_drafts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    startup_id TEXT NOT NULL,
                    draft_text TEXT NOT NULL,
                    output_status TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn
