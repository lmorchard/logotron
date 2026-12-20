from __future__ import annotations

import json
import random
import textwrap

from .base import SpeciesGenome, SpeciesHandler, quote_color

PROCS: dict[str, str] = {
    "wave.band": textwrap.dedent(
        """\
        to wave.band :y0 :amp :freq :phase :steps :ps :col
          setpencolor :col
          setpensize :ps
          localmake "dx (680 / :steps)
          repeat (:steps + 1) [
            localmake "i (repcount - 1)
            localmake "x (-340 + :i * :dx)
            localmake "y (:y0 + :amp * sin (:i * :freq + :phase))
            ifelse :i = 0 [pu setxy :x :y pd] [setxy :x :y]
          ]
        end"""
    ),
}


class HorizonSpecies(SpeciesHandler):
    name = "horizon"
    procs = PROCS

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
        num_waves = int(genome.params.get("num_waves", 7))
        amp = int(genome.params.get("amp", 26))
        freq = int(genome.params.get("freq", 12))
        phase_step = int(genome.params.get("phase_step", 32))
        pal_words = " ".join(colors[:4])
        mx = int(genome.params.get("moon_x", 185))
        my = int(genome.params.get("moon_y", 145))
        moon_petals = int(genome.params.get("moon_petals", 9))
        moon_sides = int(genome.params.get("moon_sides", 5))
        body = [
            textwrap.dedent(
                f"""\
                repeat {num_waves} [
                  localmake "w (repcount - 1)
                  localmake "m modulo :w 2
                  localmake "ps 1
                  if :m = 0 [localmake "ps 2]
                  localmake "c item (1 + modulo :w 4) [{pal_words}]
                  wave.band (-190 + :w * 38) {amp} {freq} (:w * {phase_step}) 48 :ps :c
                ]"""
            ),
            f"stamp.rosette {mx} {my} {moon_petals} {moon_sides} 46 2 {quote_color(colors[1])}",
            f"pu setxy {mx} {my} seth 0 pd setpensize 1 setpencolor {quote_color(colors[-1])} arc 360 58",
        ]
        for f in genome.params.get("ferns", []):
            body.append(
                f"stamp.fern {int(f['x'])} -230 {int(f['hdg'])} 5 {int(f['len'])} {int(f['ang'])} 2 {quote_color(colors[2])}"
            )
        return {"wave.band", "stamp.rosette", "stamp.fern"}, body
