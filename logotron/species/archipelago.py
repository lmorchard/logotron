from __future__ import annotations

import json
import random
import textwrap
from collections.abc import Callable
from typing import Any

from .base import SpeciesGenome, SpeciesHandler, quote_color

PROCS: dict[str, str] = {
    "_arch.ring": textwrap.dedent(
        """\
        to _arch.ring :x :y :r :ps :c
          pu setxy :x :y seth 0 pd setpensize :ps setpencolor :c arc 360 :r
        end"""
    ),
}

_COLONY_PRESETS = [
    [(-90, 25, 92, "rosette"), (165, 115, 58, "rosette"), (180, -105, 64, "fern"), (-220, -125, 48, "rosette")],
    [(-155, 65, 86, "rosette"), (155, -55, 80, "rosette"), (35, 130, 52, "fern"), (-35, -135, 52, "fern")],
    [(0, 20, 96, "rosette"), (-215, 95, 56, "fern"), (215, 95, 56, "fern"), (0, -145, 52, "rosette")],
]


def _emit_fern_colony(node: dict[str, Any], color: str) -> tuple[str, str]:
    cx, cy = int(node["cx"]), int(node["cy"])
    line = (
        f"stamp.fern {cx} {cy - 22} 12 5 {int(node.get('fern_len', 22))} "
        f"{int(node.get('fern_ang', 25))} 2 {quote_color(color)}"
    )
    return "stamp.fern", line


def _emit_rosette_colony(node: dict[str, Any], color: str) -> tuple[str, str]:
    cx, cy, r = int(node["cx"]), int(node["cy"]), int(node["r"])
    line = (
        f"stamp.rosette {cx} {cy} {int(node.get('petals', 8))} {int(node.get('sides', 5))} "
        f"{int(r * 0.65)} 2 {quote_color(color)}"
    )
    return "stamp.rosette", line


COLONY_EMITTERS: dict[str, Callable[[dict[str, Any], str], tuple[str, str]]] = {
    "fern": _emit_fern_colony,
    "rosette": _emit_rosette_colony,
}


class ArchipelagoSpecies(SpeciesHandler):
    name = "archipelago"
    procs = PROCS

    def random(self, pal_idx: int, colors: list[str], rng: random.Random) -> SpeciesGenome:
        nodes = [
            {
                "cx": ax + rng.randint(-18, 18),
                "cy": ay + rng.randint(-14, 14),
                "r": r,
                "kind": kind,
                "petals": rng.randint(6, 11),
                "sides": rng.randint(4, 6),
                "fern_ang": rng.randint(20, 30),
                "fern_len": rng.randint(19, 26),
            }
            for ax, ay, r, kind in rng.choice(_COLONY_PRESETS)
        ]
        return SpeciesGenome(
            self.name,
            "constellation",
            pal_idx,
            {"nodes": nodes, "ring_double": rng.choice([0, 1])},
        )

    def mutate(
        self,
        parent: SpeciesGenome,
        pal_idx: int,
        colors: list[str],
        parents: list[str],
        rng: random.Random,
    ) -> SpeciesGenome:
        params = json.loads(json.dumps(parent.params))
        for node in params.get("nodes", []):
            node["cx"] = max(-250, min(250, int(node["cx"]) + rng.randint(-20, 20)))
            node["cy"] = max(-170, min(170, int(node["cy"]) + rng.randint(-16, 16)))
            node["petals"] = max(5, min(12, int(node.get("petals", 8)) + rng.choice([-1, 0, 1])))
            if rng.random() < 0.25:
                node["kind"] = "fern" if node.get("kind") != "fern" else "rosette"
        return SpeciesGenome(self.name, parent.subtype, pal_idx, params, parents)

    def crossover(
        self,
        a: SpeciesGenome,
        b: SpeciesGenome,
        pal_idx: int,
        colors: list[str],
        parents: list[str],
        rng: random.Random,
    ) -> SpeciesGenome | None:
        na = json.loads(json.dumps(a.params.get("nodes", [])))
        nb = json.loads(json.dumps(b.params.get("nodes", [])))
        half = max(1, len(na) // 2)
        nodes = na[:half] + nb[half:]
        if not nodes:
            return None
        return SpeciesGenome(
            self.name,
            a.subtype,
            pal_idx,
            {"nodes": nodes, "ring_double": b.params.get("ring_double", 0)},
            parents,
        )

    def compile(self, genome: SpeciesGenome, colors: list[str]) -> tuple[set[str], list[str]]:
        used: set[str] = {"_arch.ring"}
        body: list[str] = []
        nodes = genome.params.get("nodes", [])
        dbl = int(genome.params.get("ring_double", 0))
        if nodes:
            first = nodes[0]
            pts = " ".join(f"setxy {int(n['cx'])} {int(n['cy'])}" for n in [*nodes[1:], first])
            body.append(f"setpencolor {quote_color(colors[-1])} setpensize 1")
            body.append(f"pu setxy {int(first['cx'])} {int(first['cy'])} pd {pts}")
        for t_idx, node in enumerate(nodes, start=1):
            cx, cy, r = int(node["cx"]), int(node["cy"]), int(node["r"])
            c_main = colors[(t_idx - 1) % len(colors)]
            c_ring = colors[t_idx % len(colors)]
            body.append(f"setturtle {t_idx}")
            emitter = COLONY_EMITTERS.get(str(node.get("kind", "rosette")), _emit_rosette_colony)
            proc_name, call = emitter(node, c_main)
            used.add(proc_name)
            body.append(call)
            body.append(f"_arch.ring {cx} {cy} {r} 1 {quote_color(c_ring)}")
            if dbl:
                body.append(f"_arch.ring {cx} {cy} {r + 9} 1 {quote_color(c_main)}")
            body.append("ht")
        return used, body
