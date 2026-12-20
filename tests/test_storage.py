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


def test_storage_bot_posts_engagement_migration_and_picking(tmp_path):
    import sqlite3

    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute(
        """
        CREATE TABLE bot_posts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,
            status_id TEXT DEFAULT '',
            title TEXT DEFAULT '',
            source TEXT NOT NULL,
            riff_of_submission_id INTEGER,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO bot_posts (kind, status_id, title, source, created_at) VALUES ('demo', 'st-1', 'Legacy Star', 'repeat 5 [fd 80 rt 144]', '2026-12-01T00:00:00+00:00')"
    )
    conn.commit()
    conn.close()

    db = Storage(db_file)
    p2_id = db.record_bot_post(
        kind="demo",
        status_id="st-2",
        title="Popular Mandala",
        source="repeat 12 [fd 60 rt 30]",
        judge_score=8,
        judge_notes="Crisp radial layering",
        seed_family="mandala",
        parent_ids=["bot_post:1"],
    )
    assert db.update_bot_post_engagement("st-1", favourites_count=1, reblogs_count=0, replies_count=0)
    assert db.update_bot_post_engagement("st-2", favourites_count=3, reblogs_count=2, replies_count=1)
    assert not db.update_bot_post_engagement("missing", favourites_count=1, reblogs_count=0, replies_count=0)

    top = db.top_bot_posts(limit=2, min_engagement=1)
    assert len(top) == 2
    assert top[0].id == p2_id
    assert top[0].engagement_score == 1.5 * 3 + 3.0 * 2 + 2.0 * 1
    assert top[0].seed_family == "mandala"
    assert top[0].parent_ids == ["bot_post:1"]
    assert top[0].last_synced_at != ""

    picked = db.pick_bot_post_riff_candidate(exclude_ids={1})
    assert picked is not None
    assert picked.id == p2_id
    db.close()


def test_storage_seed_pool_niche_buckets_and_genome_picking():
    db = Storage(":memory:")
    # Fill concentric niche with 3 high-scoring (9/10) entries, capped at 2 per species
    for i in range(3):
        db.record_seed_candidate(
            title=f"Concentric {i}",
            source=f"repeat {i + 5} [fd 50 rt 30]",
            seed_label=f"concentric-{i}",
            judge_score=9,
            judge_reason="sharp",
            species="concentric",
            genome_json=f'{{"species": "concentric", "subtype": "rings", "palette_idx": {i}}}',
            max_per_species=2,
            max_entries=10,
        )
    # Add a 7/10 lattice genome + a 7/10 non-genome freeform entry
    db.record_seed_candidate(
        title="Lattice Cubes",
        source="; lattice/isocubes\nfd 10",
        seed_label="lattice/isocubes",
        judge_score=7,
        judge_reason="cool cubes",
        species="lattice",
        genome_json='{"species": "lattice", "subtype": "isocubes", "palette_idx": 2}',
        max_per_species=2,
        max_entries=10,
    )
    db.record_seed_candidate(
        title="Freeform Spiral",
        source="repeat 36 [fd 40 rt 10]",
        seed_label="freeform",
        judge_score=7,
        judge_reason="nice spiral",
        species="freeform",
        genome_json="",
        max_per_species=2,
        max_entries=10,
    )

    pool = db.list_seed_pool(limit=20)
    assert sum(1 for e in pool if e.species == "concentric") == 2
    assert any(e.species == "lattice" for e in pool)

    genomes = db.list_genome_seeds(limit=20)
    assert len(genomes) == 3
    picked = db.pick_genome_seed()
    assert picked is not None
    assert picked.genome_json != ""
    db.close()


def test_pick_genome_seed_boosts_engaged_bot_posts():
    import random

    db = Storage(":memory:")
    src_plain = "; lattice/diamond\nfd 10"
    src_viral = "; horizon/waves\nfd 20"

    db.record_seed_candidate(
        title="Plain",
        source=src_plain,
        seed_label="plain",
        judge_score=7,
        species="lattice",
        genome_json='{"species": "lattice", "subtype": "diamond", "palette_idx": 0}',
    )
    db.record_seed_candidate(
        title="Viral",
        source=src_viral,
        seed_label="viral",
        judge_score=7,
        species="horizon",
        genome_json='{"species": "horizon", "subtype": "waves", "palette_idx": 1}',
    )
    db.record_bot_post(
        kind="demo",
        status_id="st-viral",
        title="Viral",
        source=src_viral,
        judge_score=7,
        seed_family="horizon/waves",
    )
    # 10 boosts + 8 favs = 42.0 extra weight on top of 7.0
    db.update_bot_post_engagement("st-viral", favourites_count=8, reblogs_count=10, replies_count=2)

    random.seed(123)
    picks = 0
    for _ in range(10):
        chosen = db.pick_genome_seed()
        assert chosen is not None
        if chosen.title == "Viral":
            picks += 1
        # Reset times_used so each draw tests raw engagement weighting
        db._conn.execute("UPDATE seed_pool SET times_used = 0")
    assert picks >= 7
    db.close()
