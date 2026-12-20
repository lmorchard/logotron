from __future__ import annotations

import json
import random
import textwrap

from .base import SpeciesGenome, SpeciesHandler, quote_color

PROCS: dict[str, str] = {
    "ribbon.lissajous": textwrap.dedent(
        """\
        to ribbon.lissajous :ax :ay :fx :fy :phase :steps :node_every :node_r :ps_line :col_line :col_node
          repeat (:steps + 1) [
            localmake "i (repcount - 1)
            localmake "t (:i * 360 / :steps)
            localmake "x (:ax * sin (:fx * :t + :phase))
            localmake "y (:ay * sin (:fy * :t))
            ifelse :i = 0 [
              pu setxy :x :y pd
            ] [
              setpencolor :col_line
              setpensize :ps_line
              setxy :x :y
              localmake "m modulo :i :node_every
              if :m = 0 [
                stamp.bead :x :y :node_r 0 1 :col_node
                pu setxy :x :y pd
              ]
            ]
          ]
        end"""
    ),
    "ribbon.chords": textwrap.dedent(
        """\
        to ribbon.chords :ax :ay :fx :fy :phase :steps :lag :ps :col
          setpencolor :col
          setpensize :ps
          repeat :steps [
            localmake "i (repcount - 1)
            localmake "t1 (:i * 360 / :steps)
            localmake "t2 ((:i + :lag) * 360 / :steps)
            localmake "x1 (:ax * sin (:fx * :t1 + :phase))
            localmake "y1 (:ay * sin (:fy * :t1))
            localmake "x2 (:ax * sin (:fx * :t2 + :phase))
            localmake "y2 (:ay * sin (:fy * :t2))
            pu setxy :x1 :y1 pd
            setxy :x2 :y2
          ]
        end"""
    ),
}


class RibbonSpecies(SpeciesHandler):
    name = "ribbon"
    procs = PROCS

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
        fx = int(genome.params.get("fx", 3))
        fy = int(genome.params.get("fy", 4))
        phase = int(genome.params.get("phase", 45))
        steps = int(genome.params.get("steps", 96))
        lag = int(genome.params.get("lag", 14))
        node_every = int(genome.params.get("node_every", 6))
        node_r = int(genome.params.get("node_r", 7))
        body = [
            f"ribbon.chords 310 215 {fx} {fy} {phase} {steps} {lag} 1 {quote_color(colors[2])}",
            f"ribbon.lissajous 310 215 {fx} {fy} {phase} {steps} {node_every} {node_r} 2 {quote_color(colors[0])} {quote_color(colors[1])}",
            f"ribbon.lissajous 240 165 {fx} {fy} {phase + 25} 72 8 5 1 {quote_color(colors[3])} {quote_color(colors[0])}",
        ]
        return {"ribbon.chords", "ribbon.lissajous"}, body
