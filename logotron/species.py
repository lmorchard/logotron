from __future__ import annotations

import json
import random
import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from string import Template
from typing import Any

SPECIES_DATA_DIR = Path(__file__).resolve().parent / "species_data"
PROCS_DIR = SPECIES_DATA_DIR / "procs"
TEMPLATES_DIR = SPECIES_DATA_DIR / "templates"

CURATED_PALETTES: list[tuple[str, str, list[str]]] = [
    ("Deep Slate Neon", "#161822", ["cyan", "gold", "hotpink", "aquamarine"]),
    ("Woodblock Indigo", "#121926", ["tomato", "wheat", "lightseagreen", "skyblue"]),
    ("Desert Night", "#1c1614", ["sandybrown", "coral", "turquoise", "khaki"]),
    ("Mid-Century Pine", "#111d1a", ["orange", "palegreen", "plum", "lemonchiffon"]),
    ("Bauhaus Ink", "#18181f", ["crimson", "gold", "deepskyblue", "whitesmoke"]),
    ("Aubergine Dusk", "#1e141c", ["orchid", "springgreen", "peachpuff", "cyan"]),
]

SPECIES_NAMES: tuple[str, ...] = (
    "lattice",
    "archipelago",
    "horizon",
    "totem",
    "ribbon",
    "concentric",
)


def _parse_logo_procs(text: str) -> dict[str, str]:
    procs: dict[str, str] = {}
    current_name: str | None = None
    current_lines: list[str] = []

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if current_name is None:
            if not stripped or stripped.startswith(";"):
                continue
            m = re.match(r"^to\s+([^\s:]+)", stripped, re.IGNORECASE)
            if m:
                current_name = m.group(1)
                current_lines = [raw_line.rstrip()]
        else:
            current_lines.append(raw_line.rstrip())
            if stripped.lower() == "end":
                procs[current_name] = "\n".join(current_lines)
                current_name = None
                current_lines = []
    return procs


@cache
def load_logo_procs() -> dict[str, str]:
    procs: dict[str, str] = {}
    if PROCS_DIR.is_dir():
        for path in sorted(PROCS_DIR.glob("*.logo")):
            procs.update(_parse_logo_procs(path.read_text(encoding="utf-8")))
    return procs


@cache
def _load_template(name: str) -> Template:
    path = TEMPLATES_DIR / name
    return Template(path.read_text(encoding="utf-8").strip())


def _render_template(name: str, **kwargs: Any) -> str:
    return _load_template(name).substitute(**kwargs)


LOGO_PROCS: dict[str, str] = load_logo_procs()


def _infer_proc_deps() -> dict[str, tuple[str, ...]]:
    all_names = set(LOGO_PROCS)
    deps: dict[str, tuple[str, ...]] = {}
    for name, body in LOGO_PROCS.items():
        # Skip the signature line ("to <name> ...") when scanning for calls
        body_lines = body.splitlines()[1:]
        body_text = "\n".join(body_lines)
        called = [
            other
            for other in sorted(all_names)
            if other != name and re.search(rf"(?<![\w.]){re.escape(other)}(?![\w.])", body_text)
        ]
        if called:
            deps[name] = tuple(called)
    return deps


PROC_DEPS: dict[str, tuple[str, ...]] = _infer_proc_deps()

CONCENTRIC_RINGS = ("ring.necklace", "ring.pinwheel", "ring.keystone", "ring.sunburst")


def _q(color_name: str) -> str:
    return f'"{color_name}'


@dataclass
class SpeciesGenome:
    species: str
    subtype: str
    palette_idx: int
    params: dict[str, Any] = field(default_factory=dict)
    parents: list[str] = field(default_factory=list)

    @property
    def seed_family(self) -> str:
        return f"{self.species}/{self.subtype}"

    @property
    def label(self) -> str:
        pal_name = CURATED_PALETTES[self.palette_idx % len(CURATED_PALETTES)][0]
        return f"{self.species}/{self.subtype} ({pal_name})"

    def to_json(self) -> str:
        return json.dumps(
            {
                "species": self.species,
                "subtype": self.subtype,
                "palette_idx": self.palette_idx,
                "params": self.params,
                "parents": self.parents,
            },
            sort_keys=True,
        )

    @classmethod
    def from_json(cls, raw: str) -> SpeciesGenome:
        data = json.loads(raw)
        return cls(
            species=str(data["species"]),
            subtype=str(data["subtype"]),
            palette_idx=int(data["palette_idx"]) % len(CURATED_PALETTES),
            params=dict(data.get("params") or {}),
            parents=[str(p) for p in (data.get("parents") or [])],
        )


def _random_concentric_ring(
    element: str,
    r: int,
    color: str,
    rng: random.Random,
) -> dict[str, Any]:
    if element == "ring.spacer":
        return {"element": "ring.spacer", "r": r, "ps": rng.choice([1, 2]), "dbl": rng.choice([0, 1]), "col": color}
    if element == "ring.necklace":
        return {
            "element": "ring.necklace",
            "r": r,
            "cnt": rng.randint(10, 28),
            "br": rng.randint(4, 10),
            "isfilled": rng.choice([0, 1]),
            "ps": rng.choice([1, 2]),
            "col": color,
        }
    if element == "ring.pinwheel":
        return {
            "element": "ring.pinwheel",
            "r": r,
            "cnt": rng.randint(8, 22),
            "arm": rng.randint(18, 40),
            "tilt": rng.randint(20, 68),
            "ps": rng.choice([1, 2]),
            "col": color,
        }
    if element == "ring.keystone":
        return {
            "element": "ring.keystone",
            "r": r,
            "cnt": rng.randint(8, 20),
            "depth": rng.randint(12, 26),
            "ps": rng.choice([1, 2]),
            "col": color,
        }
    return {
        "element": "ring.sunburst",
        "r": r,
        "cnt": rng.randint(14, 34),
        "len": rng.randint(14, 34),
        "ps": rng.choice([1, 2]),
        "col": color,
    }


def random_genome(species: str | None = None, rng: random.Random | None = None) -> SpeciesGenome:
    rng = rng or random.Random()
    chosen = species if species in SPECIES_NAMES else rng.choice(SPECIES_NAMES)
    pal_idx = rng.randrange(len(CURATED_PALETTES))
    _, _, colors = CURATED_PALETTES[pal_idx]

    if chosen == "lattice":
        subtype = rng.choice(["isocubes", "diamond", "truchet", "cross_diag"])
        if subtype == "isocubes":
            params = {
                "rad": rng.choice([32, 38, 44]),
                "gap_prob": round(rng.uniform(0.12, 0.28), 2),
                "seed": rng.randint(1, 99999),
            }
        else:
            params = {
                "cell": rng.choice([56, 68, 80]),
                "ps": rng.choice([2, 3]),
                "checker_bias": round(rng.uniform(0.25, 0.85), 2),
                "seed": rng.randint(1, 99999),
            }
        return SpeciesGenome("lattice", subtype, pal_idx, params)

    if chosen == "archipelago":
        presets = [
            [(-90, 25, 92, "rosette"), (165, 115, 58, "rosette"), (180, -105, 64, "fern"), (-220, -125, 48, "rosette")],
            [(-155, 65, 86, "rosette"), (155, -55, 80, "rosette"), (35, 130, 52, "fern"), (-35, -135, 52, "fern")],
            [(0, 20, 96, "rosette"), (-215, 95, 56, "fern"), (215, 95, 56, "fern"), (0, -145, 52, "rosette")],
        ]
        nodes = [
            {
                "cx": ax + rng.randint(-18, 18),
                "cy": ay + rng.randint(-14, 14),
                "r": r,
                "kind": kind,
                "petals": rng.randint(6, 11),
                "sides": rng.randint(4, 6),
                "fern_ang": rng.randint(20, 30),
                "fern_len": rng.randint(19, 26),
            }
            for ax, ay, r, kind in rng.choice(presets)
        ]
        return SpeciesGenome(
            "archipelago",
            "constellation",
            pal_idx,
            {"nodes": nodes, "ring_double": rng.choice([0, 1])},
        )

    if chosen == "horizon":
        moon_x = rng.choice([-190, 185])
        moon_y = rng.randint(120, 170)
        ferns = [
            {"x": fx, "hdg": rng.randint(-14, 14), "len": rng.randint(22, 32), "ang": rng.randint(20, 28)}
            for fx in (-235, 0, 235)
        ]
        return SpeciesGenome(
            "horizon",
            "waves",
            pal_idx,
            {
                "num_waves": rng.randint(6, 9),
                "freq": rng.randint(9, 18),
                "amp": rng.randint(18, 38),
                "phase_step": rng.randint(22, 48),
                "moon_x": moon_x,
                "moon_y": moon_y,
                "moon_petals": rng.randint(7, 12),
                "moon_sides": rng.randint(4, 6),
                "ferns": ferns,
            },
        )

    if chosen == "totem":
        tiers = [
            {"y": y, "span": span + rng.randint(-20, 22), "h": h, "bead_r": rng.randint(12, 22)}
            for y, span, h in [(-175, 165, 55), (-85, 210, 60), (15, 145, 52), (105, 185, 50)]
        ]
        return SpeciesGenome(
            "totem",
            "bilateral",
            pal_idx,
            {
                "tiers": tiers,
                "fern_tilt": rng.randint(14, 24),
                "fern_len": rng.randint(22, 30),
                "fern_ang": rng.randint(20, 28),
            },
        )

    if chosen == "ribbon":
        fx = rng.choice([2, 3, 4])
        fy = rng.choice([3, 4, 5])
        if fx == fy:
            fy += 1
        return SpeciesGenome(
            "ribbon",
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

    # concentric
    layers: list[dict[str, Any]] = []
    if rng.random() < 0.65:
        layers.append(
            {
                "element": "center.rosette",
                "petals": rng.randint(5, 14),
                "sides": rng.randint(3, 7),
                "r": rng.randint(32, 60),
                "ps": rng.choice([1, 2]),
                "col": colors[0],
            }
        )
    else:
        pts = rng.randint(18, 36)
        layers.append(
            {
                "element": "field.moire",
                "r": rng.randint(48, 74),
                "pts": pts,
                "step": rng.randint(5, max(6, pts // 2 - 2)),
                "ps": 1,
                "col": colors[0],
            }
        )
    r_cur = rng.randint(82, 98)
    for band in range(rng.randint(2, 3)):
        layers.append(_random_concentric_ring("ring.spacer", r_cur, colors[-1], rng))
        r_cur += rng.randint(18, 28)
        layers.append(_random_concentric_ring(rng.choice(CONCENTRIC_RINGS), r_cur, colors[(band + 1) % len(colors)], rng))
        r_cur += rng.randint(38, 52)
        if r_cur > 230:
            break
    layers.append(_random_concentric_ring("ring.spacer", min(252, r_cur + 8), colors[2], rng))
    return SpeciesGenome("concentric", "rings", pal_idx, {"layers": layers})


def mutate_genome(
    parent: SpeciesGenome,
    *,
    parent_ref: str = "",
    rng: random.Random | None = None,
) -> SpeciesGenome:
    rng = rng or random.Random()
    pal_idx = parent.palette_idx if rng.random() < 0.55 else rng.randrange(len(CURATED_PALETTES))
    _, _, colors = CURATED_PALETTES[pal_idx]
    p = json.loads(json.dumps(parent.params))
    subtype = parent.subtype
    parents = [parent_ref] if parent_ref else list(parent.parents)

    if parent.species == "lattice":
        if rng.random() < 0.35:
            if subtype == "isocubes":
                p["rad"] = max(28, min(48, int(p.get("rad", 38)) + rng.choice([-6, 6])))
                p["gap_prob"] = round(max(0.05, min(0.35, float(p.get("gap_prob", 0.18)) + rng.uniform(-0.08, 0.08))), 2)
            else:
                subtype = rng.choice(["diamond", "truchet", "cross_diag"])
                p["cell"] = rng.choice([56, 68, 80])
        p["seed"] = rng.randint(1, 99999)
        if "checker_bias" in p:
            p["checker_bias"] = round(max(0.1, min(0.95, float(p["checker_bias"]) + rng.uniform(-0.2, 0.2))), 2)
        return SpeciesGenome("lattice", subtype, pal_idx, p, parents)

    if parent.species == "archipelago":
        for node in p.get("nodes", []):
            node["cx"] = max(-250, min(250, int(node["cx"]) + rng.randint(-20, 20)))
            node["cy"] = max(-170, min(170, int(node["cy"]) + rng.randint(-16, 16)))
            node["petals"] = max(5, min(12, int(node.get("petals", 8)) + rng.choice([-1, 0, 1])))
            if rng.random() < 0.25:
                node["kind"] = "fern" if node.get("kind") != "fern" else "rosette"
        return SpeciesGenome("archipelago", subtype, pal_idx, p, parents)

    if parent.species == "horizon":
        p["num_waves"] = max(5, min(10, int(p.get("num_waves", 7)) + rng.choice([-1, 0, 1])))
        p["freq"] = max(7, min(22, int(p.get("freq", 12)) + rng.choice([-2, 0, 2])))
        p["amp"] = max(14, min(44, int(p.get("amp", 26)) + rng.randint(-6, 6)))
        if rng.random() < 0.4:
            p["moon_x"] = -int(p.get("moon_x", 185))
        return SpeciesGenome("horizon", subtype, pal_idx, p, parents)

    if parent.species == "totem":
        for tier in p.get("tiers", []):
            tier["span"] = max(100, min(250, int(tier["span"]) + rng.randint(-22, 22)))
            tier["bead_r"] = max(10, min(26, int(tier["bead_r"]) + rng.randint(-3, 3)))
        return SpeciesGenome("totem", subtype, pal_idx, p, parents)

    if parent.species == "ribbon":
        if rng.random() < 0.4:
            fx = rng.choice([2, 3, 4])
            fy = rng.choice([3, 4, 5])
            if fx == fy:
                fy += 1
            p["fx"], p["fy"] = fx, fy
            subtype = f"lissajous_{fx}x{fy}"
        p["phase"] = (int(p.get("phase", 45)) + rng.choice([-15, 15, 30])) % 180
        p["lag"] = max(6, min(26, int(p.get("lag", 14)) + rng.randint(-4, 4)))
        return SpeciesGenome("ribbon", subtype, pal_idx, p, parents)

    # concentric
    new_layers = []
    for idx, layer in enumerate(p.get("layers", [])):
        elem = layer["element"]
        col = colors[idx % len(colors)] if pal_idx != parent.palette_idx else layer.get("col", colors[0])
        if elem == "center.rosette":
            layer["petals"] = max(4, min(16, int(layer["petals"]) + rng.choice([-2, -1, 1, 2])))
            layer["sides"] = max(3, min(8, int(layer["sides"]) + rng.choice([-1, 0, 1])))
            layer["col"] = col
            new_layers.append(layer)
        elif elem == "field.moire":
            layer["step"] = max(3, min(int(layer["pts"]) // 2 - 1, int(layer["step"]) + rng.choice([-2, 1, 2])))
            layer["col"] = col
            new_layers.append(layer)
        elif elem in CONCENTRIC_RINGS and rng.random() < 0.35:
            new_layers.append(_random_concentric_ring(rng.choice(CONCENTRIC_RINGS), int(layer["r"]), col, rng))
        else:
            layer["col"] = col
            if "cnt" in layer:
                layer["cnt"] = max(6, min(36, int(layer["cnt"]) + rng.choice([-3, 0, 3])))
            new_layers.append(layer)
    return SpeciesGenome("concentric", subtype, pal_idx, {"layers": new_layers}, parents)


def crossover_genomes(
    a: SpeciesGenome,
    b: SpeciesGenome,
    *,
    ref_a: str = "",
    ref_b: str = "",
    rng: random.Random | None = None,
) -> SpeciesGenome:
    rng = rng or random.Random()
    pal_idx = b.palette_idx if rng.random() < 0.6 else a.palette_idx
    _, _, colors = CURATED_PALETTES[pal_idx]
    parents = [r for r in (ref_a, ref_b) if r]

    if a.species == "concentric" and b.species == "concentric":
        la = json.loads(json.dumps(a.params.get("layers", [])))
        lb = json.loads(json.dumps(b.params.get("layers", [])))
        if la and lb:
            split = max(1, min(len(la) - 1, len(la) // 2))
            child_layers = la[:split] + lb[split:]
            r_cur = 86
            for idx, layer in enumerate(child_layers):
                layer["col"] = colors[idx % len(colors)]
                if layer["element"] not in ("center.rosette", "field.moire"):
                    layer["r"] = min(252, r_cur)
                    r_cur += 20 if layer["element"] == "ring.spacer" else 44
            return SpeciesGenome("concentric", "rings", pal_idx, {"layers": child_layers}, parents)

    if a.species == "archipelago" and b.species == "archipelago":
        na = json.loads(json.dumps(a.params.get("nodes", [])))
        nb = json.loads(json.dumps(b.params.get("nodes", [])))
        half = max(1, len(na) // 2)
        nodes = na[:half] + nb[half:]
        if nodes:
            return SpeciesGenome(
                "archipelago",
                a.subtype,
                pal_idx,
                {"nodes": nodes, "ring_double": b.params.get("ring_double", 0)},
                parents,
            )

    # Cross-species or general recombination: take structure of A, palette of B, then mutate lightly
    child = SpeciesGenome(
        species=a.species,
        subtype=a.subtype,
        palette_idx=pal_idx,
        params=json.loads(json.dumps(a.params)),
        parents=parents,
    )
    return mutate_genome(child, rng=rng)


def _collect_deps(used: set[str]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()

    def _visit(name: str) -> None:
        if name in seen:
            return
        seen.add(name)
        for dep in PROC_DEPS.get(name, ()):
            _visit(dep)
        if name in LOGO_PROCS:
            ordered.append(name)

    for name in sorted(used):
        _visit(name)
    return ordered


def _emit_ring_or_center(layer: dict[str, Any], cx: int = 0, cy: int = 0) -> tuple[str, str]:
    el = layer["element"]
    col = _q(str(layer["col"]))
    if el == "center.rosette":
        return el, f'center.rosette {cx} {cy} {layer["petals"]} {layer["sides"]} {layer["r"]} {layer["ps"]} {col}'
    if el == "ring.spacer":
        return el, f'ring.spacer {cx} {cy} {layer["r"]} {layer["ps"]} {layer["dbl"]} {col}'
    if el == "ring.necklace":
        return el, f'ring.necklace {cx} {cy} {layer["r"]} {layer["cnt"]} {layer["br"]} {layer["isfilled"]} {layer["ps"]} {col}'
    if el == "ring.pinwheel":
        return el, f'ring.pinwheel {cx} {cy} {layer["r"]} {layer["cnt"]} {layer["arm"]} {layer["tilt"]} {layer["ps"]} {col}'
    if el == "ring.keystone":
        return el, f'ring.keystone {cx} {cy} {layer["r"]} {layer["cnt"]} {layer["depth"]} {layer["ps"]} {col}'
    if el == "ring.sunburst":
        return el, f'ring.sunburst {cx} {cy} {layer["r"]} {layer["cnt"]} {layer["len"]} {layer["ps"]} {col}'
    if el == "field.moire":
        return el, f'field.moire {cx} {cy} {layer["r"]} {layer["pts"]} {layer["step"]} {layer["ps"]} {col}'
    raise ValueError(f"Unknown layer element: {el}")


def compile_genome(genome: SpeciesGenome) -> str:
    pal_name, bg, colors = CURATED_PALETTES[genome.palette_idx % len(CURATED_PALETTES)]
    used_procs: set[str] = set()
    body: list[str] = [f'setbg "{bg}"', "ht"]

    if genome.species == "lattice":
        if genome.subtype == "isocubes":
            used_procs.add("tile.isocube")
            body.append(
                _render_template(
                    "lattice_isocubes.logo.tmpl",
                    rad=int(genome.params.get("rad", 38)),
                    gap_pct=round(float(genome.params.get("gap_prob", 0.18)) * 100),
                    seed=int(genome.params.get("seed", 42)),
                    c0=colors[0],
                    c1=colors[1],
                    c2=colors[2],
                )
            )
        else:
            cell = int(genome.params.get("cell", 68))
            cols = max(5, 640 // cell)
            rows = max(4, 440 // cell)
            proc = f"tile.{genome.subtype}"
            if proc not in LOGO_PROCS:
                proc = "tile.diamond"
            used_procs.add(proc)
            fx = (cols * cell) / 2 + 10
            fy = (rows * cell) / 2 + 10
            body.append(
                _render_template(
                    "lattice_grid.logo.tmpl",
                    tile_proc=proc,
                    cols=cols,
                    rows=rows,
                    cell=cell,
                    ps=int(genome.params.get("ps", 2)),
                    bias_pct=round(float(genome.params.get("checker_bias", 0.4)) * 100),
                    seed=int(genome.params.get("seed", 42)),
                    c_frame=colors[-1],
                    fx=f"{fx:.1f}",
                    fy=f"{fy:.1f}",
                    nfx=f"{-fx:.1f}",
                    nfy=f"{-fy:.1f}",
                    pal_words=" ".join(colors[:4]),
                )
            )

    elif genome.species == "archipelago":
        nodes = genome.params.get("nodes", [])
        dbl = int(genome.params.get("ring_double", 0))
        bridge_block = ""
        if nodes:
            first = nodes[0]
            pts = " ".join(f"setxy {int(n['cx'])} {int(n['cy'])}" for n in [*nodes[1:], first])
            bridge_block = (
                f"setpencolor {_q(colors[-1])} setpensize 1\n"
                f"pu setxy {int(first['cx'])} {int(first['cy'])} pd {pts}"
            )
        col_lines: list[str] = []
        for t_idx, node in enumerate(nodes, start=1):
            cx, cy, r = int(node["cx"]), int(node["cy"]), int(node["r"])
            c_main = colors[(t_idx - 1) % len(colors)]
            c_ring = colors[t_idx % len(colors)]
            col_lines.append(f"setturtle {t_idx} ht")
            if node.get("kind") == "fern":
                used_procs.add("stamp.fern")
                col_lines.append(
                    f"stamp.fern {cx} {cy - 22} 12 5 {int(node.get('fern_len', 22))} "
                    f"{int(node.get('fern_ang', 25))} 2 {_q(c_main)}"
                )
            else:
                used_procs.add("stamp.rosette")
                col_lines.append(
                    f"stamp.rosette {cx} {cy} {int(node.get('petals', 8))} {int(node.get('sides', 5))} "
                    f"{int(r * 0.65)} 2 {_q(c_main)}"
                )
            col_lines.append(f"_ring {cx} {cy} {r} 1 {_q(c_ring)}")
            if dbl:
                col_lines.append(f"_ring {cx} {cy} {r + 9} 1 {_q(c_main)}")
        body.append(
            _render_template(
                "archipelago.logo.tmpl",
                bridge_block=bridge_block,
                colony_calls="\n".join(col_lines),
            )
        )

    elif genome.species == "horizon":
        used_procs.update({"wave.band", "stamp.rosette", "stamp.fern"})
        fern_calls = "\n".join(
            f"stamp.fern {int(f['x'])} -230 {int(f['hdg'])} 5 {int(f['len'])} {int(f['ang'])} 2 {_q(colors[2])}"
            for f in genome.params.get("ferns", [])
        )
        body.append(
            _render_template(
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
        )

    elif genome.species == "totem":
        used_procs.update({"totem.wing", "stamp.bead", "stamp.fern"})
        tier_lines: list[str] = []
        for idx, tier in enumerate(genome.params.get("tiers", [])):
            col = colors[idx % len(colors)]
            bead_col = colors[(idx + 1) % len(colors)]
            tier_lines.append(f"totem.wing {int(tier['y'])} {int(tier['span'])} {int(tier['h'])} 2 {_q(col)}")
            tier_lines.append(
                f"stamp.bead 0 {int(tier['y']) + 20} {int(tier['bead_r'])} {idx % 2} 2 {_q(bead_col)}"
            )
        tilt = int(genome.params.get("fern_tilt", 18))
        body.append(
            _render_template(
                "totem.logo.tmpl",
                c_axis=colors[-1],
                tier_calls="\n".join(tier_lines),
                tilt=tilt,
                neg_tilt=-tilt,
                flen=int(genome.params.get("fern_len", 26)),
                fang=int(genome.params.get("fern_ang", 24)),
                c_fern=colors[1],
            )
        )

    elif genome.species == "ribbon":
        used_procs.update({"ribbon.chords", "ribbon.lissajous"})
        phase = int(genome.params.get("phase", 45))
        body.append(
            _render_template(
                "ribbon.logo.tmpl",
                fx=int(genome.params.get("fx", 3)),
                fy=int(genome.params.get("fy", 4)),
                phase=phase,
                phase2=phase + 25,
                steps=int(genome.params.get("steps", 96)),
                lag=int(genome.params.get("lag", 14)),
                node_every=int(genome.params.get("node_every", 6)),
                node_r=int(genome.params.get("node_r", 7)),
                c0=colors[0],
                c1=colors[1],
                c2=colors[2],
                c3=colors[3],
            )
        )

    else:  # concentric
        for layer in genome.params.get("layers", []):
            proc_name, call = _emit_ring_or_center(layer, 0, 0)
            used_procs.add(proc_name)
            body.append(call)

    proc_defs = [
        "\n".join(line.strip() for line in LOGO_PROCS[name].splitlines())
        for name in _collect_deps(used_procs)
    ]
    header = f"; species: {genome.seed_family} ({pal_name})"
    return "\n".join([header, *proc_defs, "", *body]) + "\n"
