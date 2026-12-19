from __future__ import annotations

import random
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


@dataclass
class Submission:
    id: int
    status_id: str
    acct: str
    title: str
    source: str
    succeeded: bool
    error: str
    duration_sec: float
    created_at: str


@dataclass
class SeedEntry:
    id: int
    title: str
    source: str
    seed_label: str
    judge_score: int
    judge_reason: str
    times_used: int
    created_at: str


class Storage:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS processed_notifications (
                    notification_id TEXT PRIMARY KEY,
                    status_id TEXT,
                    outcome TEXT NOT NULL,
                    error TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS submissions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    status_id TEXT UNIQUE NOT NULL,
                    acct TEXT NOT NULL,
                    title TEXT DEFAULT '',
                    source TEXT NOT NULL,
                    succeeded INTEGER NOT NULL,
                    error TEXT DEFAULT '',
                    duration_sec REAL DEFAULT 0.0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS bot_posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    status_id TEXT DEFAULT '',
                    title TEXT DEFAULT '',
                    source TEXT NOT NULL,
                    riff_of_submission_id INTEGER,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS seed_pool (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT DEFAULT '',
                    source TEXT UNIQUE NOT NULL,
                    seed_label TEXT DEFAULT '',
                    judge_score INTEGER NOT NULL,
                    judge_reason TEXT DEFAULT '',
                    times_used INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                """
            )

    def is_notification_processed(self, notification_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM processed_notifications WHERE notification_id = ?",
                (str(notification_id),),
            ).fetchone()
            return row is not None

    def is_status_processed(self, status_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT 1 FROM processed_notifications WHERE status_id = ?
                UNION ALL
                SELECT 1 FROM submissions WHERE status_id = ?
                LIMIT 1
                """,
                (str(status_id), str(status_id)),
            ).fetchone()
            return row is not None

    def record_notification(
        self,
        notification_id: str,
        status_id: str,
        outcome: str,
        error: str = "",
    ) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO processed_notifications
                    (notification_id, status_id, outcome, error, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (str(notification_id), str(status_id), outcome, error, _utc_now_iso()),
            )

    def record_submission(
        self,
        *,
        status_id: str,
        acct: str,
        title: str,
        source: str,
        succeeded: bool,
        error: str = "",
        duration_sec: float = 0.0,
    ) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO submissions
                    (status_id, acct, title, source, succeeded, error, duration_sec, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(status_id) DO UPDATE SET
                    acct = excluded.acct,
                    title = excluded.title,
                    source = excluded.source,
                    succeeded = excluded.succeeded,
                    error = excluded.error,
                    duration_sec = excluded.duration_sec
                """,
                (
                    str(status_id),
                    acct,
                    title,
                    source,
                    1 if succeeded else 0,
                    error,
                    float(duration_sec),
                    _utc_now_iso(),
                ),
            )
            return int(cur.lastrowid or 0)

    def record_bot_post(
        self,
        *,
        kind: str,
        status_id: str,
        title: str,
        source: str,
        riff_of_submission_id: int | None = None,
    ) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO bot_posts
                    (kind, status_id, title, source, riff_of_submission_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (kind, str(status_id), title, source, riff_of_submission_id, _utc_now_iso()),
            )

    def pick_riff_candidate(self) -> Submission | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT id, status_id, acct, title, source, succeeded, error, duration_sec, created_at
                FROM submissions
                WHERE succeeded = 1 AND length(trim(source)) > 0
                ORDER BY RANDOM()
                LIMIT 1
                """
            ).fetchone()
        if not row:
            return None
        return Submission(
            id=row["id"],
            status_id=row["status_id"],
            acct=row["acct"],
            title=row["title"],
            source=row["source"],
            succeeded=bool(row["succeeded"]),
            error=row["error"],
            duration_sec=float(row["duration_sec"]),
            created_at=row["created_at"],
        )

    def recent_post_titles(self, limit: int = 10) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT title FROM bot_posts
                WHERE length(trim(title)) > 0
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [str(r["title"]) for r in rows]

    def last_submission_at(self) -> datetime | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT MAX(created_at) AS ts FROM submissions WHERE succeeded = 1"
            ).fetchone()
        return _parse_iso(row["ts"] if row else None)

    def last_bot_post_at(self) -> datetime | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT MAX(created_at) AS ts FROM bot_posts"
            ).fetchone()
        return _parse_iso(row["ts"] if row else None)

    def record_seed_candidate(
        self,
        *,
        title: str,
        source: str,
        seed_label: str,
        judge_score: int,
        judge_reason: str = "",
        max_entries: int = 24,
    ) -> int:
        normalized = source.strip()
        if not normalized:
            return 0
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO seed_pool
                    (title, source, seed_label, judge_score, judge_reason, times_used, created_at)
                VALUES (?, ?, ?, ?, ?, 0, ?)
                ON CONFLICT(source) DO UPDATE SET
                    title = excluded.title,
                    seed_label = excluded.seed_label,
                    judge_score = MAX(seed_pool.judge_score, excluded.judge_score),
                    judge_reason = CASE
                        WHEN excluded.judge_score >= seed_pool.judge_score
                        THEN excluded.judge_reason
                        ELSE seed_pool.judge_reason
                    END
                """,
                (title, normalized, seed_label, int(judge_score), judge_reason, _utc_now_iso()),
            )
            row = self._conn.execute(
                "SELECT id FROM seed_pool WHERE source = ?",
                (normalized,),
            ).fetchone()
            row_id = int(row["id"]) if row else 0
            if max_entries > 0:
                self._conn.execute(
                    """
                    DELETE FROM seed_pool
                    WHERE id NOT IN (
                        SELECT id FROM seed_pool
                        ORDER BY judge_score DESC, id DESC
                        LIMIT ?
                    )
                    """,
                    (max_entries,),
                )
            return row_id

    def list_seed_pool(self, limit: int = 24) -> list[SeedEntry]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, title, source, seed_label, judge_score, judge_reason, times_used, created_at
                FROM seed_pool
                ORDER BY judge_score DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            SeedEntry(
                id=int(r["id"]),
                title=str(r["title"]),
                source=str(r["source"]),
                seed_label=str(r["seed_label"]),
                judge_score=int(r["judge_score"]),
                judge_reason=str(r["judge_reason"]),
                times_used=int(r["times_used"]),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]

    def pick_seed_candidate(self, *, exclude_ids: set[int] | None = None) -> SeedEntry | None:
        with self._lock, self._conn:
            entries = self.list_seed_pool(limit=50)
            if exclude_ids:
                entries = [e for e in entries if e.id not in exclude_ids]
            if not entries:
                return None
            weights = [max(0.1, float(e.judge_score)) * (0.5 ** e.times_used) for e in entries]
            chosen = random.choices(entries, weights=weights, k=1)[0]
            self._conn.execute(
                "UPDATE seed_pool SET times_used = times_used + 1 WHERE id = ?",
                (chosen.id,),
            )
            return SeedEntry(
                id=chosen.id,
                title=chosen.title,
                source=chosen.source,
                seed_label=chosen.seed_label,
                judge_score=chosen.judge_score,
                judge_reason=chosen.judge_reason,
                times_used=chosen.times_used + 1,
                created_at=chosen.created_at,
            )
