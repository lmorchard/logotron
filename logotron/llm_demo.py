from __future__ import annotations

import json
import logging
import random
import re
from dataclasses import dataclass
from pathlib import Path

import httpx

from .config import Config
from .logo_runner import LogoRunner, RenderResult
from .parser import sanitize_title
from .storage import Storage, Submission

THEME_SEEDS = [
    "spirograph / hypotrochoid curves with shifting neon palette",
    "layered mandala of rotated polygons and stars",
    "recursive branching tree or botanical fern (bounded depth <= 7)",
    "geometric moire interference lines from concentric rotations",
    "retro arcade wireframe tunnel or perspective grid",
    "phyllotaxis / golden-angle sunflower dot & petal pattern",
    "tessellated isometric cubes or Truchet-like tiles",
    "multi-turtle synchronized geometric dance (using setturtle 1..4)",
    "filled stained-glass mosaic using filled [ ... ] polygons",
    "kaleidoscope starburst with varying pen sizes and arcs",
    "orbital Lissajous-inspired planetary loops",
    "calligraphic spiral constellation with small labels or stars",
]

SYSTEM_PROMPT = """You are LogoTron, a creative Mastodon turtle-graphics bot running jslogo (a UCBLogo subset).
Your job is to write compact, visually striking Logo programs that animate nicely on an 800x600 dark canvas (#161822).

Dialect & runtime rules (CRITICAL — follow strictly):
1. Canvas coordinates are [-400..400] x [-300..300], center [0 0], initial heading 0 (up).
2. Default background is dark (#161822). Bright colors look best:
   - Numbered palette 2..7, 9, 11, 12, 14 (2=lime, 3=cyan, 4=red, 5=magenta, 6=yellow, 7=white, 9=tan, 11=aquamarine, 12=salmon, 14=orange)
   - CSS color names MUST be quoted with a leading `"` (e.g. `setpencolor "gold`, `setpencolor "hotpink`, `setpencolor "springgreen`, `setbg "#161822` — NEVER unquoted `springgreen` or `#161822`, and inside `[ ... ]` lists use bare names like `pick [cyan gold hotpink]`)
   - RGB triples [r g b] with values 0..99, e.g. setpencolor [99 40 80]
3. Supported turtle commands:
   - Motion: fd, bk, lt, rt, setxy x y, setpos [x y], seth deg, home, arc angle radius
   - Pen: pu, pd, setpensize n, setpencolor c, setbg c, penpaint, penerase, penreverse
   - Mode & fill: wrap, window, fence, filled "color [ ... ], fill, label "text, setlabelheight n
   - Multi-turtle: setturtle 1..N, ask 2 [ ... ], ht, st, cs, clean
   - Control: to name :arg ... end, repeat N [ ... ], repcount (or #), for [i start end step] [ ... ], while [cond] [ ... ], if / ifelse, make "var val, localmake "var val
   - Math: +, -, *, /, %, remainder, modulo, sin, cos, arctan, sqrt, abs, int, round, random N, (random a b), pick [ ... ] (NEVER write `MOD` — use `modulo` or `%`)
4. Variable syntax: `make "x 10` to assign, `:x` to read. NEVER omit the colon when reading a variable (write `:x + 1`, NOT `x + 1`).
5. No tail-call optimization: prefer `repeat` / `for` / `while` over deep recursion, and keep recursive depth <= 8.
6. Keep total turtle commands well under 5,000 so the animation is brisk and readable. Do NOT use `forever` or `wait 120`.
7. Do NOT invent commands that don't exist in jslogo (no `MOD`, `setfloodcolor`, `savepict`, `shell`, `rgb`).

Respond ONLY with a JSON object (no markdown outside JSON if avoidable) with these keys:
{
  "title": "Short 2-5 word title",
  "commentary": "One brief, playful sentence describing the sketch (under 140 chars)",
  "code": "Full runnable Logo program with newlines"
}"""


@dataclass
class DemoArtifact:
    title: str
    commentary: str
    source: str
    render_result: RenderResult
    riff_of: Submission | None = None


DEFAULT_EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"
EXCLUDED_EXAMPLE_STEMS = {"avatar", "banner"}


def load_example_seeds(examples_dir: Path | None = None) -> list[tuple[str, str]]:
    directory = examples_dir or DEFAULT_EXAMPLES_DIR
    if not directory.is_dir():
        return []
    seeds: list[tuple[str, str]] = []
    for path in sorted(directory.glob("*.logo")):
        if path.stem in EXCLUDED_EXAMPLE_STEMS:
            continue
        source = path.read_text(encoding="utf-8").strip()
        if not source:
            continue
        first_line = source.splitlines()[0].strip()
        if first_line.startswith(";"):
            title = sanitize_title(first_line.lstrip(";").strip())
        else:
            title = path.stem.replace("_", " ").title()
        seeds.append((title or path.stem.title(), source))
    return seeds


def _parse_llm_json(text: str) -> dict[str, str]:
    raw = text.strip()
    # Strip outer markdown code fence if the model wrapped JSON in ```json ... ```
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, re.DOTALL)
    if fence:
        raw = fence.group(1)
    else:
        brace_start = raw.find("{")
        brace_end = raw.rfind("}")
        if brace_start != -1 and brace_end > brace_start:
            raw = raw[brace_start : brace_end + 1]
    data = json.loads(raw, strict=False)
    if not isinstance(data, dict) or not data.get("code"):
        raise ValueError("JSON response missing required 'code' field")
    return {
        "title": sanitize_title(str(data.get("title") or "Turtle Sketch")),
        "commentary": str(data.get("commentary") or "").strip(),
        "code": str(data["code"]).strip(),
    }


class LlmDemoGenerator:
    def __init__(
        self,
        config: Config,
        runner: LogoRunner,
        storage: Storage | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.runner = runner
        self.storage = storage
        self.logger = logger or logging.getLogger("logotron.llm")

    def _chat_completion(self, messages: list[dict[str, str]]) -> str:
        if not self.config.llm_configured:
            raise RuntimeError(
                "LLM not configured (set LOGOTRON_LLM_BASE_URL and LOGOTRON_LLM_MODEL)"
            )
        url = self.config.llm_base_url.rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.config.llm_api_key:
            headers["Authorization"] = f"Bearer {self.config.llm_api_key}"

        payload = {
            "model": self.config.llm_model,
            "messages": messages,
            "temperature": 0.9,
        }
        with httpx.Client(timeout=self.config.llm_timeout_sec) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            body = resp.json()
        try:
            return str(body["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"Unexpected LLM response shape: {body}") from exc

    def _build_user_prompt(
        self,
        riff_candidate: Submission | None,
        example_seed: tuple[str, str] | None = None,
    ) -> str:
        recent = self.storage.recent_post_titles(8) if self.storage else []
        avoid_note = f"\nAvoid repeating recent titles: {', '.join(recent)}." if recent else ""

        if riff_candidate is not None:
            title_hint = f' titled "{riff_candidate.title}"' if riff_candidate.title else ""
            return (
                f"Create an inventive remix/riff on this Logo program{title_hint}:\n\n"
                f"```logo\n{riff_candidate.source}\n```\n\n"
                "Keep a recognizable visual kinship or motif, but transform it — try a fresh "
                "symmetry, color palette, layering, pen size variation, or extra geometric twist."
                f"{avoid_note}"
            )

        if example_seed is not None:
            seed_title, seed_source = example_seed
            return (
                f'Create an inventive remix/riff on the classic Logo program "{seed_title}":\n\n'
                f"```logo\n{seed_source}\n```\n\n"
                "Keep a recognizable visual kinship or motif, but transform it — try a fresh "
                "symmetry, color palette, layering, pen size variation, or extra geometric twist."
                f"{avoid_note}"
            )

        theme = random.choice(THEME_SEEDS)
        return (
            f"Compose an original, visually compelling Logo turtle drawing inspired by: {theme}.\n"
            "Make sure the drawing fits comfortably inside the 800x600 viewport and uses "
            "lively colors against the dark #161822 background."
            f"{avoid_note}"
        )

    def generate_and_render(
        self,
        output_path: Path,
        *,
        riff: bool | None = None,
        max_attempts: int = 3,
    ) -> DemoArtifact:
        riff_candidate: Submission | None = None
        example_seed: tuple[str, str] | None = None
        want_riff = riff is True or (
            riff is None and random.random() < self.config.demo_riff_probability
        )
        if want_riff:
            user_sub = self.storage.pick_riff_candidate() if self.storage is not None else None
            examples = load_example_seeds()
            if user_sub is not None and (not examples or random.random() < 0.5):
                riff_candidate = user_sub
            elif examples:
                example_seed = random.choice(examples)

        messages: list[dict[str, str]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": self._build_user_prompt(riff_candidate, example_seed)},
        ]

        last_error = "unknown failure"
        for attempt in range(1, max_attempts + 1):
            self.logger.info(
                "Generating LLM %s demo (attempt %d/%d)",
                "riff" if riff_candidate else "original",
                attempt,
                max_attempts,
            )
            raw = self._chat_completion(messages)
            messages.append({"role": "assistant", "content": raw})

            try:
                parsed = _parse_llm_json(raw)
            except (ValueError, json.JSONDecodeError) as exc:
                last_error = f"Invalid JSON output: {exc}"
                self.logger.warning("Attempt %d JSON parse failed: %s", attempt, last_error)
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Your response could not be parsed ({last_error}). "
                            "Reply ONLY with a valid JSON object containing title, commentary, and code."
                        ),
                    }
                )
                continue

            result = self.runner.render(parsed["code"], output_path)
            if not result.ok:
                last_error = result.error
                self.logger.warning("Attempt %d Logo error: %s", attempt, last_error)
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"That Logo program failed to run with error:\n{last_error}\n\n"
                            "Fix the Logo code and reply ONLY with the corrected JSON object."
                        ),
                    }
                )
                continue

            if result.blank:
                last_error = "Rendered video was completely blank (nothing drawn)"
                self.logger.warning("Attempt %d produced a blank canvas", attempt)
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "That program ran without errors, but the canvas stayed completely blank "
                            "(maybe penup stayed active, coordinates were off-screen, or the main procedure wasn't called). "
                            "Fix it and reply ONLY with the updated JSON object."
                        ),
                    }
                )
                continue

            return DemoArtifact(
                title=parsed["title"] or "Turtle Sketch",
                commentary=parsed["commentary"],
                source=parsed["code"],
                render_result=result,
                riff_of=riff_candidate,
            )

        raise RuntimeError(f"Failed to generate a valid Logo demo after {max_attempts} attempts: {last_error}")
