"""Self-tests for the shaft family: hand-calculated cases and deliberate-damage (mutation) tests."""
import copy
import os
import random
import tempfile

from . import rules as R
from . import shaft_audit as A
from . import shaft_gen as G
from . import shaft_render as RN

MM = 25.4


def _sec(i, d, l, tol=None, c=None):
    return {"id": f"S{i}", "d": d, "l": l, "c": c, "tol": tol}


def _spec(units, secs, keyways=(), threads=(), grooves=(), cross=()):
    sp = {"family": "shaft", "name": "TEST SHAFT", "material": "STEEL C45", "units": units,
          "sections": [dict(s) for s in secs], "keyways": [dict(k) for k in keyways], "threads": [dict(t) for t in threads],
          "grooves": [dict(g) for g in grooves], "cross": [dict(x) for x in cross]}
    return G.relayout(sp)


I = lambda v: round(v * MM, 6)   # inches -> mm

# (name, spec, expected violations) - every expected result below was worked out by hand from the default limits
GOLDEN = [
    ("SG1 clean shaft (mm)",
     _spec("mm", [_sec(1, 30, 60), _sec(2, 40, 60)],
           keyways=[{"id": "K1", "sec": "S2", "b": 8, "t": 4.0, "kl": 30.0, "s": 10.0}],
           threads=[{"id": "T1", "sec": "S1", "end": "LEFT", "l": 40.0, "dia": 30, "pitch": 2.0, "series": None}],
           cross=[{"id": "X1", "sec": "S1", "d": 6, "s": 50.0}]),
     set()),                                                    # 120/30=4; 4/40=.10; run 10; 6<=9; 40<=60; step 10
    ("SG2 too slender (mm)",
     _spec("mm", [_sec(1, 10, 70), _sec(2, 20, 60)]),
     {("SHAFT", "SHAFT_SLENDER")}),                             # 130/10 = 13 > 12
    ("SG3 keyway too deep (mm)",
     _spec("mm", [_sec(1, 30, 80)], keyways=[{"id": "K1", "sec": "S1", "b": 8, "t": 5.0, "kl": 30.0, "s": 10.0}]),
     {("K1", "KEYWAY_DEPTH_RATIO")}),                           # 5/30 = 0.167 > 0.15
    ("SG4 keyway runs out too close to the shoulder (mm)",
     _spec("mm", [_sec(1, 30, 80)], keyways=[{"id": "K1", "sec": "S1", "b": 8, "t": 3.0, "kl": 29.0, "s": 50.0}]),
     {("K1", "KEYWAY_RUNOUT")}),                                # 80-50-29 = 1 mm < 2
    ("SG5 cross hole too big (mm)",
     _spec("mm", [_sec(1, 20, 80)], cross=[{"id": "X1", "sec": "S1", "d": 7, "s": 40.0}, {"id": "X2", "sec": "S1", "d": 3, "s": 60.0}]),
     {("X1", "CROSS_HOLE_RATIO")}),                             # 7 > 0.3*20 = 6
    ("SG6 thread too long (inch)",
     _spec("inch", [_sec(1, I(1.0), I(3.0)), _sec(2, I(1.5), I(1.5))],
           threads=[{"id": "T1", "sec": "S1", "end": "LEFT", "l": I(2.5), "dia": I(1.0), "pitch": 8, "series": "UNC"}]),
     {("T1", "THREAD_LENGTH")}),                                # 2.5 in > 2 x 1.0 in
    ("SG7 diameter step too small (inch)",
     _spec("inch", [_sec(1, I(1.0), I(2.0)), _sec(2, I(1.02), I(2.0))]),
     {("S1-S2", "ADJACENT_STEP")}),                             # 0.02 in = 0.508 mm < 1 mm
    ("SG8 tolerance too tight (inch)",
     _spec("inch", [_sec(1, I(1.0), I(2.0), tol=I(0.0005)), _sec(2, I(1.5), I(2.0), tol=I(0.002))]),
     {("S1", "TOLERANCE_LIMIT")}),                              # 0.0127 mm < 0.02 mm; 0.0508 mm is fine
    ("SG9 cross hole below minimum (inch)",
     _spec("inch", [_sec(1, I(1.5), I(3.0))], cross=[{"id": "X1", "sec": "S1", "d": I(0.0625), "s": I(1.5)}]),
     {("X1", "MIN_HOLE_DIA")}),                                 # 1.59 mm < 2 mm
    ("SG10 two faults on one shaft (mm)",
     _spec("mm", [_sec(1, 20, 80), _sec(2, 20.5, 60)],
           keyways=[{"id": "K1", "sec": "S1", "b": 6, "t": 2.0, "kl": 50.0, "s": 15.0}]),
     {("S1-S2", "ADJACENT_STEP"), ("K1", "KEYWAY_DEPTH_RATIO")}),   # step 0.5; 2/20 = .10 ok? -> see below
]
# SG10 hand check: keyway depth 2.0/20 = 0.10 is fine, run = min(15, 80-15-50=15) = 15 fine -> only the step fails.
GOLDEN[-1] = (GOLDEN[-1][0], GOLDEN[-1][1], {("S1-S2", "ADJACENT_STEP")})
GOLDEN.append(("SG11 two keyways, thread and cross hole - every keyway has its own section view (mm)",
               _spec("mm", [_sec(1, 30, 70, c=1.5), _sec(2, 40, 60), _sec(3, 28, 50)],
                     keyways=[{"id": "K1", "sec": "S1", "b": 8, "t": 3.5, "kl": 30.0, "s": 15.0},
                              {"id": "K2", "sec": "S2", "b": 12, "t": 4.5, "kl": 28.0, "s": 14.0}],
                     threads=[{"id": "T1", "sec": "S3", "end": "RIGHT", "l": 30.0, "dia": 28, "pitch": 1.5, "series": None}],
                     cross=[{"id": "X1", "sec": "S3", "d": 6, "s": 20.0}]),
               set()))                                      # 180/28=6.4; 3.5/30=.117, 4.5/40=.113; runout 15, 18; 30<=56; 6<=8.4


def _record(spec, tmp, tag, rs):
    ann = G.build_annotations(spec)
    return RN.render(spec, ann, os.path.join(tmp, tag + ".png"), tag, random.Random(1), rules=rs)


def run_golden(rs, tmp, say):
    ok = True
    for name, spec, expected in GOLDEN:
        got_rules = R.violation_set(G.check_shaft(spec, rs))
        rec = _record(spec, tmp, name.split()[0], rs)
        au = A.audit_record(rec, rs)
        n_key = sum(1 for f in au["recon"]["features"] if f["kind"] == "keyways")
        good = (got_rules == expected and au["shop_violations"] == expected and au["rules_match"] is True
                and not au["dimension_issues"] and au["geometry_agrees"] and len(rec["section_views"]) == n_key
                and [v["label"] for v in rec["section_views"]] == [chr(65 + i) for i in range(n_key)])
        if name.startswith("SG11"):      # M28 x 1.5: minor diameter (28 - 1.0825 x 1.5) / 28 = 0.942, drawn that way
            good = good and abs(rec["drawn"]["threads"][0]["minor_ratio"] - 0.942) < 0.001 and len(rec["section_views"]) == 2
        ok &= good
        if good:
            say(f"PASS  {name}  (expected: {', '.join(k + ':' + r for k, r in sorted(expected)) or 'no violations'})")
        else:
            say(f"FAIL  {name}: hand-calculated {sorted(expected)}; rule engine {sorted(got_rules)}; "
                f"independent audit {sorted(au['shop_violations'] or [])} issues {au['dimension_issues']}")
    return ok


# ---- mutations: damage the drawing record, the audit must notice ----------------------------
def _callout(rec, kind_letter, rng):
    c = [x for x in rec["callouts"] if x["id"][0] == kind_letter]
    return rng.choice(c) if c else None


def m_drop_callout(rec, rng):
    c = rng.choice(rec["callouts"])
    rec["callouts"].remove(c)
    return {(c["id"], "MISSING_DIMENSION")}


def _pos_for(rec, fid):
    """index of the position dimension that touches feature fid (read from the drawn shapes)."""
    g = next(x for kind in ("keyways", "threads", "grooves", "cross") for x in rec["drawn"][kind] if x["id"] == fid)
    bx = g["box"]
    mid = (bx[0] + bx[2]) / 2
    sec = next(q for q in rec["drawn"]["sections"] if q["box"][0] <= mid <= q["box"][2])
    if fid[0] in "KG":
        want = (sec["box"][0], bx[0])
    elif fid[0] == "X":
        want = (sec["box"][0], g["pxc"])
    else:
        want = (bx[0], bx[2])
    for i, d in enumerate(rec["pos_dims"]):
        if abs(d["x_from"] - want[0]) < 0.4 and abs(d["x_to"] - want[1]) < 0.4:
            return i
    return None


def m_drop_pos(rec, rng):
    ids = [x["id"] for kind in ("keyways", "threads", "grooves", "cross") for x in rec["drawn"][kind]]
    if not ids:
        return None
    fid = rng.choice(ids)
    i = _pos_for(rec, fid)
    if i is None:
        return None
    del rec["pos_dims"][i]
    return {(fid, "MISSING_DIMENSION")}


def m_shift_pos(rec, rng):
    if not rec["pos_dims"]:
        return None
    d = rng.choice(rec["pos_dims"])
    v = float(d["text"])
    d["text"] = f"{v + 2.5:.1f}" if rec["units"] == "mm" else f"{v + 0.125:.3f}"
    return "GEOMETRY"


def m_chain(rec, rng):
    seg = rng.choice(rec["chain"])
    v = float(seg["text"])
    d = rng.choice([-2.0, 2.5]) if rec["units"] == "mm" else rng.choice([-0.1, 0.125])
    seg["text"] = f"{v + d:.1f}" if rec["units"] == "mm" else f"{v + d:.3f}"
    return {("CHAIN_X", "CHAIN_MISMATCH")}


def m_overall(rec, rng):
    v = float(rec["overall_text"])
    rec["overall_text"] = f"{v + 3:.1f}" if rec["units"] == "mm" else f"{v + 0.2:.3f}"
    return {("CHAIN_X", "CHAIN_MISMATCH")}


def _bump(num, units, mm_step, in_step):
    n = float(num)
    d = len(num.split(".")[1]) if "." in num else 1
    return f"{n + (mm_step if units == 'mm' else in_step):.{d}f}"


def m_diameter(rec, rng):
    """printed diameter of a section changed: the drawn outline no longer matches."""
    c = _callout(rec, "S", rng)
    num = c["text"].split("Ø")[1].split(" ")[0]
    c["text"] = c["text"].replace("Ø" + num, "Ø" + _bump(num, rec["units"], 4.0, 0.2), 1)
    return "GEOMETRY"


def m_cross_hole(rec, rng):
    c = _callout(rec, "X", rng)
    if c is None:
        return None
    num = c["text"].split("Ø")[1].split(" ")[0]
    c["text"] = c["text"].replace("Ø" + num, "Ø" + _bump(num, rec["units"], 3.0, 0.15), 1)
    return "GEOMETRY"


def m_keyway_size(rec, rng):
    c = _callout(rec, "K", rng)
    if c is None:
        return None
    parts = c["text"].split(" ")          # KEYWAY b x t x l
    parts[1] = _bump(parts[1], rec["units"], 2.0, 0.125)
    c["text"] = " ".join(parts)
    return "GEOMETRY"


def m_section_view(rec, rng):
    if not rec.get("section_views"):
        return None
    sv = rng.choice(rec["section_views"])
    num = sv["t_text"].split(" ")[2]
    sv["t_text"] = sv["t_text"].replace(num, _bump(num, rec["units"], 1.0, 0.05), 1)
    return "GEOMETRY"


def m_swap_balloons(rec, rng):
    """two ids printed on the wrong features."""
    bl = rec["balloons"]
    letters = {}
    for b in bl:
        letters.setdefault(b["text"][0], []).append(b)
    pool = [v for v in letters.values() if len(v) > 1]
    if not pool:
        return None
    a, b = rng.sample(rng.choice(pool), 2)
    a["text"], b["text"] = b["text"], a["text"]
    return "GEOMETRY"


def m_drop_balloon(rec, rng):
    rec["balloons"].remove(rng.choice(rec["balloons"]))
    return "GEOMETRY"


def m_centerline(rec, rng):
    cl = rec["centerline"]
    if rng.random() < 0.5:
        cl["y"] += rng.choice([-1.5, 1.5])
    else:
        cl["x1"] = max(b["box"][2] for b in rec["drawn"]["sections"]) + 0.5      # stops flush with the end: no overhang
    return "GEOMETRY"


def m_drop_view(rec, rng):
    if not rec.get("section_views"):
        return None
    rec["section_views"].remove(rng.choice(rec["section_views"]))
    return "GEOMETRY"


def m_notch(rec, rng):
    if not rec.get("section_views"):
        return None
    sv = rng.choice(rec["section_views"])
    sv["notch"][0] += 1.0
    return "GEOMETRY"


def m_thread_minor(rec, rng):
    if not rec["drawn"]["threads"]:
        return None
    rng.choice(rec["drawn"]["threads"])["minor_ratio"] -= 0.08
    return "GEOMETRY"


def m_dim_span(rec, rng):
    ds = [c for c in rec["callouts"] if c.get("dim")]
    c = rng.choice(ds)
    c["dim"]["y1"] += 2.0
    return "GEOMETRY"


def m_wrong_leader(rec, rng):
    """a leader that points at the wrong feature."""
    ks = [c for c in rec["callouts"] if c["id"][0] == "K"]
    others = [g for g in rec["drawn"]["sections"]]
    if not ks:
        return None
    c = rng.choice(ks)
    sec = rng.choice(others)
    c["anchor"] = [sec["box"][0] + 0.5, sec["box"][3] + 40.0]       # far from every keyway
    return "GEOMETRY"


def m_rule(rec, rng):
    rec["shop_rules"] = [[c, t.replace("<= 12", "<= 20", 1) if c == "SHAFT_SLENDER" else t] for c, t in rec["shop_rules"]]
    return "RULES"


def run_mutation(rs, tmp, say, n_parts=18):
    rng = random.Random(77)
    applied = killed = 0
    survivors = []
    for i in range(n_parts):
        units = "inch" if i % 2 else "mm"
        spec = None
        for tries in range(8):
            try:
                spec = G.make_clean_shaft(random.Random(f"smut-{i}-{tries}"), rs, units, need=("keyway", "cross", "thread"), n_sec=(3, 5), n_feat=(4, 7))
                rec = _record(spec, tmp, f"sm{i}", rs)
                break
            except Exception:
                spec = None
        if spec is None:
            survivors.append(f"part {i}: could not be drawn")
            continue
        base = A.audit_record(rec, rs)
        if base["shop_violations"] or base["dimension_issues"] or not base["rules_match"] or not base["geometry_agrees"]:
            survivors.append(f"baseline {i} was not clean")
            continue
        for name, fn in [("drop_callout", m_drop_callout), ("drop_position_dimension", m_drop_pos), ("shift_position_dimension", m_shift_pos),
                         ("shift_chain", m_chain), ("wrong_overall", m_overall), ("change_diameter_callout", m_diameter),
                         ("thicken_cross_hole", m_cross_hole), ("change_keyway_callout", m_keyway_size),
                         ("change_section_view_number", m_section_view), ("leader_to_wrong_place", m_wrong_leader),
                         ("tamper_printed_rule", m_rule), ("swap_balloon_ids", m_swap_balloons),
                         ("drop_balloon", m_drop_balloon), ("centreline_off_axis", m_centerline), ("drop_section_view", m_drop_view),
                         ("notch_not_matching_b_t", m_notch), ("thread_minor_diameter", m_thread_minor), ("dimension_line_span", m_dim_span)]:
            r2 = copy.deepcopy(rec)
            want = fn(r2, rng)
            if want is None:
                continue
            applied += 1
            au = A.audit_record(r2, rs)
            if want == "RULES":
                hit = au["rules_match"] is False
            elif want == "GEOMETRY":
                hit = bool(au["dimension_issues"]) or au["geometry_agrees"] is False
            else:
                hit = bool(set(au["dimension_issues"]) & want)
            if hit:
                killed += 1
            else:
                survivors.append(f"part {i}: {name} not detected")
    score = killed / applied if applied else 0.0
    say(("PASS" if killed == applied and applied > 0 else "FAIL") +
        f"  Shaft mutation test: {killed} of {applied} deliberate drawing errors were caught by the audit ({score:.0%}).")
    for s in survivors[:10]:
        say("      survivor: " + s)
    return killed == applied and applied > 0, {"applied": applied, "killed": killed, "score": score}


def run_all(rs, say=print):
    with tempfile.TemporaryDirectory() as tmp:
        say("Checking hand-calculated shaft cases ...")
        a = run_golden(rs, tmp, say)
        say("Checking deliberate shaft drawing errors (mutation test) ...")
        b, stats = run_mutation(rs, tmp, say)
    return a and b, stats
