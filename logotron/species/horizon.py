from __future__ import annotations

import json
import random

from .base import SpeciesGenome, SpeciesHandler, quote_color, render_template


class HorizonSpecies(SpeciesHandler):
    name = "horizon"

    def random(self, pal_idx: int, colors: list[str], rng: random.Random) -> SpeciesGenome:
        ferns = [
            {"x": fx, "hdg": rng.randint(-14, 14), "len": rng.randint(22, 32), "ang": rng.randint(20, 28)}
            for fx in (-235, 0, 235)
        ]
        return SpeciesGenome(
            self.name,
            "waves",
            pal_idx,
            {
                "num_waves": rng.randint(6, 9),
                "freq": rng.randint(9, 18),
                "amp": rng.randint(18, 38),
                "phase_step": rng.randint(22, 48),
                "moon_x": rng.choice([-190, 185]),
                "moon_y": rng.randint(120, 170),
                "moon_petals": rng.randint(7, 12),
                "moon_sides": rng.randint(4, 6),
                "ferns": ferns,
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
        params["num_waves"] = max(5, min(10, int(params.get("num_waves", 7)) + rng.choice([-1, 0, 1])))
        params["freq"] = max(7, min(22, int(params.get("freq", 12)) + rng.choice([-2, 0, 2])))
        params["amp"] = max(14, min(44, int(params.get("amp", 26)) + rng.randint(-6, 6)))
        if rng.random() < 0.4:
            params["moon_x"] = -int(params.get("moon_x", 185))
        return SpeciesGenome(self.name, parent.subtype, pal_idx, params, parents)

    def compile(self, genome: SpeciesGenome, colors: list[str]) -> tuple[set[str], list[str]]:
        fern_calls = "\n".join(
            f"stamp.fern {int(f['x'])} -230 {int(f['hdg'])} 5 {int(f['len'])} {int(f['ang'])} 2 {quote_color(colors[2])}"
            for f in genome.params.get("ferns", [])
        )
        rendered = render_template(
            "horizon.logo.tmpl",
            num_waves=int(genome.params.get("num_waves", 7)),
            amp=int(genome.params.get("amp", 26)),
            freq=int(genome.params.get("freq", 12)),
            phase_step=int(genome.params.get("phase_step", 32)),
            pal_words=" ".join(colors[:4]),
            mx=int(genome.params.get("moon_x", 185)),
            my=int(genome.params.get("moon_y", 145)),
            moon_petals=int(genome.params.get("moon_petals", 9)),
            moon_sides=int(genome.params.get("moon_sides", 5)),
            c1=colors[1],
            c_ring=colors[-1],
            fern_calls=fern_calls,
        )
        return {"wave.band", "stamp.rosette", "stamp.fern"}, [rendered]
