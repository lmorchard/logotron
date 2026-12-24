import random

from logotron.species import (
    ALL_SPECIES_NAMES,
    SPECIES_NAMES,
    SpeciesGenome,
    active_species_names,
    compile_genome,
    crossover_genomes,
    mutate_genome,
    random_genome,
    seasonal_species_names,
)


def test_all_species_compile_compact_and_roundtrip():
    rng = random.Random(12345)
    for sp in ALL_SPECIES_NAMES:
        g = random_genome(species=sp, rng=rng)
        restored = SpeciesGenome.from_json(g.to_json())
        assert restored.species == g.species
        assert restored.subtype == g.subtype
        assert restored.palette_idx == g.palette_idx

        code = compile_genome(g)
        assert f"; species: {g.seed_family}" in code
        assert "setbg" in code
        assert not code.splitlines()[-1].startswith("setbg") and code.strip().splitlines()[-1] == "ht"
        assert "\nht\n" not in code.split('setbg "', 1)[1].splitlines()[1:2]
        # Keep compiled .logo compact enough to fit inside Mastodon/GoToSocial 1400-char alt-text
        assert len(code) <= 1400, f"{g.seed_family} compiled to {len(code)} chars"


def test_lattice_subtypes_and_crossover_and_mutation():
    rng = random.Random(99)
    a = random_genome(species="concentric", rng=rng)
    b = random_genome(species="concentric", rng=rng)
    child = crossover_genomes(a, b, ref_a="seed_pool:1", ref_b="seed_pool:2", rng=rng)
    assert child.parents == ["seed_pool:1", "seed_pool:2"]
    assert "center." in compile_genome(child) or "field.moire" in compile_genome(child)

    for sp in ALL_SPECIES_NAMES:
        parent = random_genome(species=sp, rng=rng)
        mutant = mutate_genome(parent, parent_ref="seed_pool:9", rng=rng)
        assert mutant.species == parent.species
        assert mutant.parents == ["seed_pool:9"]
        assert len(compile_genome(mutant)) <= 1400


def test_species_procs_and_deps_loaded():
    from logotron.species import LOGO_PROCS, PROC_DEPS

    assert "tile.isocube" in LOGO_PROCS
    assert "lattice.isocubes" in LOGO_PROCS
    assert "stamp.fern" in LOGO_PROCS
    assert "_fern.branch" in PROC_DEPS.get("stamp.fern", ())
    assert "stamp.bead" in PROC_DEPS.get("ribbon.lissajous", ())
    assert "tile.isocube" in PROC_DEPS.get("lattice.isocubes", ())


def test_species_registry_handlers():
    from logotron.species import SPECIES_REGISTRY, SpeciesHandler

    assert tuple(SPECIES_REGISTRY) == ALL_SPECIES_NAMES
    assert "evergreen" not in SPECIES_NAMES
    assert "garland" not in SPECIES_NAMES
    assert set(seasonal_species_names("christmas")) == {"evergreen", "garland"}
    assert set(active_species_names("christmas")) == set(ALL_SPECIES_NAMES)
    for name, handler in SPECIES_REGISTRY.items():
        assert isinstance(handler, SpeciesHandler)
        assert handler.name == name
