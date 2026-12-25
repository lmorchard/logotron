from __future__ import annotations

import json
import random
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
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
    species: str = ""
    genome_json: str = ""


@dataclass
class BotPost:
    id: int
    kind: str
    status_id: str
    title: str
    source: str
    riff_of_submission_id: int | None
    favourites_count: int = 0
    reblogs_count: int = 0
    replies_count: int = 0
    last_synced_at: str = ""
    judge_score: int | None = None
    judge_notes: str = ""
    seed_family: str = ""
    parent_ids: list[str] = field(default_factory=list)
    created_at: str = ""

    @property
    def engagement_score(self) -> float:
        return (
            1.5 * self.favourites_count
            + 3.0 * self.reblogs_count
            + 2.0 * self.replies_count
        )


def _parse_parent_ids(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return [str(x) for x in data if x]
    except (ValueError, TypeError):
        pass
    return []


def _row_to_bot_post(row: sqlite3.Row) -> BotPost:
    return BotPost(
        id=int(row["id"]),
        kind=str(row["kind"]),
        status_id=str(row["status_id"] or ""),
        title=str(row["title"] or ""),
        source=str(row["source"]),
        riff_of_submission_id=(
            int(row["riff_of_submission_id"])
            if row["riff_of_submission_id"] is not None
            else None
        ),
        favourites_count=int(row["favourites_count"] or 0),
        reblogs_count=int(row["reblogs_count"] or 0),
        replies_count=int(row["replies_count"] or 0),
        last_synced_at=str(row["last_synced_at"] or ""),
        judge_score=int(row["judge_score"]) if row["judge_score"] is not None else None,
        judge_notes=str(row["judge_notes"] or ""),
        seed_family=str(row["seed_family"] or ""),
        parent_ids=_parse_parent_ids(row["parent_ids"]),
        created_at=str(row["created_at"]),
    )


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
                    favourites_count INTEGER NOT NULL DEFAULT 0,
                    reblogs_count INTEGER NOT NULL DEFAULT 0,
                    replies_count INTEGER NOT NULL DEFAULT 0,
                    last_synced_at TEXT DEFAULT '',
                    judge_score INTEGER,
                    judge_notes TEXT DEFAULT '',
                    seed_family TEXT DEFAULT '',
                    parent_ids TEXT DEFAULT '[]',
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
                    species TEXT DEFAULT '',
                    genome_json TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """
            )
            existing_cols = {
                str(r["name"])
                for r in self._conn.execute("PRAGMA table_info(bot_posts)").fetchall()
            }
            migrations = [
                ("favourites_count", "INTEGER NOT NULL DEFAULT 0"),
                ("reblogs_count", "INTEGER NOT NULL DEFAULT 0"),
                ("replies_count", "INTEGER NOT NULL DEFAULT 0"),
                ("last_synced_at", "TEXT DEFAULT ''"),
                ("judge_score", "INTEGER"),
                ("judge_notes", "TEXT DEFAULT ''"),
                ("seed_family", "TEXT DEFAULT ''"),
                ("parent_ids", "TEXT DEFAULT '[]'"),
            ]
            for col_name, col_def in migrations:
                if col_name not in existing_cols:
                    self._conn.execute(
                        f"ALTER TABLE bot_posts ADD COLUMN {col_name} {col_def}"
                    )
            seed_cols = {
                str(r["name"])
                for r in self._conn.execute("PRAGMA table_info(seed_pool)").fetchall()
            }
            for col_name, col_def in (
                ("species", "TEXT DEFAULT ''"),
                ("genome_json", "TEXT DEFAULT ''"),
            ):
                if col_name not in seed_cols:
                    self._conn.execute(
                        f"ALTER TABLE seed_pool ADD COLUMN {col_name} {col_def}"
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
        judge_score: int | None = None,
        judge_notes: str = "",
        seed_family: str = "",
        parent_ids: list[str] | None = None,
    ) -> int:
        parent_json = json.dumps(list(parent_ids or []))
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO bot_posts (
                    kind, status_id, title, source, riff_of_submission_id,
                    judge_score, judge_notes, seed_family, parent_ids, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    kind,
                    str(status_id),
                    title,
                    source,
                    riff_of_submission_id,
                    int(judge_score) if judge_score is not None else None,
                    judge_notes,
                    seed_family,
                    parent_json,
                    _utc_now_iso(),
                ),
            )
            return int(cur.lastrowid or 0)

    def list_bot_posts(self, limit: int = 50) -> list[BotPost]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM bot_posts
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [_row_to_bot_post(r) for r in rows]

    def update_bot_post_engagement(
        self,
        status_id: str,
        *,
        favourites_count: int,
        reblogs_count: int,
        replies_count: int,
    ) -> bool:
        if not status_id:
            return False
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                UPDATE bot_posts
                SET favourites_count = ?,
                    reblogs_count = ?,
                    replies_count = ?,
                    last_synced_at = ?
                WHERE status_id = ?
                """,
                (
                    max(0, int(favourites_count)),
                    max(0, int(reblogs_count)),
                    max(0, int(replies_count)),
                    _utc_now_iso(),
                    str(status_id),
                ),
            )
            return cur.rowcount > 0

    def top_bot_posts(self, limit: int = 3, *, min_engagement: int = 1) -> list[BotPost]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM bot_posts
                WHERE length(trim(source)) > 0
                  AND (favourites_count + reblogs_count + replies_count) >= ?
                ORDER BY (
                    1.5 * favourites_count
                    + 3.0 * reblogs_count
                    + 2.0 * replies_count
                    + COALESCE(judge_score, 0) * 0.25
                ) DESC, id DESC
                LIMIT ?
                """,
                (max(0, int(min_engagement)), max(1, int(limit))),
            ).fetchall()
        return [_row_to_bot_post(r) for r in rows]

    def pick_bot_post_riff_candidate(
        self,
        *,
        exclude_ids: set[int] | None = None,
        cooldown_hours: float = 12.0,
        now: datetime | None = None,
    ) -> BotPost | None:
        now = now or datetime.now(UTC)
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM bot_posts
                WHERE length(trim(source)) > 0
                ORDER BY id DESC
                LIMIT 60
                """
            ).fetchall()
        posts = [_row_to_bot_post(r) for r in rows]
        if not posts:
            return None

        recent_parent_refs: set[str] = set()
        cutoff = now - timedelta(hours=cooldown_hours)
        for p in posts:
            created = _parse_iso(p.created_at)
            if created is not None and created >= cutoff:
                recent_parent_refs.update(p.parent_ids)

        candidates = [p for p in posts if not exclude_ids or p.id not in exclude_ids]
        if not candidates:
            return None

        weights: list[float] = []
        for p in candidates:
            base = (
                1.0
                + 1.5 * p.favourites_count
                + 3.0 * p.reblogs_count
                + 1.0 * p.replies_count
                + 0.3 * float(p.judge_score if p.judge_score is not None else 5)
            )
            penalty = 0.2 if f"bot_post:{p.id}" in recent_parent_refs else 1.0
            weights.append(max(0.05, base * penalty))
        return random.choices(candidates, weights=weights, k=1)[0]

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

    def recent_post_seed_families(self, limit: int = 10) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT seed_family FROM bot_posts
                WHERE length(trim(seed_family)) > 0
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [str(r["seed_family"]) for r in rows]

    def last_submission_at(self) -> datetime | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT MAX(created_at) AS ts FROM submissions WHERE succeeded = 1"
            ).fetchone()
        return _parse_iso(row["ts"] if row else None)

    def recent_submission_accts(self, limit: int = 10) -> list[tuple[str, datetime]]:
        if limit <= 0:
            return []
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT acct, created_at FROM submissions
                WHERE length(trim(acct)) > 0
                ORDER BY id DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
        out: list[tuple[str, datetime]] = []
        for r in reversed(rows):
            dt = _parse_iso(r["created_at"])
            if dt is not None:
                out.append((str(r["acct"]).lower(), dt))
        return out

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
        species: str = "",
        genome_json: str = "",
        max_per_species: int = 4,
        max_entries: int = 24,
    ) -> int:
        normalized = source.strip()
        if not normalized:
            return 0
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO seed_pool
                    (title, source, seed_label, judge_score, judge_reason, times_used, species, genome_json, created_at)
                VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)
                ON CONFLICT(source) DO UPDATE SET
                    title = excluded.title,
                    seed_label = excluded.seed_label,
                    species = CASE
                        WHEN length(excluded.species) > 0 THEN excluded.species
                        ELSE seed_pool.species
                    END,
                    genome_json = CASE
                        WHEN length(excluded.genome_json) > 0 THEN excluded.genome_json
                        ELSE seed_pool.genome_json
                    END,
                    judge_score = MAX(seed_pool.judge_score, excluded.judge_score),
                    judge_reason = CASE
                        WHEN excluded.judge_score >= seed_pool.judge_score
                        THEN excluded.judge_reason
                        ELSE seed_pool.judge_reason
                    END
                """,
                (
                    title,
                    normalized,
                    seed_label,
                    int(judge_score),
                    judge_reason,
                    species,
                    genome_json,
                    _utc_now_iso(),
                ),
            )
            row = self._conn.execute(
                "SELECT id FROM seed_pool WHERE source = ?",
                (normalized,),
            ).fetchone()
            row_id = int(row["id"]) if row else 0
            if max_per_species > 0:
                sp_rows = self._conn.execute(
                    "SELECT DISTINCT species FROM seed_pool WHERE length(trim(species)) > 0"
                ).fetchall()
                for sp_row in sp_rows:
                    sp = str(sp_row["species"])
                    self._conn.execute(
                        """
                        DELETE FROM seed_pool
                        WHERE species = ?
                          AND id NOT IN (
                              SELECT id FROM seed_pool
                              WHERE species = ?
                              ORDER BY judge_score DESC, id DESC
                              LIMIT ?
                          )
                        """,
                        (sp, sp, max_per_species),
                    )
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

    @staticmethod
    def _row_to_seed_entry(r: sqlite3.Row) -> SeedEntry:
        return SeedEntry(
            id=int(r["id"]),
            title=str(r["title"]),
            source=str(r["source"]),
            seed_label=str(r["seed_label"]),
            judge_score=int(r["judge_score"]),
            judge_reason=str(r["judge_reason"]),
            times_used=int(r["times_used"]),
            created_at=str(r["created_at"]),
            species=str(r["species"] or ""),
            genome_json=str(r["genome_json"] or ""),
        )

    def list_seed_pool(self, limit: int = 24) -> list[SeedEntry]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, title, source, seed_label, judge_score, judge_reason,
                       times_used, species, genome_json, created_at
                FROM seed_pool
                ORDER BY judge_score DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [self._row_to_seed_entry(r) for r in rows]

    def list_genome_seeds(self, limit: int = 24) -> list[SeedEntry]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, title, source, seed_label, judge_score, judge_reason,
                       times_used, species, genome_json, created_at
                FROM seed_pool
                WHERE length(trim(genome_json)) > 0
                ORDER BY judge_score DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [self._row_to_seed_entry(r) for r in rows]

    def _engagement_by_source(self) -> dict[str, float]:
        rows = self._conn.execute(
            """
            SELECT trim(source) AS src,
                   MAX(1.5 * favourites_count + 3.0 * reblogs_count + 2.0 * replies_count) AS eng
            FROM bot_posts
            WHERE (favourites_count + reblogs_count + replies_count) > 0
            GROUP BY trim(source)
            """
        ).fetchall()
        return {str(r["src"]): float(r["eng"] or 0.0) for r in rows}

    def pick_seed_candidate(self, *, exclude_ids: set[int] | None = None) -> SeedEntry | None:
        with self._lock, self._conn:
            entries = self.list_seed_pool(limit=50)
            if exclude_ids:
                entries = [e for e in entries if e.id not in exclude_ids]
            if not entries:
                return None
            eng_by_source = self._engagement_by_source()
            weights = [
                max(0.1, float(e.judge_score) + eng_by_source.get(e.source.strip(), 0.0))
                * (0.5 ** e.times_used)
                for e in entries
            ]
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
                species=chosen.species,
                genome_json=chosen.genome_json,
            )

    def pick_genome_seed(self, *, exclude_ids: set[int] | None = None) -> SeedEntry | None:
        with self._lock, self._conn:
            entries = self.list_genome_seeds(limit=50)
            if exclude_ids:
                entries = [e for e in entries if e.id not in exclude_ids]
            if not entries:
                return None
            eng_by_source = self._engagement_by_source()
            weights = [
                max(0.1, float(e.judge_score) + eng_by_source.get(e.source.strip(), 0.0))
                * (0.5 ** e.times_used)
                for e in entries
            ]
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
                species=chosen.species,
                genome_json=chosen.genome_json,
            )
