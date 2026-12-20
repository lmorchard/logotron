from __future__ import annotations

import json
import random

from .base import SpeciesGenome, SpeciesHandler, quote_color, render_template


class TotemSpecies(SpeciesHandler):
    name = "totem"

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
        tier_lines: list[str] = []
        for idx, tier in enumerate(genome.params.get("tiers", [])):
            col = colors[idx % len(colors)]
            bead_col = colors[(idx + 1) % len(colors)]
            tier_lines.append(f"totem.wing {int(tier['y'])} {int(tier['span'])} {int(tier['h'])} 2 {quote_color(col)}")
            tier_lines.append(
                f"stamp.bead 0 {int(tier['y']) + 20} {int(tier['bead_r'])} {idx % 2} 2 {quote_color(bead_col)}"
            )
        tilt = int(genome.params.get("fern_tilt", 18))
        rendered = render_template(
            "totem.logo.tmpl",
            c_axis=colors[-1],
            tier_calls="\n".join(tier_lines),
            tilt=tilt,
            neg_tilt=-tilt,
            flen=int(genome.params.get("fern_len", 26)),
            fang=int(genome.params.get("fern_ang", 24)),
            c_fern=colors[1],
        )
        return {"totem.wing", "stamp.bead", "stamp.fern"}, [rendered]
