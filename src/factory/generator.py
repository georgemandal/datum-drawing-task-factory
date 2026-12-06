"""Part generator: builds clean plates, injects known flaws, and builds the dimension annotations."""
import math

from . import rules as R

MM = 25.4
_i = lambda *v: [round(x * MM, 6) for x in v]
HOLE_D = {"mm": [3, 4, 5, 6, 8, 10, 12, 14, 16, 20], "inch": _i(0.125, 0.156, 0.187, 0.250, 0.312, 0.375, 0.500, 0.625, 0.750)}
SLOT_W = {"mm": [3.5, 4, 5, 6, 8, 10], "inch": _i(0.156, 0.187, 0.250, 0.312, 0.375)}
POCKET_R = {"mm": [2, 2.5, 3, 4, 5, 6], "inch": _i(0.078, 0.094, 0.125, 0.156, 0.187, 0.250)}
THICK = {"mm": [6, 8, 10, 12, 16, 20, 25], "inch": _i(0.250, 0.312, 0.375, 0.500, 0.625, 0.750, 1.000)}
CLEAN_TOLS = {"mm": [0.025, 0.05, 0.1, 0.2], "inch": _i(0.001, 0.002, 0.005, 0.010)}
FLAW_SEVERITY = {"obvious": (0.35, 0.65), "subtle": (0.75, 0.92)}

# Which flaws need which features, and what plate thickness they need.
FLAW_NEEDS = {
    "EDGE_WEB": {"hole"}, "HOLE_SPACING": {"hole"}, "DEPTH_RATIO": {"hole"}, "MIN_HOLE_DIA": {"hole"},
    "CORNER_RADIUS": {"pocket"}, "WALL_THICKNESS": {"slot_or_pocket"}, "MIN_SLOT_WIDTH": {"slot"},
    "TOLERANCE_LIMIT": {"hole"}, "FLOOR_THICKNESS": {"pocket"},
}
FLAW_THICKNESS = {"mm": {"DEPTH_RATIO": [20.0, 25.0], "MIN_HOLE_DIA": [6.0]},
                  "inch": {"DEPTH_RATIO": _i(0.750, 1.000), "MIN_HOLE_DIA": _i(0.250)}}


class Fail(Exception):
    pass


def q1(v):
    """Round to the 0.1 mm drawing grid."""
    return round(round(v * 10) / 10.0, 1)


def paper_scale(W, H):
    return min(228.0 / W, 165.0 / H, 4.0)


def min_gap(W, H):
    return max(7.0, 17.0 / paper_scale(W, H))


def _grid(v, g_in, nd=6):
    return round(round(v / MM / g_in) * g_in * MM, nd)


def snap(v, units, kind="pos"):
    """Put a length on the drawing grid: 0.1 mm, or for inch drawings 0.005 in (positions/lengths),
    0.001 in (sizes) or 0.125 in (plate width/height)."""
    if units == "mm":
        return q1(v)
    return _grid(v, {"pos": 0.005, "size": 0.001, "plate": 0.125}[kind])


def snap_tol(t, units):
    return t if units == "mm" else round(round(t / MM, 4) * MM, 6)


def snap_spec(spec, units):
    spec["units"] = units
    if units == "mm":
        return spec
    for k in ("W", "H"):
        spec[k] = snap(spec[k], units, "plate")
    for f in spec["features"]:
        for k in ("x", "y", "L", "w", "h", "depth"):
            if f.get(k) is not None:
                f[k] = snap(f[k], units, "pos")
        for k in ("d", "Wd", "r"):
            if f.get(k) is not None:
                f[k] = snap(f[k], units, "size")
        if f.get("tol") is not None:
            f["tol"] = snap_tol(f["tol"], units)
    return spec


# ------------------------------------------------------------------------------------------
def layout_ok(spec):
    """Feature centres need distinct x and y (so each has its own dimension), nothing may leave the plate."""
    W, H = spec["W"], spec["H"]
    g = min_gap(W, H)
    feats = spec["features"]
    for f in feats:
        if R.edge_wall(f, W, H) < 0.3:
            return False
    for a in range(len(feats)):
        for b in range(a + 1, len(feats)):
            if abs(feats[a]["x"] - feats[b]["x"]) < g or abs(feats[a]["y"] - feats[b]["y"]) < g:
                return False
            if R.feature_gap(feats[a], feats[b]) < 0.3:
                return False
    return True


def assign_ids(spec):
    counters = {"hole": 0, "slot": 0, "pocket": 0}
    prefix = {"hole": "H", "slot": "S", "pocket": "P"}
    order = {"hole": 0, "slot": 1, "pocket": 2}
    feats = sorted(spec["features"], key=lambda f: (order[f["type"]], f["x"]))
    for f in feats:
        counters[f["type"]] += 1
        f["id"] = f"{prefix[f['type']]}{counters[f['type']]}"
    spec["features"] = feats
    return spec


def _sample_feature(rng, spec_stub, rs, ftype, margin, units="mm"):
    W, H, T = spec_stub["W"], spec_stub["H"], spec_stub["T"]
    m = margin
    if ftype == "hole":
        ds = [d for d in HOLE_D[units]
              if d >= rs["MIN_HOLE_DIA"] * m and T / d <= rs["DEPTH_RATIO"] / m and d <= min(W, H) / 5]
        if not ds:
            raise Fail("no hole size")
        d = float(rng.choice(ds))
        f = {"type": "hole", "d": d, "depth": None, "tol": None}
        if rng.random() < 0.4:
            lo = d
            hi = min(T - rs["FLOOR_THICKNESS"] * m * 1.02, rs["DEPTH_RATIO"] * d / m)
            if hi - lo >= 1.0:
                f["depth"] = q1(rng.uniform(lo, hi) - 0.05)
                if f["depth"] < lo or T - f["depth"] < rs["FLOOR_THICKNESS"] * m:
                    f["depth"] = None
        ext = d / 2.0
        f["ex"], f["ey"] = ext, ext
        return f
    if ftype == "slot":
        wds = [w for w in SLOT_W[units] if w >= rs["MIN_SLOT_WIDTH"] * m]
        wd = float(rng.choice(wds))
        L = q1(rng.uniform(wd * 2.5, min(45.0, W / 2.5)))
        return {"type": "slot", "L": L, "Wd": wd, "ex": L / 2, "ey": wd / 2}
    if ftype == "pocket":
        w = q1(rng.uniform(16, min(46.0, W / 2.5)))
        h = q1(rng.uniform(12, min(32.0, H / 2.2)))
        rs_ok = [r for r in POCKET_R[units] if r >= rs["CORNER_RADIUS"] * m and r <= min(w, h) / 2 - 2]
        if not rs_ok:
            raise Fail("no radius")
        r = float(rng.choice(rs_ok))
        dmax = T - rs["FLOOR_THICKNESS"] * m * 1.02
        if dmax < 2.0:
            raise Fail("plate too thin for a pocket")
        depth = q1(rng.uniform(2.0, dmax) - 0.05)
        if depth < 2.0:
            depth = 2.0
        return {"type": "pocket", "w": w, "h": h, "r": r, "depth": depth, "ex": w / 2, "ey": h / 2}
    raise ValueError(ftype)


MODE = {"hard": False}   # set by the pipeline: hard mode = bigger plates, more features, more near-limit decoys


def make_clean_spec(rng, rs, need=(), T=None, n_total=(4, 6), margin=1.25, decoys=0, min_holes=2, units="mm", tries=None):
    for _ in range(tries or (400 if MODE["hard"] else 120)):
        try:
            return _try_make(rng, rs, need, T, n_total, margin, decoys, min_holes, units)
        except Fail:
            continue
    raise Fail("could not build a clean part")


def _try_make(rng, rs, need, T, n_total, margin, decoys, min_holes, units):
    hard = MODE["hard"]
    W = snap(rng.uniform(140, 200) if hard else rng.uniform(70, 160), units, "plate")
    H = snap(rng.uniform(95, 135) if hard else rng.uniform(50, 110), units, "plate")
    Tt = T if T else float(rng.choice(THICK[units]))
    spec = {"W": W, "H": H, "T": Tt, "material": "AL 6061-T6", "units": units, "features": []}
    gap_xy = min_gap(W, H)

    plan = []
    for n in need:
        plan.append("slot" if n == "slot_or_pocket" and rng.random() < 0.5 else
                    "pocket" if n == "slot_or_pocket" else n)
    holes_have = plan.count("hole")
    for _ in range(max(0, min_holes - holes_have)):
        plan.append("hole")
    target = rng.randint(*n_total)
    while len(plan) < target:
        plan.append(rng.choices(["hole", "slot", "pocket"], weights=[0.62, 0.18, 0.20])[0])
    # keep at most 2 pockets / 2 slots
    cap = 3 if hard else 2
    plan = [p for i, p in enumerate(plan) if plan[:i + 1].count(p) <= (cap if p != "hole" else 99)]
    if "pocket" in plan and Tt - rs["FLOOR_THICKNESS"] * margin * 1.02 < 2.0:
        plan = [p for p in plan if p != "pocket"]
        if "pocket" in need:
            raise Fail("pocket needed but plate too thin")
    order = {"pocket": 0, "slot": 1, "hole": 2}
    plan.sort(key=lambda p: order[p])

    placed = []
    for idx, ftype in enumerate(plan):
        ok = False
        decoy = idx < decoys
        for _ in range(400):
            m_here = rng.uniform(1.06, 1.15) if decoy else margin
            f = _sample_feature(rng, spec, rs, ftype, m_here, units)
            lo_x, hi_x = f["ex"] + 1.0, W - f["ex"] - 1.0
            lo_y, hi_y = f["ey"] + 1.0, H - f["ey"] - 1.0
            if hi_x <= lo_x or hi_y <= lo_y:
                continue
            f["x"], f["y"] = q1(rng.uniform(lo_x, hi_x)), q1(rng.uniform(lo_y, hi_y))
            cand = dict(spec, features=placed + [dict(f, id=f"X{idx}")])
            cand["features"][-1]["id"] = f"X{idx}"
            for k, g in enumerate(cand["features"][:-1]):
                g.setdefault("id", f"X{k}")
            if not layout_ok(cand):
                continue
            if R.check_part(cand, rs, m_here if decoy else margin):
                continue
            placed.append(dict(f, id=f"X{idx}"))
            ok = True
            break
        if not ok:
            raise Fail("placement failed")
    spec["features"] = placed
    for f in spec["features"]:
        f.pop("ex", None)
        f.pop("ey", None)
        if f["type"] == "hole" and rng.random() < 0.5:
            f["tol"] = float(rng.choice([t for t in CLEAN_TOLS[units] if t >= rs["TOLERANCE_LIMIT"] * margin]))
    snap_spec(spec, units)
    if not layout_ok(spec):
        raise Fail("layout after snapping")
    assign_ids(spec)
    if R.check_part(spec, rs):
        raise Fail("clean part is not clean")
    if not R.is_stable(spec, rs):
        raise Fail("borderline")
    return spec


# ------------------------------------------------------------------------------------------
# Flaw injection (shop rules).  Each returns the list of (key, rule) it intends, or None.
# ------------------------------------------------------------------------------------------
def _frac(rng, severity):
    lo, hi = FLAW_SEVERITY[severity]
    return rng.uniform(lo, hi)


def _pick(rng, spec, kinds, avoid):
    c = [f for f in spec["features"] if f["type"] in kinds and f["id"] not in avoid]
    return rng.choice(c) if c else None


def inject(spec, rs, rng, flaw, severity, avoid):
    W, H, T = spec["W"], spec["H"], spec["T"]
    units = spec.get("units", "mm")
    fr = _frac(rng, severity)
    if flaw == "EDGE_WEB":
        f = _pick(rng, spec, {"hole"}, avoid)
        if not f:
            return None
        web = fr * rs["EDGE_WEB"] * f["d"]
        side = rng.choice(["L", "R", "B", "T"])
        if side == "L":
            f["x"] = q1(web + f["d"] / 2)
        elif side == "R":
            f["x"] = q1(W - web - f["d"] / 2)
        elif side == "B":
            f["y"] = q1(web + f["d"] / 2)
        else:
            f["y"] = q1(H - web - f["d"] / 2)
        avoid.add(f["id"])
        return [(f["id"], "EDGE_WEB")]
    if flaw == "HOLE_SPACING":
        holes = [f for f in spec["features"] if f["type"] == "hole" and f["id"] not in avoid]
        if len(holes) < 2:
            return None
        a, b = rng.sample(holes, 2)
        dist = (a["d"] + b["d"]) / 2 + fr * rs["HOLE_SPACING"] * min(a["d"], b["d"])
        ang = rng.choice([0, 45, 90, 135, 180, 225, 270, 315]) + rng.uniform(-8, 8)
        b["x"] = q1(a["x"] + dist * math.cos(math.radians(ang)))
        b["y"] = q1(a["y"] + dist * math.sin(math.radians(ang)))
        avoid.update([a["id"], b["id"]])
        return [(R.pair_key([a["id"], b["id"]]), "HOLE_SPACING")]
    if flaw == "DEPTH_RATIO":
        f = _pick(rng, spec, {"hole"}, avoid)
        if not f:
            return None
        mult = 1.0 + (1.0 - fr) * 0.9 if severity == "obvious" else rng.uniform(1.05, 1.2)
        d = q1(T / (rs["DEPTH_RATIO"] * mult))
        if d < rs["MIN_HOLE_DIA"] * 1.05:
            return None
        f["d"], f["depth"] = d, None
        avoid.add(f["id"])
        return [(f["id"], "DEPTH_RATIO")]
    if flaw == "MIN_HOLE_DIA":
        f = _pick(rng, spec, {"hole"}, avoid)
        if not f:
            return None
        d = q1(max(1.0, fr * rs["MIN_HOLE_DIA"]))
        f["d"], f["depth"] = d, None
        avoid.add(f["id"])
        return [(f["id"], "MIN_HOLE_DIA")]
    if flaw == "CORNER_RADIUS":
        f = _pick(rng, spec, {"pocket"}, avoid)
        if not f:
            return None
        r = q1(fr * rs["CORNER_RADIUS"] * (0.6 if severity == "obvious" else 1.0))
        f["r"] = r if r >= 0.3 else 0.0
        avoid.add(f["id"])
        return [(f["id"], "CORNER_RADIUS")]
    if flaw == "WALL_THICKNESS":
        f = _pick(rng, spec, {"slot", "pocket"}, avoid)
        if not f:
            return None
        wall = fr * rs["WALL_THICKNESS"]
        ex = f["L"] / 2 if f["type"] == "slot" else f["w"] / 2
        ey = f["Wd"] / 2 if f["type"] == "slot" else f["h"] / 2
        side = rng.choice(["L", "R", "B", "T"])
        if side == "L":
            f["x"] = q1(wall + ex)
        elif side == "R":
            f["x"] = q1(W - wall - ex)
        elif side == "B":
            f["y"] = q1(wall + ey)
        else:
            f["y"] = q1(H - wall - ey)
        avoid.add(f["id"])
        return [(f["id"], "WALL_THICKNESS")]
    if flaw == "MIN_SLOT_WIDTH":
        f = _pick(rng, spec, {"slot"}, avoid)
        if not f:
            return None
        f["Wd"] = q1(max(1.0, fr * rs["MIN_SLOT_WIDTH"]))
        avoid.add(f["id"])
        return [(f["id"], "MIN_SLOT_WIDTH")]
    if flaw == "TOLERANCE_LIMIT":
        f = _pick(rng, spec, {"hole"}, avoid)
        if not f:
            return None
        if units == "mm":
            f["tol"] = float(rng.choice([0.005, 0.01])) if severity == "obvious" else 0.015
        else:
            f["tol"] = round((rng.choice([0.0002, 0.0004]) if severity == "obvious" else 0.0006) * MM, 6)
        avoid.add(f["id"])
        return [(f["id"], "TOLERANCE_LIMIT")]
    if flaw == "FLOOR_THICKNESS":
        f = _pick(rng, spec, {"pocket"}, avoid)
        if not f:
            return None
        floor = fr * rs["FLOOR_THICKNESS"]
        f["depth"] = q1(T - floor)
        avoid.add(f["id"])
        return [(f["id"], "FLOOR_THICKNESS")]
    raise ValueError(flaw)


def make_flawed_spec(rng, rs, flaws, severity, decoys=1, units="mm"):
    """Build a part that violates exactly the requested rules. `flaws` is a list of rule codes."""
    needs = set()
    for fl in flaws:
        needs |= FLAW_NEEDS[fl]
    Ts = None
    for fl in flaws:
        if fl in FLAW_THICKNESS[units]:
            Ts = set(FLAW_THICKNESS[units][fl]) if Ts is None else Ts & set(FLAW_THICKNESS[units][fl])
    if Ts is not None and not Ts:
        raise Fail("incompatible flaws")
    need = list(needs)
    if "hole" in needs and "HOLE_SPACING" in flaws:
        need += ["hole"]
    for _ in range(80):
        T = float(rng.choice(sorted(Ts))) if Ts else None
        try:
            spec = make_clean_spec(rng, rs, need=need, T=T, n_total=(7, 10) if MODE["hard"] else (4, 6), decoys=max(decoys, 3) if MODE["hard"] else decoys, min_holes=3, units=units, tries=100)
        except Fail:
            continue
        intended, avoid, ok = [], set(), True
        for fl in flaws:
            got = inject(spec, rs, rng, fl, severity, avoid)
            if got is None:
                ok = False
                break
            intended += got
        if not ok:
            continue
        snap_spec(spec, units)
        if not layout_ok(spec):
            continue
        viol = R.check_part(spec, rs)
        if R.violation_set(viol) != set(intended) or not R.is_stable(spec, rs):
            continue
        return spec, viol
    raise Fail("could not build flawed part for " + ",".join(flaws))


# ------------------------------------------------------------------------------------------
# Dimension annotations
# ------------------------------------------------------------------------------------------
def fmt(v, units="mm"):
    return f"{v:.1f}" if units == "mm" else f"{v / MM:.3f}"


def fmt_tol(t, units="mm"):
    return f"{t:g}" if units == "mm" else f"{round(t / MM, 4):g}"


def callout(f, units="mm"):
    t = f["type"]
    if t == "hole":
        s = "\u00d8" + fmt(f["d"], units)
        if f.get("tol") is not None:
            s += f" \u00b1{fmt_tol(f['tol'], units)}"
        s += " THRU" if f["depth"] is None else f" DEPTH {fmt(f['depth'], units)}"
        return s
    if t == "slot":
        return f"SLOT {fmt(f['L'], units)} x {fmt(f['Wd'], units)} THRU"
    return f"POCKET {fmt(f['w'], units)} x {fmt(f['h'], units)}, R{fmt(f['r'], units)}, DEPTH {fmt(f['depth'], units)}"


def build_annotations(spec):
    """The complete, correct dimension scheme. Returns dict with chain_x, ord_y, overall, size."""
    units = spec.get("units", "mm")
    W, H = spec["W"], spec["H"]
    feats = sorted(spec["features"], key=lambda f: f["x"])
    xs = [0.0] + [f["x"] for f in feats] + [W]
    chain = []
    for i in range(len(xs) - 1):
        left = "EDGE" if i == 0 else feats[i - 1]["id"]
        right = "EDGE" if i == len(xs) - 2 else feats[i]["id"]
        chain.append({"from": left, "to": right, "value": snap(xs[i + 1] - xs[i], units, "pos") if units == "mm"
                      else round(xs[i + 1] - xs[i], 6)})
    return {
        "units": units,
        "overall_x": W,
        "overall_y": H,
        "chain_x": chain,
        "ord_y": {f["id"]: f["y"] for f in spec["features"]},
        "size": {f["id"]: callout(f, units) for f in spec["features"]},
    }


DIM_FLAWS = ["MISSING_SIZE", "MISSING_POSITION", "CHAIN_MISMATCH"]


def inject_dimension_flaw(ann, spec, rng, flaw, severity, avoid):
    """Damage the annotations. Returns the (key, issue) it intends."""
    units = spec.get("units", "mm")
    feats = [f for f in spec["features"] if f["id"] not in avoid]
    if flaw == "MISSING_SIZE":
        if not feats:
            return None
        f = rng.choice(feats)
        del ann["size"][f["id"]]
        avoid.add(f["id"])
        return (f["id"], "MISSING_DIMENSION")
    if flaw == "MISSING_POSITION":
        if not feats:
            return None
        f = rng.choice(feats)
        del ann["ord_y"][f["id"]]
        avoid.add(f["id"])
        return (f["id"], "MISSING_DIMENSION")
    if flaw == "CHAIN_MISMATCH":
        if "CHAIN_X" in avoid:
            return None
        delta = round(rng.uniform(0.2, 0.4) if severity == "subtle" else rng.uniform(1.0, 4.0), 1)
        delta *= rng.choice([-1, 1])
        if rng.random() < 0.75:
            seg = rng.choice(ann["chain_x"])
            seg["value"] = snap(seg["value"] + delta, units, "pos")
            if seg["value"] <= 0:
                seg["value"] = snap(abs(delta) + 1, units, "pos")
        else:
            ann["overall_x"] = snap(ann["overall_x"] + delta, units, "pos")
        avoid.add("CHAIN_X")
        return ("CHAIN_X", "CHAIN_MISMATCH")
    raise ValueError(flaw)


def check_dimensioning(spec, ann, rs):
    """Reference check of the annotations against the part. Returns list of (key, issue)."""
    issues = []
    for f in spec["features"]:
        if f["id"] not in ann["size"] or f["id"] not in ann["ord_y"]:
            issues.append((f["id"], "MISSING_DIMENSION"))
    total = sum(s["value"] for s in ann["chain_x"])
    if abs(total - ann["overall_x"]) > rs["CHAIN_TOLERANCE"]:
        issues.append(("CHAIN_X", "CHAIN_MISMATCH"))
    return sorted(set(issues))
