"""Draws the engineering sheet (PNG) and returns a 'drawing record' of everything printed on it."""
import math

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Circle, Polygon, Rectangle  # noqa: E402

from . import callouts as C  # noqa: E402
from . import generator as G  # noqa: E402

SAFE_NOTES = [
    "REMOVE BURRS AND SHARP EDGES",
    "SURFACE FINISH Ra 3.2 ALL OVER",
    "MATERIAL CERTIFICATE REQUIRED",
    "FIRST ANGLE PROJECTION",
    "SHEET 1 OF 1",
]

OX, OY = 56.0, 88.0          # paper position (mm) of the part's bottom-left corner
PAGE_W, PAGE_H = 420.0, 297.0


def _arc_pts(cx, cy, r, a0, a1, n=24):
    return [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


def _rounded_rect(cx, cy, w, h, r):
    x0, y0, x1, y1 = cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2
    if r <= 0:
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    pts = []
    pts += _arc_pts(x1 - r, y0 + r, r, -90, 0)
    pts += _arc_pts(x1 - r, y1 - r, r, 0, 90)
    pts += _arc_pts(x0 + r, y1 - r, r, 90, 180)
    pts += _arc_pts(x0 + r, y0 + r, r, 180, 270)
    return pts


def _slot_poly(cx, cy, L, Wd):
    r = Wd / 2
    half = L / 2 - r
    pts = _arc_pts(cx + half, cy, r, -90, 90) + _arc_pts(cx - half, cy, r, 90, 270)
    return pts


def render(spec, ann, path, task_id, rng, style=None, rules=None):
    """Render to `path`. Returns the drawing record (what is drawn + the exact annotation text)."""
    W, H, T = spec["W"], spec["H"], spec["T"]
    u = spec.get("units", "mm")
    unit_word = "mm" if u == "mm" else "in"
    s = G.paper_scale(W, H)
    style = style or {}
    lw = style.get("lw", rng.choice([1.2, 1.5, 1.8]))
    fs = style.get("fs", rng.choice([8.0, 8.5, 9.0]))
    fig = plt.figure(figsize=(12, 8.5), dpi=120)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, PAGE_W)
    ax.set_ylim(0, PAGE_H)
    ax.set_aspect("equal")
    ax.axis("off")

    def P(x, y):
        return OX + x * s, OY + y * s

    PL = C.Placer(fig, ax)

    # sheet border
    ax.add_patch(Rectangle((8, 8), PAGE_W - 16, PAGE_H - 16, fill=False, lw=1.4, ec="black"))
    ax.add_patch(Rectangle((12, 12), PAGE_W - 24, PAGE_H - 24, fill=False, lw=0.6, ec="black"))

    # outline
    ax.add_patch(Rectangle(P(0, 0), W * s, H * s, fill=False, lw=lw + 0.6, ec="black", zorder=3))
    PL.add_poly([P(0, 0), P(W, 0), P(W, H), P(0, H)])

    # features
    drawn = []
    fboxes = {}
    for f in spec["features"]:
        cx, cy = P(f["x"], f["y"])
        if f["type"] == "hole":
            ax.add_patch(Circle((cx, cy), f["d"] / 2 * s, fc="white", ec="black", lw=lw, zorder=4))
            geom = {"id": f["id"], "type": "hole", "x": f["x"], "y": f["y"], "d": f["d"]}
            ext = f["d"] / 2 * s
        elif f["type"] == "slot":
            pts = _slot_poly(cx, cy, f["L"] * s, f["Wd"] * s)
            ax.add_patch(Polygon(pts, closed=True, fc="white", ec="black", lw=lw, zorder=4))
            geom = {"id": f["id"], "type": "slot", "x": f["x"], "y": f["y"], "L": f["L"], "Wd": f["Wd"]}
            ext = f["Wd"] / 2 * s
        else:
            pts = _rounded_rect(cx, cy, f["w"] * s, f["h"] * s, f["r"] * s)
            ax.add_patch(Polygon(pts, closed=True, fc="#e6e6e6", ec="black", lw=lw, zorder=4))
            geom = {"id": f["id"], "type": "pocket", "x": f["x"], "y": f["y"], "w": f["w"], "h": f["h"], "r": f["r"]}
            ext = f["h"] / 2 * s
        drawn.append(geom)
        # centre cross
        ax.plot([cx - 3, cx + 3], [cy, cy], color="black", lw=0.5, zorder=5)
        ax.plot([cx, cx], [cy - 3, cy + 3], color="black", lw=0.5, zorder=5)
        fbox = (cx - (f["d"] / 2 if f["type"] == "hole" else f["L"] / 2 if f["type"] == "slot" else f["w"] / 2) * s - 1.2,
                cy - (f["d"] / 2 if f["type"] == "hole" else f["Wd"] / 2 if f["type"] == "slot" else f["h"] / 2) * s - 1.2,
                cx + (f["d"] / 2 if f["type"] == "hole" else f["L"] / 2 if f["type"] == "slot" else f["w"] / 2) * s + 1.2,
                cy + (f["d"] / 2 if f["type"] == "hole" else f["Wd"] / 2 if f["type"] == "slot" else f["h"] / 2) * s + 1.2)
        fboxes[f["id"]] = fbox
        PL.reserved.append(fbox)

    # ---------- top chain (X positions) ----------
    chain_y = OY + H * s + 14
    feats_sorted = sorted(spec["features"], key=lambda f: f["x"])
    ext_x = [0.0] + [f["x"] for f in feats_sorted] + [W]
    record_chain = []
    for i, seg in enumerate(ann["chain_x"]):
        xa, xb = P(ext_x[i], 0)[0], P(ext_x[i + 1], 0)[0]
        ax.annotate("", xy=(xa, chain_y), xytext=(xb, chain_y),
                    arrowprops=dict(arrowstyle="<|-|>", lw=0.7, color="black", mutation_scale=7))
        txt = G.fmt(seg["value"], u)
        dy = 1.6 + (4.6 if i % 2 else 0.0)
        ax.text((xa + xb) / 2, chain_y + dy, txt, ha="center", va="bottom", fontsize=fs, zorder=6)
        record_chain.append({"from": seg["from"], "to": seg["to"], "text": txt})
    PL.add_seg((P(0, 0)[0], chain_y), (P(W, 0)[0], chain_y))
    for xv in ext_x:
        xp = P(xv, 0)[0]
        ax.plot([xp, xp], [OY + H * s + 1.0, chain_y + 3], color="black", lw=0.5, zorder=2)
        PL.add_seg((xp, OY + H * s + 1.0), (xp, chain_y + 3))
    for f in feats_sorted:
        cx, cy = P(f["x"], f["y"])
        ax.plot([cx, cx], [cy + 3.5, OY + H * s], color="black", lw=0.5, ls=(0, (6, 2, 1, 2)), zorder=2)

    # ---------- overall width (below) ----------
    oy_line = OY - 18
    ax.annotate("", xy=(OX, oy_line), xytext=(OX + W * s, oy_line),
                arrowprops=dict(arrowstyle="<|-|>", lw=0.8, color="black", mutation_scale=8))
    otxt_x = G.fmt(ann["overall_x"], u)
    ax.text(OX + W * s / 2, oy_line - 1.6, otxt_x, ha="center", va="top", fontsize=fs + 1.5, fontweight="bold")
    ax.plot([OX, OX], [OY - 1, oy_line - 3], color="black", lw=0.5)
    ax.plot([OX + W * s] * 2, [OY - 1, oy_line - 3], color="black", lw=0.5)
    PL.add_seg((OX, oy_line), (OX + W * s, oy_line))
    PL.add_seg((OX, OY - 1), (OX, oy_line - 3))
    PL.add_seg((OX + W * s, OY - 1), (OX + W * s, oy_line - 3))

    # ---------- overall height (right) ----------
    ox_line = OX + W * s + 16
    ax.annotate("", xy=(ox_line, OY), xytext=(ox_line, OY + H * s),
                arrowprops=dict(arrowstyle="<|-|>", lw=0.8, color="black", mutation_scale=8))
    otxt_y = G.fmt(ann["overall_y"], u)
    ax.text(ox_line + 1.8, OY + H * s / 2, otxt_y, ha="left", va="center", rotation=90, fontsize=fs + 1.5, fontweight="bold")
    ax.plot([OX + W * s + 1, ox_line + 3], [OY, OY], color="black", lw=0.5)
    ax.plot([OX + W * s + 1, ox_line + 3], [OY + H * s] * 2, color="black", lw=0.5)
    PL.add_seg((ox_line, OY), (ox_line, OY + H * s))
    PL.add_seg((OX + W * s + 1, OY), (ox_line + 3, OY))
    PL.add_seg((OX + W * s + 1, OY + H * s), (ox_line + 3, OY + H * s))

    # ---------- ordinate Y (left) ----------
    ord_x = OX - 16
    ax.plot([ord_x, ord_x], [OY - 2, OY + H * s + 2], color="black", lw=0.6)
    PL.add_seg((ord_x, OY - 2), (ord_x, OY + H * s + 2))
    ax.text(ord_x - 1.2, OY, "0", ha="right", va="center", fontsize=fs, zorder=6)
    ax.plot([ord_x - 2.5, ord_x + 2.5], [OY, OY], color="black", lw=0.6)
    record_ord = []
    for f in spec["features"]:
        if f["id"] not in ann["ord_y"]:
            continue
        cx, cy = P(f["x"], f["y"])
        ax.plot([OX, cx - 3.5], [cy, cy], color="black", lw=0.5, ls=(0, (6, 2, 1, 2)), zorder=2)
        ax.plot([OX - 1, ord_x - 2.5], [cy, cy], color="black", lw=0.4)
        txt = G.fmt(ann["ord_y"][f["id"]], u)
        ax.text(ord_x - 1.2, cy, txt, ha="right", va="center", fontsize=fs, zorder=6)
        record_ord.append({"feature": f["id"], "text": txt})

    # ---------- notes ----------
    tx0 = 316.0
    notes = rng.sample(SAFE_NOTES, rng.randint(1, 3))
    notes.insert(rng.randint(0, len(notes)), "ALL DIMENSIONS IN INCHES" if u == "inch" else rng.choice(["ALL DIMENSIONS IN mm", "DIMENSIONS IN MILLIMETRES"]))
    ny = 276.0
    ax.text(tx0, ny, "NOTES", fontsize=fs - 0.5, fontweight="bold", va="top")
    for i, n in enumerate(notes):
        ax.text(tx0, ny - 5.5 - i * 4.8, f"{i + 1}. {n}", fontsize=fs - 1.5, va="top")

    # ---------- title block ----------
    bx0, bx1, by0, by1 = 250.0, 404.0, 14.0, 62.0
    ax.add_patch(Rectangle((bx0, by0), bx1 - bx0, by1 - by0, fill=False, ec="black", lw=1.0))
    thickness_text = f"{G.fmt(T, u)} {unit_word}"
    units_text = "mm" if u == "mm" else "INCH"
    rows = [("PART", f"{spec.get('name', 'FLAT PLATE')}  -  {task_id}"), ("MATERIAL", spec["material"]),
            ("THICKNESS (T)", thickness_text),
            ("GENERAL TOL.", "±0.1 UNLESS STATED" if u == "mm" else "±0.005 UNLESS STATED"),
            ("UNITS", units_text), ("NOTE", "DO NOT SCALE DRAWING")]
    rh = (by1 - by0) / len(rows)
    for i, (k, v) in enumerate(rows):
        yy = by1 - (i + 1) * rh
        ax.plot([bx0, bx1], [yy, yy], color="black", lw=0.5)
        ax.text(bx0 + 2, yy + rh / 2, k, fontsize=fs - 1.5, va="center", color="#444444")
        ax.text(bx0 + 44, yy + rh / 2, v, fontsize=fs - 0.5, va="center", fontweight="bold")
    ax.plot([bx0 + 42, bx0 + 42], [by0, by1], color="black", lw=0.5)
    ax.text(OX, 30.0, "TOP VIEW", fontsize=fs + 1, fontweight="bold", va="center")

    # ---------- shop rules box (only when the task needs them) ----------
    rule_lines = []
    if rules is not None:
        from . import rules as _R
        rule_lines = _R.sheet_rule_lines(rules)
        rx0, rx1, ry0 = 96.0, 246.0, 15.5
        line_h = 3.7
        head = "SHOP RULES (all limits in mm)" + ("  -  THIS DRAWING IS IN INCHES, 1 in = 25.4 mm" if u == "inch" else "")
        rh_total = 7 + line_h * len(rule_lines) + 2
        ax.add_patch(Rectangle((rx0, ry0), rx1 - rx0, rh_total, fill=False, ec="black", lw=1.0))
        ax.add_patch(Rectangle((rx0, ry0 + rh_total - 6), rx1 - rx0, 6, fc="#1f3864", ec="black", lw=0.8))
        ax.text(rx0 + 2, ry0 + rh_total - 3, head, color="white", fontsize=fs - 2, fontweight="bold", va="center")
        for i, (_, txt) in enumerate(rule_lines):
            ax.text(rx0 + 2, ry0 + rh_total - 6 - 2.4 - i * line_h, txt, fontsize=fs - 2.6, va="center")

    # ---------- callouts with leaders: placed where nothing overlaps ----------
    PL.absorb_texts()
    cfs = fs - 1.0
    fby_id = {f["id"]: f for f in spec["features"]}
    callout_text = {}
    for fid, txt in ann["size"].items():
        f = fby_id[fid]
        if f["type"] == "pocket":
            head, _, tail = txt.partition(", ")
            callout_text[fid] = (txt, f"{head},\n{tail}")
        else:
            callout_text[fid] = (txt, txt)

    def anchor_fn(f):
        cx, cy = P(f["x"], f["y"])
        if f["type"] == "hole":
            r = f["d"] / 2 * s

            def fn(tx, ty):
                d = math.hypot(tx - cx, ty - cy) or 1.0
                return (cx + (tx - cx) / d * r, cy + (ty - cy) / d * r)
        elif f["type"] == "slot":
            half, r = (f["L"] - f["Wd"]) / 2 * s, f["Wd"] / 2 * s

            def fn(tx, ty):
                sx = min(max(tx, cx - half), cx + half)
                d = math.hypot(tx - sx, ty - cy) or 1.0
                return (sx + (tx - sx) / d * r, cy + (ty - cy) / d * r)
        else:
            hw, hh = f["w"] / 2 * s, f["h"] / 2 * s

            def fn(tx, ty):
                px, py = min(max(tx, cx - hw), cx + hw), min(max(ty, cy - hh), cy + hh)
                if px == tx and py == ty:
                    return (cx, cy)
                return (px, py)
        return fn

    def cands(f):
        cx, cy = P(f["x"], f["y"])
        out = []
        for dx in range(-130, 131, 5):
            for dy in range(-70, 71, 4):
                out.append((math.hypot(dx, dy * 1.4), cx + dx, cy + dy))
        out.sort()
        return [(x, y) for _, x, y in out]

    snap = PL.snapshot()
    last = None
    orderings = [list(spec["features"]), list(reversed(spec["features"])), sorted(spec["features"], key=lambda f: f["x"]),
                 sorted(spec["features"], key=lambda f: -f["y"])]
    for order in orderings:
        rec_callouts = []
        try:
            for f in order:
                fid = f["id"]
                if fid not in callout_text:
                    continue
                PL.keepout = {k: v for k, v in fboxes.items() if k != fid}
                txt, printed = callout_text[fid]
                at, anc = PL.place_callout(printed, anchor_fn(f), cands(f), cfs, own_id=fid, white=True, min_len=8.0)
                rec_callouts.append({"id": fid, "text": txt, "printed": printed, "anchor": [anc[0], anc[1]], "at": list(at)})
            last = None
            break
        except C.Crowded as e:
            last = e
            PL.restore(snap)
    if last is not None:
        plt.close(fig)
        raise last
    # balloons: the ids, in small circles beside the features, tied to the outline by a short leader
    rec_balloons = []
    try:
        for f in spec["features"]:
            cx, cy = P(f["x"], f["y"])
            seeds = []
            if f["type"] == "hole":
                r = f["d"] / 2 * s
                for ang in (90, 45, 135, -90, 0, 180, -45, -135):
                    ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
                    seeds.append(((cx + r * ca, cy + r * sa), [(ca, sa)]))
            elif f["type"] == "slot":
                hl, r = (f["L"] - f["Wd"]) / 2 * s, f["Wd"] / 2 * s
                seeds = [((cx, cy + r), [(0, 1)]), ((cx, cy - r), [(0, -1)]), ((cx + hl + r, cy), [(1, 0)]), ((cx - hl - r, cy), [(-1, 0)])]
            else:
                hw, hh = f["w"] / 2 * s, f["h"] / 2 * s
                seeds = [((cx, cy + hh), [(0, 1)]), ((cx, cy - hh), [(0, -1)]), ((cx + hw, cy), [(1, 0)]), ((cx - hw, cy), [(-1, 0)])]
            PL.keepout = {k_: v_ for k_, v_ in fboxes.items() if k_ != f["id"]}
            rec_balloons.append(PL.place_balloon(f["id"], seeds, fs - 2.6))
    except C.Crowded:
        plt.close(fig)
        raise
    PL.verify()

    # Self-check: every string the record claims is printed must really be a text on the sheet.
    printed = {t.get_text() for t in ax.texts}
    claimed = ([thickness_text, units_text, otxt_x, otxt_y] + [c["text"] for c in record_chain]
               + [o["text"] for o in record_ord] + [c["printed"] for c in rec_callouts] + [b["text"] for b in rec_balloons] + list(notes) + [t for _, t in rule_lines])
    missing = [c for c in claimed if c not in printed and not any(c in p for p in printed)]
    if missing:
        plt.close(fig)
        raise AssertionError(f"record and picture disagree: {missing[:3]}")

    fig.savefig(path, dpi=120, facecolor="white")
    plt.close(fig)

    return {
        "task_id": task_id,
        "units": u,
        "title_block": {"thickness_text": thickness_text, "units_text": units_text},
        "outline": {"W": W, "H": H},
        "drawn_features": drawn,
        "overall_x_text": otxt_x,
        "overall_y_text": otxt_y,
        "chain_x": record_chain,
        "ord_y": record_ord,
        "callouts": rec_callouts,
        "balloons": rec_balloons,
        "sheet": {"ox": OX, "oy": OY, "s": s},
        "notes": notes,
        "shop_rules": [[c, t] for c, t in rule_lines],
    }
