from __future__ import annotations

import base64
import json
import logging
import os
import random
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from .config import Config
from .logo_runner import LogoRunner, RenderResult, evaluate_pixel_gate
from .parser import sanitize_title
from .species import (
    CURATED_PALETTES,
    SPECIES_NAMES,
    SpeciesGenome,
    active_species_names,
    compile_genome,
    crossover_genomes,
    mutate_genome,
    random_genome,
    seasonal_species_names,
)
from .storage import BotPost, SeedEntry, Storage, Submission

THEME_SEEDS = [
    "spirograph / hypotrochoid curves with shifting palette",
    "layered mandala of rotated polygons and stars with clean spacer rings",
    "recursive branching tree or botanical fern (bounded depth <= 7)",
    "geometric moire interference lines from concentric rotations",
    "retro arcade wireframe tunnel or perspective grid",
    "phyllotaxis / golden-angle sunflower dot & petal pattern",
    "tessellated isometric cubes or Truchet-like tiles",
    "multi-turtle synchronized geometric dance or colonies (using setturtle 1..5)",
    "filled stained-glass mosaic using filled [ ... ] polygons",
    "kaleidoscope starburst with alternating busy rings and plain spacer rings",
    "orbital Lissajous-inspired harmonic loops",
    "calligraphic spiral constellation with small labels or stars",
]

HOLIDAY_THEME_SEEDS: dict[str, list[str]] = {
    "christmas": [
        "ornate evergreen Christmas tree with glowing ornaments, garland swoops, and a golden star topper",
        "festive holiday pine wreath with crimson holly berries and a bright ribbon bow",
        "six-fold crystal winter snowflake with delicate fractal branches in ice cyan and white",
        "hanging holiday glass ornament baubles filled with geometric stars and spirals",
        "peppermint candy-cane rosette and glowing 16-ray North Star burst",
        "snowy winter pine forest silhouette under a starry northern sky",
    ],
}


def resolve_holiday_mode(mode: str, today: date | None = None) -> str:
    norm = (mode or "").strip().lower()
    if not norm or norm in {"off", "none", "false", "0"}:
        return ""
    if norm == "auto":
        d = today or date.today()
        if (d.month == 12 and d.day >= 20) or (d.month == 1 and d.day <= 5):
            return "christmas"
        return ""
    return norm

CODE_SYSTEM_PROMPT = """You are LogoTron, a creative turtle-graphics programmer running jslogo (a UCBLogo subset).
Your job is to write compact, visually striking Logo programs that animate nicely on an 800x600 canvas.

Dialect & runtime rules (CRITICAL — follow strictly):
1. Canvas coordinates are [-400..400] x [-300..300], center [0 0], initial heading 0 (up).
2. Background MUST ALWAYS BE DARK: keep the default `#161822` or pick another deep dark color with `setbg` (`#0d1321`, `#121520`, `#1a1625`). NEVER use white, cream, beige, or light backgrounds.
   - CSS color names MUST be quoted with a leading `"` (e.g. `setpencolor "gold`, `setpencolor "hotpink`, `setpencolor "springgreen`, `setbg "#161822` — NEVER unquoted `springgreen` or `#161822`, and inside `[ ... ]` lists use bare names like `pick [cyan gold hotpink aquamarine]`)
   - Numbered palette 2..7, 9, 11, 12, 14 (2=lime, 3=cyan, 4=red, 5=magenta, 6=yellow, 7=white, 9=tan, 11=aquamarine, 12=salmon, 14=orange)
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
7. Do NOT invent commands that don't exist in jslogo (no `MOD`, `CIRCLE`, `DOT`, `setfloodcolor`, `savepict`, `shell`, `rgb`, `max`, `min`).
8. Composition craft: fill a generous portion of the [-340..340] x [-250..250] canvas with clean breathing room, use multiple bright contrasting colors, and alternate busy patterned layers with clean spacing so layers stay legible.
9. Turtle visibility: leave the turtle visible while drawing (do NOT put `ht` at the start — optionally put `ht` on the final line so viewers watch the turtle draw and then see the clean finished piece).

Working reference patterns (valid jslogo syntax):
```logo
; Layered mandala with spacer rings
setbg "#161822"
repeat 12 [
  setpencolor pick [cyan gold hotpink aquamarine]
  setpensize 2
  repeat 6 [fd 110 rt 60]
  rt 30
]
pu home pd
setpencolor "white
setpensize 1
arc 360 155
```

Respond ONLY with a JSON object (no markdown outside JSON if avoidable) with this key:
{
  "code": "Full runnable Logo program with newlines"
}"""

# Backwards-compatible alias
SYSTEM_PROMPT = CODE_SYSTEM_PROMPT

DEFAULT_JUDGE_PROMPT = """You are the visual art director for LogoTron, a generative Logo turtle-graphics bot.
You will be shown 1 or more candidate PNG renders (800x600) with pure drawn strokes (no turtle cursor). Score each candidate from 1 to 10, pick the single best winner (or null if none meet the bar), and write a short title and commentary grounded strictly in what is actually visible in the winning image.

Judging criteria:
1. Dark canvas & strong contrast (required): Dark background (#161822 / deep slate / midnight) with vivid, legible strokes.
2. Intentional structure (weight: high): Clear geometry, symmetry, recursion, organic branching, rhythmic ring layering, or expressive mathematical curves — NOT an accidental tangle, random walk, plain stripes, or a single basic shape.
3. Composition & framing: Generous scale filling 30-70% of the 800x600 canvas with balanced breathing room — NOT squished into a tiny sub-25% doodle and NOT mostly clipped off-screen.
4. Visual richness, palette & legibility: Multi-colored contrast, varied stroke weights, and clean spacing between busy layers — NOT monochrome scratches or muddy solid blobs.

Automatic rejects (score <= 3; return "winner": null if NO candidate scores >= 6):
- Light, white, cream, or beige background.
- Nearly empty canvas, tiny doodle, plain stripes, chaotic random-walk scribble soup, or broken asymmetric math that looks accidental.

Captioning rules (CRITICAL):
- Write "title" (2-5 evocative words) and "commentary" (1 brief sentence under 140 chars) describing ONLY what is actually visible in the winning image (actual shapes, patterns, colors, and mood).
- Do NOT hallucinate objects, cubes, flowers, or themes that are not clearly visible in the pixels.

Respond ONLY with a JSON object matching this exact shape:
{
  "scores": [
    {"candidate": 1, "score": 7, "reason": "Crisp 7-fold radial symmetry with good contrast"}
  ],
  "winner": 1,
  "runners_up": [2],
  "title": "Short Visual Title",
  "commentary": "One brief sentence describing what is actually visible in the winning sketch."
}
("runners_up" is an optional list of other strong candidate numbers worth keeping as future remix seeds.)"""


@dataclass
class CandidateResult:
    index: int
    mode: str
    seed_label: str
    source: str
    render_result: RenderResult
    passed_gate: bool
    gate_reason: str
    png_path: Path | None = None
    riff_of: Submission | None = None
    judge_score: int | None = None
    judge_reason: str = ""
    seed_family: str = ""
    parent_ids: list[str] = field(default_factory=list)
    species: str = ""
    genome_json: str = ""


@dataclass
class DemoArtifact:
    title: str
    commentary: str
    source: str
    render_result: RenderResult
    riff_of: Submission | None = None
    judge_score: int | None = None
    judge_reason: str = ""
    seed_family: str = ""
    parent_ids: list[str] = field(default_factory=list)
    species: str = ""
    candidates_summary: list[dict[str, Any]] = field(default_factory=list)


DEFAULT_EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"
EXCLUDED_EXAMPLE_STEMS = {"avatar", "banner", "flag", "randomwalk", "wandermess"}
WINTER_EXAMPLE_STEMS = {"snowflake", "tree"}


def resolve_examples_dir(examples_dir: Path | None = None) -> Path:
    if examples_dir is not None:
        return examples_dir
    env_dir = os.environ.get("LOGOTRON_EXAMPLES_DIR", "").strip()
    candidates = [
        *( [Path(env_dir)] if env_dir else [] ),
        DEFAULT_EXAMPLES_DIR,
        Path.cwd() / "examples",
        Path("/app/examples"),
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return DEFAULT_EXAMPLES_DIR


def _read_example_dir(directory: Path, *, exclude_stems: set[str] | None = None) -> list[tuple[str, str]]:
    if not directory.is_dir():
        return []
    seeds: list[tuple[str, str]] = []
    for path in sorted(directory.glob("*.logo")):
        if exclude_stems and path.stem in exclude_stems:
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


def load_example_seeds(examples_dir: Path | None = None) -> list[tuple[str, str]]:
    directory = resolve_examples_dir(examples_dir)
    return _read_example_dir(directory, exclude_stems=EXCLUDED_EXAMPLE_STEMS)


def load_holiday_example_seeds(
    examples_dir: Path | None = None,
    *,
    holiday_mode: str = "christmas",
) -> list[tuple[str, str]]:
    mode = resolve_holiday_mode(holiday_mode)
    if not mode:
        return []
    directory = resolve_examples_dir(examples_dir)
    seeds = _read_example_dir(directory / "holiday")
    for path in sorted(directory.glob("*.logo")):
        if path.stem in WINTER_EXAMPLE_STEMS:
            source = path.read_text(encoding="utf-8").strip()
            if source:
                first_line = source.splitlines()[0].strip()
                title = (
                    sanitize_title(first_line.lstrip(";").strip())
                    if first_line.startswith(";")
                    else path.stem.replace("_", " ").title()
                )
                seeds.append((title or path.stem.title(), source))
    return seeds


def load_judge_prompt(
    config: Config,
    override_path: Path | None = None,
    *,
    holiday_mode: str = "",
) -> str:
    if override_path is not None:
        base = override_path.read_text(encoding="utf-8").strip()
    elif config.judge_prompt_file and Path(config.judge_prompt_file).is_file():
        base = Path(config.judge_prompt_file).read_text(encoding="utf-8").strip()
    else:
        base = DEFAULT_JUDGE_PROMPT
    if resolve_holiday_mode(holiday_mode):
        base = (
            f"{base}\n\n"
            "Seasonal special (Christmas / Winter mode active): Favor sketches that clearly evoke "
            "winter or holiday imagery (evergreen trees, wreaths, snowflakes, ornaments, stars, "
            "festive patterns) over generic non-seasonal geometry when both are well-crafted."
        )
    return base


def _extract_json_object(text: str) -> dict[str, Any]:
    raw = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, re.DOTALL)
    if fence:
        raw = fence.group(1)
    else:
        brace_start = raw.find("{")
        brace_end = raw.rfind("}")
        if brace_start != -1 and brace_end > brace_start:
            raw = raw[brace_start : brace_end + 1]
    data = json.loads(raw, strict=False)
    if not isinstance(data, dict):
        raise TypeError("Expected JSON object")
    return data


def _parse_llm_json(text: str) -> dict[str, str]:
    data = _extract_json_object(text)
    if not data.get("code"):
        raise ValueError("JSON response missing required 'code' field")
    return {
        "title": sanitize_title(str(data.get("title") or "")),
        "commentary": str(data.get("commentary") or "").strip(),
        "code": str(data["code"]).strip(),
    }


def _heuristic_score(res: RenderResult) -> float:
    m = res.metrics or {}
    cov = float(m.get("non_bg_ratio", 0.05))
    bw = float(m.get("bbox_width_ratio", 0.5))
    bh = float(m.get("bbox_height_ratio", 0.5))
    colors = int(m.get("unique_colors", 1))
    edge = float(m.get("edge_touch_ratio", 0.0))
    cov_score = max(0.0, 1.0 - abs(cov - 0.14) / 0.35)
    bbox_score = min(1.0, (bw + bh) / 1.4)
    color_score = min(1.0, colors / 6.0)
    edge_penalty = min(0.5, edge * 2.0)
    return cov_score + bbox_score + color_score - edge_penalty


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

    def _chat_completion(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float = 0.9,
    ) -> str:
        chosen_model = model or self.config.llm_model
        if not self.config.llm_base_url or not chosen_model:
            raise RuntimeError(
                "LLM not configured (set LOGOTRON_LLM_BASE_URL and LOGOTRON_LLM_MODEL)"
            )
        url = self.config.llm_base_url.rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.config.llm_api_key:
            headers["Authorization"] = f"Bearer {self.config.llm_api_key}"

        payload = {
            "model": chosen_model,
            "messages": messages,
            "temperature": temperature,
        }
        with httpx.Client(timeout=self.config.llm_timeout_sec) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            body = resp.json()
        try:
            return str(body["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"Unexpected LLM response shape: {body}") from exc

    def _format_favorites_context(self) -> str:
        if self.storage is None or self.config.feedback_few_shot_count <= 0:
            return ""
        favorites = self.storage.top_bot_posts(
            limit=self.config.feedback_few_shot_count,
            min_engagement=1,
        )
        if not favorites:
            return ""
        lines = [
            "Audience favorites on the timeline (notice their framing, contrast, and clean layering — invent something fresh rather than copying):"
        ]
        for fav in favorites:
            stats = f"{fav.favourites_count} favs, {fav.reblogs_count} boosts"
            if fav.replies_count:
                stats += f", {fav.replies_count} replies"
            notes = f" — {fav.judge_notes}" if fav.judge_notes else ""
            snippet = fav.source.strip()
            if len(snippet) > 360:
                snippet = snippet[:357] + "..."
            lines.append(f'- "{fav.title or "Untitled"}" ({stats}{notes}):\n```logo\n{snippet}\n```')
        return "\n".join(lines)

    def _pick_seed(
        self,
        *,
        riff: bool | None,
        used_themes: set[str],
        used_examples: set[str],
        used_seed_ids: set[int] | None = None,
        used_bot_ids: set[int] | None = None,
        holiday_mode: str = "",
    ) -> dict[str, Any]:
        holiday = resolve_holiday_mode(holiday_mode)
        want_riff = riff is True or (
            riff is None and random.random() < self.config.demo_riff_probability
        )
        if want_riff:
            user_sub = self.storage.pick_riff_candidate() if self.storage is not None else None
            seed_entry = (
                self.storage.pick_seed_candidate(exclude_ids=used_seed_ids)
                if self.storage is not None
                else None
            )
            bot_post = (
                self.storage.pick_bot_post_riff_candidate(exclude_ids=used_bot_ids)
                if self.storage is not None
                else None
            )
            holiday_examples = load_holiday_example_seeds(holiday_mode=holiday) if holiday else []
            examples = load_example_seeds()
            if holiday_examples and random.random() < 0.75:
                pool_candidates = holiday_examples
            else:
                pool_candidates = [*holiday_examples, *examples] if holiday_examples else examples
            fresh_examples = [ex for ex in pool_candidates if ex[0] not in used_examples]
            pool_examples = fresh_examples or pool_candidates

            # Stage 3 crossover: breed two distinct strong parents when available
            crossover_pool: list[tuple[str, str, str]] = []
            if seed_entry is not None:
                crossover_pool.append(
                    (
                        f"seed_pool:{seed_entry.id}",
                        seed_entry.title or seed_entry.seed_label or f"seed-{seed_entry.id}",
                        seed_entry.source,
                    )
                )
            if bot_post is not None:
                crossover_pool.append(
                    (
                        f"bot_post:{bot_post.id}",
                        bot_post.title or f"post-{bot_post.id}",
                        bot_post.source,
                    )
                )
            if len(pool_examples) >= 2 and len(crossover_pool) < 2:
                for ex_title, ex_src in random.sample(pool_examples, k=2 - len(crossover_pool)):
                    crossover_pool.append((f"example:{ex_title}", ex_title, ex_src))

            if (
                len(crossover_pool) >= 2
                and (seed_entry is not None or bot_post is not None)
                and random.random() < self.config.demo_crossover_probability
            ):
                p_a, p_b = crossover_pool[0], crossover_pool[1]
                if used_seed_ids is not None and p_a[0].startswith("seed_pool:") and seed_entry is not None:
                    used_seed_ids.add(seed_entry.id)
                if used_bot_ids is not None and bot_post is not None and p_b[0] == f"bot_post:{bot_post.id}":
                    used_bot_ids.add(bot_post.id)
                return {
                    "mode": "crossover",
                    "seed_label": f"{p_a[1]} x {p_b[1]}",
                    "seed_family": "crossover",
                    "parent_ids": [p_a[0], p_b[0]],
                    "crossover_parents": (p_a, p_b),
                }

            sources: list[str] = []
            if seed_entry is not None:
                sources.append("seed_pool")
            if bot_post is not None:
                sources.append("bot_post")
            if user_sub is not None:
                sources.append("user_sub")
            if pool_examples:
                sources.append("example")
                if holiday_examples:
                    sources.extend(["example", "example"])

            if sources:
                chosen_source = random.choice(sources)
                if chosen_source == "seed_pool" and seed_entry is not None:
                    if used_seed_ids is not None:
                        used_seed_ids.add(seed_entry.id)
                    label = seed_entry.title or seed_entry.seed_label or f"seed-{seed_entry.id}"
                    return {
                        "mode": "riff_runner_up",
                        "seed_label": label,
                        "seed_family": seed_entry.seed_label or label,
                        "parent_ids": [f"seed_pool:{seed_entry.id}"],
                        "seed_entry": seed_entry,
                    }
                if chosen_source == "bot_post" and bot_post is not None:
                    if used_bot_ids is not None:
                        used_bot_ids.add(bot_post.id)
                    label = bot_post.title or f"post-{bot_post.id}"
                    return {
                        "mode": "riff_bot_post",
                        "seed_label": label,
                        "seed_family": bot_post.seed_family or label,
                        "parent_ids": [f"bot_post:{bot_post.id}"],
                        "bot_post": bot_post,
                    }
                if chosen_source == "user_sub" and user_sub is not None:
                    label = user_sub.title or user_sub.acct
                    return {
                        "mode": "riff_user",
                        "seed_label": label,
                        "seed_family": label,
                        "parent_ids": [f"submission:{user_sub.id}"],
                        "riff_candidate": user_sub,
                    }
                if pool_examples:
                    ex = random.choice(pool_examples)
                    used_examples.add(ex[0])
                    return {
                        "mode": "riff_example",
                        "seed_label": ex[0],
                        "seed_family": ex[0],
                        "parent_ids": [f"example:{ex[0]}"],
                        "example_seed": ex,
                    }

        holiday_themes = HOLIDAY_THEME_SEEDS.get(holiday, []) if holiday else []
        if holiday_themes and random.random() < 0.75:
            fresh_holiday = [t for t in holiday_themes if t not in used_themes]
            theme = random.choice(fresh_holiday or holiday_themes)
        else:
            fresh_themes = [t for t in THEME_SEEDS if t not in used_themes]
            theme = random.choice(fresh_themes or THEME_SEEDS)
        used_themes.add(theme)
        return {
            "mode": "original",
            "seed_label": theme,
            "seed_family": theme,
            "parent_ids": [],
            "theme": theme,
        }

    def _build_code_prompt(
        self,
        *,
        riff_candidate: Submission | None = None,
        seed_entry: SeedEntry | None = None,
        bot_post: BotPost | None = None,
        crossover_parents: tuple[tuple[str, str, str], tuple[str, str, str]] | None = None,
        example_seed: tuple[str, str] | None = None,
        theme: str | None = None,
        palette: tuple[str, str, list[str]] | None = None,
        favorites_context: str = "",
    ) -> str:
        pal = palette or random.choice(CURATED_PALETTES)
        pal_name, pal_bg, pal_colors = pal
        pal_hint = (
            f'Suggested palette "{pal_name}": `setbg "{pal_bg}"` with `pick [{" ".join(pal_colors)}]` '
            "(alternate busy patterned layers with clean spacer rings so the composition stays legible)."
        )
        fav_block = f"\n\n{favorites_context}" if favorites_context else ""

        if crossover_parents is not None:
            (_, title_a, src_a), (_, title_b, src_b) = crossover_parents
            return (
                f'Crossbreed a new Logo program combining the structural geometry of "{title_a}" '
                f'with the motif, layering, or texture of "{title_b}":\n\n'
                f"Parent A ({title_a}):\n```logo\n{src_a}\n```\n\n"
                f"Parent B ({title_b}):\n```logo\n{src_b}\n```\n\n"
                f"{pal_hint}\n"
                "Keep the result cohesive, well-centered inside [-340..340] x [-250..250], and cleanly spaced."
                f"{fav_block}\n"
                'Reply ONLY with JSON: {"code": "..."}'
            )

        if bot_post is not None:
            stats = f"{bot_post.favourites_count} favs, {bot_post.reblogs_count} boosts"
            notes = f'\nJudge note on parent: "{bot_post.judge_notes}"' if bot_post.judge_notes else ""
            return (
                f'Create an inventive descendant remixing our prior sketch "{bot_post.title or "Untitled"}" ({stats}):\n\n'
                f"```logo\n{bot_post.source}\n```"
                f"{notes}\n"
                f"{pal_hint}\n"
                "Keep a recognizable visual kinship, then push the symmetry, spacing, or geometric twist further."
                f"{fav_block}\n"
                'Reply ONLY with JSON: {"code": "..."}'
            )

        if seed_entry is not None:
            label = seed_entry.title or seed_entry.seed_label or "runner-up sketch"
            critique = (
                f'\nJudge feedback to build on: "{seed_entry.judge_reason}"\n'
                if seed_entry.judge_reason
                else "\n"
            )
            return (
                f'Create an inventive remix/riff on this strong runner-up Logo sketch "{label}" '
                f"(scored {seed_entry.judge_score}/10):\n\n"
                f"```logo\n{seed_entry.source}\n```\n"
                f"{critique}"
                f"{pal_hint}\n"
                "Keep what works visually, address or elevate what the judge noted, and push the "
                "symmetry, color palette, layering, or spacing further on a dark canvas."
                f"{fav_block}\n"
                'Reply ONLY with JSON: {"code": "..."}'
            )

        if riff_candidate is not None:
            title_hint = f' titled "{riff_candidate.title}"' if riff_candidate.title else ""
            return (
                f"Create an inventive remix/riff on this Logo program{title_hint}:\n\n"
                f"```logo\n{riff_candidate.source}\n```\n\n"
                f"{pal_hint}\n"
                "Keep a recognizable visual kinship or motif, but transform it — try a fresh "
                "symmetry, color palette or dark canvas ground, layering, pen size variation, or extra geometric twist."
                f"{fav_block}\n"
                'Reply ONLY with JSON: {"code": "..."}'
            )

        if example_seed is not None:
            seed_title, seed_source = example_seed
            return (
                f'Create an inventive remix/riff on the classic Logo program "{seed_title}":\n\n'
                f"```logo\n{seed_source}\n```\n\n"
                f"{pal_hint}\n"
                "Keep a recognizable visual kinship or motif, but transform it — try a fresh "
                "symmetry, color palette or dark canvas ground, layering, pen size variation, or extra geometric twist."
                f"{fav_block}\n"
                'Reply ONLY with JSON: {"code": "..."}'
            )

        chosen_theme = theme or random.choice(THEME_SEEDS)
        return (
            f"Compose an original, visually compelling Logo turtle drawing inspired by: {chosen_theme}.\n"
            f"{pal_hint}\n"
            "Make sure the drawing fits comfortably inside the 800x600 viewport with clean breathing room."
            f"{fav_block}\n"
            'Reply ONLY with JSON: {"code": "..."}'
        )

    def _generate_one_candidate(
        self,
        idx: int,
        png_path: Path,
        *,
        riff: bool | None,
        max_attempts: int,
        used_themes: set[str],
        used_examples: set[str],
        used_seed_ids: set[int] | None = None,
        used_bot_ids: set[int] | None = None,
        favorites_context: str = "",
        holiday_mode: str = "",
    ) -> tuple[CandidateResult, str, str]:
        picked = self._pick_seed(
            riff=riff,
            used_themes=used_themes,
            used_examples=used_examples,
            used_seed_ids=used_seed_ids,
            used_bot_ids=used_bot_ids,
            holiday_mode=holiday_mode,
        )
        mode = picked["mode"]
        seed_label = picked["seed_label"]
        seed_family = picked["seed_family"]
        parent_ids = list(picked["parent_ids"])
        riff_candidate = picked.get("riff_candidate")
        palette = CURATED_PALETTES[(idx - 1) % len(CURATED_PALETTES)]
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": CODE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": self._build_code_prompt(
                    riff_candidate=riff_candidate,
                    seed_entry=picked.get("seed_entry"),
                    bot_post=picked.get("bot_post"),
                    crossover_parents=picked.get("crossover_parents"),
                    example_seed=picked.get("example_seed"),
                    theme=picked.get("theme"),
                    palette=palette,
                    favorites_context=favorites_context,
                ),
            },
        ]

        last_error = "unknown failure"
        for attempt in range(1, max_attempts + 1):
            self.logger.info(
                "Candidate %d (%s: %s) attempt %d/%d",
                idx,
                mode,
                seed_label[:48],
                attempt,
                max_attempts,
            )
            raw = self._chat_completion(messages)
            messages.append({"role": "assistant", "content": raw})

            try:
                parsed = _parse_llm_json(raw)
            except (ValueError, json.JSONDecodeError) as exc:
                last_error = f"Invalid JSON output: {exc}"
                self.logger.warning("Candidate %d attempt %d JSON parse failed: %s", idx, attempt, last_error)
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"Your response could not be parsed ({last_error}). "
                            'Reply ONLY with a valid JSON object: {"code": "..."}'
                        ),
                    }
                )
                continue

            res = self.runner.render(parsed["code"], png_path, hide_turtle=True)
            if not res.ok:
                last_error = res.error
                self.logger.warning("Candidate %d attempt %d Logo error: %s", idx, attempt, last_error)
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"That Logo program failed to run with error:\n{last_error}\n\n"
                            'Fix the Logo code and reply ONLY with {"code": "..."}.'
                        ),
                    }
                )
                continue

            passed, gate_reason = evaluate_pixel_gate(res, self.config)
            if not passed and res.blank and attempt < max_attempts:
                last_error = gate_reason
                self.logger.warning("Candidate %d attempt %d produced blank canvas", idx, attempt)
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "That program ran without errors, but the canvas stayed completely blank "
                            "(maybe penup stayed active, coordinates were off-screen, or the main procedure wasn't called). "
                            'Fix it and reply ONLY with {"code": "..."}.'
                        ),
                    }
                )
                continue

            return (
                CandidateResult(
                    index=idx,
                    mode=mode,
                    seed_label=seed_label,
                    source=parsed["code"],
                    render_result=res,
                    passed_gate=passed,
                    gate_reason=gate_reason,
                    png_path=png_path,
                    riff_of=riff_candidate,
                    seed_family=seed_family,
                    parent_ids=parent_ids,
                ),
                parsed["title"],
                parsed["commentary"],
            )

        return (
            CandidateResult(
                index=idx,
                mode=mode,
                seed_label=seed_label,
                source="",
                render_result=RenderResult(ok=False, error=last_error),
                passed_gate=False,
                gate_reason=last_error,
                png_path=None,
                riff_of=riff_candidate,
                seed_family=seed_family,
                parent_ids=parent_ids,
            ),
            "",
            "",
        )

    def judge_images(
        self,
        items: list[tuple[Path, str]],
        *,
        judge_prompt: str | None = None,
    ) -> dict[str, Any]:
        if not items:
            raise ValueError("No images supplied to judge")
        vision_model = self.config.vision_model or self.config.llm_model
        rubric = judge_prompt or load_judge_prompt(self.config)

        content: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": (
                    f"{rubric}\n\n"
                    f"Evaluate the following {len(items)} candidate render(s):"
                ),
            }
        ]
        for idx, (img_path, label) in enumerate(items, start=1):
            b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
            content.append({"type": "text", "text": f"Candidate {idx}: {label}"})
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{b64}"},
                }
            )

        raw = self._chat_completion(
            [{"role": "user", "content": content}],
            model=vision_model,
            temperature=0.4,
        )
        data = _extract_json_object(raw)

        scores_by_idx: dict[int, tuple[int, str]] = {}
        for entry in data.get("scores") or []:
            if not isinstance(entry, dict):
                continue
            try:
                c_idx = int(entry["candidate"])
                c_score = int(entry["score"])
            except (KeyError, TypeError, ValueError):
                continue
            scores_by_idx[c_idx] = (c_score, str(entry.get("reason") or "").strip())

        winner_raw = data.get("winner")
        winner_idx = int(winner_raw) if isinstance(winner_raw, (int, float, str)) and str(winner_raw).isdigit() else None
        if winner_idx is not None and (winner_idx < 1 or winner_idx > len(items)):
            winner_idx = None

        runners_up: list[int] = []
        raw_runners = data.get("runners_up")
        if isinstance(raw_runners, list):
            for entry in raw_runners:
                if isinstance(entry, (int, float, str)) and str(entry).isdigit():
                    r_idx = int(entry)
                    if 1 <= r_idx <= len(items) and r_idx != winner_idx and r_idx not in runners_up:
                        runners_up.append(r_idx)

        return {
            "winner": winner_idx,
            "runners_up": runners_up,
            "scores": scores_by_idx,
            "title": sanitize_title(str(data.get("title") or "Turtle Sketch")),
            "commentary": str(data.get("commentary") or "").strip(),
            "raw": data,
        }

    def _caption_from_code(self, source: str) -> tuple[str, str]:
        prompt = (
            "Write a short title (2-5 words) and one brief sentence commentary (<140 chars) "
            "for this Logo turtle program. Reply ONLY with JSON {\"title\": \"...\", \"commentary\": \"...\"}:\n\n"
            f"```logo\n{source}\n```"
        )
        try:
            raw = self._chat_completion(
                [{"role": "user", "content": prompt}],
                temperature=0.5,
            )
            data = _extract_json_object(raw)
            return (
                sanitize_title(str(data.get("title") or "Turtle Sketch")) or "Turtle Sketch",
                str(data.get("commentary") or "").strip(),
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.debug("Fallback caption failed: %s", exc)
            return ("Turtle Sketch", "")

    def _generate_genome_candidate(
        self,
        idx: int,
        png_path: Path,
        *,
        used_species: set[str],
        used_genome_ids: set[int],
        holiday_mode: str = "",
    ) -> CandidateResult:
        genome: SpeciesGenome | None = None
        mode = "genome_fresh"
        holiday = resolve_holiday_mode(holiday_mode)
        seasonal_pool = seasonal_species_names(holiday) if holiday else ()
        prefer_seasonal = bool(seasonal_pool and random.random() < 0.90)

        if self.storage is not None and not prefer_seasonal:
            seed_a = self.storage.pick_genome_seed(exclude_ids=used_genome_ids)
            if seed_a is not None:
                try:
                    ga = SpeciesGenome.from_json(seed_a.genome_json)
                except (ValueError, KeyError, TypeError):
                    ga = None
                if ga is not None:
                    used_genome_ids.add(seed_a.id)
                    if random.random() < self.config.demo_crossover_probability:
                        seed_b = self.storage.pick_genome_seed(exclude_ids=used_genome_ids)
                        if seed_b is not None:
                            try:
                                gb = SpeciesGenome.from_json(seed_b.genome_json)
                            except (ValueError, KeyError, TypeError):
                                gb = None
                            if gb is not None:
                                used_genome_ids.add(seed_b.id)
                                genome = crossover_genomes(
                                    ga,
                                    gb,
                                    ref_a=f"seed_pool:{seed_a.id}",
                                    ref_b=f"seed_pool:{seed_b.id}",
                                )
                                mode = "genome_crossover"
                    if genome is None and random.random() < 0.65:
                        genome = mutate_genome(ga, parent_ref=f"seed_pool:{seed_a.id}")
                        mode = "genome_mutant"

        if genome is None:
            if prefer_seasonal:
                fresh_seasonal = [s for s in seasonal_pool if s not in used_species]
                chosen_species = random.choice(fresh_seasonal or list(seasonal_pool))
            else:
                pool = active_species_names(holiday) or SPECIES_NAMES
                fresh_species = [s for s in pool if s not in used_species]
                chosen_species = random.choice(fresh_species or list(pool))
            used_species.add(chosen_species)
            genome = random_genome(species=chosen_species, holiday_mode=holiday)
            mode = "genome_fresh"

        used_species.add(genome.species)
        source = compile_genome(genome)
        self.logger.info(
            "Candidate %d (%s: %s) zero-LLM render",
            idx,
            mode,
            genome.label,
        )
        res = self.runner.render(source, png_path, hide_turtle=True)
        passed, gate_reason = evaluate_pixel_gate(res, self.config)
        return CandidateResult(
            index=idx,
            mode=mode,
            seed_label=genome.label,
            source=source,
            render_result=res,
            passed_gate=passed,
            gate_reason=gate_reason,
            png_path=png_path if res.ok else None,
            seed_family=genome.seed_family,
            parent_ids=list(genome.parents),
            species=genome.species,
            genome_json=genome.to_json(),
        )

    def _generate_example_candidate(
        self,
        idx: int,
        png_path: Path,
        *,
        used_examples: set[str],
        recent_titles: list[str],
        recent_seed_families: list[str] | None = None,
        holiday_mode: str = "",
    ) -> CandidateResult | None:
        holiday = resolve_holiday_mode(holiday_mode)
        holiday_examples = load_holiday_example_seeds(holiday_mode=holiday) if holiday else []
        all_examples = load_example_seeds()
        if holiday_examples and random.random() < 0.8:
            candidates = holiday_examples
        else:
            candidates = [*holiday_examples, *all_examples] if holiday_examples else all_examples
        if not candidates:
            return None

        recent_lower = {t.lower() for t in recent_titles}
        recent_families = {f.lower() for f in (recent_seed_families or [])}
        def _slug(title: str) -> str:
            return f"example:{re.sub(r'[^a-z0-9]+', '_', title.lower()).strip('_') or 'example'}"

        fresh = [
            ex
            for ex in candidates
            if ex[0] not in used_examples
            and ex[0].lower() not in recent_lower
            and _slug(ex[0]) not in recent_families
        ]
        if not fresh:
            fresh = [ex for ex in candidates if ex[0] not in used_examples]
        ex_title, ex_source = random.choice(fresh or candidates)
        used_examples.add(ex_title)

        source = ex_source.strip()
        if not re.search(r"(?im)^\s*setbg\b", source):
            source = f'setbg "#161822"\n{source}'
        if not source.endswith("\n"):
            source += "\n"

        self.logger.info("Candidate %d (example_direct: %s) zero-LLM render", idx, ex_title)
        res = self.runner.render(source, png_path, hide_turtle=True)
        passed, gate_reason = evaluate_pixel_gate(res, self.config)
        return CandidateResult(
            index=idx,
            mode="example_direct",
            seed_label=ex_title,
            source=source,
            render_result=res,
            passed_gate=passed,
            gate_reason=gate_reason,
            png_path=png_path if res.ok else None,
            seed_family=_slug(ex_title),
            parent_ids=[f"example:{ex_title}"],
        )

    def generate_and_render(
        self,
        output_path: Path,
        *,
        riff: bool | None = None,
        max_attempts: int = 3,
        candidates: int | None = None,
        genome_candidates: int | None = None,
        keep_candidates_dir: Path | None = None,
        judge_prompt_path: Path | None = None,
    ) -> DemoArtifact:
        num_candidates = max(1, candidates if candidates is not None else self.config.demo_candidates)
        if genome_candidates is not None:
            num_genome = max(0, min(num_candidates, genome_candidates))
        elif num_candidates >= 4:
            num_genome = min(max(0, self.config.demo_genome_candidates), num_candidates // 2)
        else:
            num_genome = 0

        holiday = resolve_holiday_mode(self.config.holiday_mode)
        num_examples = 0
        if num_candidates >= 6 and num_genome >= 2 and self.config.demo_example_candidates > 0:
            wanted_ex = self.config.demo_example_candidates + (1 if holiday and num_genome >= 4 else 0)
            num_examples = min(wanted_ex, num_genome - 1)
        num_species_slots = num_genome - num_examples

        recent = self.storage.recent_post_titles(8) if self.storage else []
        recent_families = self.storage.recent_post_seed_families(8) if self.storage else []
        favorites_context = self._format_favorites_context()
        used_themes: set[str] = set()
        used_examples: set[str] = set()
        used_seed_ids: set[int] = set()
        used_bot_ids: set[int] = set()
        used_species: set[str] = set()
        used_genome_ids: set[int] = set()

        def _run_in_dir(work_dir: Path) -> DemoArtifact:
            all_candidates: list[CandidateResult] = []
            inline_captions: dict[int, tuple[str, str]] = {}

            for idx in range(1, num_candidates + 1):
                png_path = work_dir / f"cand_{idx:02d}.png"
                if idx <= num_species_slots:
                    cand = self._generate_genome_candidate(
                        idx,
                        png_path,
                        used_species=used_species,
                        used_genome_ids=used_genome_ids,
                        holiday_mode=holiday,
                    )
                    inline_title, inline_commentary = "", ""
                elif idx <= num_genome:
                    ex_cand = self._generate_example_candidate(
                        idx,
                        png_path,
                        used_examples=used_examples,
                        recent_titles=recent,
                        recent_seed_families=recent_families,
                        holiday_mode=holiday,
                    )
                    if ex_cand is not None:
                        cand = ex_cand
                    else:
                        cand = self._generate_genome_candidate(
                            idx,
                            png_path,
                            used_species=used_species,
                            used_genome_ids=used_genome_ids,
                            holiday_mode=holiday,
                        )
                    inline_title, inline_commentary = "", ""
                else:
                    cand, inline_title, inline_commentary = self._generate_one_candidate(
                        idx,
                        png_path,
                        riff=riff,
                        max_attempts=max_attempts,
                        used_themes=used_themes,
                        used_examples=used_examples,
                        used_seed_ids=used_seed_ids,
                        used_bot_ids=used_bot_ids,
                        favorites_context=favorites_context,
                        holiday_mode=holiday,
                    )
                if cand.source:
                    (work_dir / f"cand_{idx:02d}.logo").write_text(
                        cand.source if cand.source.lstrip().startswith(";") else f"; {cand.mode}: {cand.seed_label}\n{cand.source}\n",
                        encoding="utf-8",
                    )
                inline_captions[idx] = (inline_title, inline_commentary)
                all_candidates.append(cand)

            survivors = [c for c in all_candidates if c.passed_gate and c.png_path and c.png_path.is_file()]
            if not survivors:
                reasons = "; ".join(f"#{c.index}: {c.gate_reason}" for c in all_candidates)
                raise RuntimeError(
                    f"Failed to generate a valid Logo demo across {num_candidates} candidate(s): {reasons}"
                )

            winner: CandidateResult | None = None
            title = ""
            commentary = ""

            if self.config.vision_model:
                rubric = load_judge_prompt(
                    self.config,
                    override_path=judge_prompt_path,
                    holiday_mode=holiday,
                )
                if recent:
                    rubric = f"{rubric}\n\nAvoid repeating recent titles: {', '.join(recent)}."
                judge_items = [
                    (
                        c.png_path,
                        (
                            f"{c.mode} ({c.seed_label}), ops={c.render_result.turtle_ops}, "
                            f"coverage={c.render_result.metrics.get('non_bg_ratio', '?')}, "
                            f"colors={c.render_result.metrics.get('unique_colors', '?')}"
                        ),
                    )
                    for c in survivors
                    if c.png_path is not None
                ]
                verdict = self.judge_images(judge_items, judge_prompt=rubric)
                for local_idx, cand in enumerate(survivors, start=1):
                    if local_idx in verdict["scores"]:
                        cand.judge_score, cand.judge_reason = verdict["scores"][local_idx]
                w_local = verdict["winner"]
                if w_local is not None:
                    cand = survivors[w_local - 1]
                    score = cand.judge_score if cand.judge_score is not None else self.config.demo_min_judge_score
                    if score >= self.config.demo_min_judge_score:
                        winner = cand
                        title = verdict["title"]
                        commentary = verdict["commentary"]
                        if self.storage is not None:
                            flagged = set(verdict.get("runners_up") or [])
                            for local_idx, r_cand in enumerate(survivors, start=1):
                                r_score = r_cand.judge_score or 0
                                if local_idx == w_local:
                                    # Keep winning genome DNA in seed_pool for future mutations/crossovers
                                    if r_cand.genome_json and score >= 7:
                                        self.storage.record_seed_candidate(
                                            title=title,
                                            source=r_cand.source,
                                            seed_label=r_cand.seed_label,
                                            judge_score=score,
                                            judge_reason=r_cand.judge_reason,
                                            species=r_cand.species,
                                            genome_json=r_cand.genome_json,
                                        )
                                    continue
                                if r_score >= 7 or (local_idx in flagged and r_score >= 6):
                                    self.storage.record_seed_candidate(
                                        title="",
                                        source=r_cand.source,
                                        seed_label=r_cand.seed_label,
                                        judge_score=r_score,
                                        judge_reason=r_cand.judge_reason,
                                        species=r_cand.species or "freeform",
                                        genome_json=r_cand.genome_json,
                                    )
                    else:
                        raise RuntimeError(
                            f"Best candidate scored {score}/{self.config.demo_min_judge_score} "
                            f"below minimum threshold ({cand.judge_reason})"
                        )
                else:
                    raise RuntimeError("Vision judge rejected all candidates (winner=null)")
            else:
                winner = max(survivors, key=lambda c: _heuristic_score(c.render_result))
                title, commentary = inline_captions.get(winner.index, ("", ""))
                if not title:
                    title, commentary = self._caption_from_code(winner.source)

            if output_path.suffix.lower() == ".png" and winner.png_path is not None:
                output_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(winner.png_path, output_path)
                final_res = RenderResult(
                    ok=True,
                    video_path=output_path,
                    duration_seconds=0.0,
                    turtle_ops=winner.render_result.turtle_ops,
                    frames=1,
                    blank=winner.render_result.blank,
                    seed=winner.render_result.seed,
                    metrics=winner.render_result.metrics,
                    text_output=winner.render_result.text_output,
                )
            else:
                replay_seed = winner.render_result.seed or None
                if replay_seed is not None:
                    final_res = self.runner.render(winner.source, output_path, seed=replay_seed)
                else:
                    final_res = self.runner.render(winner.source, output_path)
                if not final_res.ok:
                    raise RuntimeError(f"Winning candidate failed MP4 replay: {final_res.error}")

            summary = [
                {
                    "index": c.index,
                    "mode": c.mode,
                    "species": c.species,
                    "seed_label": c.seed_label,
                    "seed_family": c.seed_family,
                    "parent_ids": c.parent_ids,
                    "passed_gate": c.passed_gate,
                    "gate_reason": c.gate_reason,
                    "turtle_ops": c.render_result.turtle_ops,
                    "seed": c.render_result.seed,
                    "metrics": c.render_result.metrics,
                    "judge_score": c.judge_score,
                    "judge_reason": c.judge_reason,
                    "png_path": str(c.png_path) if c.png_path else None,
                }
                for c in all_candidates
            ]

            if keep_candidates_dir is not None:
                (work_dir / "tournament.json").write_text(
                    json.dumps(
                        {
                            "winner_index": winner.index,
                            "title": title,
                            "commentary": commentary,
                            "species": winner.species,
                            "seed_family": winner.seed_family,
                            "parent_ids": winner.parent_ids,
                            "output": str(output_path),
                            "candidates": summary,
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )

            return DemoArtifact(
                title=title or "Turtle Sketch",
                commentary=commentary,
                source=winner.source,
                render_result=final_res,
                riff_of=winner.riff_of,
                judge_score=winner.judge_score,
                judge_reason=winner.judge_reason,
                seed_family=winner.seed_family,
                parent_ids=winner.parent_ids,
                species=winner.species,
                candidates_summary=summary,
            )

        if keep_candidates_dir is not None:
            keep_candidates_dir.mkdir(parents=True, exist_ok=True)
            return _run_in_dir(keep_candidates_dir)

        with tempfile.TemporaryDirectory(prefix="logotron-tourney-") as td:
            return _run_in_dir(Path(td))
