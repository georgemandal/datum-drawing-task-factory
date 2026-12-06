"""Builds the question, the exact prompt shown to the model, the reference answer, and the grader."""
import json
import re

from . import rules as R

LEVEL_NAMES = {1: "L1 Read", 2: "L2 Count and locate", 3: "L3 Dimension check", 4: "L4 Manufacturability"}

DIM_ISSUE_HELP = (
    "A drawing is correctly dimensioned when:\n"
    "- every feature in the drawing has a printed size callout (tied to the feature by a leader; the feature ids H1, S1, P1 ... are printed only in the small circles beside the features), and\n"
    "- every feature has a Y position on the left ordinate scale, and\n"
    "- the dimension chain along the top (X positions) adds up to the overall width.\n"
    "Issue codes: MISSING_DIMENSION (a feature has no size callout or no Y position; use the feature id, e.g. H3) "
    "and CHAIN_MISMATCH (the top chain does not add up to the overall width; use the feature id CHAIN_X)."
)

SHOP_FORMAT = (
    "Respond with JSON only, exactly in this form:\n"
    '{"violations": [{"feature": "H3", "rule": "EDGE_WEB"}]}\n'
    "Use an empty list [] if the part can be machined as drawn. For a rule that involves two features "
    "(HOLE_SPACING, or WALL_THICKNESS between two features) give both ids joined with a hyphen in "
    "ascending order, e.g. \"H1-H3\". List every violation you find, each rule once per feature."
)
DIM_FORMAT = (
    "Respond with JSON only, exactly in this form:\n"
    '{"issues": [{"feature": "H3", "issue": "MISSING_DIMENSION"}]}\n'
    "Use an empty list [] if the drawing is correctly dimensioned."
)
NUM_FORMAT = 'Respond with JSON only, exactly in this form: {"answer": <number>}. Give the number only, in {unit}, no units written.'
INT_FORMAT = 'Respond with JSON only, exactly in this form: {"answer": <whole number>}.'
ID_FORMAT = 'Respond with JSON only, exactly in this form: {"answer": "<feature id such as H2>"}.'

def intro(units):
    word = "millimetres" if units == "mm" else "inches (decimal inches, as printed)"
    return ("You are looking at an engineering drawing of a flat rectangular plate (top view). "
            f"All lengths on the drawing are in {word}. Do not measure the picture; read the printed callouts and dimensions.\n\n")


def _u(v, units, tol=False):
    """Internal millimetres -> the number as printed on the drawing."""
    if v is None:
        return None
    return round(v, 3) if units == "mm" else round(v / 25.4, 4 if tol else 3)


INCH_RULES_NOTE = ("NOTE: this drawing is in inches but the shop's rules below are written in millimetres "
                   "(1 inch = 25.4 mm). Apply the rules to the real sizes.\n")


def _pick(rng, items):
    return rng.choice(items) if items else None


def build_question(level, spec, rs, rng, flaws, dim_issues):
    """Returns dict(kind, params, text, format, answer_type, reference)."""
    if spec.get("family") == "shaft":
        from . import shaft_questions
        return shaft_questions.build_question(level, spec, rs, rng, flaws, dim_issues)
    feats = spec["features"]
    holes = [f for f in feats if f["type"] == "hole"]
    slots = [f for f in feats if f["type"] == "slot"]
    pockets = [f for f in feats if f["type"] == "pocket"]
    ordered = sorted(feats, key=lambda f: f["x"])
    units = spec.get("units", "mm")
    INTRO = intro(units)
    tolr = 0.011 if units == "mm" else 0.0011

    if level == 4:
        return {"kind": "shop_check", "params": {}, "answer_type": "violations",
                "text": INTRO + "The part will be milled and drilled in a standard CNC shop. The shop's rules are printed on the drawing, "
                        "in the box headed SHOP RULES (all limits in mm" + (", while this drawing is in inches: 1 inch = 25.4 mm" if units == "inch" else "") + ").\n\n"
                        "Task: decide whether the part can be machined as drawn. Check every feature against every printed rule.\n\n"
                        + SHOP_FORMAT,
                "reference": [[k, r] for k, r in sorted(flaws)], "answer_tol": tolr}
    if level == 3:
        return {"kind": "dimension_check", "params": {}, "answer_type": "issues",
                "text": INTRO + "Task: check whether this drawing is completely and consistently dimensioned.\n\n"
                        + DIM_ISSUE_HELP + "\n\n" + DIM_FORMAT,
                "reference": [[k, r] for k, r in sorted(dim_issues)], "answer_tol": tolr}

    # L1 / L2 : simple reading and counting questions
    kinds = []
    if level == 1:
        kinds += ["plate_thickness", "overall_width", "overall_height", "y_position", "y_position"]
        if holes:
            kinds += ["hole_dia", "hole_dia"]
        if [h for h in holes if h.get("tol") is not None]:
            kinds.append("hole_tol")
        if slots:
            kinds.append("slot_width")
        if pockets:
            kinds.append("pocket_depth")
        if len(ordered) >= 2:
            kinds += ["x_distance", "x_distance"]
    else:
        kinds += ["count_features", "count_holes", "count_through", "closest_left", "topmost"]
        if len({h["d"] for h in holes}) == len(holes) and len(holes) >= 2:
            kinds.append("largest_hole")
        if holes:
            kinds.append("count_blind_holes")
    kind = rng.choice(kinds)
    ans_type = "number" if kind in ("plate_thickness", "overall_width", "overall_height", "y_position", "hole_dia",
                                    "hole_tol", "slot_width", "pocket_depth", "x_distance") else \
        ("id" if kind in ("largest_hole", "closest_left", "topmost") else "int")
    params, text, ref = {}, "", None
    if kind == "plate_thickness":
        text, ref = "What is the thickness T of the plate?", _u(spec["T"], units)
    elif kind == "overall_width":
        text, ref = "What is the overall width of the plate (the horizontal overall dimension)?", _u(spec["W"], units)
    elif kind == "overall_height":
        text, ref = "What is the overall height of the plate (the vertical overall dimension)?", _u(spec["H"], units)
    elif kind == "y_position":
        f = rng.choice(feats)
        params = {"id": f["id"]}
        text, ref = f"What is the Y position of the centre of feature {f['id']}, measured from the bottom edge?", _u(f["y"], units)
    elif kind == "hole_dia":
        f = rng.choice(holes)
        params = {"id": f["id"]}
        text, ref = f"What is the diameter of hole {f['id']}?", _u(f["d"], units)
    elif kind == "hole_tol":
        f = rng.choice([h for h in holes if h.get("tol") is not None])
        params = {"id": f["id"]}
        text, ref = f"What is the stated tolerance (the plus/minus value) on the diameter of hole {f['id']}?", _u(f["tol"], units, tol=True)
    elif kind == "slot_width":
        f = rng.choice(slots)
        params = {"id": f["id"]}
        text, ref = f"What is the width of slot {f['id']}?", _u(f["Wd"], units)
    elif kind == "pocket_depth":
        f = rng.choice(pockets)
        params = {"id": f["id"]}
        text, ref = f"What is the depth of pocket {f['id']}?", _u(f["depth"], units)
    elif kind == "x_distance":
        i = rng.randrange(len(ordered) - 1)
        a, b = ordered[i], ordered[i + 1]
        params = {"a": a["id"], "b": b["id"]}
        text, ref = (f"What is the horizontal distance between the centres of {a['id']} and {b['id']} "
                     f"(read from the dimension chain along the top)?"), _u(b["x"] - a["x"], units)
    elif kind == "count_features":
        text, ref = "How many features (holes, slots and pockets together) are on the plate?", len(feats)
    elif kind == "count_holes":
        text, ref = "How many round holes are on the plate?", len(holes)
    elif kind == "count_through":
        text, ref = ("How many features are cut through the full plate thickness "
                     "(THRU holes and slots)?"), len([f for f in feats if f["type"] == "slot" or (f["type"] == "hole" and f["depth"] is None)])
    elif kind == "count_blind_holes":
        text, ref = "How many holes are blind (not THRU)?", len([h for h in holes if h["depth"] is not None])
    elif kind == "largest_hole":
        text, ref = "Which hole has the largest diameter? Give its id.", max(holes, key=lambda f: f["d"])["id"]
    elif kind == "closest_left":
        text, ref = "Which feature is closest to the left edge of the plate (smallest X position)? Give its id.", ordered[0]["id"]
    elif kind == "topmost":
        text, ref = "Which feature has its centre highest on the plate (largest Y position)? Give its id.", max(feats, key=lambda f: f["y"])["id"]
    fmt = {"number": NUM_FORMAT.replace("{unit}", "mm" if units == "mm" else "inches"), "int": INT_FORMAT, "id": ID_FORMAT}[ans_type]
    return {"kind": kind, "params": params, "answer_type": ans_type, "text": INTRO + text + "\n\n" + fmt,
            "reference": ref, "answer_tol": tolr}


# ------------------------------------------------------------------------------------------
# Grading
# ------------------------------------------------------------------------------------------
def extract_json(text):
    """Pull the first JSON object out of a model reply (handles ```json fences and chatter)."""
    if text is None:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t.strip(), flags=re.M).strip()
    try:
        return json.loads(t)
    except Exception:
        pass
    start = t.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(t)):
            depth += (t[i] == "{") - (t[i] == "}")
            if depth == 0:
                try:
                    return json.loads(t[start:i + 1])
                except Exception:
                    break
        start = t.find("{", start + 1)
    return None


def _norm_key(k):
    parts = [p.strip().upper() for p in re.split(r"[-,/ ]+", str(k)) if p.strip()]
    return "-".join(sorted(parts))


def grade(task, reply_text):
    """Returns dict(correct, partial, parsed_ok, detail)."""
    obj = extract_json(reply_text)
    out = {"correct": False, "precision": None, "recall": None, "parsed_ok": obj is not None, "detail": "", "answered": None}
    if obj is None:
        out["detail"] = "reply was not valid JSON"
        return out
    at = task["answer_type"]
    ref = task["reference"]
    try:
        if at == "number":
            got = float(obj["answer"])
            out["correct"] = abs(got - float(ref)) <= task.get("answer_tol", 0.011)
            out["answered"] = got
            out["detail"] = f"answered {got:g}, expected {float(ref):g}"
        elif at == "int":
            got = int(round(float(obj["answer"])))
            out["correct"] = got == int(ref)
            out["answered"] = got
            out["detail"] = f"answered {got}, expected {ref}"
        elif at == "id":
            got = str(obj["answer"]).strip().upper()
            out["correct"] = got == str(ref).upper()
            out["answered"] = got
            out["detail"] = f"answered {got}, expected {ref}"
        else:
            key_name = "violations" if at == "violations" else "issues"
            code_name = "rule" if at == "violations" else "issue"
            items = obj[key_name]
            got = {(_norm_key(i["feature"]), str(i[code_name]).strip().upper()) for i in items}
            exp = {(_norm_key(k), r) for k, r in ref}
            hit = len(got & exp)
            out["precision"] = hit / len(got) if got else (1.0 if not exp else 0.0)
            out["recall"] = hit / len(exp) if exp else (1.0 if not got else 0.0)
            out["correct"] = got == exp
            out["answered"] = sorted([k, r] for k, r in got)
            out["detail"] = f"answered {sorted(got)}, expected {sorted(exp)}"
    except Exception as exc:
        out["parsed_ok"] = False
        out["detail"] = f"reply did not match the required format ({type(exc).__name__})"
    return out


def short_question(text):
    """The question itself, without the intro sentence, the answer-format instructions or the long help text."""
    parts = text.split("\n\n")
    out = []
    for para in parts[1:]:
        if para.startswith("Respond with JSON") or para.startswith("A drawing is correctly dimensioned"):
            break
        out.append(para.replace("\n", " "))
    return " ".join(out) or parts[0]
