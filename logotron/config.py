from __future__ import annotations

import os
from dataclasses import dataclass, fields
from pathlib import Path

from dotenv import dotenv_values


def _coerce(value: object, default: object) -> object:
    if isinstance(default, bool):
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "on"}
    if isinstance(default, int):
        return int(value)
    if isinstance(default, float):
        return float(value)
    return str(value)


@dataclass
class Config:
    # Mastodon credentials & connection
    api_base_url: str = ""
    client_key: str = ""
    client_secret: str = ""
    access_token: str = ""
    user_agent: str = "LogoTron/2.0"
    debug_requests: bool = False
    bot_acct: str = ""

    # Logging
    log_level: str = "INFO"
    log_filename: str = ""
    log_maxbytes: int = 1_000_000
    log_backup_count: int = 5

    # Renderer (Node + jslogo + ffmpeg)
    node_bin: str = "node"
    ffmpeg_bin: str = "ffmpeg"
    canvas_width: int = 800
    canvas_height: int = 600
    video_fps: int = 30
    bg_color: str = "#161822"
    fg_color: str = "#f8f8f2"
    turtle_color: str = "#4ade80"
    max_turtle_ops: int = 25000
    max_exec_calls: int = 250000
    max_draw_frames: int = 240
    max_wait_seconds: float = 3.0
    hold_seconds: float = 1.5
    render_timeout_sec: int = 30

    # Storage & runtime behavior
    data_base_dir: str = "data"
    db_path: str = ""
    stream_mode: str = "auto"  # auto | websocket | sse | poll
    poll_interval_sec: int = 60
    allow_unlisted: bool = True
    reply_on_error: bool = True
    mention_window_size: int = 5
    mention_window_ttl_sec: float = 15.0

    # Periodic LLM demo & riff scheduler (OpenAI-compatible endpoint)
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    vision_model: str = ""
    llm_timeout_sec: int = 60
    demo_enabled: bool = False
    demo_interval_hours: float = 1.0
    demo_min_idle_hours: float = 0.5
    demo_riff_probability: float = 0.4
    demo_candidates: int = 8
    demo_min_judge_score: int = 6
    judge_prompt_file: str = ""
    min_coverage_ratio: float = 0.012
    max_coverage_ratio: float = 0.90
    min_bbox_ratio: float = 0.25
    max_bg_luminance: float = 0.28
    demo_visibility: str = "public"
    demo_tag_author: bool = False

    # Stage 2/3 feedback sync & evolutionary breeding
    feedback_sync_interval_min: int = 30
    feedback_sync_window: int = 40
    feedback_few_shot_count: int = 2
    demo_crossover_probability: float = 0.2
    demo_genome_candidates: int = 4
    demo_example_candidates: int = 1
    holiday_mode: str = ""  # "" | "christmas" | "auto"

    def __post_init__(self) -> None:
        if not self.db_path:
            self.db_path = str(Path(self.data_base_dir) / "logotron.db")

    @classmethod
    def from_env(
        cls,
        raw_config: dict[str, object] | None = None,
        env_file: str | Path = ".env",
    ) -> Config:
        if raw_config is None:
            merged: dict[str, object] = {}
            env_path = Path(env_file)
            if env_path.is_file():
                merged.update({k: v for k, v in dotenv_values(env_path).items() if v is not None})
            merged.update(os.environ)
        else:
            merged = raw_config

        defaults = cls()
        kwargs: dict[str, object] = {}
        for field in fields(cls):
            env_name = f"LOGOTRON_{field.name.upper()}"
            if env_name in merged and merged[env_name] != "":
                kwargs[field.name] = _coerce(merged[env_name], getattr(defaults, field.name))
        return cls(**kwargs)

    @property
    def mastodon_configured(self) -> bool:
        return bool(self.api_base_url and self.access_token)

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_base_url and self.llm_model)
