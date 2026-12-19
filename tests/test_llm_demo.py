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

        def render(self, source, output_path, work_dir=None):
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

    artifact = gen.generate_and_render(tmp_path / "demo.mp4", riff=False, max_attempts=3)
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
        def render(self, source, output_path, work_dir=None):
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
        def render(self, source, output_path, work_dir=None):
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

    artifact = gen.generate_and_render(tmp_path / "riff.mp4", riff=True)
    assert artifact.riff_of is None
    assert "remix/riff" in seen_prompts[0]
