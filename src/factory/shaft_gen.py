"""Turned-shaft family: clean part generator, shop-rule engine, flaw injection and dimension annotations.

Internal lengths are always millimetres. Inch drawings are generated on inch grids (so every printed number is exact)
and converted. A shaft is a row of cylindrical sections S1..Sn with optional keyways, threads, grooves and cross holes.
"""
import math

from . import generator as G
from . import rules as R

Fail = G.Fail
MM = 25.4

DIA = {"mm": [10, 12, 14, 15, 16, 18, 20, 22, 24, 25, 28, 30, 32, 35, 38, 40, 45, 50],
       "inch": [0.375, 0.5, 0.625, 0.75, 0.875, 1.0, 1.125, 1.25, 1.5, 1.75, 2.0]}
THREAD = {"mm": {10: [1.0, 1.25, 1.5], 12: [1.25, 1.5, 1.75], 14: [1.5], 16: [1.5, 2.0], 18: [1.5, 2.0],
                 20: [1.5, 2.0, 2.5], 22: [1.5, 2.0], 24: [2.0, 3.0], 30: [2.0, 3.5]},
          "inch": {0.375: [16, 24], 0.5: [13, 20], 0.625: [11, 18], 0.75: [10, 16], 0.875: [9, 14], 1.0: [8, 12], 1.25: [7, 12]}}
COARSE_TPI = {0.375: 16, 0.5: 13, 0.625: 11, 0.75: 10, 0.875: 9, 1.0: 8, 1.25: 7}
SEC_LEN = {"mm": (20.0, 80.0), "inch": (0.75, 3.25)}
SEC_LEN_HARD = {"mm": (18.0, 55.0), "inch": (0.70, 2.25)}
GRID = {"mm": 0.5, "inch": 0.025}          # axial positions and lengths
T_GRID = {"mm": 0.1, "inch": 0.005}        # keyway depth, tolerances etc.
KW_B = {"mm": [4, 5, 6, 8, 10, 12], "inch": [0.125, 0.25, 0.375]}
KW_TMIN = {"mm": 1.0, "inch": 0.04}
CHAMFER = {"mm": [0.5, 1.0, 1.5, 2.0], "inch": [0.02, 0.04, 0.06]}
XHOLE = {"mm": [3, 4, 5, 6, 8, 10], "inch": [0.125, 0.156, 0.188, 0.25, 0.312, 0.375]}
GROOVE_W = {"mm": [2, 2.5, 3, 4], "inch": [0.08, 0.12, 0.16]}
GROOVE_D = {"mm": [0.5, 1.0, 1.5], "inch": [0.02, 0.04, 0.06]}
TOLS = {"mm": [0.03, 0.05, 0.1], "inch": [0.001, 0.002, 0.005]}
NAMES = ["AXLE STUB", "GEAR SHAFT", "PULLEY SHAFT", "PUMP SHAFT", "SPINDLE", "DRIVE SHAFT", "COUNTERSHAFT",
         "MOTOR SHAFT", "STEERING SHAFT", "FAN SHAFT"]
MATERIALS = ["STEEL C45", "STEEL EN8", "STAINLESS 304", "ALLOY STEEL 4140"]
SHAFT_FLAWS = ["SHAFT_SLENDER", "KEYWAY_DEPTH_RATIO", "KEYWAY_RUNOUT", "CROSS_HOLE_RATIO", "THREAD_LENGTH",
               "ADJACENT_STEP", "MIN_HOLE_DIA", "TOLERANCE_LIMIT"]
FLAW_NEEDS = {"KEYWAY_DEPTH_RATIO": "keyway", "KEYWAY_RUNOUT": "keyway", "CROSS_HOLE_RATIO": "cross",
              "MIN_HOLE_DIA": "cross", "THREAD_LENGTH": "thread"}


def conv(units):
    return (lambda v: v) if units == "mm" else (lambda v: round(v * MM, 6))


def disp(v, units):
    return v if units == "mm" else v / MM


def fl(v, g):
    return round(math.floor(v / g + 1e-9) * g, 6)


def ce(v, g):
    return round(math.ceil(v / g - 1e-9) * g, 6)


# ------------------------------------------------------------------------------------------
# structure helpers
# ------------------------------------------------------------------------------------------
def relayout(spec):
    x = 0.0
    for s in spec["sections"]:
        s["x0"] = round(x, 6)
        x += s["l"]
        s["x1"] = round(x, 6)
    spec["L"] = round(x, 6)
    return spec


def sec_of(spec, sid):
    for s in spec["sections"]:
        if s["id"] == sid:
            return s
    raise KeyError(sid)


def all_features(spec):
    out = []
    for kind in ("keyways", "threads", "grooves", "cross"):
        out += spec[kind]
    return out


def feat_interval(spec, f):
    """(start, end) of a feature along the axis, absolute mm."""
    s = sec_of(spec, f["sec"])
    if f["id"][0] == "K":
        return s["x0"] + f["s"], s["x0"] + f["s"] + f["kl"]
    if f["id"][0] == "G":
        return s["x0"] + f["s"], s["x0"] + f["s"] + f["w"]
    if f["id"][0] == "X":
        c = s["x0"] + f["s"]
        return c - f["d"] / 2, c + f["d"] / 2
    if f["end"] == "LEFT":
        return s["x0"], s["x0"] + f["l"]
    return s["x1"] - f["l"], s["x1"]


def assign_ids(spec):
    for k, pre in (("keyways", "K"), ("threads", "T"), ("grooves", "G"), ("cross", "X")):
        for f in spec[k]:
            f["id"] = pre + "0"
        spec[k].sort(key=lambda f: feat_interval(spec, f)[0])
        for i, f in enumerate(spec[k], start=1):
            f["id"] = f"{pre}{i}"
    return spec


# ------------------------------------------------------------------------------------------
# shop rules
# ------------------------------------------------------------------------------------------
def check_shaft(spec, rs, margin=1.0, use_m=False):
    """List of violations (same dict layout as the plate engine). margin>1 = stricter. With use_m the per-feature
    margin stored in f['m'] (near-limit decoys) replaces `margin` for that feature."""
    out = []
    V = R._viol
    secs = spec["sections"]
    dmin = min(s["d"] for s in secs)
    mg = margin
    if spec["L"] / dmin > rs["SHAFT_SLENDER"] / mg:
        out.append(V("SHAFT_SLENDER", ["SHAFT"], spec["L"] / dmin, rs["SHAFT_SLENDER"],
                     f"SHAFT: overall length / smallest diameter = {spec['L']:g}/{dmin:g} = {spec['L'] / dmin:.2f}; limit is {rs['SHAFT_SLENDER']:g}."))
    for a, b in zip(secs, secs[1:]):
        step = abs(a["d"] - b["d"])
        if step < rs["ADJACENT_STEP"] * mg:
            out.append(V("ADJACENT_STEP", [a["id"], b["id"]], step, rs["ADJACENT_STEP"],
                         f"{a['id']}-{b['id']}: diameter step is {step:.2f} mm; needs at least {rs['ADJACENT_STEP']:g} mm."))
    for s in secs:
        if s.get("tol") is not None and s["tol"] < rs["TOLERANCE_LIMIT"] * mg:
            out.append(V("TOLERANCE_LIMIT", [s["id"]], s["tol"], rs["TOLERANCE_LIMIT"],
                         f"{s['id']}: tolerance +/-{s['tol']:g} is tighter than the +/-{rs['TOLERANCE_LIMIT']:g} limit."))
    for k in spec["keyways"]:
        m = k.get("m", margin) if use_m else margin
        s = sec_of(spec, k["sec"])
        ratio = k["t"] / s["d"]
        if ratio > rs["KEYWAY_DEPTH_RATIO"] / m:
            out.append(V("KEYWAY_DEPTH_RATIO", [k["id"]], ratio, rs["KEYWAY_DEPTH_RATIO"],
                         f"{k['id']}: keyway depth / diameter = {k['t']:g}/{s['d']:g} = {ratio:.3f}; limit is {rs['KEYWAY_DEPTH_RATIO']:g}."))
        run = min(k["s"], s["l"] - k["s"] - k["kl"])
        if run < rs["KEYWAY_RUNOUT"] * m:
            out.append(V("KEYWAY_RUNOUT", [k["id"]], run, rs["KEYWAY_RUNOUT"],
                         f"{k['id']}: keyway ends {run:.2f} mm from the end of its section; needs at least {rs['KEYWAY_RUNOUT']:g} mm."))
    for x in spec["cross"]:
        m = x.get("m", margin) if use_m else margin
        s = sec_of(spec, x["sec"])
        if x["d"] > rs["CROSS_HOLE_RATIO"] * s["d"] / m:
            out.append(V("CROSS_HOLE_RATIO", [x["id"]], x["d"] / s["d"], rs["CROSS_HOLE_RATIO"],
                         f"{x['id']}: cross hole / section diameter = {x['d']:g}/{s['d']:g} = {x['d'] / s['d']:.3f}; limit is {rs['CROSS_HOLE_RATIO']:g}."))
        if x["d"] < rs["MIN_HOLE_DIA"] * m:
            out.append(V("MIN_HOLE_DIA", [x["id"]], x["d"], rs["MIN_HOLE_DIA"],
                         f"{x['id']}: hole diameter {x['d']:g} mm is below the {rs['MIN_HOLE_DIA']:g} mm minimum."))
    for t in spec["threads"]:
        m = t.get("m", margin) if use_m else margin
        if t["l"] > rs["THREAD_LENGTH"] * t["dia"] / m:
            out.append(V("THREAD_LENGTH", [t["id"]], t["l"] / t["dia"], rs["THREAD_LENGTH"],
                         f"{t['id']}: thread length / major diameter = {t['l']:g}/{t['dia']:g} = {t['l'] / t['dia']:.2f}; limit is {rs['THREAD_LENGTH']:g}."))
    out.sort(key=lambda v: (v["rule"], v["key"]))
    return out


def is_stable(spec, rs, delta=0.03):
    return R.violation_set(check_shaft(spec, rs, 1 + delta)) == R.violation_set(check_shaft(spec, rs, 1 - delta))


# ------------------------------------------------------------------------------------------
# clean part generation
# ------------------------------------------------------------------------------------------
def _overlaps(spec, placed, a, b, gap=3.0):
    for (p, q) in placed:
        if a < q + gap and b > p - gap:
            return True
    return False


def make_clean_shaft(rng, rs, units="mm", need=(), n_sec=(3, 5), n_feat=(2, 4), decoys=0, margin=1.25, hard=False):
    for _ in range(300):
        try:
            return _try_shaft(rng, rs, units, list(need), n_sec, n_feat, decoys, margin, hard)
        except Fail:
            continue
    raise Fail("could not build a clean shaft")


def _try_shaft(rng, rs, units, need, n_sec, n_feat, decoys, margin, hard):
    U = conv(units)
    grid, tg = GRID[units], T_GRID[units]
    lo, hi = (SEC_LEN_HARD if hard else SEC_LEN)[units]
    n = rng.randint(*n_sec)
    dl = DIA[units]
    min_step = 2.0 if units == "mm" else 0.125
    dd = []
    for _ in range(n):
        for _t in range(40):
            d = rng.choice(dl)
            if not dd or abs(d - dd[-1]) >= min_step - 1e-9:
                dd.append(d)
                break
        else:
            raise Fail("diameters")
    secs = []
    for i, d in enumerate(dd, start=1):
        l = ce(rng.uniform(lo, hi), grid)
        secs.append({"id": f"S{i}", "d": U(d), "dd": d, "l": U(l), "ll": l, "c": None, "tol": None})
    spec = {"family": "shaft", "name": rng.choice(NAMES), "material": rng.choice(MATERIALS), "units": units,
            "sections": secs, "keyways": [], "threads": [], "grooves": [], "cross": []}
    relayout(spec)
    if spec["L"] > 330.0 or spec["L"] / min(s["d"] for s in secs) > rs["SHAFT_SLENDER"] / margin:
        raise Fail("too long or slender")

    plan = list(need)
    target = rng.randint(*n_feat)
    while len(plan) < target:
        plan.append(rng.choices(["keyway", "cross", "thread", "groove"], weights=[0.34, 0.26, 0.2, 0.2])[0])
    plan = [p for i, p in enumerate(plan) if plan[:i + 1].count(p) <= (3 if p in ("keyway", "cross") else 2)]
    placed = {s["id"]: [] for s in secs}
    for idx, kind in enumerate(plan):
        decoy = idx < decoys and kind in ("keyway", "cross", "thread")
        m = rng.uniform(1.06, 1.15) if decoy else margin
        ok = False
        for _t in range(60):
            s = rng.choice(secs)
            lst = placed[s["id"]]
            if kind == "keyway":
                if s["d"] < U(14 if units == "mm" else 0.625):
                    continue
                tmax = rs["KEYWAY_DEPTH_RATIO"] * s["d"] / m
                tmin = U(KW_TMIN[units])
                tmax_g = fl(disp(tmax, units), tg)
                if tmax_g < disp(tmin, units):
                    continue
                t = tmax_g if decoy else round(rng.uniform(disp(tmin, units), max(disp(tmin, units), 0.8 * tmax_g)) // tg * tg, 6)
                t = max(t, disp(tmin, units))
                bs = [b for b in KW_B[units] if U(b) <= 0.4 * s["d"]]
                if not bs:
                    continue
                b = rng.choice(bs)
                run = ce(disp(rs["KEYWAY_RUNOUT"] * m, units), grid)
                free = disp(s["l"], units) - 2 * run
                if free < GRID[units] * 8:
                    continue
                klmax = fl(min(free, 70.0 if units == "mm" else 2.75), grid)
                kl = ce(rng.uniform(min(8.0 if units == "mm" else 0.4, klmax), klmax), grid)
                if kl > klmax:
                    continue
                s0 = run if decoy and rng.random() < 0.6 else ce(rng.uniform(run, disp(s["l"], units) - kl - run), grid)
                if s0 + kl + run > disp(s["l"], units) + 1e-9:
                    continue
                a, bb = s["x0"] + U(s0), s["x0"] + U(s0 + kl)
                if _overlaps(spec, lst, a, bb):
                    continue
                f = {"sec": s["id"], "b": U(b), "t": U(t), "kl": U(kl), "s": U(s0), "m": m}
                spec["keyways"].append(dict(f, id=f"K{len(spec['keyways']) + 1}"))
                lst.append((a, bb))
                ok = True
            elif kind == "cross":
                opts = [h for h in XHOLE[units] if U(h) <= rs["CROSS_HOLE_RATIO"] * s["d"] / m and U(h) >= rs["MIN_HOLE_DIA"] * m]
                if not opts:
                    continue
                dh = opts[-1] if decoy and rng.random() < 0.7 else rng.choice(opts)
                lo_c = ce(dh + U_(units, 1.5), grid)
                hi_c = fl(disp(s["l"], units) - dh - U_(units, 1.5), grid)
                if hi_c < lo_c:
                    continue
                c = ce(rng.uniform(lo_c, hi_c), grid)
                a, bb = s["x0"] + U(c) - U(dh) / 2, s["x0"] + U(c) + U(dh) / 2
                if _overlaps(spec, lst, a, bb):
                    continue
                spec["cross"].append({"id": f"X{len(spec['cross']) + 1}", "sec": s["id"], "d": U(dh), "s": U(c), "m": m})
                lst.append((a, bb))
                ok = True
            elif kind == "thread":
                if s["id"] not in ("S1", secs[-1]["id"]):
                    continue
                if s["dd"] not in THREAD[units]:
                    continue
                end = "LEFT" if s["id"] == "S1" else "RIGHT"
                if any(t["end"] == end for t in spec["threads"]):
                    continue
                dmaj = s["dd"]
                lmax = fl(min(rs["THREAD_LENGTH"] * dmaj / m, disp(s["l"], units) - U_(units, 5.0)), grid)
                lmin = ce(0.8 * dmaj, grid)
                if lmax < lmin:
                    continue
                tl = lmax if decoy else ce(rng.uniform(lmin, lmax), grid)
                a, bb = (s["x0"], s["x0"] + U(tl)) if end == "LEFT" else (s["x1"] - U(tl), s["x1"])
                if _overlaps(spec, lst, a, bb):
                    continue
                pit = rng.choice(THREAD[units][dmaj])
                spec["threads"].append({"id": f"T{len(spec['threads']) + 1}", "sec": s["id"], "end": end, "l": U(tl),
                                        "dia": s["d"], "pitch": pit, "m": m,
                                        "series": None if units == "mm" else ("UNC" if COARSE_TPI.get(dmaj) == pit else "UNF")})
                lst.append((a, bb))
                ok = True
            else:  # groove
                w = rng.choice(GROOVE_W[units])
                gd = rng.choice(GROOVE_D[units])
                if U(gd) > s["d"] / 8:
                    continue
                hi_s = fl(disp(s["l"], units) - w - U_(units, 3.0), grid)
                lo_s = ce(U_(units, 3.0), grid)
                if hi_s < lo_s:
                    continue
                s0 = ce(rng.uniform(lo_s, hi_s), grid)
                a, bb = s["x0"] + U(s0), s["x0"] + U(s0 + w)
                if _overlaps(spec, lst, a, bb):
                    continue
                spec["grooves"].append({"id": f"G{len(spec['grooves']) + 1}", "sec": s["id"], "w": U(w), "depth": U(gd), "s": U(s0)})
                lst.append((a, bb))
                ok = True
            if ok:
                break
        if not ok:
            raise Fail("placement failed")
    # chamfers on the two free ends, tolerances on some sections
    for s in (secs[0], secs[-1]):
        if rng.random() < 0.6:
            cs = [c for c in CHAMFER[units] if U(c) <= s["d"] / 8]
            if cs:
                s["c"] = U(rng.choice(cs))
    tolmin = rs["TOLERANCE_LIMIT"] * margin
    for s in secs:
        if rng.random() < 0.25:
            ts = [t for t in TOLS[units] if U(t) >= tolmin]
            if ts:
                s["tol"] = U(rng.choice(ts))
    assign_ids(spec)
    for s in secs:
        s.pop("dd", None)
        s.pop("ll", None)
    if check_shaft(spec, rs, 1.0, use_m=True) or check_shaft(spec, rs, margin, use_m=True):
        raise Fail("clean part not clean")
    if check_shaft(spec, rs, 1.0):
        raise Fail("not clean")
    return spec


def U_(units, v):
    """A fixed clearance written in mm, expressed in drawing units (so grids stay exact)."""
    return v if units == "mm" else round(v / MM, 3)


# ------------------------------------------------------------------------------------------
# flaw injection
# ------------------------------------------------------------------------------------------
def _frac(rng, severity):
    return rng.uniform(0.35, 0.65) if severity == "obvious" else rng.uniform(0.75, 0.92)


def clash(spec):
    """True if any feature leaves its section or two features on one section overlap (drawing would be a mess)."""
    for sec in spec["sections"]:
        iv = []
        for f in all_features(spec):
            if f["sec"] != sec["id"]:
                continue
            a, b = feat_interval(spec, f)
            if a < sec["x0"] - 1e-9 or b > sec["x1"] + 1e-9:
                return True
            iv.append((a, b))
        iv.sort()
        for (a1, b1), (a2, b2) in zip(iv, iv[1:]):
            if a2 < b1 + 1.0:
                return True
    return False


def inject(spec, rs, rng, flaw, severity, avoid):
    """Damage the (clean) spec so it breaks `flaw`. Returns True if done."""
    units = spec["units"]
    U = conv(units)
    grid, tg = GRID[units], T_GRID[units]
    ex = rng.uniform(0.12, 0.45) if severity == "obvious" else rng.uniform(0.05, 0.12)   # how far over a max limit
    under = _frac(rng, severity)                                                          # fraction of a min limit
    secs = spec["sections"]
    used = {f["sec"] for f in all_features(spec)}
    if flaw == "SHAFT_SLENDER":
        s = min(secs, key=lambda q: q["d"])
        if s["id"] in used or s["id"] in avoid:
            return False
        target = spec["L"] / (rs["SHAFT_SLENDER"] * (1 + ex))
        nd = fl(disp(target, units), 1.0 if units == "mm" else 0.025)
        if nd <= 0 or U(nd) >= s["d"]:
            return False
        s["d"] = U(nd)
        avoid.add(s["id"])
        return True
    if flaw == "ADJACENT_STEP":
        order = list(range(len(secs) - 1))
        rng.shuffle(order)
        for i in order:
            a, b = secs[i], secs[i + 1]
            for mod, ref in ((b, a), (a, b)):
                if mod["id"] in used or mod["id"] in avoid or ref["id"] in avoid:
                    continue
                gap = max(tg, fl(disp(rs["ADJACENT_STEP"] * under, units), tg))
                sign = 1 if rng.random() < 0.5 else -1
                nd = round(disp(ref["d"], units) + sign * gap, 6)
                if nd <= 0:
                    continue
                mod["d"] = U(nd)
                avoid.update([a["id"], b["id"]])
                return True
        return False
    if flaw == "TOLERANCE_LIMIT":
        cands = [q for q in secs if q["id"] not in avoid]
        if not cands:
            return False
        q = rng.choice(cands)
        tol_mm = max(0.004, rs["TOLERANCE_LIMIT"] * under)
        q["tol"] = round(tol_mm, 3) if units == "mm" else round(round(tol_mm / MM, 4) * MM, 6)
        avoid.add(q["id"])
        return True
    if flaw in ("KEYWAY_DEPTH_RATIO", "KEYWAY_RUNOUT"):
        cands = [k for k in spec["keyways"] if k["id"] not in avoid]
        if not cands:
            return False
        k = rng.choice(cands)
        s = sec_of(spec, k["sec"])
        if flaw == "KEYWAY_DEPTH_RATIO":
            t = ce(disp(rs["KEYWAY_DEPTH_RATIO"] * s["d"] * (1 + ex), units), tg)
            if U(t) > s["d"] / 3:
                return False
            k["t"] = U(t)
        else:
            tgt = fl(disp(rs["KEYWAY_RUNOUT"] * under, units), grid)
            if rng.random() < 0.5:
                k["s"] = U(tgt)
            else:
                k["kl"] = round(s["l"] - k["s"] - U(tgt), 6)
            if k["kl"] <= 0:
                return False
        avoid.add(k["id"])
        return True
    if flaw in ("CROSS_HOLE_RATIO", "MIN_HOLE_DIA"):
        cands = [x for x in spec["cross"] if x["id"] not in avoid]
        if not cands:
            return False
        x = rng.choice(cands)
        s = sec_of(spec, x["sec"])
        if flaw == "CROSS_HOLE_RATIO":
            nd = ce(disp(rs["CROSS_HOLE_RATIO"] * s["d"] * (1 + ex), units), tg)
            if U(nd) > 0.6 * s["d"]:
                return False
        else:
            nd = fl(disp(rs["MIN_HOLE_DIA"] * under, units), tg)
            if nd <= 0:
                return False
        x["d"] = U(nd)
        avoid.add(x["id"])
        return True
    if flaw == "THREAD_LENGTH":
        cands = [t for t in spec["threads"] if t["id"] not in avoid]
        if not cands:
            return False
        t = rng.choice(cands)
        s = sec_of(spec, t["sec"])
        t["l"] = U(ce(disp(rs["THREAD_LENGTH"] * t["dia"] * (1 + ex), units), grid))
        if t["l"] > s["l"] - U(ce(U_(units, 4.0), grid)):
            s["l"] = round(t["l"] + U(ce(U_(units, 6.0), grid)), 6)   # lengthen the section so the thread fits
        relayout(spec)
        avoid.add(t["id"])
        return True
    raise ValueError(flaw)


def make_flawed_shaft(rng, rs, flaws, severity, units="mm", hard=False, decoys=1):
    need = [FLAW_NEEDS[f] for f in flaws if f in FLAW_NEEDS]
    for _ in range(120):
        try:
            spec = make_clean_shaft(rng, rs, units, need=need, n_sec=(4, 6) if hard else (3, 5),
                                    n_feat=(max(len(need), 5), 8) if hard else (max(len(need), 2), max(len(need), 4)),
                                    decoys=3 if hard else decoys, hard=hard)
        except Fail:
            continue
        avoid, ok = set(), True
        for fl_ in flaws:
            if not inject(spec, rs, rng, fl_, severity, avoid):
                ok = False
                break
        if not ok:
            continue
        relayout(spec)
        if clash(spec):
            continue
        viol = check_shaft(spec, rs)
        if {v["rule"] for v in viol} == set(flaws) and len(viol) == len(flaws) and is_stable(spec, rs):
            return spec, viol
    raise Fail("could not build flawed shaft for " + ",".join(flaws))


# ------------------------------------------------------------------------------------------
# annotations (the dimension scheme printed on the sheet)
# ------------------------------------------------------------------------------------------
def fmt(v, units):
    return G.fmt(v, units)


def fmt_tol(t, units):
    return G.fmt_tol(t, units)


def size_text(spec, kind_id):
    """Printed text of the SIZE callout of a section or feature (its position is a separate dimension)."""
    units = spec["units"]
    if kind_id[0] == "S":
        s = sec_of(spec, kind_id)
        txt = "Ø" + fmt(s["d"], units)
        if s.get("tol") is not None:
            txt += f" ±{fmt_tol(s['tol'], units)}"
        return txt
    f = next(x for x in all_features(spec) if x["id"] == kind_id)
    if kind_id[0] == "K":
        return f"KEYWAY {fmt(f['b'], units)} x {fmt(f['t'], units)} x {fmt(f['kl'], units)}"
    if kind_id[0] == "T":
        if units == "mm":
            return f"M{int(round(f['dia']))} x {f['pitch']:g}"
        return f"{fmt(f['dia'], units)}-{int(f['pitch'])} {f['series']}"
    if kind_id[0] == "G":
        return f"GROOVE {fmt(f['w'], units)} WIDE x {fmt(f['depth'], units)} DEEP"
    return "Ø" + fmt(f["d"], units) + " THRU"


def pos_value(spec, fid):
    """The position dimension of a feature: start of keyway/groove or hole axis measured from the left end of its
    section; for a thread its length."""
    f = next(x for x in all_features(spec) if x["id"] == fid)
    return f["l"] if fid[0] == "T" else f["s"]


def build_annotations(spec):
    units = spec["units"]
    ids = [s["id"] for s in spec["sections"]] + [f["id"] for f in all_features(spec)]
    return {"units": units, "overall": spec["L"],
            "chain": [{"section": s["id"], "value": s["l"]} for s in spec["sections"]],
            "size": {i: size_text(spec, i) for i in ids},
            "pos": {f["id"]: pos_value(spec, f["id"]) for f in all_features(spec)},
            "cham": {s["id"]: "C" + fmt(s["c"], units) for s in spec["sections"] if s.get("c") is not None}}


SHAFT_DIM_FLAWS = ["MISSING_SIZE", "MISSING_POSITION", "CHAIN_MISMATCH"]


def inject_dimension_flaw(ann, spec, rng, flaw, severity, avoid):
    units = spec["units"]
    ids = [s["id"] for s in spec["sections"]] + [f["id"] for f in all_features(spec)]
    pool = [i for i in ids if i not in avoid]
    if flaw == "MISSING_SIZE":
        if not pool:
            return None
        i = rng.choice(pool)
        del ann["size"][i]
        avoid.add(i)
        return (i, "MISSING_DIMENSION")
    if flaw == "MISSING_POSITION":
        cands = [i for i in pool if i[0] in "KGXT"]
        if not cands:
            return None
        i = rng.choice(cands)
        del ann["pos"][i]
        avoid.add(i)
        return (i, "MISSING_DIMENSION")
    if flaw == "CHAIN_MISMATCH":
        if "CHAIN_X" in avoid:
            return None
        gm = conv(units)(GRID[units])
        delta = (rng.uniform(0.5, 1.0) if severity == "subtle" else rng.uniform(2.0, 8.0))
        dm = round(max(gm, round(delta / gm) * gm) * rng.choice([-1, 1]), 6)
        if rng.random() < 0.75:
            seg = rng.choice(ann["chain"])
            seg["value"] = round(seg["value"] + dm, 6)
            if seg["value"] <= 0:
                seg["value"] = round(abs(dm) + gm * 4, 6)
        else:
            ann["overall"] = round(ann["overall"] + dm, 6)
        avoid.add("CHAIN_X")
        return ("CHAIN_X", "CHAIN_MISMATCH")
    raise ValueError(flaw)


def check_dimensioning(spec, ann, rs):
    issues = []
    ids = [s["id"] for s in spec["sections"]] + [f["id"] for f in all_features(spec)]
    for i in ids:
        if i not in ann["size"] or (i[0] in "KGXT" and i not in ann["pos"]):
            issues.append((i, "MISSING_DIMENSION"))
    if abs(sum(c["value"] for c in ann["chain"]) - ann["overall"]) > rs["CHAIN_TOLERANCE"]:
        issues.append(("CHAIN_X", "CHAIN_MISMATCH"))
    return sorted(set(issues))
