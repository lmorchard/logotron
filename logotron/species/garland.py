from __future__ import annotations

import json
import random
import textwrap

from .base import SpeciesGenome, SpeciesHandler, quote_color

PROCS: dict[str, str] = {
    "gar.loop": textwrap.dedent(
        """\
        to gar.loop :cx :cy :r :cnt :sz :ps :col
          setpencolor :col setpensize :ps
          repeat :cnt [
            localmake "a (repcount * 360 / :cnt)
            pu setxy (:cx + :r * sin :a) (:cy + :r * cos :a) seth :a pd
            repeat 4 [fd :sz rt 90]
          ]
        end"""
    ),
    "gar.bauble": textwrap.dedent(
        """\
        to gar.bauble :cx :cy :r :petals :c1 :c2
          setpencolor "gold setpensize 2
          pu setxy :cx 230 pd setxy :cx (:cy + :r)
          pu setxy :cx :cy seth 0 setpencolor :c1 setpensize 3 pd arc 360 :r
          setpensize 1 arc 360 (:r - 8)
          stamp.rosette :cx :cy :petals 4 (:r * 0.36) 2 :c2
          stamp.bead :cx :cy (int (:r * 0.2)) 1 1 :c1
        end"""
    ),
}


class GarlandSpecies(SpeciesHandler):
    name = "garland"
    seasonal = "christmas"
    procs = PROCS

    def random(self, pal_idx: int, colors: list[str], rng: random.Random) -> SpeciesGenome:
        subtype = rng.choice(["wreath", "baubles"])
        if subtype == "baubles":
            nodes = [
                {
                    "cx": -185 + rng.randint(-15, 15),
                    "cy": rng.randint(-55, 45),
                    "r": rng.randint(58, 74),
                    "petals": rng.choice([8, 10, 12]),
                },
                {
                    "cx": rng.randint(-15, 15),
                    "cy": rng.randint(5, 75),
                    "r": rng.randint(72, 88),
                    "petals": rng.choice([10, 12, 16]),
                },
                {
                    "cx": 185 + rng.randint(-15, 15),
                    "cy": rng.randint(-55, 45),
                    "r": rng.randint(56, 72),
                    "petals": rng.choice([8, 10, 12]),
                },
            ]
            return SpeciesGenome(self.name, subtype, pal_idx, {"baubles": nodes})
        return SpeciesGenome(
            self.name,
            subtype,
            pal_idx,
            {
                "r": rng.randint(115, 138),
                "cnt": rng.choice([36, 48, 60]),
                "sz": rng.randint(28, 40),
                "berries": rng.choice([10, 12, 16]),
                "bow_w": rng.randint(42, 58),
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
        if parent.subtype == "baubles":
            for b in params.get("baubles", []):
                b["cy"] = max(-75, min(85, int(b["cy"]) + rng.randint(-18, 18)))
                b["r"] = max(48, min(92, int(b["r"]) + rng.randint(-8, 8)))
                b["petals"] = rng.choice([8, 10, 12, 16])
        else:
            params["r"] = max(100, min(148, int(params.get("r", 125)) + rng.randint(-10, 10)))
            params["sz"] = max(24, min(44, int(params.get("sz", 34)) + rng.randint(-4, 4)))
            params["berries"] = rng.choice([10, 12, 16])
        return SpeciesGenome(self.name, parent.subtype, pal_idx, params, parents)

    def compile(self, genome: SpeciesGenome, colors: list[str]) -> tuple[set[str], list[str]]:
        p = genome.params
        if genome.subtype == "baubles":
            festive = [("crimson", "gold"), ("springgreen", "crimson"), ("deepskyblue", "whitesmoke")]
            body: list[str] = []
            for idx, b in enumerate(p.get("baubles", [])):
                c1, c2 = festive[idx % len(festive)]
                body.append(
                    f"gar.bauble {int(b['cx'])} {int(b['cy'])} {int(b['r'])} {int(b['petals'])} {quote_color(c1)} {quote_color(c2)}"
                )
            return {"gar.bauble"}, body

        r = int(p.get("r", 126))
        cnt = int(p.get("cnt", 48))
        sz = int(p.get("sz", 34))
        berries = int(p.get("berries", 12))
        bw = int(p.get("bow_w", 50))
        cy = 14
        body = [
            f"gar.loop 0 {cy} {r} {cnt} {sz} 2 {quote_color('forestgreen')}",
            f"gar.loop 0 {cy} {r - 10} {cnt // 2} {sz - 6} 2 {quote_color('springgreen')}",
            f"pu setxy 0 {cy} seth 0 setpencolor {quote_color('gold')} setpensize 2 pd arc 360 {r - 16}",
            textwrap.dedent(
                f"""\
                repeat {berries} [
                  localmake "a (repcount * 360 / {berries})
                  stamp.bead ({r + 8} * sin :a) ({cy} + {r + 8} * cos :a) 7 1 1 "crimson
                ]"""
            ),
            f"setpencolor {quote_color('crimson')} pu setxy 0 {cy - r} pd filled {quote_color('crimson')} [setxy {-bw} {cy - r + 24} setxy {-bw - 8} {cy - r - 14} setxy 0 {cy - r} setxy {bw} {cy - r + 24} setxy {bw + 8} {cy - r - 14} setxy 0 {cy - r}]",
            f"stamp.bead 0 {cy - r} 10 1 1 {quote_color('gold')}",
            f"stamp.rosette -220 155 6 4 24 2 {quote_color('aquamarine')}",
            f"stamp.rosette 220 155 6 4 24 2 {quote_color('aquamarine')}",
        ]
        return {"gar.loop", "stamp.bead", "stamp.rosette"}, body
