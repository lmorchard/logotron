from logotron.storage import Storage


def test_storage_notifications_and_submissions():
    db = Storage(":memory:")
    assert not db.is_notification_processed("n1")
    db.record_notification("n1", "s1", "replied")
    assert db.is_notification_processed("n1")

    db.record_submission(
        status_id="s1",
        acct="alice@example.social",
        title="Spiral",
        source="repeat 4 [ fd 50 rt 90 ]",
        succeeded=True,
        duration_sec=3.2,
    )
    db.record_submission(
        status_id="s2",
        acct="bob@example.social",
        title="Broken",
        source="badcmd",
        succeeded=False,
        error="Don't know how to BADCMD",
    )

    candidate = db.pick_riff_candidate()
    assert candidate is not None
    assert candidate.status_id == "s1"
    assert candidate.acct == "alice@example.social"
    assert db.last_submission_at() is not None

    db.record_bot_post(
        kind="riff",
        status_id="p1",
        title="Spiral Remix",
        source="repeat 8 [ fd 50 rt 45 ]",
        riff_of_submission_id=candidate.id,
    )
    assert db.recent_post_titles() == ["Spiral Remix"]
    assert db.last_bot_post_at() is not None
    db.close()
