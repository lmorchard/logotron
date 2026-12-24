from __future__ import annotations

import json
import random
import textwrap

from .base import SpeciesGenome, SpeciesHandler, quote_color

PROCS: dict[str, str] = {
    "eg.bough": textwrap.dedent(
        """\
        to eg.bough :cx :y :w :h :col
          setpencolor :col setpensize 2
          pu setxy :cx (:y + :h) pd
          filled :col [
            setxy (:cx + :w) :y
            setxy (:cx - :w) :y
            setxy :cx (:y + :h)
          ]
        end"""
    ),
    "eg.star": textwrap.dedent(
        """\
        to eg.star :cx :cy :r :col
          setpencolor :col setpensize 2
          pu setxy :cx (:cy + :r) seth 162 pd
          repeat 5 [fd (:r * 1.9) rt 144]
        end"""
    ),
    "eg.snow": textwrap.dedent(
        """\
        to eg.snow :n :seed :col
          (rerandom :seed)
          setpencolor :col setpensize 1
          repeat :n [
            localmake "x ((random 600) - 300)
            localmake "y ((random 410) - 205)
            pu setxy :x :y seth 0 pd arc 360 2
          ]
        end"""
    ),
    "eg.tree": textwrap.dedent(
        """\
        to eg.tree :cx :by :sc :tiers :c1 :c2
          localmake "tw (18 * :sc)
          setpencolor "saddlebrown pu setxy (:cx - :tw) (:by - 32) pd
          filled "saddlebrown [setxy (:cx + :tw) (:by - 32) setxy (:cx + :tw) :by setxy (:cx - :tw) :by setxy (:cx - :tw) (:by - 32)]
          localmake "yc :by
          repeat :tiers [
            localmake "t (repcount - 1)
            localmake "w ((125 - :t * 24) * :sc)
            localmake "h ((92 - :t * 10) * :sc)
            ifelse (modulo :t 2) = 0 [localmake "c :c1] [localmake "c :c2]
            eg.bough :cx :yc :w :h :c
            localmake "yc (:yc + :h * 0.62)
          ]
          eg.star :cx (:yc + 28 * :sc) (18 * :sc) "gold
        end"""
    ),
}

_HOLIDAY_PINES = ["forestgreen", "seagreen", "mediumseagreen", "springgreen"]
_ORNAMENT_COLS = ["crimson", "gold", "cyan", "hotpink", "whitesmoke"]


class EvergreenSpecies(SpeciesHandler):
    name = "evergreen"
    seasonal = "christmas"
    procs = PROCS

    def random(self, pal_idx: int, colors: list[str], rng: random.Random) -> SpeciesGenome:
        subtype = rng.choice(["tree", "forest"])
        if subtype == "forest":
            trees = [
                {"x": -185 + rng.randint(-15, 15), "y": -175, "scale": 0.56 + rng.uniform(-0.05, 0.06)},
                {"x": rng.randint(-20, 20), "y": -190, "scale": 0.92 + rng.uniform(-0.06, 0.06)},
                {"x": 185 + rng.randint(-15, 15), "y": -170, "scale": 0.62 + rng.uniform(-0.05, 0.06)},
            ]
            return SpeciesGenome(
                self.name,
                subtype,
                pal_idx,
                {
                    "trees": trees,
                    "tiers": rng.choice([3, 4]),
                    "snow_count": rng.randint(18, 28),
                    "seed": rng.randint(1, 99999),
                    "star_x": rng.choice([-220, 220]),
                    "star_y": rng.randint(145, 180),
                },
            )
        tiers = rng.choice([4, 5])
        base_w = rng.randint(140, 175)
        ornaments = [
            {
                "x": rng.choice([-1, 1]) * rng.randint(16, max(24, base_w - idx * 24)),
                "y": -135 + idx * 62 + rng.randint(-8, 8),
                "r": rng.randint(6, 9),
                "col_idx": idx,
            }
            for idx in range(tiers)
        ]
        return SpeciesGenome(
            self.name,
            subtype,
            pal_idx,
            {
                "tiers": tiers,
                "base_w": base_w,
                "snow_count": rng.randint(16, 26),
                "seed": rng.randint(1, 99999),
                "star_r": rng.randint(18, 25),
                "ornaments": ornaments,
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
        params["seed"] = rng.randint(1, 99999)
        params["snow_count"] = max(12, min(32, int(params.get("snow_count", 20)) + rng.randint(-4, 4)))
        if parent.subtype == "forest":
            for tree in params.get("trees", []):
                tree["scale"] = round(max(0.45, min(1.05, float(tree["scale"]) + rng.uniform(-0.08, 0.08))), 2)
        else:
            params["base_w"] = max(120, min(185, int(params.get("base_w", 155)) + rng.randint(-12, 12)))
            for orn in params.get("ornaments", []):
                orn["r"] = max(5, min(11, int(orn.get("r", 8)) + rng.choice([-1, 0, 1])))
        return SpeciesGenome(self.name, parent.subtype, pal_idx, params, parents)

    def compile(self, genome: SpeciesGenome, colors: list[str]) -> tuple[set[str], list[str]]:
        p = genome.params
        used: set[str] = {"eg.bough", "eg.star", "eg.snow"}
        body: list[str] = [
            f"eg.snow {int(p.get('snow_count', 20))} {int(p.get('seed', 42))} {quote_color('whitesmoke')}"
        ]
        if genome.subtype == "forest":
            tiers = int(p.get("tiers", 4))
            used = {"eg.tree", "eg.snow"}
            for idx, tr in enumerate(p.get("trees", [])):
                c1 = _HOLIDAY_PINES[idx % len(_HOLIDAY_PINES)]
                c2 = _HOLIDAY_PINES[(idx + 1) % len(_HOLIDAY_PINES)]
                body.append(
                    f"eg.tree {int(tr['x'])} {int(tr['y'])} {float(tr['scale']):.2f} {tiers} {quote_color(c1)} {quote_color(c2)}"
                )
            body.append(f"eg.star {int(p.get('star_x', 220))} {int(p.get('star_y', 165))} 22 {quote_color(colors[1])}")
        else:
            tiers = int(p.get("tiers", 4))
            bw = int(p.get("base_w", 155))
            body.append(
                f"setpencolor {quote_color('saddlebrown')} pu setxy -22 -205 pd "
                f"filled {quote_color('saddlebrown')} [setxy 22 -205 setxy 22 -155 setxy -22 -155 setxy -22 -205]"
            )
            y_cur = -155
            for t in range(tiers):
                w = max(38, bw - t * (bw // (tiers + 1)))
                h = max(65, 118 - t * 11)
                body.append(f"eg.bough 0 {y_cur} {w} {h} {quote_color(_HOLIDAY_PINES[t % len(_HOLIDAY_PINES)])}")
                y_cur += round(h * 0.65)
            body.append(f"eg.star 0 {y_cur + 24} {int(p.get('star_r', 22))} {quote_color('gold')}")
            used.add("stamp.bead")
            for orn in p.get("ornaments", [])[:5]:
                col = _ORNAMENT_COLS[int(orn.get("col_idx", 0)) % len(_ORNAMENT_COLS)]
                body.append(f"stamp.bead {int(orn['x'])} {int(orn['y'])} {int(orn['r'])} 1 1 {quote_color(col)}")
        return used, body
