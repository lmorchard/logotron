from __future__ import annotations

import logging
import tempfile
import threading
from collections import deque
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import mastodon.streaming

from .client import Client
from .config import Config
from .llm_demo import DemoArtifact, LlmDemoGenerator
from .logo_runner import LogoRunner, RenderResult
from .parser import parse_toot
from .storage import Storage


def _format_success_reply(acct: str, title: str, *, include_mention: bool = True) -> str:
    prefix = f"@{acct} " if include_mention and acct else ""
    if title:
        return f"{prefix}🐢 I ran your #logo program, ✨ {title} ✨! Here's what happened..."
    return f"{prefix}🐢 I ran your #logo program! Here's what happened..."


def _format_error_reply(acct: str, error: str, *, include_mention: bool = True) -> str:
    prefix = f"@{acct} " if include_mention and acct else ""
    snippet = " ".join(error.strip().split())
    if len(snippet) > 320:
        snippet = snippet[:317] + "..."
    return f"{prefix}🐢 Hit a snag running your #logo program:\n\n{snippet}"


def _format_demo_post(artifact: DemoArtifact, *, tag_author: bool = False) -> str:
    lines: list[str] = []
    if artifact.riff_of is not None:
        author = artifact.riff_of.acct
        author_ref = f"@{author}" if tag_author else author
        orig_title = f' "{artifact.riff_of.title}"' if artifact.riff_of.title else ""
        lines.append(
            f"🐢 ✨ {artifact.title} ✨ — remixing a #logo sketch{orig_title} by {author_ref}"
        )
    else:
        lines.append(f"🐢 ✨ {artifact.title} ✨ — an autonomous #logo sketch")

    if artifact.commentary:
        lines.append("")
        lines.append(artifact.commentary)

    return "\n".join(lines)


class Bot:
    def __init__(
        self,
        config: Config,
        *,
        storage: Storage | None = None,
        runner: LogoRunner | None = None,
        client: Any | None = None,
        demo_generator: LlmDemoGenerator | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.logger = logger or logging.getLogger("logotron.bot")
        self.storage = storage if storage is not None else Storage(config.db_path)
        self.runner = runner if runner is not None else LogoRunner(config, logger=self.logger)
        self.demo_generator = (
            demo_generator
            if demo_generator is not None
            else LlmDemoGenerator(config, self.runner, self.storage, logger=self.logger)
        )
        self._client = client
        self._stop_event = threading.Event()
        self._dismiss_supported = True
        self._notif_lock = threading.Lock()
        self._in_flight_notifications: set[str] = set()
        self._in_flight_statuses: set[str] = set()
        self._demo_lock = threading.Lock()
        self._rate_lock = threading.Lock()
        win_size = max(0, int(config.mention_window_size))
        self._recent_reply_window: deque[tuple[str, datetime]] = deque(
            maxlen=max(1, win_size)
        )
        if win_size > 0 and config.mention_window_ttl_sec > 0:
            for prev_acct, prev_ts in self.storage.recent_submission_accts(limit=win_size):
                self._recent_reply_window.append((prev_acct.lower(), prev_ts))
        self._account_id: str | None = None
        self._last_feedback_sync_at: datetime | None = None

    @property
    def client(self) -> Any:
        if self._client is None:
            if not self.config.mastodon_configured:
                raise RuntimeError(
                    "Mastodon credentials missing (set LOGOTRON_API_BASE_URL and LOGOTRON_ACCESS_TOKEN)"
                )
            self._client = Client(
                user_agent=self.config.user_agent,
                api_base_url=self.config.api_base_url,
                client_id=self.config.client_key or None,
                client_secret=self.config.client_secret or None,
                access_token=self.config.access_token,
                debug_requests=self.config.debug_requests,
            )
        return self._client

    def _check_and_record_rate_limit(
        self,
        acct: str,
        *,
        now: datetime | None = None,
        record: bool = True,
    ) -> bool:
        win_size = int(self.config.mention_window_size)
        ttl_sec = float(self.config.mention_window_ttl_sec)
        if win_size <= 0 or ttl_sec <= 0 or not acct:
            return False

        acct_norm = acct.strip().lower()
        now = now or datetime.now(UTC)
        cutoff = now - timedelta(seconds=ttl_sec)

        with self._rate_lock:
            active = [
                (entry_acct, ts)
                for entry_acct, ts in self._recent_reply_window
                if ts > cutoff
            ]
            if record:
                self._recent_reply_window.clear()
                self._recent_reply_window.extend(active[-win_size:])
            in_window = any(entry_acct == acct_norm for entry_acct, _ in active[-win_size:])
            if in_window:
                return True
            if record:
                self._recent_reply_window.append((acct_norm, now))
            return False

    def handle_notification(
        self,
        notification: dict[str, Any],
        *,
        dry_run: bool = False,
        output_path: Path | None = None,
        is_html: bool = True,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        nid = str(notification.get("id", ""))
        status = notification.get("status") or {}
        status_id = str(status.get("id", ""))

        if not dry_run:
            with self._notif_lock:
                already_notif = bool(
                    nid
                    and (
                        nid in self._in_flight_notifications
                        or self.storage.is_notification_processed(nid)
                    )
                )
                already_status = bool(
                    status_id
                    and (
                        status_id in self._in_flight_statuses
                        or self.storage.is_status_processed(status_id)
                    )
                )
                if already_notif or already_status:
                    self.logger.debug(
                        "Skipping already-processed/in-flight notification %s (status %s)",
                        nid,
                        status_id,
                    )
                    return {"action": "skipped", "reason": "already_processed"}
                if nid:
                    self._in_flight_notifications.add(nid)
                if status_id:
                    self._in_flight_statuses.add(status_id)

        try:
            return self._handle_notification_unlocked(
                notification,
                nid=nid,
                status=status,
                status_id=status_id,
                dry_run=dry_run,
                output_path=output_path,
                is_html=is_html,
                now=now,
            )
        finally:
            if not dry_run:
                with self._notif_lock:
                    if nid:
                        self._in_flight_notifications.discard(nid)
                    if status_id:
                        self._in_flight_statuses.discard(status_id)

    def _handle_notification_unlocked(
        self,
        notification: dict[str, Any],
        *,
        nid: str,
        status: dict[str, Any],
        status_id: str,
        dry_run: bool,
        output_path: Path | None,
        is_html: bool,
        now: datetime | None = None,
    ) -> dict[str, Any]:

        if notification.get("type") != "mention":
            return {"action": "ignored", "reason": "not_mention"}

        account = notification.get("account") or {}
        acct = str(account.get("acct") or "")
        if account.get("bot"):
            return {"action": "ignored", "reason": "sender_is_bot"}

        if self.config.bot_acct and acct.lower() == self.config.bot_acct.lower():
            return {"action": "ignored", "reason": "self_mention"}

        visibility = str(status.get("visibility") or "public")
        allowed_vis = {"public", "unlisted"} if self.config.allow_unlisted else {"public"}
        if visibility not in allowed_vis:
            return {"action": "ignored", "reason": f"visibility_{visibility}"}

        parsed = parse_toot(
            str(status.get("content") or ""),
            spoiler_text=str(status.get("spoiler_text") or ""),
            tags=status.get("tags"),
            is_html=is_html,
        )
        if not parsed.has_trigger:
            return {"action": "ignored", "reason": "no_logo_trigger"}

        if acct and self._check_and_record_rate_limit(acct, now=now, record=not dry_run):
            self.logger.info(
                "Rate-limiting mention id=%s status=%s acct=%s",
                nid,
                status_id,
                acct,
            )
            if not dry_run and nid:
                self.storage.record_notification(nid, status_id, "rate_limited")
                self._safe_dismiss(nid)
            return {"action": "rate_limited", "reason": "user_rate_limited", "acct": acct}

        if not parsed.source:
            reply_text = f"@{acct} 🐢 I saw #logo, but couldn't find any Logo code in your post!"
            if not dry_run:
                self.client.status_post(
                    reply_text,
                    in_reply_to_id=status_id,
                    visibility=visibility,
                )
                if nid:
                    self.storage.record_notification(nid, status_id, "empty_source")
                    self._safe_dismiss(nid)
            return {"action": "empty_source", "reply_text": reply_text}

        self.logger.info(
            "Running Logo submission id=%s acct=%s title=%r",
            status_id,
            acct,
            parsed.title,
        )

        # Render video
        if output_path is not None:
            result = self.runner.render(parsed.source, output_path)
            return self._finish_submission(
                nid=nid,
                status_id=status_id,
                acct=acct,
                visibility=visibility,
                title=parsed.title,
                source=parsed.source,
                result=result,
                dry_run=dry_run,
            )

        with tempfile.TemporaryDirectory(prefix=f"logotron-job-{status_id or 'local'}-") as td:
            video_path = Path(td) / "output.mp4"
            result = self.runner.render(parsed.source, video_path, work_dir=Path(td))
            return self._finish_submission(
                nid=nid,
                status_id=status_id,
                acct=acct,
                visibility=visibility,
                title=parsed.title,
                source=parsed.source,
                result=result,
                dry_run=dry_run,
            )

    def _finish_submission(
        self,
        *,
        nid: str,
        status_id: str,
        acct: str,
        visibility: str,
        title: str,
        source: str,
        result: RenderResult,
        dry_run: bool,
    ) -> dict[str, Any]:
        if result.ok and result.video_path is not None:
            reply_text = _format_success_reply(acct, title)
            posted_id = ""
            if not dry_run:
                media = self.client.media_post(
                    str(result.video_path),
                    "video/mp4",
                    synchronous=True,
                    description=f"Turtle graphics animation generated from Logo code:\n{source[:1400]}",
                    focus=(0, 0),
                )
                posted = self.client.status_post(
                    reply_text,
                    in_reply_to_id=status_id,
                    media_ids=[media["id"]],
                    visibility=visibility,
                )
                posted_id = str(posted.get("id", ""))
                self.logger.info("Posted reply status id=%s", posted_id)
                if nid:
                    self.storage.record_notification(nid, status_id, "replied")
                    self._safe_dismiss(nid)

            if status_id:
                self.storage.record_submission(
                    status_id=status_id,
                    acct=acct,
                    title=title,
                    source=source,
                    succeeded=True,
                    duration_sec=result.duration_seconds,
                )

            return {
                "action": "replied",
                "status_id": posted_id,
                "reply_text": reply_text,
                "title": title,
                "source": source,
                "video_path": str(result.video_path),
                "duration_seconds": result.duration_seconds,
                "turtle_ops": result.turtle_ops,
                "blank": result.blank,
            }

        # Render failed
        self.logger.warning("Logo run failed for status %s: %s", status_id, result.error)
        reply_text = _format_error_reply(acct, result.error)
        if not dry_run:
            if self.config.reply_on_error:
                self.client.status_post(
                    reply_text,
                    in_reply_to_id=status_id,
                    visibility=visibility,
                )
            if nid:
                self.storage.record_notification(nid, status_id, "error", result.error)
                self._safe_dismiss(nid)

        if status_id:
            self.storage.record_submission(
                status_id=status_id,
                acct=acct,
                title=title,
                source=source,
                succeeded=False,
                error=result.error,
            )

        return {
            "action": "error",
            "error": result.error,
            "reply_text": reply_text,
            "title": title,
            "source": source,
        }

    def _safe_dismiss(self, notification_id: str) -> None:
        if not self._dismiss_supported:
            return
        try:
            self.client.notifications_dismiss(notification_id)
        except Exception as exc:  # noqa: BLE001 - dismissal must not fail a completed reply
            msg = str(exc)
            if "405" in msg or "404" in msg or "Method Not Allowed" in msg:
                self._dismiss_supported = False
                self.logger.info(
                    "Server does not support notification dismissal (%s); using SQLite dedup only",
                    msg,
                )
            else:
                self.logger.warning("Could not dismiss notification %s: %s", notification_id, exc)

    def poll_notifications(self, *, dry_run: bool = False) -> list[dict[str, Any]]:
        self.logger.debug("Polling notifications...")
        notifications = self.client.notifications(types=["mention"])
        results: list[dict[str, Any]] = []
        # Process oldest-first
        for notification in reversed(list(notifications)):
            try:
                res = self.handle_notification(notification, dry_run=dry_run)
                results.append(res)
            except Exception:
                self.logger.exception(
                    "Unexpected failure handling notification id=%s",
                    notification.get("id"),
                )
        return results

    def generate_and_post_demo(
        self,
        *,
        riff: bool | None = None,
        post: bool = True,
        output_path: Path | None = None,
        candidates: int | None = None,
        genome_candidates: int | None = None,
        keep_candidates_dir: Path | None = None,
        judge_prompt_path: Path | None = None,
    ) -> dict[str, Any]:
        extra: dict[str, Any] = {}
        if candidates is not None:
            extra["candidates"] = candidates
        if genome_candidates is not None:
            extra["genome_candidates"] = genome_candidates
        if keep_candidates_dir is not None:
            extra["keep_candidates_dir"] = keep_candidates_dir
        if judge_prompt_path is not None:
            extra["judge_prompt_path"] = judge_prompt_path

        if output_path is not None:
            artifact = self.demo_generator.generate_and_render(output_path, riff=riff, **extra)
            return self._publish_demo(artifact, post=post)

        with tempfile.TemporaryDirectory(prefix="logotron-demo-") as td:
            video_path = Path(td) / "demo.mp4"
            artifact = self.demo_generator.generate_and_render(video_path, riff=riff, **extra)
            return self._publish_demo(artifact, post=post)

    def _publish_demo(self, artifact: DemoArtifact, *, post: bool) -> dict[str, Any]:
        post_text = _format_demo_post(artifact, tag_author=self.config.demo_tag_author)
        posted_id = ""
        if post:
            media = self.client.media_post(
                str(artifact.render_result.video_path),
                "video/mp4",
                synchronous=True,
                description=f"Turtle graphics animation generated from Logo code:\n{artifact.source[:1400]}",
                focus=(0, 0),
            )
            posted = self.client.status_post(
                post_text,
                media_ids=[media["id"]],
                visibility=self.config.demo_visibility,
            )
            posted_id = str(posted.get("id", ""))
            self.storage.record_bot_post(
                kind="riff" if artifact.riff_of else "demo",
                status_id=posted_id,
                title=artifact.title,
                source=artifact.source,
                riff_of_submission_id=artifact.riff_of.id if artifact.riff_of else None,
                judge_score=artifact.judge_score,
                judge_notes=artifact.judge_reason,
                seed_family=artifact.seed_family,
                parent_ids=artifact.parent_ids,
            )
            self.logger.info("Posted autonomous demo id=%s title=%r", posted_id, artifact.title)

        return {
            "posted": post,
            "status_id": posted_id,
            "title": artifact.title,
            "commentary": artifact.commentary,
            "post_text": post_text,
            "source": artifact.source,
            "riff_of_acct": artifact.riff_of.acct if artifact.riff_of else None,
            "video_path": str(artifact.render_result.video_path),
            "duration_seconds": artifact.render_result.duration_seconds,
            "turtle_ops": artifact.render_result.turtle_ops,
            "judge_score": artifact.judge_score,
            "judge_reason": artifact.judge_reason,
            "species": artifact.species,
            "seed_family": artifact.seed_family,
            "parent_ids": artifact.parent_ids,
            "candidates": artifact.candidates_summary,
        }

    def sync_engagement(self, *, limit: int | None = None) -> dict[str, Any]:
        if self._account_id is None:
            me = self.client.account_verify_credentials()
            self._account_id = str(me["id"])
        fetch_limit = max(1, min(80, limit or self.config.feedback_sync_window))
        statuses = list(self.client.account_statuses(self._account_id, limit=fetch_limit))
        updated = 0
        for st in statuses:
            sid = str(st.get("id", ""))
            if not sid:
                continue
            if self.storage.update_bot_post_engagement(
                sid,
                favourites_count=int(st.get("favourites_count") or 0),
                reblogs_count=int(st.get("reblogs_count") or 0),
                replies_count=int(st.get("replies_count") or 0),
            ):
                updated += 1
        self._last_feedback_sync_at = datetime.now(UTC)
        self.logger.info("Synced Fediverse engagement: fetched=%d updated=%d", len(statuses), updated)
        return {"fetched": len(statuses), "updated": updated}

    def maybe_sync_engagement(self, now: datetime | None = None) -> dict[str, Any] | None:
        if not self.config.mastodon_configured or self.config.feedback_sync_interval_min <= 0:
            return None
        now = now or datetime.now(UTC)
        if (
            self._last_feedback_sync_at is not None
            and now - self._last_feedback_sync_at < timedelta(minutes=self.config.feedback_sync_interval_min)
        ):
            return None
        try:
            return self.sync_engagement()
        except Exception as exc:  # noqa: BLE001 - engagement sync is best-effort
            self.logger.warning("Fediverse engagement sync failed: %s", exc)
            return None

    def should_post_scheduled_demo(self, now: datetime | None = None) -> bool:
        if not self.config.demo_enabled or not self.config.llm_configured:
            return False
        now = now or datetime.now(UTC)

        last_sub = self.storage.last_submission_at()
        if last_sub is not None and (
            now - last_sub < timedelta(hours=self.config.demo_min_idle_hours)
        ):
            return False

        last_demo = self.storage.last_bot_post_at()
        return not (
            last_demo is not None
            and now - last_demo < timedelta(hours=self.config.demo_interval_hours)
        )

    def maybe_post_scheduled_demo(self) -> dict[str, Any] | None:
        if not self._demo_lock.acquire(blocking=False):
            return None
        try:
            if not self.should_post_scheduled_demo():
                return None
            self.maybe_sync_engagement()
            try:
                return self.generate_and_post_demo(post=True)
            except Exception:
                self.logger.exception("Scheduled LLM demo failed")
                return None
        finally:
            self._demo_lock.release()

    def _demo_loop(self) -> None:
        while not self._stop_event.wait(timeout=300):
            self.maybe_sync_engagement()
            self.maybe_post_scheduled_demo()

    def _resolve_stream_mode(self) -> str:
        mode = self.config.stream_mode.strip().lower()
        if mode in {"websocket", "sse", "poll"}:
            return mode
        try:
            instance = self.client.instance()
            streaming_url = str((instance.get("urls") or {}).get("streaming_api") or "")
            if streaming_url.startswith(("ws://", "wss://")):
                return "websocket"
        except Exception as exc:  # noqa: BLE001 - fall back to SSE/poll probe
            self.logger.debug("Could not inspect instance streaming URL: %s", exc)
        return "sse"

    def _run_websocket_stream(self, listener: _BotStreamListener) -> None:
        ws = self.client.stream_open_websocket(
            listener=listener,
            reconnect_async=True,
            reconnect_async_wait_sec=10,
        )
        try:
            self.client.stream_user(listener=listener, websocket_handle=ws)
            self.logger.info("Connected to WebSocket user stream")
            while not self._stop_event.wait(timeout=self.config.poll_interval_sec):
                if not ws.is_alive():
                    raise RuntimeError("WebSocket stream thread exited")
                self.poll_notifications()
                self.maybe_post_scheduled_demo()
        finally:
            ws.close()

    def _run_polling_loop(self) -> None:
        self.logger.info(
            "Running in polling mode (every %ds)...", self.config.poll_interval_sec
        )
        while not self._stop_event.wait(timeout=self.config.poll_interval_sec):
            self.poll_notifications()
            self.maybe_post_scheduled_demo()

    def run_streaming(self) -> None:
        self._stop_event.clear()
        if self.config.demo_enabled and self.config.llm_configured:
            t = threading.Thread(target=self._demo_loop, name="logotron-demo", daemon=True)
            t.start()

        backoff = 5
        try:
            while not self._stop_event.is_set():
                try:
                    self.poll_notifications()
                    self.maybe_post_scheduled_demo()
                    mode = self._resolve_stream_mode()
                    backoff = 5
                    listener = _BotStreamListener(bot=self)
                    if mode == "poll":
                        self._run_polling_loop()
                    elif mode == "websocket":
                        try:
                            self._run_websocket_stream(listener)
                        except NotImplementedError:
                            self.logger.warning(
                                "WebSocket dependency missing; falling back to polling"
                            )
                            self._run_polling_loop()
                    else:
                        self.logger.info("Listening to SSE user stream...")
                        self.client.stream_user(
                            listener=listener,
                            reconnect_async=True,
                            reconnect_async_wait_sec=10,
                        )
                except KeyboardInterrupt:
                    raise
                except Exception:
                    self.logger.exception(
                        "Stream loop error; polling & reconnecting in %ds", backoff
                    )
                    self._stop_event.wait(timeout=backoff)
                    backoff = min(backoff * 2, 120)
        finally:
            self._stop_event.set()


class _BotStreamListener(mastodon.streaming.StreamListener):
    def __init__(self, bot: Bot) -> None:
        super().__init__()
        self.bot = bot

    def on_notification(self, notification: dict[str, Any]) -> None:
        try:
            self.bot.handle_notification(notification)
        except Exception:
            self.bot.logger.exception(
                "Error in stream on_notification id=%s", notification.get("id")
            )
