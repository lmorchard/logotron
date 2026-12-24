from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass, field
from typing import Any, ClassVar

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


def infer_proc_deps(procs: dict[str, str]) -> dict[str, tuple[str, ...]]:
    all_names = set(procs)
    deps: dict[str, tuple[str, ...]] = {}
    for name, body in procs.items():
        body_text = "\n".join(body.splitlines()[1:])
        called = [
            other
            for other in sorted(all_names)
            if other != name and re.search(rf"(?<![\w.]){re.escape(other)}(?![\w.])", body_text)
        ]
        if called:
            deps[name] = tuple(called)
    return deps


def collect_deps(
    used: set[str],
    procs: dict[str, str],
    deps: dict[str, tuple[str, ...]],
) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()

    def _visit(name: str) -> None:
        if name in seen:
            return
        seen.add(name)
        for dep in deps.get(name, ()):
            _visit(dep)
        if name in procs:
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
    name: ClassVar[str] = ""
    seasonal: ClassVar[str] = ""
    procs: ClassVar[dict[str, str]] = {}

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
