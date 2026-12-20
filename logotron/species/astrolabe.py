from __future__ import annotations

import json
import math
import random
import textwrap

from .base import SpeciesGenome, SpeciesHandler, quote_color

PROCS: dict[str, str] = {
    "ast.orb": textwrap.dedent(
        """\
        to ast.orb :rx :ry :t :n :k :tk :ps :col
         setpencolor :col setpensize :ps
         localmake "ct (cos :t) localmake "st (sin :t)
         repeat (:n + 1) [
          localmake "i (repcount - 1)
          localmake "a (:i * ((360 * :k) / :n))
          localmake "ex (:rx * (cos :a)) localmake "ey (:ry * (sin :a))
          localmake "x ((:ex * :ct) - (:ey * :st))
          localmake "y ((:ex * :st) + (:ey * :ct))
          ifelse :i = 0 [pu setxy :x :y pd] [setxy :x :y]
          if :tk > 0 [if (modulo :i :tk) = 0 [setxy (:x * 1.07) (:y * 1.07) setxy :x :y] ]
         ]
        end"""
    ),
    "ast.gem": textwrap.dedent(
        """\
        to ast.gem :cx :cy :r :s :rot :col
         setpencolor :col setpensize 1
         pu setxy (:cx + (:r * (cos :rot))) (:cy + (:r * (sin :rot))) pd
         filled :col [repeat :s [
          localmake "a (:rot + (repcount * (360 / :s)))
          setxy (:cx + (:r * (cos :a))) (:cy + (:r * (sin :a)))
         ] ]
        end"""
    ),
}


def _lnum(v: int) -> str:
    return f"({v})" if v < 0 else str(v)


def _valid_ks(n: int) -> list[int]:
    ks = [k for k in range(2, (n + 1) // 2) if math.gcd(n, k) == 1]
    return ks or [1]


def _clamp_ellipse(
    rx: int, ry: int, tilt: int, max_w: int = 296, max_h: int = 200
) -> tuple[int, int]:
    rad = math.radians(tilt)
    mx = math.hypot(rx * math.cos(rad), ry * math.sin(rad))
    my = math.hypot(rx * math.sin(rad), ry * math.cos(rad))
    scale = min(1.0, max_w / mx if mx > 0 else 1.0, max_h / my if my > 0 else 1.0)
    return max(40, int(rx * scale)), max(30, int(ry * scale))


def _ellipse_point(rx: int, ry: int, tilt: int, theta: int) -> tuple[int, int]:
    tr = math.radians(tilt)
    ar = math.radians(theta)
    ex = rx * math.cos(ar)
    ey = ry * math.sin(ar)
    x = round(ex * math.cos(tr) - ey * math.sin(tr))
    y = round(ex * math.sin(tr) + ey * math.cos(tr))
    return x, y


class AstrolabeSpecies(SpeciesHandler):
    name = "astrolabe"
    procs = PROCS

    def random(self, pal_idx: int, colors: list[str], rng: random.Random) -> SpeciesGenome:
        subtype = rng.choice(["ecliptic", "armillary"])
        if subtype == "ecliptic":
            outer_rx = rng.randint(250, 282)
            outer_ry = rng.randint(172, 192)
            t1 = rng.choice([-1, 1]) * rng.randint(16, 38)
            rx1, ry1 = _clamp_ellipse(rng.randint(215, 258), rng.randint(86, 126), t1)
            t2 = -t1 + rng.randint(-8, 8)
            rx2, ry2 = _clamp_ellipse(rng.randint(195, 245), rng.randint(78, 118), t2)
            inner_r = rng.randint(120, 148)
        else:
            outer_rx = rng.randint(174, 190)
            outer_ry = outer_rx
            t1 = rng.randint(-12, 12)
            rx1, ry1 = _clamp_ellipse(rng.randint(268, 294), rng.randint(58, 88), t1)
            t2 = rng.choice([-1, 1]) * rng.randint(10, 26)
            rx2, ry2 = _clamp_ellipse(rng.randint(86, 130), rng.randint(165, 194), t2)
            inner_r = rng.randint(114, 138)

        star_n = rng.choice([7, 8, 9, 10, 11, 12, 13])
        star_k = rng.choice(_valid_ks(star_n))
        gems = [
            {"ring": 0, "theta": rng.randint(15, 165), "r": rng.randint(10, 14), "sides": rng.choice([4, 6, 8])},
            {"ring": 1, "theta": rng.randint(195, 345), "r": rng.randint(9, 13), "sides": rng.choice([4, 6, 8])},
            {"ring": 2, "theta": rng.randint(0, 359), "r": rng.randint(8, 11), "sides": rng.choice([4, 6])},
        ]
        params = {
            "outer_rx": outer_rx,
            "outer_ry": outer_ry,
            "outer_tk": rng.choice([3, 4, 6]),
            "inner_r": inner_r,
            "inner_tk": rng.choice([0, 4, 6]),
            "rings": [
                {"rx": rx1, "ry": ry1, "tilt": t1, "ps": 2},
                {"rx": rx2, "ry": ry2, "tilt": t2, "ps": rng.choice([1, 2])},
            ],
            "star_n": star_n,
            "star_k": star_k,
            "star_r": rng.randint(76, 106),
            "star_rot": rng.randint(0, 35),
            "hub_r": rng.randint(14, 21),
            "hub_sides": rng.choice([6, 8, 12]),
            "gems": gems,
        }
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
        if parent.subtype == "armillary":
            r = max(168, min(192, int(params.get("outer_rx", 182)) + rng.randint(-8, 8)))
            params["outer_rx"] = r
            params["outer_ry"] = r
        else:
            params["outer_rx"] = max(240, min(284, int(params.get("outer_rx", 270)) + rng.randint(-12, 12)))
            params["outer_ry"] = max(166, min(193, int(params.get("outer_ry", 184)) + rng.randint(-8, 8)))

        params["inner_r"] = max(108, min(154, int(params.get("inner_r", 136)) + rng.randint(-10, 10)))
        for ring in params.get("rings", []):
            tilt = max(-55, min(55, int(ring.get("tilt", 20)) + rng.randint(-10, 10)))
            rx = max(70, min(296, int(ring.get("rx", 220)) + rng.randint(-16, 16)))
            ry = max(50, min(195, int(ring.get("ry", 100)) + rng.randint(-14, 14)))
            rx, ry = _clamp_ellipse(rx, ry, tilt)
            ring["rx"], ring["ry"], ring["tilt"] = rx, ry, tilt

        n = max(7, min(13, int(params.get("star_n", 11)) + (rng.choice([-1, 0, 1]) if rng.random() < 0.35 else 0)))
        ks = _valid_ks(n)
        k = int(params.get("star_k", ks[0]))
        params["star_n"] = n
        params["star_k"] = k if k in ks else rng.choice(ks)
        params["star_r"] = max(68, min(110, int(params.get("star_r", 92)) + rng.randint(-8, 8)))
        params["star_rot"] = (int(params.get("star_rot", 15)) + rng.randint(-15, 15)) % 360
        params["hub_r"] = max(12, min(22, int(params.get("hub_r", 17)) + rng.randint(-3, 3)))
        for gem in params.get("gems", []):
            gem["theta"] = (int(gem.get("theta", 45)) + rng.randint(-28, 28)) % 360
            gem["r"] = max(7, min(15, int(gem.get("r", 10)) + rng.randint(-2, 2)))
        return SpeciesGenome(self.name, parent.subtype, pal_idx, params, parents)

    def crossover(
        self,
        a: SpeciesGenome,
        b: SpeciesGenome,
        pal_idx: int,
        colors: list[str],
        parents: list[str],
        rng: random.Random,
    ) -> SpeciesGenome | None:
        take_a = rng.random() < 0.5
        base = a.params if take_a else b.params
        other = b.params if take_a else a.params
        subtype = a.subtype if take_a else b.subtype
        params = json.loads(json.dumps(base))
        if len(other.get("rings", [])) >= 2 and len(params.get("rings", [])) >= 2:
            params["rings"][1] = json.loads(json.dumps(other["rings"][1]))
        if "star_n" in other:
            n = max(7, min(13, int(other["star_n"])))
            ks = _valid_ks(n)
            k = int(other.get("star_k", ks[0]))
            params["star_n"] = n
            params["star_k"] = k if k in ks else ks[0]
            params["star_r"] = int(other.get("star_r", params.get("star_r", 92)))
        if "gems" in other:
            params["gems"] = json.loads(json.dumps(other["gems"]))
        return SpeciesGenome(self.name, subtype, pal_idx, params, parents)

    def compile(self, genome: SpeciesGenome, colors: list[str]) -> tuple[set[str], list[str]]:
        p = genome.params
        c0, c1, c2, c3 = (colors[i % len(colors)] for i in range(4))
        orx = int(p.get("outer_rx", 275))
        ory = int(p.get("outer_ry", 185))
        otk = int(p.get("outer_tk", 3))
        ir = int(p.get("inner_r", 136))
        itk = int(p.get("inner_tk", 4))
        rings = p.get("rings", [])
        ax_x = min(302, max(orx, max((int(r["rx"]) for r in rings), default=orx)))

        body: list[str] = [
            f"ast.orb {ir} {ir} 0 48 1 {itk} 1 {quote_color(c3)}",
            f"pu setxy {_lnum(-ax_x)} 0 pd setxy {ax_x} 0 pu setxy 0 {_lnum(-ory)} pd setxy 0 {ory}",
            f"ast.orb {orx} {ory} 0 72 1 {otk} 2 {quote_color(c0)}",
        ]
        for idx, ring in enumerate(rings[:2]):
            col = c1 if idx == 0 else c2
            rx, ry = _clamp_ellipse(int(ring["rx"]), int(ring["ry"]), int(ring["tilt"]))
            body.append(
                f"ast.orb {rx} {ry} {_lnum(int(ring['tilt']))} 60 1 0 {int(ring.get('ps', 2))} {quote_color(col)}"
            )

        sn = int(p.get("star_n", 11))
        sk = int(p.get("star_k", 4))
        sr = int(p.get("star_r", 92))
        srot = int(p.get("star_rot", 15))
        body.append(f"ast.orb {sr} {sr} {_lnum(srot)} {sn} {sk} 0 2 {quote_color(c0)}")

        hub_r = int(p.get("hub_r", 17))
        hub_s = int(p.get("hub_sides", 8))
        body.append(f"ast.gem 0 0 {hub_r} {hub_s} 22 {quote_color(c1)}")
        body.append(f"ast.gem 0 0 {max(5, hub_r // 2)} {hub_s} 22 {quote_color(c3)}")

        gem_cols = [c2, c1, c0]
        for gidx, gem in enumerate(p.get("gems", [])[:3]):
            r_idx = int(gem.get("ring", 0))
            if r_idx < len(rings):
                rrx, rry = _clamp_ellipse(
                    int(rings[r_idx]["rx"]), int(rings[r_idx]["ry"]), int(rings[r_idx]["tilt"])
                )
                rtilt = int(rings[r_idx]["tilt"])
            else:
                rrx, rry, rtilt = ir, ir, 0
            gx, gy = _ellipse_point(rrx, rry, rtilt, int(gem.get("theta", 45)))
            gr = int(gem.get("r", 10))
            gx = max(-308 + gr, min(308 - gr, gx))
            gy = max(-213 + gr, min(213 - gr, gy))
            gs = int(gem.get("sides", 6))
            body.append(
                f"ast.gem {_lnum(gx)} {_lnum(gy)} {gr} {gs} 0 {quote_color(gem_cols[gidx % len(gem_cols)])}"
            )

        return {"ast.orb", "ast.gem"}, body
