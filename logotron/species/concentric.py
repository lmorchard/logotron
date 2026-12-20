from __future__ import annotations

import json
import random
import textwrap
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .base import SpeciesGenome, SpeciesHandler, quote_color

PROCS: dict[str, str] = {
    "center.rosette": textwrap.dedent(
        """\
        to center.rosette :cx :cy :p :s :r :ps :c
          setpencolor :c setpensize :ps
          localmake "st (:r * 3.0 / :s)
          repeat :p [pu setxy :cx :cy seth (repcount * 360 / :p) pd repeat :s [fd :st rt (360 / :s)]]
        end"""
    ),
    "ring.spacer": textwrap.dedent(
        """\
        to ring.spacer :cx :cy :r :ps :dbl :c
          setpencolor :c setpensize :ps pu setxy :cx :cy seth 0 pd arc 360 :r
          if :dbl > 0 [arc 360 (:r + 6)]
        end"""
    ),
    "ring.necklace": textwrap.dedent(
        """\
        to ring.necklace :cx :cy :r :cnt :br :isfilled :ps :col
          setpencolor :col setpensize :ps
          repeat :cnt [
            localmake "ang ((repcount - 1) * 360 / :cnt)
            pu setxy (:cx + :r * sin :ang) (:cy + :r * cos :ang) seth 0 pd
            ifelse :isfilled > 0 [filled :col [arc 360 :br]] [arc 360 :br]
          ]
        end"""
    ),
    "ring.pinwheel": textwrap.dedent(
        """\
        to ring.pinwheel :cx :cy :r :cnt :arm :tilt :ps :col
          setpencolor :col setpensize :ps
          repeat :cnt [
            localmake "ang ((repcount - 1) * 360 / :cnt)
            pu setxy (:cx + :r * sin :ang) (:cy + :r * cos :ang) seth (:ang + :tilt) pd
            fd :arm rt 135 fd (:arm * 0.45)
          ]
        end"""
    ),
    "ring.keystone": textwrap.dedent(
        """\
        to ring.keystone :cx :cy :r :n :d :ps :col
          setpencolor :col setpensize :ps
          localmake "da (360 / :n) localmake "ro (:r + :d)
          pu setxy :cx (:cy + :r) pd
          repeat :n [
            localmake "a0 ((repcount - 1) * :da) localmake "a1 (:a0 + :da * 0.5) localmake "a2 (:a0 + :da)
            setxy (:cx + :ro * sin :a0) (:cy + :ro * cos :a0)
            setxy (:cx + :ro * sin :a1) (:cy + :ro * cos :a1)
            setxy (:cx + :r * sin :a1) (:cy + :r * cos :a1)
            setxy (:cx + :r * sin :a2) (:cy + :r * cos :a2)
          ]
        end"""
    ),
    "ring.sunburst": textwrap.dedent(
        """\
        to ring.sunburst :cx :cy :r :n :len :ps :col
          setpencolor :col setpensize :ps
          repeat :n [
            localmake "i (repcount - 1) localmake "ang (:i * 360 / :n)
            ifelse (modulo :i 2) = 0 [localmake "l :len] [localmake "l (:len * 0.52)]
            pu setxy (:cx + :r * sin :ang) (:cy + :r * cos :ang) seth :ang pd fd :l
          ]
        end"""
    ),
    "field.moire": textwrap.dedent(
        """\
        to field.moire :cx :cy :r :pts :step :ps :col
          setpencolor :col setpensize :ps
          localmake "da (360 / :pts)
          repeat :pts [
            localmake "i (repcount - 1)
            localmake "a1 (:i * :da)
            localmake "a2 ((modulo (:i + :step) :pts) * :da)
            pu setxy (:cx + :r * sin :a1) (:cy + :r * cos :a1) pd
            setxy (:cx + :r * sin :a2) (:cy + :r * cos :a2)
          ]
        end"""
    ),
}


@dataclass(frozen=True)
class LayerElementSpec:
    make_random: Callable[[int, str, random.Random], dict[str, Any]]
    mutate: Callable[[dict[str, Any], str, random.Random], dict[str, Any]]
    emit: Callable[[dict[str, Any], int, int], str]
    is_center: bool = False


def _mutate_cnt_layer(layer: dict[str, Any], color: str, rng: random.Random) -> dict[str, Any]:
    layer["col"] = color
    if "cnt" in layer:
        layer["cnt"] = max(6, min(36, int(layer["cnt"]) + rng.choice([-3, 0, 3])))
    return layer


def _mutate_rosette(layer: dict[str, Any], color: str, rng: random.Random) -> dict[str, Any]:
    layer["petals"] = max(4, min(16, int(layer["petals"]) + rng.choice([-2, -1, 1, 2])))
    layer["sides"] = max(3, min(8, int(layer["sides"]) + rng.choice([-1, 0, 1])))
    layer["col"] = color
    return layer


def _make_moire(_r: int, col: str, rng: random.Random) -> dict[str, Any]:
    pts = rng.randint(18, 36)
    return {
        "element": "field.moire",
        "r": rng.randint(48, 74),
        "pts": pts,
        "step": rng.randint(5, max(6, pts // 2 - 2)),
        "ps": 1,
        "col": col,
    }


def _mutate_moire(layer: dict[str, Any], color: str, rng: random.Random) -> dict[str, Any]:
    layer["step"] = max(3, min(int(layer["pts"]) // 2 - 1, int(layer["step"]) + rng.choice([-2, 1, 2])))
    layer["col"] = color
    return layer


LAYER_ELEMENT_SPECS: dict[str, LayerElementSpec] = {
    "center.rosette": LayerElementSpec(
        is_center=True,
        make_random=lambda _r, col, rng: {
            "element": "center.rosette",
            "petals": rng.randint(5, 14),
            "sides": rng.randint(3, 7),
            "r": rng.randint(32, 60),
            "ps": rng.choice([1, 2]),
            "col": col,
        },
        mutate=_mutate_rosette,
        emit=lambda l, cx, cy: f'center.rosette {cx} {cy} {l["petals"]} {l["sides"]} {l["r"]} {l["ps"]} {quote_color(str(l["col"]))}',
    ),
    "field.moire": LayerElementSpec(
        is_center=True,
        make_random=_make_moire,
        mutate=_mutate_moire,
        emit=lambda l, cx, cy: f'field.moire {cx} {cy} {l["r"]} {l["pts"]} {l["step"]} {l["ps"]} {quote_color(str(l["col"]))}',
    ),
    "ring.spacer": LayerElementSpec(
        make_random=lambda r, col, rng: {
            "element": "ring.spacer",
            "r": r,
            "ps": rng.choice([1, 2]),
            "dbl": rng.choice([0, 1]),
            "col": col,
        },
        mutate=_mutate_cnt_layer,
        emit=lambda l, cx, cy: f'ring.spacer {cx} {cy} {l["r"]} {l["ps"]} {l["dbl"]} {quote_color(str(l["col"]))}',
    ),
    "ring.necklace": LayerElementSpec(
        make_random=lambda r, col, rng: {
            "element": "ring.necklace",
            "r": r,
            "cnt": rng.randint(10, 28),
            "br": rng.randint(4, 10),
            "isfilled": rng.choice([0, 1]),
            "ps": rng.choice([1, 2]),
            "col": col,
        },
        mutate=_mutate_cnt_layer,
        emit=lambda l, cx, cy: f'ring.necklace {cx} {cy} {l["r"]} {l["cnt"]} {l["br"]} {l["isfilled"]} {l["ps"]} {quote_color(str(l["col"]))}',
    ),
    "ring.pinwheel": LayerElementSpec(
        make_random=lambda r, col, rng: {
            "element": "ring.pinwheel",
            "r": r,
            "cnt": rng.randint(8, 22),
            "arm": rng.randint(18, 40),
            "tilt": rng.randint(20, 68),
            "ps": rng.choice([1, 2]),
            "col": col,
        },
        mutate=_mutate_cnt_layer,
        emit=lambda l, cx, cy: f'ring.pinwheel {cx} {cy} {l["r"]} {l["cnt"]} {l["arm"]} {l["tilt"]} {l["ps"]} {quote_color(str(l["col"]))}',
    ),
    "ring.keystone": LayerElementSpec(
        make_random=lambda r, col, rng: {
            "element": "ring.keystone",
            "r": r,
            "cnt": rng.randint(8, 20),
            "depth": rng.randint(12, 26),
            "ps": rng.choice([1, 2]),
            "col": col,
        },
        mutate=_mutate_cnt_layer,
        emit=lambda l, cx, cy: f'ring.keystone {cx} {cy} {l["r"]} {l["cnt"]} {l["depth"]} {l["ps"]} {quote_color(str(l["col"]))}',
    ),
    "ring.sunburst": LayerElementSpec(
        make_random=lambda r, col, rng: {
            "element": "ring.sunburst",
            "r": r,
            "cnt": rng.randint(14, 34),
            "len": rng.randint(14, 34),
            "ps": rng.choice([1, 2]),
            "col": col,
        },
        mutate=_mutate_cnt_layer,
        emit=lambda l, cx, cy: f'ring.sunburst {cx} {cy} {l["r"]} {l["cnt"]} {l["len"]} {l["ps"]} {quote_color(str(l["col"]))}',
    ),
}

CONCENTRIC_RINGS: tuple[str, ...] = tuple(
    name for name, spec in LAYER_ELEMENT_SPECS.items() if not spec.is_center and name != "ring.spacer"
)


class ConcentricSpecies(SpeciesHandler):
    name = "concentric"
    procs = PROCS

    def random(self, pal_idx: int, colors: list[str], rng: random.Random) -> SpeciesGenome:
        center_name = "center.rosette" if rng.random() < 0.65 else "field.moire"
        layers: list[dict[str, Any]] = [LAYER_ELEMENT_SPECS[center_name].make_random(0, colors[0], rng)]
        r_cur = rng.randint(82, 98)
        for band in range(rng.randint(2, 3)):
            layers.append(LAYER_ELEMENT_SPECS["ring.spacer"].make_random(r_cur, colors[-1], rng))
            r_cur += rng.randint(18, 28)
            ring_name = rng.choice(CONCENTRIC_RINGS)
            layers.append(LAYER_ELEMENT_SPECS[ring_name].make_random(r_cur, colors[(band + 1) % len(colors)], rng))
            r_cur += rng.randint(38, 52)
            if r_cur > 230:
                break
        layers.append(LAYER_ELEMENT_SPECS["ring.spacer"].make_random(min(252, r_cur + 8), colors[2], rng))
        return SpeciesGenome(self.name, "rings", pal_idx, {"layers": layers})

    def mutate(
        self,
        parent: SpeciesGenome,
        pal_idx: int,
        colors: list[str],
        parents: list[str],
        rng: random.Random,
    ) -> SpeciesGenome:
        params = json.loads(json.dumps(parent.params))
        new_layers: list[dict[str, Any]] = []
        for idx, layer in enumerate(params.get("layers", [])):
            elem = layer["element"]
            col = colors[idx % len(colors)] if pal_idx != parent.palette_idx else str(layer.get("col", colors[0]))
            if elem in CONCENTRIC_RINGS and rng.random() < 0.35:
                replacement = rng.choice(CONCENTRIC_RINGS)
                new_layers.append(LAYER_ELEMENT_SPECS[replacement].make_random(int(layer["r"]), col, rng))
            else:
                spec = LAYER_ELEMENT_SPECS[elem]
                new_layers.append(spec.mutate(layer, col, rng))
        return SpeciesGenome(self.name, parent.subtype, pal_idx, {"layers": new_layers}, parents)

    def crossover(
        self,
        a: SpeciesGenome,
        b: SpeciesGenome,
        pal_idx: int,
        colors: list[str],
        parents: list[str],
        rng: random.Random,
    ) -> SpeciesGenome | None:
        la = json.loads(json.dumps(a.params.get("layers", [])))
        lb = json.loads(json.dumps(b.params.get("layers", [])))
        if not la or not lb:
            return None
        split = max(1, min(len(la) - 1, len(la) // 2))
        child_layers = la[:split] + lb[split:]
        r_cur = 86
        for idx, layer in enumerate(child_layers):
            layer["col"] = colors[idx % len(colors)]
            spec = LAYER_ELEMENT_SPECS.get(layer["element"])
            if spec is not None and not spec.is_center:
                layer["r"] = min(252, r_cur)
                r_cur += 20 if layer["element"] == "ring.spacer" else 44
        return SpeciesGenome(self.name, "rings", pal_idx, {"layers": child_layers}, parents)

    def compile(self, genome: SpeciesGenome, colors: list[str]) -> tuple[set[str], list[str]]:
        used: set[str] = set()
        lines: list[str] = []
        for layer in genome.params.get("layers", []):
            elem = layer["element"]
            spec = LAYER_ELEMENT_SPECS.get(elem)
            if spec is None:
                raise ValueError(f"Unknown layer element: {elem}")
            used.add(elem)
            lines.append(spec.emit(layer, 0, 0))
        return used, lines
