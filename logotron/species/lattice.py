from __future__ import annotations

import json
import random
from dataclasses import dataclass
from typing import Any

from .base import LOGO_PROCS, SpeciesGenome, SpeciesHandler, render_template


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
        rendered = render_template(
            "lattice_isocubes.logo.tmpl",
            rad=int(params.get("rad", 38)),
            gap_pct=round(float(params.get("gap_prob", 0.18)) * 100),
            seed=int(params.get("seed", 42)),
            c0=colors[0],
            c1=colors[1],
            c2=colors[2],
        )
        return {"tile.isocube"}, [rendered]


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
        cols = max(5, 640 // cell)
        rows = max(4, 440 // cell)
        proc = self.proc_name if self.proc_name in LOGO_PROCS else "tile.diamond"
        fx = (cols * cell) / 2 + 10
        fy = (rows * cell) / 2 + 10
        rendered = render_template(
            "lattice_grid.logo.tmpl",
            tile_proc=proc,
            cols=cols,
            rows=rows,
            cell=cell,
            ps=int(params.get("ps", 2)),
            bias_pct=round(float(params.get("checker_bias", 0.4)) * 100),
            seed=int(params.get("seed", 42)),
            c_frame=colors[-1],
            fx=f"{fx:.1f}",
            fy=f"{fy:.1f}",
            nfx=f"{-fx:.1f}",
            nfy=f"{-fy:.1f}",
            pal_words=" ".join(colors[:4]),
        )
        return {proc}, [rendered]


_DEFAULT_GRID_SUBTYPE = _GridTileSubtype("tile.diamond")

LATTICE_SUBTYPES: dict[str, _LatticeSubtype] = {
    "isocubes": _IsocubesSubtype(),
    "diamond": _GridTileSubtype("tile.diamond"),
    "truchet": _GridTileSubtype("tile.truchet"),
    "cross_diag": _GridTileSubtype("tile.cross_diag"),
}


class LatticeSpecies(SpeciesHandler):
    name = "lattice"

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
