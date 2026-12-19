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


def test_storage_seed_pool_dedups_trims_and_decays():
    db = Storage(":memory:")
    assert db.pick_seed_candidate() is None

    id1 = db.record_seed_candidate(
        title="Ellipses",
        source="repeat 4 [fd 50 rt 90]",
        seed_label="Lissajous",
        judge_score=8,
        judge_reason="Clean ellipses",
        max_entries=2,
    )
    # Duplicate source updates rather than duplicating
    id1_dup = db.record_seed_candidate(
        title="Ellipses Updated",
        source="  repeat 4 [fd 50 rt 90]  ",
        seed_label="Lissajous",
        judge_score=9,
        judge_reason="Very clean ellipses",
        max_entries=2,
    )
    assert id1_dup == id1
    assert len(db.list_seed_pool()) == 1
    assert db.list_seed_pool()[0].judge_score == 9

    db.record_seed_candidate(
        title="Starburst",
        source="repeat 8 [fd 60 rt 45]",
        seed_label="Starburst",
        judge_score=7,
        judge_reason="Dense center",
        max_entries=2,
    )
    db.record_seed_candidate(
        title="Tree",
        source="fd 100 rt 30 fd 50",
        seed_label="Tree",
        judge_score=8,
        judge_reason="Nice tree",
        max_entries=2,
    )
    pool = db.list_seed_pool()
    assert len(pool) == 2
    assert {e.title for e in pool} == {"Ellipses Updated", "Tree"}

    picked = db.pick_seed_candidate()
    assert picked is not None
    assert picked.times_used == 1
    # Exclude picked id
    other = db.pick_seed_candidate(exclude_ids={picked.id})
    assert other is not None
    assert other.id != picked.id
    db.close()
