"""Independent audit for turned shafts.

Re-reads ONLY the drawing record (printed callouts and dimension texts, id balloons, chain texts, drawn shapes): sizes come from regular expressions,
axial positions from cumulative chain sums, and the shop rules are applied to those re-derived numbers - never to the
generator's own part description.
"""
import re

NUM = r"(\d+(?:\.\d+)?)"
RE_SEC = re.compile(r"^Ø" + NUM + r"(?: ±" + NUM + r")?$")
RE_CHAM = re.compile(r"^C" + NUM + r"$")
RE_KEY = re.compile(r"^KEYWAY " + NUM + r" x " + NUM + r" x " + NUM + r"$")
RE_THR_MM = re.compile(r"^M(\d+) x " + NUM + r"$")
RE_THR_IN = re.compile(r"^" + NUM + r"-(\d+) (UNC|UNF)$")
RE_GRV = re.compile(r"^GROOVE " + NUM + r" WIDE x " + NUM + r" DEEP$")
RE_CRS = re.compile(r"^Ø" + NUM + r" THRU$")
RE_B = re.compile(r"^b = " + NUM + r"$")
RE_T = re.compile(r"^t = " + NUM + r"$")
KIND_OF_ID = {"S": "sections", "K": "keyways", "T": "threads", "G": "grooves", "X": "cross"}
POS_TOL = 0.4


def _kind_of_text(text):
    for kind, rx in (("keyways", RE_KEY), ("grooves", RE_GRV), ("cross", RE_CRS), ("sections", RE_SEC),
                     ("threads", RE_THR_MM), ("threads", RE_THR_IN)):
        m = rx.match(text)
        if m:
            return kind, m
    return None, None


def parse_record(rec):
    """Read the printed callouts and dimensions like a machinist: each callout belongs to the feature its leader (or
    dimension line) touches on the sheet. Returns (reconstruction, dimension issues)."""
    from .callouts import nearest
    issues = []
    consistent = True
    k = 25.4 if rec["title_block"]["units_text"].strip().upper().startswith("IN") else 1.0
    overall = float(rec["overall_text"]) * k
    dr = rec["drawn"]
    chain = {c["section"]: float(c["text"]) * k for c in rec["chain"]}
    boxes = {kind: {g["id"]: tuple(g["box"]) for g in dr[kind]} for kind in KIND_OF_ID.values()}
    # which callout belongs to which drawn item (geometry), and which text it carries
    size_text = {}
    for c in rec["callouts"]:
        kind, m = _kind_of_text(c["text"])
        if kind is None:
            consistent = False
            continue
        target = nearest(tuple(c["anchor"]), boxes[kind])
        if target is None or target != c["id"]:
            consistent = False          # the printed text and the leader / extension line disagree
            if target is None:
                continue
        if target in size_text:
            consistent = False          # two dimension texts for one feature
        dm = c.get("dim")
        if dm is not None:              # a diameter dimension must really span the section it is attached to
            bx_ = boxes[kind][target]
            if kind != "sections" or abs(dm["y0"] - bx_[1]) > 0.4 or abs(dm["y1"] - bx_[3]) > 0.4:
                consistent = False
        size_text[target] = (kind, m, c["text"])
    # ids: the small circled tags, tied to a feature by the leader tip
    printed = {}
    for bl in rec.get("balloons", []):
        letter = bl["text"][:1]
        kind = KIND_OF_ID.get(letter)
        if kind is None or not re.fullmatch(letter + r"\d+", bl["text"]):
            consistent = False
            continue
        target = nearest(tuple(bl["anchor"]), boxes[kind])
        if target is None or target in printed or bl["text"] in printed.values():
            consistent = False
            continue
        printed[target] = bl["text"]
    for kind in KIND_OF_ID.values():
        for g in dr[kind]:
            if g["id"] not in printed:
                consistent = False
    # centre line: chain-dotted, through the whole axis, past both ends, exactly on the axis
    cl = rec.get("centerline")
    allbox = [g["box"] for g in dr["sections"]]
    if not cl or cl.get("style") != "chain":
        consistent = False
    else:
        if any(abs((b_[1] + b_[3]) / 2 - cl["y"]) > 0.2 for b_ in allbox):
            consistent = False
        if cl["x0"] > min(b_[0] for b_ in allbox) - 2.0 or cl["x1"] < max(b_[2] for b_ in allbox) + 2.0:
            consistent = False
    cham = {}
    for c in rec.get("chamfers", []):
        m = RE_CHAM.match(c["text"])
        target = nearest(tuple(c["anchor"]), boxes["sections"])
        if m and target:
            cham[target] = float(m.group(1)) * k
    secs, x = [], 0.0
    for g in dr["sections"]:
        sid = g["id"]
        sec = {"id": sid, "drawn": g, "d": None, "tol": None, "c": cham.get(sid)}
        if sid not in chain:
            issues.append(("CHAIN_X", "CHAIN_MISMATCH"))
            sec["l"] = None
        else:
            sec["l"] = chain[sid]
            sec["x0"], sec["x1"] = round(x, 6), round(x + chain[sid], 6)
            x += chain[sid]
        if sid not in size_text:
            issues.append((sid, "MISSING_DIMENSION"))
        else:
            m = size_text[sid][1]
            sec["d"] = float(m.group(1)) * k
            sec["tol"] = float(m.group(2)) * k if m.group(2) else None
        secs.append(sec)
    if abs(x - overall) > 0.05:
        issues.append(("CHAIN_X", "CHAIN_MISMATCH"))

    def sec_at(px):
        for sct in secs:
            b = sct["drawn"]["box"]
            if b[0] - 0.01 <= px <= b[2] + 0.01:
                return sct
        return None

    feats = []
    taken = set()
    for kind in ("keyways", "threads", "grooves", "cross"):
        for g in dr[kind]:
            fid = g["id"]
            f = {"id": fid, "kind": kind, "drawn": g, "ok": False}
            feats.append(f)
            bx = g["box"]
            sct = sec_at((bx[0] + bx[2]) / 2)
            f["sec"] = sct["id"] if sct else None
            # position dimension: the dimension line whose extension lines touch this feature
            if kind in ("keyways", "grooves"):
                want = (sct["drawn"]["box"][0], bx[0]) if sct else None
            elif kind == "cross":
                want = (sct["drawn"]["box"][0], g["pxc"]) if sct else None
            else:
                want = (bx[0], bx[2])
            val = None
            if want is not None:
                for i, d in enumerate(rec["pos_dims"]):
                    if i not in taken and abs(d["x_from"] - want[0]) < POS_TOL and abs(d["x_to"] - want[1]) < POS_TOL:
                        taken.add(i)
                        val = float(d["text"]) * k
                        break
            if fid not in size_text or val is None:
                issues.append((fid, "MISSING_DIMENSION"))
                continue
            _, m, _t = size_text[fid]
            if kind == "keyways":
                f.update(b=float(m.group(1)) * k, t=float(m.group(2)) * k, kl=float(m.group(3)) * k, s=val)
            elif kind == "threads":
                if k == 1.0:
                    f.update(dia=float(m.group(1)), pitch=float(m.group(2)), l=val)
                else:
                    f.update(dia=float(m.group(1)) * k, pitch=float(m.group(2)), l=val)
            elif kind == "grooves":
                f.update(w=float(m.group(1)) * k, depth=float(m.group(2)) * k, s=val)
            else:
                f.update(d=float(m.group(1)) * k, s=val)
            f["ok"] = True
            sec = next(q for q in secs if q["id"] == f["sec"])
            if sec.get("x0") is None:
                f["ok"] = False
                continue
            if kind == "keyways":
                f["a"], f["b_"] = sec["x0"] + f["s"], sec["x0"] + f["s"] + f["kl"]
            elif kind == "grooves":
                f["a"], f["b_"] = sec["x0"] + f["s"], sec["x0"] + f["s"] + f["w"]
            elif kind == "cross":
                f["a"], f["b_"] = sec["x0"] + f["s"] - f["d"] / 2, sec["x0"] + f["s"] + f["d"] / 2
            else:
                left = abs(bx[0] - sec["drawn"]["box"][0]) < POS_TOL
                f["end"] = "LEFT" if left else "RIGHT"
                f["a"], f["b_"] = (sec["x0"], sec["x0"] + f["l"]) if left else (sec["x1"] - f["l"], sec["x1"])
    # keyway cross-sections: every keyway has its own view, and the view's numbers agree with the keyway callout
    views = rec.get("section_views", [])
    labels = [v["label"] for v in views]
    if len(set(labels)) != len(labels):
        consistent = False
    seen = set()
    for g in dr["keyways"]:
        hit = [v for v in views if g["box"][0] - 0.01 <= v["plane_x"] <= g["box"][2] + 0.01]
        if len(hit) != 1:
            consistent = False
            continue
        v = hit[0]
        seen.add(id(v))
        if v["id"] != g["id"] or v["title"] != f"SECTION {v['label']}-{v['label']}":
            consistent = False
        mb, mt = RE_B.match(v["b_text"]), RE_T.match(v["t_text"])
        f = next((q for q in feats if q["id"] == g["id"]), None)
        if not (mb and mt and f):
            consistent = False
        elif f["ok"]:
            if abs(float(mb.group(1)) * k - f["b"]) > 0.02 or abs(float(mt.group(1)) * k - f["t"]) > 0.02:
                consistent = False
            sct = sec_at(v["plane_x"])
            ra = v["circle"][2]
            if sct is None or sct["d"] is None:
                consistent = False
            else:
                eb, et = f["b"] * ra / (sct["d"] / 2), f["t"] * ra / (sct["d"] / 2)
                if abs(v["notch"][0] - eb) > 0.12 or abs(v["notch"][1] - et) > 0.12:
                    consistent = False      # the drawn notch does not match the printed b and t
    if any(id(v) not in seen for v in views):
        consistent = False
    # threads: thin lines at the minor diameter d - 1.0825 p
    for f in feats:
        if f["kind"] == "threads" and f["ok"]:
            p_ = f["pitch"] if k == 1.0 else 25.4 / f["pitch"]
            want = max(f["dia"] - 1.0825 * p_, 0.4 * f["dia"]) / f["dia"]
            if abs(f["drawn"].get("minor_ratio", -1) - want) > 0.01:
                consistent = False
    # the ids printed in the circles replace the generator's ids
    pid = lambda i: printed.get(i, i)
    for sct in secs:
        sct["pid"] = sct["id"]
        sct["id"] = pid(sct["id"])
    for f in feats:
        f["pid"] = f["id"]
        f["id"] = pid(f["id"])
        f["sec"] = pid(f["sec"]) if f["sec"] else None
    issues = [(pid(i) if i != "CHAIN_X" else i, c) for i, c in issues]
    recon = {"family": "shaft", "units": "inch" if k != 1.0 else "mm", "L": overall, "sections": secs, "features": feats,
             "consistent": consistent}
    return recon, sorted(set(issues))


def geometry_agrees(recon, tol=0.06):
    """True if the geometry rebuilt from the printed numbers matches what is actually drawn."""
    if not recon.get("consistent", True):
        return False
    for s in recon["sections"]:
        g = s["drawn"]
        if s["id"] != g["id"]:
            return False                # the id printed in the circle belongs to another feature
        if s.get("x0") is None or s["d"] is None:
            continue
        if abs(g["x0"] - s["x0"]) > tol or abs(g["x1"] - s["x1"]) > tol or abs(g["d"] - s["d"]) > tol:
            return False
        if (g.get("c") or 0) and s["c"] is not None and abs(g["c"] - s["c"]) > tol:
            return False
    for f in recon["features"]:
        if f["id"] != f["drawn"]["id"]:
            return False
        if not f["ok"] or "a" not in f:
            continue
        g = f["drawn"]
        pairs = []
        if f["kind"] == "cross":
            pairs = [(g["x"], (f["a"] + f["b_"]) / 2), (g["d"], f["d"])]
        else:
            pairs = [(g["x0"], f["a"]), (g["x1"], f["b_"])]
            if f["kind"] == "keyways":
                pairs += [(g["b"], f["b"]), (g["t"], f["t"])]
            if f["kind"] == "grooves":
                pairs += [(g["w"], f["w"]), (g["depth"], f["depth"])]
        if any(abs(p - q) > tol for p, q in pairs):
            return False
    return True


def shop_violations(recon, rules):
    """Apply the shop rules (limits read from the printed box) to the re-derived numbers. Set of (key, rule) or None."""
    secs = recon["sections"]
    if any(s["d"] is None or s.get("x0") is None for s in secs) or any(not f["ok"] for f in recon["features"]):
        return None
    by_id = {s["id"]: s for s in secs}
    out = set()
    L = recon["L"]
    if L / min(s["d"] for s in secs) > rules["SHAFT_SLENDER"]:
        out.add(("SHAFT", "SHAFT_SLENDER"))
    for a, b in zip(secs, secs[1:]):
        if abs(a["d"] - b["d"]) < rules["ADJACENT_STEP"]:
            out.add(("-".join(sorted([a["id"], b["id"]])), "ADJACENT_STEP"))
    for s in secs:
        if s["tol"] is not None and s["tol"] < rules["TOLERANCE_LIMIT"]:
            out.add((s["id"], "TOLERANCE_LIMIT"))
    for f in recon["features"]:
        sec = by_id[f["sec"]]
        if f["kind"] == "keyways":
            if f["t"] / sec["d"] > rules["KEYWAY_DEPTH_RATIO"]:
                out.add((f["id"], "KEYWAY_DEPTH_RATIO"))
            if min(f["a"] - sec["x0"], sec["x1"] - f["b_"]) < rules["KEYWAY_RUNOUT"]:
                out.add((f["id"], "KEYWAY_RUNOUT"))
        elif f["kind"] == "cross":
            if f["d"] > rules["CROSS_HOLE_RATIO"] * sec["d"]:
                out.add((f["id"], "CROSS_HOLE_RATIO"))
            if f["d"] < rules["MIN_HOLE_DIA"]:
                out.add((f["id"], "MIN_HOLE_DIA"))
        elif f["kind"] == "threads":
            if f["l"] > rules["THREAD_LENGTH"] * f["dia"]:
                out.add((f["id"], "THREAD_LENGTH"))
    return out


class _DrawnRules:
    def __init__(self, values):
        self.values = values

    def __getitem__(self, k):
        return self.values[k]


def audit_record(rec, rs):
    from . import rules as R
    recon, dim_issues = parse_record(rec)
    rules_match, use = None, rs
    if rec.get("shop_rules"):
        drawn = R.parse_sheet_rules(rec["shop_rules"])
        use = _DrawnRules(drawn)
        rules_match = all(drawn.get(c) is not None and abs(drawn[c] - rs.values[c]) < 1e-9 for c in R.FAMILY_CODES["shaft"])
    if not dim_issues and rec.get("shop_rules"):
        viol = shop_violations(recon, use)
    elif not dim_issues:
        viol = shop_violations(recon, rs)
    else:
        viol = None
    return {"rules_match": rules_match, "recon": recon, "dimension_issues": dim_issues, "shop_violations": viol,
            "geometry_agrees": geometry_agrees(recon) if not dim_issues else None}


# ------------------------------------------------------------------------------------------
def _disp(v, recon, tol=False):
    if v is None:
        return None
    return round(v, 3) if recon["units"] == "mm" else round(v / 25.4, 3)


def derive_answer(kind, params, au):
    recon = au["recon"]
    secs = {s["id"]: s for s in recon["sections"]}
    feats = {f["id"]: f for f in recon["features"]}
    kw = [f for f in recon["features"] if f["kind"] == "keyways"]
    if kind == "shaft_diameter":
        return _disp(secs[params["id"]]["d"], recon)
    if kind == "section_length":
        return _disp(secs[params["id"]]["l"], recon)
    if kind == "overall_length":
        return _disp(recon["L"], recon)
    if kind == "keyway_width":
        return _disp(feats[params["id"]]["b"], recon)
    if kind == "keyway_length":
        return _disp(feats[params["id"]]["kl"], recon)
    if kind == "thread_pitch":
        return feats[params["id"]]["pitch"] if recon["units"] == "mm" else int(feats[params["id"]]["pitch"])
    if kind == "cross_hole_dia":
        return _disp(feats[params["id"]]["d"], recon)
    if kind == "groove_width":
        return _disp(feats[params["id"]]["w"], recon)
    if kind == "count_sections":
        return len(recon["sections"])
    if kind == "count_keyways":
        return len(kw)
    if kind == "count_cross":
        return sum(1 for f in recon["features"] if f["kind"] == "cross")
    if kind == "count_features":
        return len(recon["features"])
    if kind == "largest_section":
        return max(recon["sections"], key=lambda s: s["d"])["id"]
    if kind == "longest_section":
        return max(recon["sections"], key=lambda s: s["l"])["id"]
    if kind == "keyway_section":
        return feats[params["id"]]["sec"]
    if kind == "dimension_check":
        return sorted(set(au["dimension_issues"]))
    if kind == "shop_check":
        return sorted(au["shop_violations"] or [])
    raise ValueError(kind)
