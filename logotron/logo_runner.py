from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .config import Config

RENDER_SCRIPT = Path(__file__).resolve().parent / "renderer" / "render.mjs"


@dataclass
class RenderResult:
    ok: bool
    video_path: Path | None = None
    duration_seconds: float = 0.0
    turtle_ops: int = 0
    frames: int = 0
    blank: bool = False
    seed: int = 0
    metrics: dict[str, float | int] = field(default_factory=dict)
    text_output: str = ""
    error: str = ""


def evaluate_pixel_gate(res: RenderResult, config: Config) -> tuple[bool, str]:
    if not res.ok:
        return False, res.error or "render failed"
    if res.blank:
        return False, "blank canvas"
    metrics = res.metrics or {}
    if not metrics:
        return True, "ok"
    cov = float(metrics.get("non_bg_ratio", 0.0))
    bw = float(metrics.get("bbox_width_ratio", 0.0))
    bh = float(metrics.get("bbox_height_ratio", 0.0))
    if cov < config.min_coverage_ratio:
        return False, f"coverage too sparse ({cov:.4f} < {config.min_coverage_ratio})"
    if cov > config.max_coverage_ratio:
        return False, f"coverage too dense ({cov:.4f} > {config.max_coverage_ratio})"
    if bw < config.min_bbox_ratio and bh < config.min_bbox_ratio:
        return False, f"drawing too small (bbox {bw:.2f}x{bh:.2f})"
    bg_lum = float(metrics.get("bg_luminance", 0.0))
    if bg_lum > config.max_bg_luminance:
        return False, f"light background rejected (luminance {bg_lum:.2f} > {config.max_bg_luminance})"
    return True, "ok"


class LogoRunner:
    def __init__(self, config: Config, logger: logging.Logger | None = None) -> None:
        self.config = config
        self.logger = logger or logging.getLogger("logotron.runner")

    def render(
        self,
        source: str,
        output_path: Path,
        *,
        work_dir: Path | None = None,
        seed: int | None = None,
        hide_turtle: bool = False,
    ) -> RenderResult:
        output_path = Path(output_path).resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if not RENDER_SCRIPT.is_file():
            return RenderResult(ok=False, error=f"Renderer script not found at {RENDER_SCRIPT}")

        def _run_in_dir(tmpdir: Path) -> RenderResult:
            program_path = tmpdir / "program.logo"
            program_path.write_text(source, encoding="utf-8")

            cmd = [
                self.config.node_bin,
                str(RENDER_SCRIPT),
                "--input",
                str(program_path),
                "--output",
                str(output_path),
                "--width",
                str(self.config.canvas_width),
                "--height",
                str(self.config.canvas_height),
                "--fps",
                str(self.config.video_fps),
                "--bg",
                self.config.bg_color,
                "--fg",
                self.config.fg_color,
                "--turtle-color",
                self.config.turtle_color,
                "--max-ops",
                str(self.config.max_turtle_ops),
                "--max-exec-calls",
                str(self.config.max_exec_calls),
                "--max-draw-frames",
                str(self.config.max_draw_frames),
                "--max-wait-seconds",
                str(self.config.max_wait_seconds),
                "--hold-seconds",
                str(self.config.hold_seconds),
                "--timeout-ms",
                str(max(1000, (self.config.render_timeout_sec - 5) * 1000)),
                "--ffmpeg",
                self.config.ffmpeg_bin,
                "--json",
            ]
            if seed is not None and seed > 0:
                cmd.extend(["--seed", str(seed)])
            if hide_turtle:
                cmd.append("--hide-turtle")

            # Strip secrets (Mastodon & LLM keys) from renderer subprocess env.
            safe_env = {
                "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                "HOME": str(tmpdir),
                "TMPDIR": str(tmpdir),
                "LANG": os.environ.get("LANG", "C.UTF-8"),
                "NODE_OPTIONS": "--max-old-space-size=256",
            }

            self.logger.debug("Running jslogo renderer for %s", output_path)
            try:
                proc = subprocess.Popen(
                    cmd,
                    env=safe_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    start_new_session=True,
                )
            except OSError as exc:
                return RenderResult(ok=False, error=f"Failed to launch renderer: {exc}")

            try:
                stdout, stderr = proc.communicate(timeout=self.config.render_timeout_sec)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    proc.communicate(timeout=5)
                except subprocess.SubprocessError:
                    proc.kill()
                    proc.wait()
                return RenderResult(
                    ok=False,
                    error=f"Rendering timed out after {self.config.render_timeout_sec}s",
                )

            if proc.returncode != 0:
                err_msg = (stderr or stdout or f"exit code {proc.returncode}").strip()
                return RenderResult(ok=False, error=err_msg)

            if not output_path.is_file() or output_path.stat().st_size == 0:
                return RenderResult(ok=False, error="Renderer exited 0 but produced no video file")

            try:
                meta = json.loads(stdout.strip().splitlines()[-1])
            except (IndexError, ValueError, json.JSONDecodeError):
                meta = {}

            return RenderResult(
                ok=True,
                video_path=output_path,
                duration_seconds=float(meta.get("duration_seconds", 0.0)),
                turtle_ops=int(meta.get("turtle_ops", 0)),
                frames=int(meta.get("frames", 0)),
                blank=bool(meta.get("blank", False)),
                seed=int(meta.get("seed", 0)),
                metrics=dict(meta.get("metrics") or {}),
                text_output=str(meta.get("text_output", "")),
            )

        if work_dir is not None:
            work_dir = Path(work_dir)
            work_dir.mkdir(parents=True, exist_ok=True)
            return _run_in_dir(work_dir)

        with tempfile.TemporaryDirectory(prefix="logotron-") as td:
            return _run_in_dir(Path(td))
