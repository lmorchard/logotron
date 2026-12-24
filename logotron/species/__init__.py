from __future__ import annotations

import importlib
import json
import pkgutil
import random

from .base import (
    CURATED_PALETTES,
    SpeciesGenome,
    SpeciesHandler,
    collect_deps,
    infer_proc_deps,
)
from .stamps import STAMPS

_SKIP_MODULES = {"base", "stamps"}


def _discover_handlers() -> dict[str, SpeciesHandler]:
    handlers: dict[str, SpeciesHandler] = {}
    for mod_info in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
        if mod_info.name.startswith("_") or mod_info.name in _SKIP_MODULES:
            continue
        mod = importlib.import_module(f"{__name__}.{mod_info.name}")
        for obj in vars(mod).values():
            if (
                isinstance(obj, type)
                and issubclass(obj, SpeciesHandler)
                and obj is not SpeciesHandler
                and obj.name
            ):
                instance = obj()
                handlers[instance.name] = instance
    return handlers


def _collect_all_procs(handlers: dict[str, SpeciesHandler]) -> dict[str, str]:
    procs: dict[str, str] = dict(STAMPS)
    for handler in handlers.values():
        procs.update(handler.procs)
    return procs


SPECIES_REGISTRY: dict[str, SpeciesHandler] = _discover_handlers()
ALL_SPECIES_NAMES: tuple[str, ...] = tuple(SPECIES_REGISTRY)
SPECIES_NAMES: tuple[str, ...] = tuple(
    name for name, handler in SPECIES_REGISTRY.items() if not handler.seasonal
)
LOGO_PROCS: dict[str, str] = _collect_all_procs(SPECIES_REGISTRY)
PROC_DEPS: dict[str, tuple[str, ...]] = infer_proc_deps(LOGO_PROCS)


def seasonal_species_names(holiday_mode: str = "") -> tuple[str, ...]:
    mode = holiday_mode.strip().lower()
    if not mode:
        return ()
    return tuple(
        name for name, handler in SPECIES_REGISTRY.items() if handler.seasonal == mode
    )


def active_species_names(holiday_mode: str = "") -> tuple[str, ...]:
    return SPECIES_NAMES + seasonal_species_names(holiday_mode)


def random_genome(
    species: str | None = None,
    rng: random.Random | None = None,
    *,
    holiday_mode: str = "",
) -> SpeciesGenome:
    rng = rng or random.Random()
    pool = active_species_names(holiday_mode) or ALL_SPECIES_NAMES
    chosen = species if species in SPECIES_REGISTRY else rng.choice(pool)
    pal_idx = rng.randrange(len(CURATED_PALETTES))
    _, _, colors = CURATED_PALETTES[pal_idx]
    return SPECIES_REGISTRY[chosen].random(pal_idx, colors, rng)


def mutate_genome(
    parent: SpeciesGenome,
    *,
    parent_ref: str = "",
    rng: random.Random | None = None,
) -> SpeciesGenome:
    rng = rng or random.Random()
    pal_idx = parent.palette_idx if rng.random() < 0.55 else rng.randrange(len(CURATED_PALETTES))
    _, _, colors = CURATED_PALETTES[pal_idx]
    parents = [parent_ref] if parent_ref else list(parent.parents)
    return SPECIES_REGISTRY[parent.species].mutate(parent, pal_idx, colors, parents, rng)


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

    if a.species == b.species and a.species in SPECIES_REGISTRY:
        crossed = SPECIES_REGISTRY[a.species].crossover(a, b, pal_idx, colors, parents, rng)
        if crossed is not None:
            return crossed

    child = SpeciesGenome(
        species=a.species,
        subtype=a.subtype,
        palette_idx=pal_idx,
        params=json.loads(json.dumps(a.params)),
        parents=parents,
    )
    return mutate_genome(child, rng=rng)


def compile_genome(genome: SpeciesGenome) -> str:
    pal_name, bg, colors = CURATED_PALETTES[genome.palette_idx % len(CURATED_PALETTES)]
    used_procs, species_body = SPECIES_REGISTRY[genome.species].compile(genome, colors)
    body = [
        "\n".join(line.strip() for line in chunk.splitlines())
        for chunk in [f'setbg "{bg}"', *species_body, "ht"]
    ]
    proc_defs = [
        "\n".join(line.strip() for line in LOGO_PROCS[name].splitlines())
        for name in collect_deps(used_procs, LOGO_PROCS, PROC_DEPS)
    ]
    header = f"; species: {genome.seed_family} ({pal_name})"
    return "\n".join([header, *proc_defs, "", *body]) + "\n"


__all__ = [
    "ALL_SPECIES_NAMES",
    "CURATED_PALETTES",
    "LOGO_PROCS",
    "PROC_DEPS",
    "SPECIES_NAMES",
    "SPECIES_REGISTRY",
    "SpeciesGenome",
    "SpeciesHandler",
    "active_species_names",
    "compile_genome",
    "crossover_genomes",
    "mutate_genome",
    "random_genome",
    "seasonal_species_names",
]
