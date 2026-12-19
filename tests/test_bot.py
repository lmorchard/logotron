from datetime import UTC, datetime, timedelta
from pathlib import Path

from logotron.bot import Bot
from logotron.config import Config
from logotron.logo_runner import RenderResult
from logotron.storage import Storage


class FakeClient:
    def __init__(self, notifications=None, statuses=None):
        self._notifications = notifications or []
        self._statuses = statuses or []
        self.media_posts = []
        self.status_posts = []
        self.dismissed = []
        self.account_status_calls = 0

    def notifications(self, types=None):
        return list(self._notifications)

    def media_post(self, filename, mime_type, **kwargs):
        self.media_posts.append((filename, mime_type, kwargs))
        return {"id": f"media-{len(self.media_posts)}"}

    def status_post(self, status, **kwargs):
        self.status_posts.append((status, kwargs))
        return {"id": f"post-{len(self.status_posts)}"}

    def notifications_dismiss(self, nid):
        self.dismissed.append(nid)

    def account_verify_credentials(self):
        return {"id": "acct-bot-1", "acct": "logotron"}

    def account_statuses(self, account_id, limit=40):
        self.account_status_calls += 1
        return list(self._statuses)[:limit]


class FakeRunner:
    def __init__(self, *, ok=True, error="", blank=False):
        self.ok = ok
        self.error = error
        self.blank = blank
        self.calls = []

    def render(self, source, output_path, work_dir=None):
        self.calls.append(source)
        if self.ok:
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            Path(output_path).write_bytes(b"fake-mp4")
            return RenderResult(
                ok=True,
                video_path=Path(output_path),
                duration_seconds=4.0,
                turtle_ops=16,
                frames=120,
                blank=self.blank,
            )
        return RenderResult(ok=False, error=self.error)


def _mention_notif(
    *,
    nid="100",
    sid="200",
    acct="alice@example.social",
    visibility="public",
    spoiler="",
    content="<p>@logotron #logo repeat 4 [ fd 50 rt 90 ]</p>",
    is_bot=False,
):
    return {
        "id": nid,
        "type": "mention",
        "account": {"acct": acct, "bot": is_bot},
        "status": {
            "id": sid,
            "visibility": visibility,
            "spoiler_text": spoiler,
            "content": content,
            "tags": [],
        },
    }


def test_bot_replies_to_public_and_unlisted_and_dedups():
    cfg = Config(api_base_url="https://example.social", access_token="tok", db_path=":memory:")
    db = Storage(":memory:")
    client = FakeClient()
    runner = FakeRunner(ok=True)
    bot = Bot(cfg, storage=db, runner=runner, client=client)

    notif = _mention_notif(visibility="unlisted", spoiler="Tiny Box")
    res = bot.handle_notification(notif)
    assert res["action"] == "replied"
    assert len(client.media_posts) == 1
    assert len(client.status_posts) == 1
    assert client.status_posts[0][1]["visibility"] == "unlisted"
    assert "Tiny Box" in client.status_posts[0][0]
    assert client.dismissed == ["100"]

    # Second pass skips duplicate notification id
    res2 = bot.handle_notification(notif)
    assert res2["action"] == "skipped"
    assert len(client.status_posts) == 1


def test_bot_ignores_direct_and_bot_accounts():
    cfg = Config(db_path=":memory:")
    db = Storage(":memory:")
    client = FakeClient()
    runner = FakeRunner(ok=True)
    bot = Bot(cfg, storage=db, runner=runner, client=client)

    assert bot.handle_notification(_mention_notif(visibility="direct"))["action"] == "ignored"
    assert bot.handle_notification(_mention_notif(is_bot=True))["action"] == "ignored"
    assert len(runner.calls) == 0


def test_bot_replies_with_error_when_logo_fails():
    cfg = Config(db_path=":memory:", reply_on_error=True)
    db = Storage(":memory:")
    client = FakeClient()
    runner = FakeRunner(ok=False, error="Don't know how to TURNS")
    bot = Bot(cfg, storage=db, runner=runner, client=client)

    res = bot.handle_notification(_mention_notif())
    assert res["action"] == "error"
    assert len(client.status_posts) == 1
    assert "TURNS" in client.status_posts[0][0]


def test_bot_dry_run_does_not_post_or_mark_notification(tmp_path):
    cfg = Config(db_path=":memory:")
    db = Storage(":memory:")
    client = FakeClient()
    runner = FakeRunner(ok=True)
    bot = Bot(cfg, storage=db, runner=runner, client=client)

    out_mp4 = tmp_path / "sim.mp4"
    res = bot.handle_notification(
        _mention_notif(content="@logotron repeat 4 [ fd 50 rt 90 ] #logo", spoiler="Box"),
        dry_run=True,
        output_path=out_mp4,
        is_html=False,
    )
    assert res["action"] == "replied"
    assert out_mp4.is_file()
    assert len(client.status_posts) == 0
    assert not db.is_notification_processed("100")


def test_scheduled_demo_respects_idle_and_interval():
    cfg = Config(
        db_path=":memory:",
        llm_base_url="http://localhost:11434/v1",
        llm_model="qwen2.5",
        demo_enabled=True,
        demo_interval_hours=12.0,
        demo_min_idle_hours=6.0,
    )
    db = Storage(":memory:")
    bot = Bot(cfg, storage=db, runner=FakeRunner(), client=FakeClient())

    # Initially no submissions and no prior demos -> ready
    assert bot.should_post_scheduled_demo()

    # Recent submission blocks scheduled demo during idle window
    db.record_submission(
        status_id="s1",
        acct="alice",
        title="Test",
        source="fd 50",
        succeeded=True,
    )
    assert not bot.should_post_scheduled_demo()

    # Future time past idle window and interval -> ready again
    future = datetime.now(UTC) + timedelta(hours=7)
    assert bot.should_post_scheduled_demo(now=future)


def test_resolve_stream_mode_auto_detects_websocket_vs_sse():
    class WsClient(FakeClient):
        def instance(self):
            return {"urls": {"streaming_api": "wss://gts.lmorchard.com"}}

    class SseClient(FakeClient):
        def instance(self):
            return {"urls": {"streaming_api": "https://toot.example.com"}}

    bot_ws = Bot(Config(db_path=":memory:"), storage=Storage(":memory:"), runner=FakeRunner(), client=WsClient())
    assert bot_ws._resolve_stream_mode() == "websocket"

    bot_sse = Bot(Config(db_path=":memory:"), storage=Storage(":memory:"), runner=FakeRunner(), client=SseClient())
    assert bot_sse._resolve_stream_mode() == "sse"

    bot_poll = Bot(Config(db_path=":memory:", stream_mode="poll"), storage=Storage(":memory:"), runner=FakeRunner(), client=WsClient())
    assert bot_poll._resolve_stream_mode() == "poll"


def test_dismiss_405_disables_future_dismiss_calls():
    class NoDismissClient(FakeClient):
        def __init__(self):
            super().__init__()
            self.dismiss_calls = 0

        def notifications_dismiss(self, nid):
            self.dismiss_calls += 1
            raise RuntimeError("('Mastodon API returned error', 405, 'Method Not Allowed', None)")

    client = NoDismissClient()
    bot = Bot(Config(db_path=":memory:"), storage=Storage(":memory:"), runner=FakeRunner(), client=client)
    bot.handle_notification(_mention_notif(nid="n1", sid="s1"))
    bot.handle_notification(_mention_notif(nid="n2", sid="s2"))
    assert client.dismiss_calls == 1


def test_concurrent_same_notification_only_replies_once():
    import threading
    import time

    class SlowRunner(FakeRunner):
        def render(self, source, output_path, *, work_dir=None):
            time.sleep(0.15)
            return super().render(source, output_path, work_dir=work_dir)

    client = FakeClient()
    bot = Bot(Config(db_path=":memory:"), storage=Storage(":memory:"), runner=SlowRunner(), client=client)
    results = []

    def worker(nid):
        results.append(bot.handle_notification(_mention_notif(nid=nid, sid="same-status")))

    t1 = threading.Thread(target=worker, args=("n1",))
    t2 = threading.Thread(target=worker, args=("n1",))
    t3 = threading.Thread(target=worker, args=("n2-dup-status",))
    t1.start()
    time.sleep(0.02)
    t2.start()
    t3.start()
    t1.join()
    t2.join()
    t3.join()

    assert len(client.status_posts) == 1
    assert sum(1 for r in results if r["action"] == "replied") == 1
    assert sum(1 for r in results if r["action"] == "skipped") == 2


def test_concurrent_scheduled_demo_only_posts_once():
    import threading
    import time

    class SlowDemoGen:
        def __init__(self):
            self.calls = 0

        def generate_and_render(self, output_path, *, riff=None):
            from logotron.llm_demo import DemoArtifact
            from logotron.logo_runner import RenderResult

            self.calls += 1
            time.sleep(0.15)
            output_path.write_bytes(b"mp4")
            return DemoArtifact(
                title="Concurrent Sketch",
                commentary="ok",
                source="fd 50",
                render_result=RenderResult(ok=True, video_path=output_path, duration_seconds=1.0, turtle_ops=1),
            )

    client = FakeClient()
    gen = SlowDemoGen()
    bot = Bot(
        Config(db_path=":memory:", demo_enabled=True, llm_base_url="http://x", llm_model="m"),
        storage=Storage(":memory:"),
        runner=FakeRunner(),
        client=client,
        demo_generator=gen,
    )
    results = []
    t1 = threading.Thread(target=lambda: results.append(bot.maybe_post_scheduled_demo()))
    t2 = threading.Thread(target=lambda: results.append(bot.maybe_post_scheduled_demo()))
    t1.start()
    time.sleep(0.02)
    t2.start()
    t1.join()
    t2.join()

    assert gen.calls == 1
    assert len(client.status_posts) == 1
    assert sum(1 for r in results if r is not None) == 1


def test_demo_post_keeps_source_in_alt_text_only(tmp_path):
    from logotron.bot import _format_demo_post
    from logotron.llm_demo import DemoArtifact

    video = tmp_path / "demo.mp4"
    video.write_bytes(b"mp4")
    artifact = DemoArtifact(
        title="Spiral Sketch",
        commentary="Spinning neon spiral.",
        source="repeat 36 [fd 50 rt 10]",
        render_result=RenderResult(ok=True, video_path=video, duration_seconds=2.0, turtle_ops=72),
    )

    body = _format_demo_post(artifact)
    assert "repeat 36" not in body
    assert "Spiral Sketch" in body
    assert "Spinning neon spiral." in body

    client = FakeClient()
    bot = Bot(Config(db_path=":memory:"), storage=Storage(":memory:"), runner=FakeRunner(), client=client)
    bot._publish_demo(artifact, post=True)
    assert "repeat 36 [fd 50 rt 10]" not in client.status_posts[0][0]
    assert "repeat 36 [fd 50 rt 10]" in client.media_posts[0][2]["description"]


def test_bot_sync_engagement_and_publish_records_lineage(tmp_path):
    from logotron.llm_demo import DemoArtifact

    video = tmp_path / "demo.mp4"
    video.write_bytes(b"mp4")
    artifact = DemoArtifact(
        title="Lineage Rosette",
        commentary="Crisp neon rosette.",
        source="repeat 12 [fd 50 rt 30]",
        render_result=RenderResult(ok=True, video_path=video, duration_seconds=2.0, turtle_ops=48),
        judge_score=8,
        judge_reason="Balanced symmetry",
        seed_family="mandala",
        parent_ids=["seed_pool:3", "bot_post:1"],
    )

    db = Storage(":memory:")
    client = FakeClient(
        statuses=[
            {"id": "post-1", "favourites_count": 5, "reblogs_count": 2, "replies_count": 1},
            {"id": "other-post", "favourites_count": 99, "reblogs_count": 0, "replies_count": 0},
        ]
    )
    cfg = Config(
        api_base_url="https://gts.example",
        access_token="tok",
        db_path=":memory:",
        feedback_sync_interval_min=30,
    )
    bot = Bot(cfg, storage=db, runner=FakeRunner(), client=client)
    bot._publish_demo(artifact, post=True)

    res = bot.maybe_sync_engagement()
    assert res == {"fetched": 2, "updated": 1}
    # Second call inside interval is throttled
    assert bot.maybe_sync_engagement() is None
    assert client.account_status_calls == 1

    # Past interval syncs again
    future = datetime.now(UTC) + timedelta(minutes=31)
    assert bot.maybe_sync_engagement(now=future) == {"fetched": 2, "updated": 1}
    assert client.account_status_calls == 2

    posts = db.list_bot_posts()
    assert len(posts) == 1
    assert posts[0].favourites_count == 5
    assert posts[0].reblogs_count == 2
    assert posts[0].replies_count == 1
    assert posts[0].judge_score == 8
    assert posts[0].judge_notes == "Balanced symmetry"
    assert posts[0].seed_family == "mandala"
    assert posts[0].parent_ids == ["seed_pool:3", "bot_post:1"]
    db.close()


def test_rate_limit_blocks_rapid_repeat_and_clears_after_ttl():
    cfg = Config(db_path=":memory:", mention_window_size=5, mention_window_ttl_sec=15.0)
    db = Storage(":memory:")
    client = FakeClient()
    runner = FakeRunner(ok=True)
    bot = Bot(cfg, storage=db, runner=runner, client=client)

    t0 = datetime.now(UTC)
    r1 = bot.handle_notification(_mention_notif(nid="n1", sid="s1", acct="alice"), now=t0)
    assert r1["action"] == "replied"
    assert len(runner.calls) == 1

    # Spam within TTL is rate-limited, recorded, and dismissed without rendering
    r2 = bot.handle_notification(
        _mention_notif(nid="n2", sid="s2", acct="alice"),
        now=t0 + timedelta(seconds=5),
    )
    assert r2["action"] == "rate_limited"
    assert len(runner.calls) == 1
    assert db.is_notification_processed("n2")
    assert client.dismissed == ["n1", "n2"]

    # After TTL expires, Alice is admitted again
    r3 = bot.handle_notification(
        _mention_notif(nid="n3", sid="s3", acct="alice"),
        now=t0 + timedelta(seconds=16),
    )
    assert r3["action"] == "replied"
    assert len(runner.calls) == 2
    db.close()


def test_rate_limit_sliding_window_evicts_after_n_other_users():
    cfg = Config(db_path=":memory:", mention_window_size=2, mention_window_ttl_sec=60.0)
    db = Storage(":memory:")
    client = FakeClient()
    runner = FakeRunner(ok=True)
    bot = Bot(cfg, storage=db, runner=runner, client=client)

    t0 = datetime.now(UTC)
    assert bot.handle_notification(_mention_notif(nid="n1", sid="s1", acct="alice"), now=t0)["action"] == "replied"
    assert bot.handle_notification(_mention_notif(nid="n2", sid="s2", acct="alice"), now=t0 + timedelta(seconds=1))["action"] == "rate_limited"
    assert bot.handle_notification(_mention_notif(nid="n3", sid="s3", acct="bob"), now=t0 + timedelta(seconds=2))["action"] == "replied"
    assert bot.handle_notification(_mention_notif(nid="n4", sid="s4", acct="carol"), now=t0 + timedelta(seconds=3))["action"] == "replied"

    # Window of size 2 now holds [bob, carol], so alice is evicted even inside 60s TTL
    assert bot.handle_notification(_mention_notif(nid="n5", sid="s5", acct="alice"), now=t0 + timedelta(seconds=4))["action"] == "replied"
    assert len(runner.calls) == 4
    db.close()


def test_rate_limit_concurrent_mentions_from_same_user_only_admit_one():
    import threading
    import time

    class SlowRunner(FakeRunner):
        def render(self, source, output_path, *, work_dir=None):
            time.sleep(0.1)
            return super().render(source, output_path, work_dir=work_dir)

    cfg = Config(db_path=":memory:", mention_window_size=5, mention_window_ttl_sec=15.0)
    bot = Bot(cfg, storage=Storage(":memory:"), runner=SlowRunner(), client=FakeClient())
    results = []

    def worker(idx):
        results.append(
            bot.handle_notification(_mention_notif(nid=f"n-{idx}", sid=f"s-{idx}", acct="alice"))
        )

    t1 = threading.Thread(target=worker, args=(1,))
    t2 = threading.Thread(target=worker, args=(2,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert sorted(r["action"] for r in results) == ["rate_limited", "replied"]


def test_rate_limit_window_seeds_from_storage_on_restart():
    cfg = Config(db_path=":memory:", mention_window_size=5, mention_window_ttl_sec=15.0)
    db = Storage(":memory:")
    bot1 = Bot(cfg, storage=db, runner=FakeRunner(), client=FakeClient())
    assert bot1.handle_notification(_mention_notif(nid="n1", sid="s1", acct="alice"))["action"] == "replied"

    # Simulate process restart on same Storage
    bot2 = Bot(cfg, storage=db, runner=FakeRunner(), client=FakeClient())
    res = bot2.handle_notification(_mention_notif(nid="n2", sid="s2", acct="alice"))
    assert res["action"] == "rate_limited"
    db.close()
