from __future__ import annotations

import json
import random

from .archipelago import ArchipelagoSpecies
from .base import (
    CURATED_PALETTES,
    LOGO_PROCS,
    PROC_DEPS,
    SpeciesGenome,
    SpeciesHandler,
    collect_deps,
    load_logo_procs,
)
from .concentric import ConcentricSpecies
from .horizon import HorizonSpecies
from .lattice import LatticeSpecies
from .ribbon import RibbonSpecies
from .totem import TotemSpecies

_HANDLERS: tuple[SpeciesHandler, ...] = (
    LatticeSpecies(),
    ArchipelagoSpecies(),
    HorizonSpecies(),
    TotemSpecies(),
    RibbonSpecies(),
    ConcentricSpecies(),
)

SPECIES_REGISTRY: dict[str, SpeciesHandler] = {h.name: h for h in _HANDLERS}
SPECIES_NAMES: tuple[str, ...] = tuple(SPECIES_REGISTRY)


def random_genome(species: str | None = None, rng: random.Random | None = None) -> SpeciesGenome:
    rng = rng or random.Random()
    chosen = species if species in SPECIES_REGISTRY else rng.choice(SPECIES_NAMES)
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
    handler = SPECIES_REGISTRY[parent.species]
    return handler.mutate(parent, pal_idx, colors, parents, rng)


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

    # Cross-species or fallback recombination: take structure of A, palette of B, then mutate lightly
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
    handler = SPECIES_REGISTRY[genome.species]
    used_procs, species_body = handler.compile(genome, colors)
    body = [f'setbg "{bg}"', "ht", *species_body]
    proc_defs = [
        "\n".join(line.strip() for line in LOGO_PROCS[name].splitlines())
        for name in collect_deps(used_procs)
    ]
    header = f"; species: {genome.seed_family} ({pal_name})"
    return "\n".join([header, *proc_defs, "", *body]) + "\n"


__all__ = [
    "CURATED_PALETTES",
    "LOGO_PROCS",
    "PROC_DEPS",
    "SPECIES_NAMES",
    "SPECIES_REGISTRY",
    "SpeciesGenome",
    "SpeciesHandler",
    "compile_genome",
    "crossover_genomes",
    "load_logo_procs",
    "mutate_genome",
    "random_genome",
]
