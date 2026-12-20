from __future__ import annotations

import json
import random
import textwrap
from dataclasses import dataclass
from typing import Any

from .base import SpeciesGenome, SpeciesHandler, quote_color

PROCS: dict[str, str] = {
    "tile.truchet": textwrap.dedent(
        """\
        to tile.truchet :cx :cy :s :orient :ps :col1 :col2
          localmake "h (:s * 0.5)
          localmake "r (:s * 0.5)
          setpensize :ps
          ifelse :orient = 0 [
            setpencolor :col1
            pu setxy (:cx - :h) (:cy + :h) seth 90 pd
            arc 90 :r
            setpencolor :col2
            pu setxy (:cx + :h) (:cy - :h) seth 270 pd
            arc 90 :r
          ] [
            setpencolor :col1
            pu setxy (:cx + :h) (:cy + :h) seth 180 pd
            arc 90 :r
            setpencolor :col2
            pu setxy (:cx - :h) (:cy - :h) seth 0 pd
            arc 90 :r
          ]
        end"""
    ),
    "tile.cross_diag": textwrap.dedent(
        """\
        to tile.cross_diag :cx :cy :s :orient :ps :col1 :col2
          localmake "h (:s * 0.46)
          setpensize :ps
          ifelse :orient = 0 [
            setpencolor :col1
            pu setxy (:cx - :h) (:cy - :h) pd setxy (:cx + :h) (:cy + :h)
            setpencolor :col2
            pu setxy (:cx - :h) (:cy + :h) pd setxy (:cx + :h) (:cy + :h)
          ] [
            setpencolor :col1
            pu setxy (:cx - :h) (:cy + :h) pd setxy (:cx + :h) (:cy - :h)
            setpencolor :col2
            pu setxy (:cx - :h) (:cy - :h) pd setxy (:cx - :h) (:cy + :h)
          ]
        end"""
    ),
    "tile.diamond": textwrap.dedent(
        """\
        to tile.diamond :cx :cy :s :rot :ps :col1 :col2
          localmake "h (:s * 0.42)
          setpensize :ps
          setpencolor :col1
          pu setxy :cx (:cy + :h) pd
          setxy (:cx + :h) :cy
          setxy :cx (:cy - :h)
          setxy (:cx - :h) :cy
          setxy :cx (:cy + :h)
          if :rot > 0 [
            setpencolor :col2
            localmake "m (:h * 0.45)
            pu setxy (:cx - :m) (:cy - :m) pd
            setxy (:cx + :m) (:cy - :m)
            setxy (:cx + :m) (:cy + :m)
            setxy (:cx - :m) (:cy + :m)
            setxy (:cx - :m) (:cy - :m)
          ]
        end"""
    ),
    "tile.isocube": textwrap.dedent(
        """\
        to tile.isocube :cx :cy :r :ps :c1 :c2 :c3
          setpensize :ps
          localmake "dx (:r * 0.866)
          localmake "dy (:r * 0.5)
          setpencolor :c1
          filled :c1 [
            pu setxy :cx (:cy + :r) pd
            setxy (:cx + :dx) (:cy + :dy)
            setxy :cx :cy
            setxy (:cx - :dx) (:cy + :dy)
            setxy :cx (:cy + :r)
          ]
          setpencolor :c2
          pu setxy :cx :cy pd
          setxy (:cx - :dx) (:cy + :dy)
          setxy (:cx - :dx) (:cy - :dy)
          setxy :cx (:cy - :r)
          setxy :cx :cy
          setpencolor :c3
          pu setxy :cx :cy pd
          setxy (:cx + :dx) (:cy + :dy)
          setxy (:cx + :dx) (:cy - :dy)
          setxy :cx (:cy - :r)
          setxy :cx :cy
        end"""
    ),
    "lattice.isocubes": textwrap.dedent(
        """\
        to lattice.isocubes :rad :gap :c1 :c2 :c3
          localmake "dx (:rad * 0.866)
          localmake "dy (:rad * 1.5)
          repeat 5 [
            localmake "r (repcount - 1)
            localmake "off 0
            localmake "rm modulo :r 2
            if :rm > 0 [localmake "off :dx]
            repeat 7 [
              localmake "c (repcount - 4)
              localmake "cx (:c * 2 * :dx + :off)
              localmake "cy ((:r - 2) * :dy)
              if (abs :cx) <= 310 [
                if (abs :cy) <= 220 [
                  if (random 100) >= :gap [
                    tile.isocube :cx :cy :rad 2 :c1 :c2 :c3
                  ]
                ]
              ]
            ]
          ]
        end"""
    ),
}


@dataclass(frozen=True)
class _LatticeSubtype:
    def random_params(self, rng: random.Random) -> dict[str, Any]:
        raise NotImplementedError

    def mutate(self, subtype: str, params: dict[str, Any], rng: random.Random) -> tuple[str, dict[str, Any]]:
        raise NotImplementedError

    def compile(self, subtype: str, params: dict[str, Any], colors: list[str]) -> tuple[set[str], list[str]]:
        raise NotImplementedError


@dataclass(frozen=True)
class _IsocubesSubtype(_LatticeSubtype):
    def random_params(self, rng: random.Random) -> dict[str, Any]:
        return {
            "rad": rng.choice([32, 38, 44]),
            "gap_prob": round(rng.uniform(0.12, 0.28), 2),
            "seed": rng.randint(1, 99999),
        }

    def mutate(self, subtype: str, params: dict[str, Any], rng: random.Random) -> tuple[str, dict[str, Any]]:
        if rng.random() < 0.35:
            params["rad"] = max(28, min(48, int(params.get("rad", 38)) + rng.choice([-6, 6])))
            params["gap_prob"] = round(
                max(0.05, min(0.35, float(params.get("gap_prob", 0.18)) + rng.uniform(-0.08, 0.08))),
                2,
            )
        params["seed"] = rng.randint(1, 99999)
        return subtype, params

    def compile(self, subtype: str, params: dict[str, Any], colors: list[str]) -> tuple[set[str], list[str]]:
        rad = int(params.get("rad", 38))
        gap_pct = round(float(params.get("gap_prob", 0.18)) * 100)
        seed = int(params.get("seed", 42))
        body = [
            f"(rerandom {seed})",
            f"lattice.isocubes {rad} {gap_pct} {quote_color(colors[0])} {quote_color(colors[1])} {quote_color(colors[2])}",
        ]
        return {"lattice.isocubes"}, body


@dataclass(frozen=True)
class _GridTileSubtype(_LatticeSubtype):
    proc_name: str

    def random_params(self, rng: random.Random) -> dict[str, Any]:
        return {
            "cell": rng.choice([56, 68, 80]),
            "ps": rng.choice([2, 3]),
            "checker_bias": round(rng.uniform(0.25, 0.85), 2),
            "seed": rng.randint(1, 99999),
        }

    def mutate(self, subtype: str, params: dict[str, Any], rng: random.Random) -> tuple[str, dict[str, Any]]:
        if rng.random() < 0.35:
            subtype = rng.choice(["diamond", "truchet", "cross_diag"])
            params["cell"] = rng.choice([56, 68, 80])
        params["seed"] = rng.randint(1, 99999)
        if "checker_bias" in params:
            params["checker_bias"] = round(
                max(0.1, min(0.95, float(params["checker_bias"]) + rng.uniform(-0.2, 0.2))),
                2,
            )
        return subtype, params

    def compile(self, subtype: str, params: dict[str, Any], colors: list[str]) -> tuple[set[str], list[str]]:
        cell = int(params.get("cell", 68))
        ps = int(params.get("ps", 2))
        bias_pct = round(float(params.get("checker_bias", 0.4)) * 100)
        seed = int(params.get("seed", 42))
        cols = max(5, 640 // cell)
        rows = max(4, 440 // cell)
        proc = self.proc_name if self.proc_name in PROCS else "tile.diamond"
        fx = (cols * cell) / 2 + 10
        fy = (rows * cell) / 2 + 10
        pal_words = " ".join(colors[:4])
        body = [
            textwrap.dedent(
                f"""\
                to lattice.grid :cols :rows :cell :ps :bias :pal
                  localmake "x0 (0 - (:cols - 1) * :cell / 2)
                  localmake "y0 (0 - (:rows - 1) * :cell / 2)
                  repeat :rows [
                    localmake "r (repcount - 1)
                    repeat :cols [
                      localmake "c (repcount - 1)
                      localmake "cx (:x0 + :c * :cell)
                      localmake "cy (:y0 + :r * :cell)
                      localmake "orient modulo (:r + :c) 2
                      if (random 100) >= :bias [localmake "orient random 2]
                      localmake "i1 (1 + modulo (:r + :c) 4)
                      localmake "i2 (1 + modulo (:r + :c + 1) 4)
                      {proc} :cx :cy :cell :orient :ps (item :i1 :pal) (item :i2 :pal)
                    ]
                  ]
                end"""
            ),
            f"(rerandom {seed})",
            f"setpencolor {quote_color(colors[-1])} setpensize 1",
            (
                f"pu setxy {-fx:.1f} {-fy:.1f} pd setxy {fx:.1f} {-fy:.1f} "
                f"setxy {fx:.1f} {fy:.1f} setxy {-fx:.1f} {fy:.1f} setxy {-fx:.1f} {-fy:.1f}"
            ),
            f"lattice.grid {cols} {rows} {cell} {ps} {bias_pct} [{pal_words}]",
        ]
        return {proc}, body


_DEFAULT_GRID_SUBTYPE = _GridTileSubtype("tile.diamond")

LATTICE_SUBTYPES: dict[str, _LatticeSubtype] = {
    "isocubes": _IsocubesSubtype(),
    "diamond": _GridTileSubtype("tile.diamond"),
    "truchet": _GridTileSubtype("tile.truchet"),
    "cross_diag": _GridTileSubtype("tile.cross_diag"),
}


class LatticeSpecies(SpeciesHandler):
    name = "lattice"
    procs = PROCS

    def random(self, pal_idx: int, colors: list[str], rng: random.Random) -> SpeciesGenome:
        subtype = rng.choice(tuple(LATTICE_SUBTYPES))
        params = LATTICE_SUBTYPES[subtype].random_params(rng)
        return SpeciesGenome(self.name, subtype, pal_idx, params)

    def mutate(
        self,
        parent: SpeciesGenome,
        pal_idx: int,
        colors: list[str],
        parents: list[str],
        rng: random.Random,
    ) -> SpeciesGenome:
        params = json.loads(json.dumps(parent.params))
        handler = LATTICE_SUBTYPES.get(parent.subtype, _DEFAULT_GRID_SUBTYPE)
        subtype, params = handler.mutate(parent.subtype, params, rng)
        return SpeciesGenome(self.name, subtype, pal_idx, params, parents)

    def compile(self, genome: SpeciesGenome, colors: list[str]) -> tuple[set[str], list[str]]:
        handler = LATTICE_SUBTYPES.get(genome.subtype, _DEFAULT_GRID_SUBTYPE)
        return handler.compile(genome.subtype, genome.params, colors)
