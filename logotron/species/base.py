from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from string import Template
from typing import Any

SPECIES_DATA_DIR = Path(__file__).resolve().parent.parent / "species_data"
PROCS_DIR = SPECIES_DATA_DIR / "procs"
TEMPLATES_DIR = SPECIES_DATA_DIR / "templates"

CURATED_PALETTES: list[tuple[str, str, list[str]]] = [
    ("Deep Slate Neon", "#161822", ["cyan", "gold", "hotpink", "aquamarine"]),
    ("Woodblock Indigo", "#121926", ["tomato", "wheat", "lightseagreen", "skyblue"]),
    ("Desert Night", "#1c1614", ["sandybrown", "coral", "turquoise", "khaki"]),
    ("Mid-Century Pine", "#111d1a", ["orange", "palegreen", "plum", "lemonchiffon"]),
    ("Bauhaus Ink", "#18181f", ["crimson", "gold", "deepskyblue", "whitesmoke"]),
    ("Aubergine Dusk", "#1e141c", ["orchid", "springgreen", "peachpuff", "cyan"]),
]


def quote_color(color_name: str) -> str:
    return f'"{color_name}'


def _parse_logo_procs(text: str) -> dict[str, str]:
    procs: dict[str, str] = {}
    current_name: str | None = None
    current_lines: list[str] = []

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if current_name is None:
            if not stripped or stripped.startswith(";"):
                continue
            m = re.match(r"^to\s+([^\s:]+)", stripped, re.IGNORECASE)
            if m:
                current_name = m.group(1)
                current_lines = [raw_line.rstrip()]
        else:
            current_lines.append(raw_line.rstrip())
            if stripped.lower() == "end":
                procs[current_name] = "\n".join(current_lines)
                current_name = None
                current_lines = []
    return procs


@cache
def load_logo_procs() -> dict[str, str]:
    procs: dict[str, str] = {}
    if PROCS_DIR.is_dir():
        for path in sorted(PROCS_DIR.glob("*.logo")):
            procs.update(_parse_logo_procs(path.read_text(encoding="utf-8")))
    return procs


@cache
def _load_template(name: str) -> Template:
    return Template((TEMPLATES_DIR / name).read_text(encoding="utf-8").strip())


def render_template(name: str, **kwargs: Any) -> str:
    return _load_template(name).substitute(**kwargs)


LOGO_PROCS: dict[str, str] = load_logo_procs()


def _infer_proc_deps() -> dict[str, tuple[str, ...]]:
    all_names = set(LOGO_PROCS)
    deps: dict[str, tuple[str, ...]] = {}
    for name, body in LOGO_PROCS.items():
        body_text = "\n".join(body.splitlines()[1:])
        called = [
            other
            for other in sorted(all_names)
            if other != name and re.search(rf"(?<![\w.]){re.escape(other)}(?![\w.])", body_text)
        ]
        if called:
            deps[name] = tuple(called)
    return deps


PROC_DEPS: dict[str, tuple[str, ...]] = _infer_proc_deps()


def collect_deps(used: set[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()

    def _visit(name: str) -> None:
        if name in seen:
            return
        seen.add(name)
        for dep in PROC_DEPS.get(name, ()):
            _visit(dep)
        if name in LOGO_PROCS:
            ordered.append(name)

    for name in sorted(used):
        _visit(name)
    return ordered


@dataclass
class SpeciesGenome:
    species: str
    subtype: str
    palette_idx: int
    params: dict[str, Any] = field(default_factory=dict)
    parents: list[str] = field(default_factory=list)

    @property
    def seed_family(self) -> str:
        return f"{self.species}/{self.subtype}"

    @property
    def label(self) -> str:
        pal_name = CURATED_PALETTES[self.palette_idx % len(CURATED_PALETTES)][0]
        return f"{self.species}/{self.subtype} ({pal_name})"

    def to_json(self) -> str:
        return json.dumps(
            {
                "species": self.species,
                "subtype": self.subtype,
                "palette_idx": self.palette_idx,
                "params": self.params,
                "parents": self.parents,
            },
            sort_keys=True,
        )

    @classmethod
    def from_json(cls, raw: str) -> SpeciesGenome:
        data = json.loads(raw)
        return cls(
            species=str(data["species"]),
            subtype=str(data["subtype"]),
            palette_idx=int(data["palette_idx"]) % len(CURATED_PALETTES),
            params=dict(data.get("params") or {}),
            parents=[str(p) for p in (data.get("parents") or [])],
        )


class SpeciesHandler:
    name: str = ""

    def random(self, pal_idx: int, colors: list[str], rng: random.Random) -> SpeciesGenome:
        raise NotImplementedError

    def mutate(
        self,
        parent: SpeciesGenome,
        pal_idx: int,
        colors: list[str],
        parents: list[str],
        rng: random.Random,
    ) -> SpeciesGenome:
        raise NotImplementedError

    def crossover(
        self,
        a: SpeciesGenome,
        b: SpeciesGenome,
        pal_idx: int,
        colors: list[str],
        parents: list[str],
        rng: random.Random,
    ) -> SpeciesGenome | None:
        return None

    def compile(self, genome: SpeciesGenome, colors: list[str]) -> tuple[set[str], list[str]]:
        raise NotImplementedError
