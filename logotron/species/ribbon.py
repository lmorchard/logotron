from __future__ import annotations

import json
import random

from .base import SpeciesGenome, SpeciesHandler, render_template


class RibbonSpecies(SpeciesHandler):
    name = "ribbon"

    def random(self, pal_idx: int, colors: list[str], rng: random.Random) -> SpeciesGenome:
        fx = rng.choice([2, 3, 4])
        fy = rng.choice([3, 4, 5])
        if fx == fy:
            fy += 1
        return SpeciesGenome(
            self.name,
            f"lissajous_{fx}x{fy}",
            pal_idx,
            {
                "fx": fx,
                "fy": fy,
                "phase": rng.choice([30, 45, 60, 90]),
                "steps": rng.choice([72, 96]),
                "lag": rng.randint(8, 22),
                "node_every": rng.choice([6, 8]),
                "node_r": rng.randint(5, 9),
            },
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
        subtype = parent.subtype
        if rng.random() < 0.4:
            fx = rng.choice([2, 3, 4])
            fy = rng.choice([3, 4, 5])
            if fx == fy:
                fy += 1
            params["fx"], params["fy"] = fx, fy
            subtype = f"lissajous_{fx}x{fy}"
        params["phase"] = (int(params.get("phase", 45)) + rng.choice([-15, 15, 30])) % 180
        params["lag"] = max(6, min(26, int(params.get("lag", 14)) + rng.randint(-4, 4)))
        return SpeciesGenome(self.name, subtype, pal_idx, params, parents)

    def compile(self, genome: SpeciesGenome, colors: list[str]) -> tuple[set[str], list[str]]:
        phase = int(genome.params.get("phase", 45))
        rendered = render_template(
            "ribbon.logo.tmpl",
            fx=int(genome.params.get("fx", 3)),
            fy=int(genome.params.get("fy", 4)),
            phase=phase,
            phase2=phase + 25,
            steps=int(genome.params.get("steps", 96)),
            lag=int(genome.params.get("lag", 14)),
            node_every=int(genome.params.get("node_every", 6)),
            node_r=int(genome.params.get("node_r", 7)),
            c0=colors[0],
            c1=colors[1],
            c2=colors[2],
            c3=colors[3],
        )
        return {"ribbon.chords", "ribbon.lissajous"}, [rendered]
