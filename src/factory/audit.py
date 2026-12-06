"""Independent audit.

Re-derives every fact from the DRAWING RECORD only (the text printed on the sheet and the drawn
shapes) - the way a machinist reads a drawing - and with a different method from the generator:
positions come from adding up the chain dimensions, sizes are parsed from the printed text, and
distances are measured numerically on densely sampled feature outlines.  The generator's internal
part description is never used here.
"""
import math
import re

import numpy as np

STEP = 0.1  # outline sampling step in mm
NUM = r"(\d+(?:\.\d+)?)"
RE_HOLE = re.compile(r"^Ø" + NUM + r"(?: ±" + NUM + r")?(?: (THRU)| DEPTH " + NUM + r")$")
RE_SLOT = re.compile(r"^SLOT " + NUM + r" x " + NUM + r" THRU$")
RE_POCKET = re.compile(r"^POCKET " + NUM + r" x " + NUM + r", R" + NUM + r", DEPTH " + NUM + r"$")


def _line(p0, p1):
    n = max(2, int(math.hypot(p1[0] - p0[0], p1[1] - p0[1]) / STEP) + 1)
    t = np.linspace(0, 1, n)
    return np.column_stack([p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t])


def _arc(cx, cy, r, a0, a1):
    n = max(8, int(abs(math.radians(a1 - a0)) * r / STEP) + 1)
    a = np.radians(np.linspace(a0, a1, n))
    return np.column_stack([cx + r * np.cos(a), cy + r * np.sin(a)])


def outline_points(f):
    t = f["type"]
    if t == "hole":
        return _arc(f["x"], f["y"], f["d"] / 2, 0, 360)
    if t == "slot":
        r, half = f["Wd"] / 2, (f["L"] - f["Wd"]) / 2
        return np.vstack([_line((f["x"] - half, f["y"] + r), (f["x"] + half, f["y"] + r)),
                          _arc(f["x"] + half, f["y"], r, -90, 90),
                          _line((f["x"] + half, f["y"] - r), (f["x"] - half, f["y"] - r)),
                          _arc(f["x"] - half, f["y"], r, 90, 270)])
    x0, x1, y0, y1, r = f["x"] - f["w"] / 2, f["x"] + f["w"] / 2, f["y"] - f["h"] / 2, f["y"] + f["h"] / 2, f["r"]
    parts = [_line((x0 + r, y0), (x1 - r, y0)), _line((x1, y0 + r), (x1, y1 - r)),
             _line((x1 - r, y1), (x0 + r, y1)), _line((x0, y1 - r), (x0, y0 + r))]
    if r > 0:
        parts += [_arc(x1 - r, y0 + r, r, -90, 0), _arc(x1 - r, y1 - r, r, 0, 90),
                  _arc(x0 + r, y1 - r, r, 90, 180), _arc(x0 + r, y0 + r, r, 180, 270)]
    return np.vstack(parts)


def _bbox(pts):
    return pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()


def _min_dist(a, b):
    """Smallest distance between two point sets (they are small, so brute force is fine)."""
    ba, bb = _bbox(a), _bbox(b)
    if max(0.0, ba[0] - bb[2], bb[0] - ba[2]) > 60 or max(0.0, ba[1] - bb[3], bb[1] - ba[3]) > 60:
        return 1e9
    best = 1e9
    for i in range(0, len(a), 400):
        chunk = a[i:i + 400]
        d = np.sqrt(((chunk[:, None, :] - b[None, :, :]) ** 2).sum(axis=2)).min()
        best = min(best, float(d))
    return best


def parse_record(rec):
    """Read the drawing the way a machinist would. Returns (reconstruction, dimension issues)."""
    issues = []
    # the UNITS row of the title block says how to read every number on the sheet
    k = 25.4 if rec["title_block"]["units_text"].strip().upper().startswith("IN") else 1.0
    T = float(re.match(NUM, rec["title_block"]["thickness_text"]).group(1)) * k
    overall_x = float(rec["overall_x_text"]) * k
    overall_y = float(rec["overall_y_text"]) * k
    drawn = sorted(rec["drawn_features"], key=lambda f: f["x"])  # left-to-right order, as seen on the sheet
    # each printed callout belongs to the feature whose OUTLINE its leader tip touches on the sheet (geometry, not labels)
    sh = rec["sheet"]
    table, consistent = {}, True
    for c in rec["callouts"]:
        kind = ("hole" if RE_HOLE.match(c["text"]) else "slot" if RE_SLOT.match(c["text"])
                else "pocket" if RE_POCKET.match(c["text"]) else None)
        ax_, ay_ = (c["anchor"][0] - sh["ox"]) / sh["s"], (c["anchor"][1] - sh["oy"]) / sh["s"]
        best, bid = 1e9, None
        for g in rec["drawn_features"]:
            if g["type"] != kind:
                continue
            pts = outline_points(g)
            d = float(np.sqrt(((pts[:, 0] - ax_) ** 2 + (pts[:, 1] - ay_) ** 2).min()))
            if d < best:
                best, bid = d, g["id"]
        if kind is None or bid is None or best > 4.0:
            consistent = False
            continue
        if bid != c["id"]:
            consistent = False          # the printed label and the leader disagree
        table[bid] = c["text"]
    # ids: the small circled tags, tied to a feature by the leader tip touching its outline
    pids = {}
    for bl in rec.get("balloons", []):
        letter = bl["text"][:1]
        kind = {"H": "hole", "S": "slot", "P": "pocket"}.get(letter)
        bx_, by_ = (bl["anchor"][0] - sh["ox"]) / sh["s"], (bl["anchor"][1] - sh["oy"]) / sh["s"]
        best, bid = 1e9, None
        for g in rec["drawn_features"]:
            if g["type"] != kind:
                continue
            pts = outline_points(g)
            d = float(np.sqrt(((pts[:, 0] - bx_) ** 2 + (pts[:, 1] - by_) ** 2).min()))
            if d < best:
                best, bid = d, g["id"]
        if kind is None or not re.fullmatch(letter + r"\d+", bl["text"]) or bid is None or best > 1.5 / sh["s"] + 0.3 \
                or bid in pids or bl["text"] in pids.values():
            consistent = False
            continue
        pids[bid] = bl["text"]
    if any(g["id"] not in pids for g in rec["drawn_features"]):
        consistent = False
    ordy = {row["feature"]: float(row["text"]) * k for row in rec["ord_y"]}
    chain = [float(seg["text"]) * k for seg in rec["chain_x"]]

    feats = []
    cumulative = 0.0
    positions = []
    for seg in chain[:-1]:
        cumulative += seg
        positions.append(round(cumulative, 3))
    if len(positions) != len(drawn):
        issues.append(("CHAIN_X", "CHAIN_MISMATCH"))
    chain_total = sum(chain)
    if abs(chain_total - overall_x) > 0.05:
        issues.append(("CHAIN_X", "CHAIN_MISMATCH"))

    for i, g in enumerate(drawn):
        fid = g["id"]
        missing = False
        if fid not in table or fid not in ordy:
            missing = True
        if missing:
            issues.append((fid, "MISSING_DIMENSION"))
        f = {"id": fid, "type": g["type"], "drawn": g}
        f["x"] = positions[i] if i < len(positions) else None
        f["y"] = ordy.get(fid)
        text = table.get(fid)
        if text is not None:
            if g["type"] == "hole":
                m = RE_HOLE.match(text)
                f["d"] = float(m.group(1)) * k
                f["tol"] = float(m.group(2)) * k if m.group(2) else None
                f["depth"] = None if m.group(3) else float(m.group(4)) * k
            elif g["type"] == "slot":
                m = RE_SLOT.match(text)
                f["L"], f["Wd"] = float(m.group(1)) * k, float(m.group(2)) * k
            else:
                m = RE_POCKET.match(text)
                f["w"], f["h"], f["r"], f["depth"] = (float(m.group(j)) * k for j in (1, 2, 3, 4))
        feats.append(f)
    for f in feats:
        f["pid"] = f["id"]
        f["id"] = pids.get(f["id"], f["id"])
    issues = [(pids.get(i, i) if i != "CHAIN_X" else i, c) for i, c in issues]
    recon = {"T": T, "W": overall_x, "H": overall_y, "features": feats, "units": "inch" if k != 1.0 else "mm",
             "consistent": consistent}
    return recon, sorted(set(issues))


def _complete(f):
    need = {"hole": ("x", "y", "d"), "slot": ("x", "y", "L", "Wd"), "pocket": ("x", "y", "w", "h", "r", "depth")}[f["type"]]
    return all(f.get(k) is not None for k in need)


def geometry_agrees(recon, tol=0.06):
    """True if the geometry rebuilt from the dimensions matches what is actually drawn."""
    if not recon.get("consistent", True):
        return False
    for f in recon["features"]:
        if f["id"] != f["drawn"]["id"]:
            return False                # the id printed in the circle belongs to another feature
        if not _complete(f):
            continue
        g = f["drawn"]
        for k in ("x", "y", "d", "L", "Wd", "w", "h", "r"):
            if k in g and f.get(k) is not None and abs(g[k] - f[k]) > tol:
                return False
    return True


def shop_violations(recon, rs):
    """Measure the rebuilt part numerically and apply the shop rules. Returns set of (key, rule) or None."""
    feats = recon["features"]
    if any(not _complete(f) for f in feats):
        return None
    W, H, T = recon["W"], recon["H"], recon["T"]
    pts = {f["id"]: outline_points(f) for f in feats}
    out = set()

    def web(f):
        p = pts[f["id"]]
        return float(np.minimum.reduce([p[:, 0], W - p[:, 0], p[:, 1], H - p[:, 1]]).min())

    for f in feats:
        i = f["id"]
        w_edge = web(f)
        if f["type"] == "hole":
            d = f["d"]
            if w_edge < rs["EDGE_WEB"] * d:
                out.add((i, "EDGE_WEB"))
            if d < rs["MIN_HOLE_DIA"]:
                out.add((i, "MIN_HOLE_DIA"))
            depth = T if f["depth"] is None else f["depth"]
            if depth / d > rs["DEPTH_RATIO"]:
                out.add((i, "DEPTH_RATIO"))
            if f["depth"] is not None and T - f["depth"] < rs["FLOOR_THICKNESS"]:
                out.add((i, "FLOOR_THICKNESS"))
            if f.get("tol") is not None and f["tol"] < rs["TOLERANCE_LIMIT"]:
                out.add((i, "TOLERANCE_LIMIT"))
        else:
            if w_edge < rs["WALL_THICKNESS"]:
                out.add((i, "WALL_THICKNESS"))
            if f["type"] == "slot" and f["Wd"] < rs["MIN_SLOT_WIDTH"]:
                out.add((i, "MIN_SLOT_WIDTH"))
            if f["type"] == "pocket":
                if f["r"] < rs["CORNER_RADIUS"]:
                    out.add((i, "CORNER_RADIUS"))
                if T - f["depth"] < rs["FLOOR_THICKNESS"]:
                    out.add((i, "FLOOR_THICKNESS"))
    for a in range(len(feats)):
        for b in range(a + 1, len(feats)):
            f, g = feats[a], feats[b]
            gap = _min_dist(pts[f["id"]], pts[g["id"]])
            key = "-".join(sorted([f["id"], g["id"]]))
            if f["type"] == "hole" and g["type"] == "hole":
                if gap < rs["HOLE_SPACING"] * min(f["d"], g["d"]):
                    out.add((key, "HOLE_SPACING"))
            elif gap < rs["WALL_THICKNESS"]:
                out.add((key, "WALL_THICKNESS"))
    return out


class _DrawnRules:
    """Rule limits as read from the SHOP RULES box printed on the drawing."""
    def __init__(self, values):
        self.values = values

    def __getitem__(self, k):
        return self.values[k]


def audit_record(rec, rs):
    if rec.get("family") == "shaft":
        from . import shaft_audit
        return shaft_audit.audit_record(rec, rs)
    recon, dim_issues = parse_record(rec)
    rules_match = None
    use = rs
    if rec.get("shop_rules"):
        from . import rules as R
        drawn = R.parse_sheet_rules(rec["shop_rules"])
        use = _DrawnRules(drawn)
        rules_match = all(drawn.get(c) is not None and abs(drawn[c] - rs.values[c]) < 1e-9 for c in R.DFM_CODES)
    viol = shop_violations(recon, use) if not dim_issues else None
    return {
        "rules_match": rules_match,
        "recon": recon,
        "dimension_issues": dim_issues,
        "shop_violations": viol,
        "geometry_agrees": geometry_agrees(recon) if not dim_issues else None,
    }


# ------------------------------------------------------------------------------------------
# Answers re-derived from the audit (for every question kind)
# ------------------------------------------------------------------------------------------
def _disp(v, recon, tol=False):
    """Convert an internal millimetre value to the units printed on the drawing."""
    if v is None:
        return None
    if recon["units"] == "mm":
        return round(v, 3)
    return round(v / 25.4, 4 if tol else 3)


def derive_answer(kind, params, au):
    if au["recon"].get("family") == "shaft":
        from . import shaft_audit
        return shaft_audit.derive_answer(kind, params, au)
    ans = _derive(kind, params, au)
    recon = au["recon"]
    if kind in ("hole_dia", "plate_thickness", "overall_width", "overall_height", "y_position", "slot_width",
                "pocket_depth", "x_distance"):
        return _disp(ans, recon)
    if kind == "hole_tol":
        return _disp(ans, recon, tol=True)
    return ans


def _derive(kind, params, au):
    recon = au["recon"]
    feats = {f["id"]: f for f in recon["features"]}
    ordered = recon["features"]  # already left-to-right
    if kind == "hole_dia":
        return feats[params["id"]]["d"]
    if kind == "hole_tol":
        return feats[params["id"]]["tol"]
    if kind == "plate_thickness":
        return recon["T"]
    if kind == "overall_width":
        return recon["W"]
    if kind == "overall_height":
        return recon["H"]
    if kind == "y_position":
        return feats[params["id"]]["y"]
    if kind == "slot_width":
        return feats[params["id"]]["Wd"]
    if kind == "pocket_depth":
        return feats[params["id"]]["depth"]
    if kind == "x_distance":
        a, b = feats[params["a"]], feats[params["b"]]
        return round(abs(b["x"] - a["x"]), 3)
    if kind == "count_holes":
        return sum(1 for f in ordered if f["type"] == "hole")
    if kind == "count_features":
        return len(ordered)
    if kind == "count_through":
        return sum(1 for f in ordered if f["type"] == "slot" or (f["type"] == "hole" and f["depth"] is None))
    if kind == "count_blind_holes":
        return sum(1 for f in ordered if f["type"] == "hole" and f["depth"] is not None)
    if kind == "largest_hole":
        holes = [f for f in ordered if f["type"] == "hole"]
        return max(holes, key=lambda f: f["d"])["id"]
    if kind == "closest_left":
        return ordered[0]["id"]
    if kind == "topmost":
        return max(ordered, key=lambda f: f["y"])["id"]
    if kind == "dimension_check":
        return sorted(set(au["dimension_issues"]))
    if kind == "shop_check":
        return sorted(au["shop_violations"] or [])
    raise ValueError(kind)
