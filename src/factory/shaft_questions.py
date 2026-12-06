"""Questions for turned-shaft drawings (same answer formats and grading as the plate questions)."""
from . import questions as Q
from . import shaft_gen as S

SHAFT_SHOP_FORMAT = (
    "Respond with JSON only, exactly in this form:\n"
    '{"violations": [{"feature": "K1", "rule": "KEYWAY_RUNOUT"}]}\n'
    "Use an empty list [] if the part can be machined as drawn. Use the feature id from the drawing (S2, K1, T1, X1 ...). "
    "For a rule about the whole shaft (SHAFT_SLENDER) use the feature id SHAFT. For ADJACENT_STEP give both section ids "
    "joined with a hyphen in ascending order, e.g. \"S1-S2\". List every violation you find, each rule once per feature."
)
SHAFT_DIM_HELP = (
    "A shaft drawing is correctly dimensioned when:\n"
    "- every section S1, S2 ... has its diameter dimensioned (a Ø dimension line with extension lines), and\n"
    "- every keyway (K), thread (T), groove (G) and cross hole (X) has a printed callout giving its size (tied to the feature by "
    "a leader), and a printed position dimension drawn along the part (keyway, groove and cross hole: "
    "distance from the left end of their section; thread: its length), and\n"
    "- the ids S1, S2 ... K1 ... are printed only in the small circles (balloons) beside the sections and features, and\n"
    "- the section lengths in the dimension chain below the part add up to the overall length.\n"
    "Issue codes: MISSING_DIMENSION (a section or feature has no size callout, or no position dimension; use its id, e.g. S2, K1, X1) "
    "and CHAIN_MISMATCH (the chain does not add up to the overall length; use the feature id CHAIN_X)."
)


def intro(units):
    word = "millimetres" if units == "mm" else "inches (decimal inches, as printed)"
    return ("You are looking at an engineering drawing of a turned shaft (side view; every keyway has its own "
            f"cross-section view A-A, B-B, ...). All lengths on the drawing are in {word}. Diameters, keyways, threads, grooves and "
            "cross holes are dimensioned by the dimension lines and callouts printed on the drawing; each section and feature carries "
            "its id (S1, K1, T1, G1, X1) in a small circle beside it; section lengths are in the dimension chain below the part. "
            "Do not measure the picture; read the printed callouts and dimensions.\n\n")


def build_question(level, spec, rs, rng, shop_truth, dim_truth):
    units = spec["units"]
    INTRO = intro(units)
    tolr = 0.011 if units == "mm" else 0.0011
    U = (lambda v: round(v, 3)) if units == "mm" else (lambda v: round(v / 25.4, 3))
    if level == 4:
        return {"kind": "shop_check", "params": {}, "answer_type": "violations",
                "text": INTRO + "The shaft will be turned and milled in a standard CNC shop. The shop's rules are printed on the drawing, "
                        "in the box headed SHOP RULES (all limits in mm" + (", while this drawing is in inches: 1 inch = 25.4 mm" if units == "inch" else "") + ").\n\n"
                        "Task: decide whether the part can be machined as drawn. Check every feature against every printed rule.\n\n" + SHAFT_SHOP_FORMAT,
                "reference": [[k, r] for k, r in sorted(shop_truth)], "answer_tol": tolr}
    if level == 3:
        return {"kind": "dimension_check", "params": {}, "answer_type": "issues",
                "text": INTRO + "Task: check whether this drawing is completely and consistently dimensioned.\n\n" + SHAFT_DIM_HELP + "\n\n" + Q.DIM_FORMAT,
                "reference": [[k, r] for k, r in sorted(dim_truth)], "answer_tol": tolr}
    secs = spec["sections"]
    kws, thr, grv, crs = spec["keyways"], spec["threads"], spec["grooves"], spec["cross"]
    kinds = ["shaft_diameter", "shaft_diameter", "section_length", "section_length", "overall_length"] if level == 1 else \
        ["count_sections", "count_features"]
    if level == 1:
        if kws:
            kinds += ["keyway_width", "keyway_length"]
        if thr:
            kinds.append("thread_pitch")
        if crs:
            kinds.append("cross_hole_dia")
        if grv:
            kinds.append("groove_width")
    else:
        if kws:
            kinds += ["count_keyways", "keyway_section"]
        if crs:
            kinds.append("count_cross")
        ds = [s["d"] for s in secs]
        if ds.count(max(ds)) == 1:
            kinds.append("largest_section")
        ls = [s["l"] for s in secs]
        if ls.count(max(ls)) == 1:
            kinds.append("longest_section")
    kind = rng.choice(kinds)
    ans_type = {"shaft_diameter": "number", "section_length": "number", "overall_length": "number", "keyway_width": "number",
                "keyway_length": "number", "thread_pitch": "number" if units == "mm" else "int", "cross_hole_dia": "number",
                "groove_width": "number", "largest_section": "id", "longest_section": "id", "keyway_section": "id"}.get(kind, "int")
    params, text, ref = {}, "", None
    if kind == "shaft_diameter":
        sec = rng.choice(secs)
        params = {"id": sec["id"]}
        text, ref = f"What is the diameter of section {sec['id']}?", U(sec["d"])
    elif kind == "section_length":
        sec = rng.choice(secs)
        params = {"id": sec["id"]}
        text, ref = f"What is the length of section {sec['id']} (read from the dimension chain above the part)?", U(sec["l"])
    elif kind == "overall_length":
        text, ref = "What is the overall length of the shaft?", U(spec["L"])
    elif kind == "keyway_width":
        k = rng.choice(kws)
        params = {"id": k["id"]}
        text, ref = f"What is the width of keyway {k['id']}?", U(k["b"])
    elif kind == "keyway_length":
        k = rng.choice(kws)
        params = {"id": k["id"]}
        text, ref = f"What is the length of keyway {k['id']}?", U(k["kl"])
    elif kind == "thread_pitch":
        t = rng.choice(thr)
        params = {"id": t["id"]}
        if units == "mm":
            text, ref = f"What is the pitch of thread {t['id']} (the number after the M-size and the first 'x')?", t["pitch"]
        else:
            text, ref = f"How many threads per inch does thread {t['id']} have?", int(t["pitch"])
    elif kind == "cross_hole_dia":
        x = rng.choice(crs)
        params = {"id": x["id"]}
        text, ref = f"What is the diameter of cross hole {x['id']}?", U(x["d"])
    elif kind == "groove_width":
        g = rng.choice(grv)
        params = {"id": g["id"]}
        text, ref = f"What is the width of groove {g['id']}?", U(g["w"])
    elif kind == "count_sections":
        text, ref = "How many cylindrical sections (S1, S2 ...) does the shaft have?", len(secs)
    elif kind == "count_features":
        text, ref = "How many keyways, threads, grooves and cross holes does the shaft have in total (not counting sections)?", len(S.all_features(spec))
    elif kind == "count_keyways":
        text, ref = "How many keyways does the shaft have?", len(kws)
    elif kind == "count_cross":
        text, ref = "How many cross holes does the shaft have?", len(crs)
    elif kind == "largest_section":
        text, ref = "Which section has the largest diameter? Give its id.", max(secs, key=lambda s: s["d"])["id"]
    elif kind == "longest_section":
        text, ref = "Which section is the longest? Give its id.", max(secs, key=lambda s: s["l"])["id"]
    elif kind == "keyway_section":
        k = rng.choice(kws)
        params = {"id": k["id"]}
        text, ref = f"On which section is keyway {k['id']} cut? Give the section id (for example S2).", k["sec"]
    unit_word = "mm" if units == "mm" else "inches"
    if kind == "thread_pitch" and units == "mm":
        fmt_text = 'Respond with JSON only, exactly in this form: {"answer": <number>}. Give the number only, in mm, no units written.'
    else:
        fmt_text = {"number": Q.NUM_FORMAT.replace("{unit}", unit_word), "int": Q.INT_FORMAT,
                    "id": 'Respond with JSON only, exactly in this form: {"answer": "<id such as S2>"}.'}[ans_type]
    return {"kind": kind, "params": params, "answer_type": ans_type, "text": INTRO + text + "\n\n" + fmt_text,
            "reference": ref, "answer_tol": tolr}
