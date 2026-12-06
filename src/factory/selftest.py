"""Self-test: hand-calculated golden cases + mutation testing of the audit.

Run with:  python app.py --selftest
Every line prints PASS or FAIL. Nothing here calls a model or needs a key.
"""
import copy
import os
import random
import tempfile

from . import audit as A
from . import generator as G
from . import render as RN
from . import rules as R

H = lambda i, x, y, d, depth=None, tol=None: {"id": i, "type": "hole", "x": x, "y": y, "d": d, "depth": depth, "tol": tol}

# Each golden case: a part, and the violations worked out BY HAND (see the comment on each).
GOLDEN = [
    ("G1 hole 1 mm from edge",
     # hole dia 8 at x=5: edge material = 5 - 4 = 1 mm, needs 1.0 x 8 = 8 mm  -> EDGE_WEB
     {"W": 100.0, "H": 60.0, "T": 10.0, "material": "AL", "features": [H("H1", 5.0, 30.0, 8.0), H("H2", 60.0, 15.0, 6.0)]},
     {("H1", "EDGE_WEB")}),
    ("G2 two holes 2 mm apart",
     {"W": 100.0, "H": 60.0, "T": 10.0, "material": "AL", "features": [H("H1", 40.0, 30.0, 6.0), H("H2", 48.0, 30.0, 6.0)]},
     {("H1-H2", "HOLE_SPACING")}),
    ("G3 deep thin hole",
     # THRU hole dia 3 in 25 mm plate: depth/dia = 25/3 = 8.33 > 6  -> DEPTH_RATIO
     {"W": 100.0, "H": 60.0, "T": 25.0, "material": "AL", "features": [H("H1", 50.0, 30.0, 3.0)]},
     {("H1", "DEPTH_RATIO")}),
    ("G4 pocket sharp corner and thin floor",
     # R0.5 < R1.5 -> CORNER_RADIUS ; floor = 10 - 9 = 1 mm < 2 mm -> FLOOR_THICKNESS
     {"W": 100.0, "H": 60.0, "T": 10.0, "material": "AL",
      "features": [{"id": "P1", "type": "pocket", "x": 50.0, "y": 30.0, "w": 30.0, "h": 20.0, "r": 0.5, "depth": 9.0}]},
     {("P1", "CORNER_RADIUS"), ("P1", "FLOOR_THICKNESS")}),
    ("G5 slot too narrow",
     # width 2.5 < 3 -> MIN_SLOT_WIDTH ; slot is centred, walls are 10 mm and 28.75 mm so only the width is wrong
     {"W": 100.0, "H": 60.0, "T": 10.0, "material": "AL", "features": [{"id": "S1", "type": "slot", "x": 25.0, "y": 30.0, "L": 30.0, "Wd": 2.5}]},
     {("S1", "MIN_SLOT_WIDTH")}),
    ("G6 tolerance too tight and hole too small",
     # tol 0.01 < 0.02 -> TOLERANCE_LIMIT ; dia 1.5 < 2.0 -> MIN_HOLE_DIA ; 10/1.5 = 6.67 > 6 -> DEPTH_RATIO too
     {"W": 100.0, "H": 60.0, "T": 10.0, "material": "AL", "features": [H("H1", 50.0, 30.0, 1.5, None, 0.01)]},
     {("H1", "TOLERANCE_LIMIT"), ("H1", "MIN_HOLE_DIA"), ("H1", "DEPTH_RATIO")}),
    ("G7 clean part",
     {"W": 100.0, "H": 60.0, "T": 10.0, "material": "AL", "features": [H("H1", 20.0, 20.0, 6.0, None, 0.05), H("H2", 60.0, 40.0, 8.0),
                                                                    {"id": "P1", "type": "pocket", "x": 80.0, "y": 15.0, "w": 20.0, "h": 15.0, "r": 3.0, "depth": 5.0}]},
     set()),
    ("G8 inch drawing, hole 0.075 in from edge",
     # 0.250 in hole at x=0.200 in: edge material = 0.200 - 0.125 = 0.075 in (1.905 mm); needs 1.0 x 0.250 in -> EDGE_WEB
     {"W": 101.6, "H": 63.5, "T": 12.7, "material": "AL", "units": "inch",
      "features": [H("H1", 5.08, 31.75, 6.35), H("H2", 63.5, 38.1, 9.525)]},
     {("H1", "EDGE_WEB")}),
    ("G9 inch drawing, tolerance 0.0002 in",
     # +/-0.0002 in = 0.00508 mm < 0.02 mm limit -> TOLERANCE_LIMIT ; everything else clear
     {"W": 101.6, "H": 63.5, "T": 12.7, "material": "AL", "units": "inch",
      "features": [H("H1", 50.8, 31.75, 9.525, None, 0.00508)]},
     {("H1", "TOLERANCE_LIMIT")}),
]


def _render_record(spec, tmpdir, tag, rs=None):
    ann = G.build_annotations(spec)
    return RN.render(spec, ann, os.path.join(tmpdir, tag + ".png"), tag, random.Random(1), rules=rs), ann


def run_golden(rs, tmpdir, say):
    ok = True
    for name, spec, expected in GOLDEN:
        got_rules = R.violation_set(R.check_part(spec, rs))
        rec, _ = _render_record(spec, tmpdir, name.split()[0], rs)
        au = A.audit_record(rec, rs)
        got_audit = au["shop_violations"]
        good = got_rules == expected and got_audit == expected and au["rules_match"] is True
        ok &= good
        if good:
            say(f"PASS  {name}  (expected: {', '.join(k + ':' + r for k, r in sorted(expected)) or 'no violations'})")
        else:
            say(f"FAIL  {name}: hand-calculated {sorted(expected)}; rule engine {sorted(got_rules)}; "
                f"independent audit {sorted(got_audit or [])}")
    return ok


# ---- mutation testing: damage a drawing record and make sure the audit notices -------------
def _find(rec, ftype):
    return [f for f in rec["drawn_features"] if f["type"] == ftype]


def _k(rec):
    return 25.4 if rec["title_block"]["units_text"].upper().startswith("IN") else 1.0


def _f(rec, mm, nd=None):
    """Format a millimetre length the way this drawing prints it."""
    return f"{mm:.1f}" if _k(rec) == 1.0 else f"{mm / 25.4:.3f}"


def mut_shrink_hole(rec, rng):
    holes = _find(rec, "hole")
    if not holes:
        return None
    f = rng.choice(holes)
    for row in rec["callouts"]:
        if row["id"] == f["id"]:
            tail = row["text"].split(" ", 1)[1] if " " in row["text"] else "THRU"
            row["text"] = "Ø" + _f(rec, 1.0) + " " + tail
            return (f["id"], "MIN_HOLE_DIA")
    return None


def mut_drop_row(rec, rng):
    row = rng.choice(rec["callouts"])
    rec["callouts"].remove(row)
    return (row["id"], "MISSING_DIMENSION")


def mut_drop_ord(rec, rng):
    row = rng.choice(rec["ord_y"])
    rec["ord_y"].remove(row)
    return (row["feature"], "MISSING_DIMENSION")


def mut_chain(rec, rng):
    seg = rng.choice(rec["chain_x"])
    seg["text"] = (f"{float(seg['text']) + rng.choice([-2.0, 2.0, 3.5]):.1f}" if _k(rec) == 1.0 else f"{float(seg['text']) + rng.choice([-0.08, 0.08, 0.14]):.3f}")
    return ("CHAIN_X", "CHAIN_MISMATCH")


def mut_tight_tol(rec, rng):
    holes = _find(rec, "hole")
    if not holes:
        return None
    f = rng.choice(holes)
    for row in rec["callouts"]:
        if row["id"] == f["id"]:
            d = row["text"].split(" ")[0].split("±")[0]
            rest = " THRU" if row["text"].endswith("THRU") else " DEPTH " + row["text"].split("DEPTH ")[1]
            row["text"] = f"{d} ±" + ("0.005" if _k(rec) == 1.0 else "0.0002") + rest
            return (f["id"], "TOLERANCE_LIMIT")
    return None


def mut_sharp_pocket(rec, rng):
    pk = _find(rec, "pocket")
    if not pk:
        return None
    f = rng.choice(pk)
    for row in rec["callouts"]:
        if row["id"] == f["id"]:
            a = row["text"].split(", R")
            depth = a[1].split(", ")[1]
            row["text"] = f"{a[0]}, R{_f(rec, 0.3)}, {depth}"
            return (f["id"], "CORNER_RADIUS")
    return None


def mut_thin_floor(rec, rng, T):
    pk = _find(rec, "pocket")
    if not pk:
        return None
    f = rng.choice(pk)
    for row in rec["callouts"]:
        if row["id"] == f["id"]:
            a = row["text"].split("DEPTH ")
            row["text"] = f"{a[0]}DEPTH {_f(rec, T - 0.5)}"
            return (f["id"], "FLOOR_THICKNESS")
    return None


def run_mutation(rs, tmpdir, say, n_parts=25):
    rng = random.Random(99)
    applied = killed = 0
    survivors = []
    for i in range(n_parts):
        for tries in range(6):
            try:
                spec = G.make_clean_spec(random.Random(f"mut-{i}-{tries}"), rs, n_total=(4, 6), decoys=0, units="inch" if i % 2 else "mm")
                rec, _ = _render_record(spec, tmpdir, f"mut{i}", rs)
                break
            except G.Fail:
                continue
        base = A.audit_record(rec, rs)
        if base["shop_violations"] != set() or base["dimension_issues"]:
            survivors.append(f"baseline {i} was not clean")
            continue
        for name, fn in [("shrink_hole", mut_shrink_hole), ("drop_size_callout", mut_drop_row), ("drop_y_position", mut_drop_ord),
                         ("shift_chain", mut_chain), ("tight_tolerance", mut_tight_tol), ("sharp_pocket", mut_sharp_pocket),
                         ("thin_floor", lambda r, g: mut_thin_floor(r, g, spec["T"]))]:
            r2 = copy.deepcopy(rec)
            want = fn(r2, rng)
            if want is None:
                continue
            applied += 1
            au = A.audit_record(r2, rs)
            seen = set(au["dimension_issues"]) | (au["shop_violations"] or set())
            if want in seen:
                killed += 1
            else:
                survivors.append(f"part {i}: {name} not detected (wanted {want}, saw {sorted(seen)})")
        # a leader that points at the wrong feature must be noticed (the audit ties callouts to features by geometry)
        r4 = copy.deepcopy(rec)
        c4 = rng.choice(r4["callouts"])
        far = max(r4["drawn_features"], key=lambda g: (g["x"] - next(q for q in r4["drawn_features"] if q["id"] == c4["id"])["x"]) ** 2
                  + (g["y"] - next(q for q in r4["drawn_features"] if q["id"] == c4["id"])["y"]) ** 2)
        sh = r4["sheet"]
        c4["anchor"] = [sh["ox"] + far["x"] * sh["s"], sh["oy"] + far["y"] * sh["s"]]
        applied += 1
        au4 = A.audit_record(r4, rs)
        if au4["geometry_agrees"] is False or au4["dimension_issues"]:
            killed += 1
        else:
            survivors.append(f"part {i}: leader to the wrong feature not detected")
        # the id circles: two ids swapped, or one circle missing, must be noticed
        for nm, how in (("swapped ids", "swap"), ("missing id circle", "drop")):
            r5 = copy.deepcopy(rec)
            if how == "swap":
                a5, b5 = rng.sample(r5["balloons"], 2)
                a5["text"], b5["text"] = b5["text"], a5["text"]
            else:
                r5["balloons"].remove(rng.choice(r5["balloons"]))
            applied += 1
            au5 = A.audit_record(r5, rs)
            if au5["geometry_agrees"] is False:
                killed += 1
            else:
                survivors.append(f"part {i}: {nm} not detected")
        # a rule number changed on the printed rules box must be noticed
        r3 = copy.deepcopy(rec)
        r3["shop_rules"] = [[c, t.replace("1 x", "0.5 x", 1) if c == "EDGE_WEB" else t] for c, t in r3["shop_rules"]]
        applied += 1
        if A.audit_record(r3, rs)["rules_match"] is False:
            killed += 1
        else:
            survivors.append(f"part {i}: changed printed rule not detected")
    score = killed / applied if applied else 0.0
    say(("PASS" if killed == applied and applied > 0 else "FAIL") +
        f"  Mutation test: {killed} of {applied} deliberate drawing errors were caught by the audit ({score:.0%}).")
    for s in survivors[:10]:
        say("      survivor: " + s)
    return killed == applied and applied > 0, {"applied": applied, "killed": killed, "score": score}


def run_all(rs, say=print):
    with tempfile.TemporaryDirectory() as tmp:
        say("Checking hand-calculated cases ...")
        a = run_golden(rs, tmp, say)
        say("Checking deliberate drawing errors (mutation test) ...")
        b, stats = run_mutation(rs, tmp, say)
    from . import selftest_shaft
    sh_ok, sh_stats = selftest_shaft.run_all(rs, say)
    stats = dict(stats, shaft=sh_stats)
    a = a and sh_ok
    say("Checking hard mode ...")
    from . import pipeline
    with tempfile.TemporaryDirectory() as tmp2:
        _, hts = pipeline.generate_run(tmp2, {1: 1, 2: 1, 3: 3, 4: 4}, 5, rs, progress=lambda m: None, difficulty="hard")
        _, sts = pipeline.generate_run(tmp2, {1: 1, 2: 1, 3: 3, 4: 4}, 5, rs, progress=lambda m: None, difficulty="standard")
    avg = lambda ts: sum(t["n_features"] for t in ts) / len(ts)
    d = (all(t["audit_ok"] and t["difficulty"] == "hard" for t in hts) and avg(hts) > avg(sts) + 1)
    say(("PASS" if d else "FAIL") + f"  Hard mode: every task passes the audit and has more features ({avg(hts):.1f} vs {avg(sts):.1f} on average)")
    c0 = d
    say("Checking model layer against a simulated service (no internet, no key) ...")
    from . import selftest_models
    c = selftest_models.run_model_layer_test(rs, say) and c0
    say("")
    say("ALL SELF-TESTS PASSED" if (a and b and c) else "SOME SELF-TESTS FAILED - see FAIL lines above")
    return a and b and c, stats
