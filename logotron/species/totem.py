from __future__ import annotations

import json
import random
import textwrap

from .base import SpeciesGenome, SpeciesHandler, quote_color

PROCS: dict[str, str] = {
    "totem.wing": textwrap.dedent(
        """\
        to totem.wing :y :span :h :ps :col
          setpencolor :col
          setpensize :ps
          pu setxy 0 :y pd
          setxy :span (:y + :h)
          setxy (:span * 0.65) (:y + :h * 1.45)
          setxy 0 (:y + :h * 0.55)
          setxy (0 - :span * 0.65) (:y + :h * 1.45)
          setxy (0 - :span) (:y + :h)
          setxy 0 :y
        end"""
    ),
}


class TotemSpecies(SpeciesHandler):
    name = "totem"
    procs = PROCS

    def random(self, pal_idx: int, colors: list[str], rng: random.Random) -> SpeciesGenome:
        tiers = [
            {"y": y, "span": span + rng.randint(-20, 22), "h": h, "bead_r": rng.randint(12, 22)}
            for y, span, h in [(-175, 165, 55), (-85, 210, 60), (15, 145, 52), (105, 185, 50)]
        ]
        return SpeciesGenome(
            self.name,
            "bilateral",
            pal_idx,
            {
                "tiers": tiers,
                "fern_tilt": rng.randint(14, 24),
                "fern_len": rng.randint(22, 30),
                "fern_ang": rng.randint(20, 28),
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
        for tier in params.get("tiers", []):
            tier["span"] = max(100, min(250, int(tier["span"]) + rng.randint(-22, 22)))
            tier["bead_r"] = max(10, min(26, int(tier["bead_r"]) + rng.randint(-3, 3)))
        return SpeciesGenome(self.name, parent.subtype, pal_idx, params, parents)

    def compile(self, genome: SpeciesGenome, colors: list[str]) -> tuple[set[str], list[str]]:
        body: list[str] = [f"setpencolor {quote_color(colors[-1])} setpensize 1 pu setxy 0 -240 pd setxy 0 240"]
        for idx, tier in enumerate(genome.params.get("tiers", [])):
            col = colors[idx % len(colors)]
            bead_col = colors[(idx + 1) % len(colors)]
            body.append(f"totem.wing {int(tier['y'])} {int(tier['span'])} {int(tier['h'])} 2 {quote_color(col)}")
            body.append(
                f"stamp.bead 0 {int(tier['y']) + 20} {int(tier['bead_r'])} {idx % 2} 2 {quote_color(bead_col)}"
            )
        tilt = int(genome.params.get("fern_tilt", 18))
        flen = int(genome.params.get("fern_len", 26))
        fang = int(genome.params.get("fern_ang", 24))
        body.append(f"stamp.fern -210 -210 {tilt} 5 {flen} {fang} 2 {quote_color(colors[1])}")
        body.append(f"stamp.fern 210 -210 {-tilt} 5 {flen} {fang} 2 {quote_color(colors[1])}")
        return {"totem.wing", "stamp.bead", "stamp.fern"}, body
