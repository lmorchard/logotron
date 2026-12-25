from pathlib import Path

import pytest

from logotron.config import Config
from logotron.llm_demo import LlmDemoGenerator, _parse_llm_json
from logotron.logo_runner import RenderResult
from logotron.storage import Storage


def test_parse_llm_json_handles_fences():
    raw = 'Here you go:\n```json\n{"title": "Star", "commentary": "A bright star", "code": "repeat 5 [ fd 100 rt 144 ]"}\n```'
    parsed = _parse_llm_json(raw)
    assert parsed["title"] == "Star"
    assert parsed["commentary"] == "A bright star"
    assert parsed["code"] == "repeat 5 [ fd 100 rt 144 ]"


def test_parse_llm_json_allows_raw_newlines_in_code():
    raw = '{"title": "Box", "commentary": "Simple box", "code": "repeat 4 [\n  fd 50\n  rt 90\n]"}'
    parsed = _parse_llm_json(raw)
    assert parsed["title"] == "Box"
    assert parsed["code"] == "repeat 4 [\n  fd 50\n  rt 90\n]"


def test_llm_demo_retries_on_blank_and_syntax_error(tmp_path):
    cfg = Config(
        db_path=":memory:",
        llm_base_url="http://localhost:11434/v1",
        llm_model="test-model",
    )
    db = Storage(":memory:")

    class SequenceRunner:
        def __init__(self):
            self.calls = []

        def render(self, source, output_path, work_dir=None, **kwargs):
            self.calls.append(source)
            if "badcmd" in source:
                return RenderResult(ok=False, error="Don't know how to BADCMD")
            if "pu" in source:
                Path(output_path).write_bytes(b"blank")
                return RenderResult(ok=True, video_path=Path(output_path), blank=True, frames=30)
            Path(output_path).write_bytes(b"good")
            return RenderResult(
                ok=True,
                video_path=Path(output_path),
                blank=False,
                frames=90,
                duration_seconds=3.0,
                turtle_ops=10,
            )

    responses = iter(
        [
            '{"title": "Try 1", "commentary": "oops", "code": "badcmd"}',
            '{"title": "Try 2", "commentary": "invisible", "code": "pu fd 50"}',
            '{"title": "Spiral", "commentary": "Glowing spiral!", "code": "repeat 5 [ fd 80 rt 144 ]"}',
        ]
    )

    gen = LlmDemoGenerator(cfg, SequenceRunner(), db)
    gen._chat_completion = lambda messages: next(responses)  # type: ignore[method-assign]

    artifact = gen.generate_and_render(
        tmp_path / "demo.mp4",
        riff=False,
        max_attempts=3,
        candidates=1,
    )
    assert artifact.title == "Spiral"
    assert artifact.render_result.ok
    assert not artifact.render_result.blank


def test_llm_demo_raises_after_max_attempts(tmp_path):
    cfg = Config(
        db_path=":memory:",
        llm_base_url="http://localhost:11434/v1",
        llm_model="test-model",
    )

    class AlwaysFailRunner:
        def render(self, source, output_path, work_dir=None, **kwargs):
            return RenderResult(ok=False, error="syntax error")

    gen = LlmDemoGenerator(cfg, AlwaysFailRunner(), Storage(":memory:"))
    gen._chat_completion = lambda messages: '{"title": "X", "commentary": "Y", "code": "bad"}'  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="Failed to generate a valid Logo demo"):
        gen.generate_and_render(tmp_path / "demo.mp4", max_attempts=2)


def test_llm_demo_falls_back_to_example_library_when_riffing(tmp_path):
    from logotron.llm_demo import load_example_seeds

    seeds = load_example_seeds()
    assert len(seeds) >= 15

    cfg = Config(
        db_path=":memory:",
        llm_base_url="http://localhost:11434/v1",
        llm_model="test-model",
    )

    class OkRunner:
        def render(self, source, output_path, work_dir=None, **kwargs):
            Path(output_path).write_bytes(b"good")
            return RenderResult(
                ok=True,
                video_path=Path(output_path),
                blank=False,
                frames=90,
                duration_seconds=3.0,
                turtle_ops=10,
            )

    seen_prompts = []

    def fake_chat(messages):
        seen_prompts.append(messages[-1]["content"])
        return '{"title": "Remixed Snowflake", "commentary": "Fresh spin!", "code": "repeat 6 [fd 80 rt 60]"}'

    gen = LlmDemoGenerator(cfg, OkRunner(), Storage(":memory:"))
    gen._chat_completion = fake_chat  # type: ignore[method-assign]

    artifact = gen.generate_and_render(tmp_path / "riff.mp4", riff=True, candidates=1)
    assert artifact.riff_of is None
    assert "remix/riff" in seen_prompts[0]


def test_pixel_gate_rejects_sparse_dense_and_tiny():
    from logotron.logo_runner import evaluate_pixel_gate

    cfg = Config(db_path=":memory:")
    ok_res = RenderResult(
        ok=True,
        blank=False,
        metrics={
            "non_bg_ratio": 0.08,
            "bbox_width_ratio": 0.6,
            "bbox_height_ratio": 0.6,
            "unique_colors": 4,
        },
    )
    assert evaluate_pixel_gate(ok_res, cfg)[0] is True

    sparse = RenderResult(
        ok=True,
        blank=False,
        metrics={"non_bg_ratio": 0.001, "bbox_width_ratio": 0.5, "bbox_height_ratio": 0.5},
    )
    assert evaluate_pixel_gate(sparse, cfg)[0] is False

    dense = RenderResult(
        ok=True,
        blank=False,
        metrics={"non_bg_ratio": 0.96, "bbox_width_ratio": 0.9, "bbox_height_ratio": 0.9},
    )
    assert evaluate_pixel_gate(dense, cfg)[0] is False

    tiny = RenderResult(
        ok=True,
        blank=False,
        metrics={"non_bg_ratio": 0.02, "bbox_width_ratio": 0.08, "bbox_height_ratio": 0.08},
    )
    assert evaluate_pixel_gate(tiny, cfg)[0] is False

    light_bg = RenderResult(
        ok=True,
        blank=False,
        metrics={
            "non_bg_ratio": 0.08,
            "bbox_width_ratio": 0.6,
            "bbox_height_ratio": 0.6,
            "bg_luminance": 0.92,
        },
    )
    assert evaluate_pixel_gate(light_bg, cfg)[0] is False


def test_png_tournament_vision_judge_replays_seed_and_keeps_artifacts(tmp_path):
    cfg = Config(
        db_path=":memory:",
        llm_base_url="http://localhost:11434/v1",
        llm_model="text-model",
        vision_model="vision-model",
        demo_candidates=3,
        demo_min_judge_score=5,
    )

    class TournamentRunner:
        def __init__(self):
            self.calls = []

        def render(self, source, output_path, *, work_dir=None, seed=None, hide_turtle=False):
            out = Path(output_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"fake-bytes")
            self.calls.append((source, out.suffix, seed))
            if "tiny" in source:
                return RenderResult(
                    ok=True,
                    video_path=out,
                    blank=False,
                    seed=101,
                    turtle_ops=5,
                    metrics={"non_bg_ratio": 0.001, "bbox_width_ratio": 0.05, "bbox_height_ratio": 0.05},
                )
            used_seed = seed or (202 if "spiral" in source else 303)
            return RenderResult(
                ok=True,
                video_path=out,
                blank=False,
                seed=used_seed,
                frames=90,
                duration_seconds=3.0,
                turtle_ops=120,
                metrics={"non_bg_ratio": 0.12, "bbox_width_ratio": 0.6, "bbox_height_ratio": 0.6, "unique_colors": 5},
            )

    code_responses = iter(
        [
            '{"code": "tiny fd 2"}',
            '{"code": "repeat 36 [fd 80 rt 10] ; spiral"}',
            '{"code": "repeat 6 [fd 100 rt 60] ; hex"}',
        ]
    )

    seen_models = []

    def fake_chat(messages, *, model=None, temperature=0.9):
        seen_models.append(model or cfg.llm_model)
        if model == "vision-model":
            # Only 2 survivors (tiny was dropped by pixel gate)
            image_parts = [p for p in messages[0]["content"] if p.get("type") == "image_url"]
            assert len(image_parts) == 2
            return (
                '{"scores": [{"candidate": 1, "score": 8, "reason": "Great spiral"}, '
                '{"candidate": 2, "score": 4, "reason": "Plain hex"}], '
                '"winner": 1, "title": "Glowing Vortex", "commentary": "A bright spiral unfolds across the canvas."}'
            )
        return next(code_responses)

    runner = TournamentRunner()
    gen = LlmDemoGenerator(cfg, runner, Storage(":memory:"))
    gen._chat_completion = fake_chat  # type: ignore[method-assign]

    keep_dir = tmp_path / "candidates"
    out_mp4 = tmp_path / "winner.mp4"
    artifact = gen.generate_and_render(
        out_mp4,
        riff=False,
        keep_candidates_dir=keep_dir,
    )

    assert artifact.title == "Glowing Vortex"
    assert artifact.commentary == "A bright spiral unfolds across the canvas."
    assert artifact.judge_score == 8
    assert "spiral" in artifact.source
    # Final MP4 replay used exact seed=202 from winning PNG
    assert runner.calls[-1][1] == ".mp4"
    assert runner.calls[-1][2] == 202
    assert "vision-model" in seen_models
    assert (keep_dir / "tournament.json").is_file()
    assert (keep_dir / "cand_02.png").is_file()
    assert (keep_dir / "cand_02.logo").is_file()


def test_tournament_saves_runners_up_and_remixes_with_critique(tmp_path):
    cfg = Config(
        db_path=":memory:",
        llm_base_url="http://localhost:11434/v1",
        llm_model="text-model",
        vision_model="vision-model",
        demo_candidates=2,
        demo_min_judge_score=6,
    )

    class OkRunner:
        def render(self, source, output_path, *, work_dir=None, seed=None, hide_turtle=False):
            out = Path(output_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"ok")
            return RenderResult(
                ok=True,
                video_path=out,
                blank=False,
                seed=seed or 777,
                frames=60,
                duration_seconds=2.0,
                turtle_ops=100,
                metrics={
                    "non_bg_ratio": 0.08,
                    "bbox_width_ratio": 0.5,
                    "bbox_height_ratio": 0.5,
                    "unique_colors": 5,
                    "bg_luminance": 0.09,
                },
            )

    db = Storage(":memory:")
    code_iter = iter(
        [
            '{"code": "repeat 10 [fd 80 rt 36] ; win1"}',
            '{"code": "repeat 12 [fd 90 rt 30] ; runnerup2"}',
            '{"code": "repeat 16 [fd 70 rt 22.5] ; remixed"}',
        ]
    )
    prompts_seen = []

    def fake_chat(messages, *, model=None, temperature=0.9):
        if model == "vision-model":
            return (
                '{"scores": [{"candidate": 1, "score": 9, "reason": "Super crisp"}, '
                '{"candidate": 2, "score": 7, "reason": "Center is slightly dense"}], '
                '"winner": 1, "runners_up": [2], '
                '"title": "Crisp Decagon", "commentary": "A crisp geometric burst."}'
            )
        prompts_seen.append(messages[-1]["content"])
        return next(code_iter)

    gen = LlmDemoGenerator(cfg, OkRunner(), db)
    gen._chat_completion = fake_chat  # type: ignore[method-assign]

    gen.generate_and_render(tmp_path / "t1.mp4", riff=False, candidates=2)
    pool = db.list_seed_pool()
    assert len(pool) == 1
    assert "runnerup2" in pool[0].source
    assert pool[0].judge_reason == "Center is slightly dense"

    # Next riff picks from seed_pool when no user submissions or examples override
    gen.generate_and_render(tmp_path / "t2.mp4", riff=True, candidates=1)
    # Force-check prompt builder directly for runner_up coaching text
    prompt = gen._build_code_prompt(seed_entry=pool[0])
    assert "runnerup2" in prompt
    assert "Center is slightly dense" in prompt
    db.close()


def test_favorites_few_shot_context_and_crossover_lineage(tmp_path):
    cfg = Config(
        db_path=":memory:",
        llm_base_url="http://localhost:11434/v1",
        llm_model="text-model",
        demo_candidates=1,
        demo_crossover_probability=1.0,
        feedback_few_shot_count=2,
    )

    class OkRunner:
        def render(self, source, output_path, *, work_dir=None, seed=None, hide_turtle=False):
            out = Path(output_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"ok")
            return RenderResult(
                ok=True,
                video_path=out,
                blank=False,
                seed=seed or 555,
                frames=60,
                duration_seconds=2.0,
                turtle_ops=80,
                metrics={"non_bg_ratio": 0.1, "bbox_width_ratio": 0.5, "bbox_height_ratio": 0.5, "unique_colors": 4, "bg_luminance": 0.09},
            )

    db = Storage(":memory:")
    db.record_bot_post(
        kind="demo",
        status_id="p-fav",
        title="Sunburst Lattice",
        source="repeat 12 [fd 70 rt 30]",
        judge_score=8,
        judge_notes="Crisp radial spacing",
        seed_family="sunburst",
    )
    db.update_bot_post_engagement("p-fav", favourites_count=4, reblogs_count=2, replies_count=1)
    db.record_seed_candidate(
        title="Hex Blossom",
        source="repeat 6 [fd 90 rt 60]",
        seed_label="Hex Blossom",
        judge_score=8,
        judge_reason="Strong outer frame",
    )

    prompts = []

    def fake_chat(messages, *, model=None, temperature=0.9):
        prompts.append(messages[-1]["content"])
        return '{"title": "Hybrid Blossom", "commentary": "Crossbred mandala.", "code": "repeat 12 [fd 65 rt 30]"}'

    gen = LlmDemoGenerator(cfg, OkRunner(), db)
    gen._chat_completion = fake_chat  # type: ignore[method-assign]

    keep_dir = tmp_path / "keep"
    artifact = gen.generate_and_render(
        tmp_path / "cross.mp4",
        riff=True,
        candidates=1,
        keep_candidates_dir=keep_dir,
    )
    assert artifact.seed_family == "crossover"
    assert len(artifact.parent_ids) == 2
    assert "Crossbreed" in prompts[0]
    assert "Parent A" in prompts[0]
    assert "Parent B" in prompts[0]
    assert "Audience favorites" in prompts[0]
    assert "Sunburst Lattice" in prompts[0]
    assert "4 favs, 2 boosts" in prompts[0]
    assert (keep_dir / "tournament.json").is_file()
    db.close()


def test_hybrid_genome_plus_llm_tournament_saves_winning_genome(tmp_path, monkeypatch):
    cfg = Config(
        db_path=":memory:",
        llm_base_url="http://localhost:11434/v1",
        llm_model="text-model",
        vision_model="vision-model",
        demo_candidates=4,
        demo_genome_candidates=2,
        demo_min_judge_score=6,
    )

    class OkRunner:
        def render(self, source, output_path, *, work_dir=None, seed=None, hide_turtle=False):
            out = Path(output_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"ok")
            return RenderResult(
                ok=True,
                video_path=out,
                blank=False,
                seed=seed or 42,
                frames=60,
                duration_seconds=2.0,
                turtle_ops=120,
                metrics={
                    "non_bg_ratio": 0.11,
                    "bbox_width_ratio": 0.65,
                    "bbox_height_ratio": 0.65,
                    "unique_colors": 5,
                    "bg_luminance": 0.09,
                },
            )

    code_calls = 0

    def fake_chat(messages, *, model=None, temperature=0.9):
        nonlocal code_calls
        if model == "vision-model":
            return (
                '{"scores": ['
                '{"candidate": 1, "score": 8, "reason": "Great lattice"}, '
                '{"candidate": 2, "score": 6, "reason": "Nice wave"}, '
                '{"candidate": 3, "score": 5, "reason": "Okay"}, '
                '{"candidate": 4, "score": 5, "reason": "Okay"}'
                '], "winner": 1, "runners_up": [2], '
                '"title": "Tiled Lattice", "commentary": "Crisp geometric tiles."}'
            )
        code_calls += 1
        return '{"code": "repeat 6 [fd 80 rt 60]"}'

    db = Storage(":memory:")
    gen = LlmDemoGenerator(cfg, OkRunner(), db)
    gen._chat_completion = fake_chat  # type: ignore[method-assign]

    artifact = gen.generate_and_render(tmp_path / "hybrid.mp4", riff=False)
    # 2 zero-LLM genome candidates + 2 LLM candidates -> only 2 code-gen calls!
    assert code_calls == 2
    assert artifact.title == "Tiled Lattice"
    assert artifact.species != ""
    # Winning genome was saved into seed_pool with genome_json intact
    genomes = db.list_genome_seeds()
    assert len(genomes) >= 1
    assert genomes[0].species == artifact.species

    # Second tournament mutates/breeds from saved genome DNA
    monkeypatch.setattr("logotron.llm_demo.random.random", lambda: 0.2)
    artifact2 = gen.generate_and_render(tmp_path / "hybrid2.mp4", riff=False)
    assert any(c["mode"] in {"genome_mutant", "genome_crossover"} for c in artifact2.candidates_summary)
    db.close()


def test_holiday_mode_examples_and_seasonal_candidates(tmp_path):
    from datetime import date

    from logotron.llm_demo import (
        load_holiday_example_seeds,
        load_judge_prompt,
        resolve_examples_dir,
        resolve_holiday_mode,
    )

    assert resolve_holiday_mode("") == ""
    assert resolve_holiday_mode("christmas") == "christmas"
    assert resolve_holiday_mode("auto", date(2026, 12, 24)) == "christmas"
    assert resolve_holiday_mode("auto", date(2026, 7, 1)) == ""
    assert resolve_examples_dir().is_dir()

    holiday_examples = load_holiday_example_seeds()
    assert len(holiday_examples) >= 6

    cfg = Config(
        db_path=":memory:",
        llm_base_url="http://localhost:11434/v1",
        llm_model="text-model",
        vision_model="vision-model",
        demo_candidates=8,
        demo_genome_candidates=4,
        demo_example_candidates=1,
        holiday_mode="christmas",
        demo_min_judge_score=6,
    )
    assert "Seasonal special" in load_judge_prompt(cfg, holiday_mode="christmas")
    assert "Seasonal special" not in load_judge_prompt(cfg, holiday_mode="")

    class OkRunner:
        def render(self, source, output_path, *, work_dir=None, seed=None, hide_turtle=False):
            out = Path(output_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"ok")
            return RenderResult(
                ok=True,
                video_path=out,
                blank=False,
                seed=seed or 42,
                frames=60,
                duration_seconds=2.0,
                turtle_ops=120,
                metrics={
                    "non_bg_ratio": 0.11,
                    "bbox_width_ratio": 0.65,
                    "bbox_height_ratio": 0.65,
                    "unique_colors": 5,
                    "bg_luminance": 0.09,
                },
            )

    def fake_chat(messages, *, model=None, temperature=0.9):
        if model == "vision-model":
            return (
                '{"scores": [{"candidate": 1, "score": 8, "reason": "Festive"}], '
                '"winner": 1, "runners_up": [], '
                '"title": "Evergreen Pines", "commentary": "Crisp holiday tree."}'
            )
        return '{"code": "repeat 6 [fd 80 rt 60]"}'

    db = Storage(":memory:")
    gen = LlmDemoGenerator(cfg, OkRunner(), db)
    gen._chat_completion = fake_chat  # type: ignore[method-assign]

    artifact = gen.generate_and_render(tmp_path / "holiday.mp4", riff=False)
    modes = [c["mode"] for c in artifact.candidates_summary]
    assert "example_direct" in modes
    assert any(c["species"] in {"evergreen", "garland"} for c in artifact.candidates_summary)
    db.close()
