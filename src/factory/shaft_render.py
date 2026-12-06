"""Draws the turned-shaft sheet and returns the drawing record.

Drafting conventions (v0.8): every section carries a proper diameter dimension (extension lines from the top and bottom
edge, a dimension line with arrowheads, the text beside it - inside the section where it clearly fits, otherwise outside
the profile in a staggered stack); a long-short chain centre line runs through the whole axis; every keyway has its own
cutting-plane line and its own cross-section view (A-A, B-B, ...) with the width b and the depth t; threads are drawn the
standard way (thin lines at the minor diameter, a thick thread-end line, chamfer at the shaft end); ids are printed only
as small circled balloon tags beside the feature - never inside a dimension text.
"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Circle, Polygon, Rectangle  # noqa: E402

from . import callouts as C  # noqa: E402
from . import generator as G  # noqa: E402
from . import rules as R  # noqa: E402
from . import shaft_gen as S  # noqa: E402
from .render import PAGE_H, PAGE_W, SAFE_NOTES, _slot_poly  # noqa: E402

X0, Y0 = 44.0, 166.0
LMAX = 214.0
LANES = 11
VIEW_Y, VIEW_R = 221.0, 10.5          # centre line height and circle radius of the keyway cross-sections
CHAIN = (0, (12, 2.5, 2.5, 2.5))      # long-short chain line


def thread_minor_ratio(t, units):
    """minor / major diameter of a metric or unified thread: (d - 1.0825 p) / d."""
    p = t["pitch"] if units == "mm" else 25.4 / t["pitch"]
    return max(t["dia"] - 1.0825 * p, 0.4 * t["dia"]) / t["dia"]


def render(spec, ann, path, task_id, rng, rules=None):
    u = spec["units"]
    secs = spec["sections"]
    L = spec["L"]
    dmax = max(s["d"] for s in secs)
    s = min(LMAX / L, 54.0 / dmax, 4.0)
    rmax = dmax * s / 2
    top = Y0 + rmax
    fs = rng.choice([8.0, 8.5, 9.0])
    lw = rng.choice([1.2, 1.5, 1.8])
    fig = plt.figure(figsize=(12, 8.5), dpi=120)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, PAGE_W)
    ax.set_ylim(0, PAGE_H)
    ax.set_aspect("equal")
    ax.axis("off")
    P = C.Placer(fig, ax)
    ax.add_patch(Rectangle((8, 8), PAGE_W - 16, PAGE_H - 16, fill=False, lw=1.4, ec="black"))
    ax.add_patch(Rectangle((12, 12), PAGE_W - 24, PAGE_H - 24, fill=False, lw=0.6, ec="black"))
    nk = len(spec["keyways"])
    VIEW_X0 = 262.0

    def X(v):
        return X0 + v * s

    # ---------- outline ----------
    up = []
    for i, sec in enumerate(secs):
        r = sec["d"] * s / 2
        xa, xb = X(sec["x0"]), X(sec["x1"])
        pts = [(xa, r), (xb, r)]
        if i == 0 and sec.get("c"):
            c = sec["c"] * s
            pts = [(xa, r - c), (xa + c, r), (xb, r)]
        if i == len(secs) - 1 and sec.get("c"):
            c = sec["c"] * s
            pts = pts[:-1] + [(xb - c, r), (xb, r - c)]
        up += pts
    poly = [(x, Y0 + y) for x, y in up] + [(x, Y0 - y) for x, y in reversed(up)]
    ax.add_patch(Polygon(poly, closed=True, fc="white", ec="black", lw=lw + 0.4, zorder=3))
    P.add_poly(poly)
    P.reserved.append((X(0) - 9, Y0 - rmax - 1.5, X(L) + 9, top + 1.5))
    if nk:
        P.reserved.append((VIEW_X0 - 4, 196.0, 410.0, 290.0))
    # centre line: chain-dotted, through the whole axis, a little past both ends, exactly on the axis
    over = 6.0
    ax.plot([X(0) - over, X(L) + over], [Y0, Y0], color="black", lw=0.5, ls=CHAIN, zorder=5.5)
    P.add_seg((X(0) - over, Y0), (X(L) + over, Y0))
    centerline = {"y": Y0, "x0": X(0) - over, "x1": X(L) + over, "style": "chain"}

    drawn = {"sections": [], "keyways": [], "threads": [], "grooves": [], "cross": []}
    sec_box = {}
    for q in secs:
        r = q["d"] * s / 2
        box = (X(q["x0"]), Y0 - r, X(q["x1"]), Y0 + r)
        sec_box[q["id"]] = box
        drawn["sections"].append({"id": q["id"], "x0": q["x0"], "x1": q["x1"], "d": q["d"], "c": q.get("c"), "box": list(box)})
    feat_anchor = {}      # id -> anchor of its callout leader
    feat_box = {}
    feat_ref = {}         # id -> (x_from, x_to, section) of its position dimension
    for k in spec["keyways"]:
        sec = S.sec_of(spec, k["sec"])
        a, b = S.feat_interval(spec, k)
        cx = X((a + b) / 2)
        bw = max(k["b"] * s, 1.2)
        ax.add_patch(Polygon(_slot_poly(cx, Y0, k["kl"] * s, bw), closed=True, fc="#e6e6e6", ec="black", lw=lw - 0.2, zorder=4))
        box = (X(a), Y0 - bw / 2, X(b), Y0 + bw / 2)
        P.add_poly(_slot_poly(cx, Y0, k["kl"] * s, bw))
        drawn["keyways"].append({"id": k["id"], "x0": a, "x1": b, "b": k["b"], "t": k["t"], "box": list(box)})
        feat_box[k["id"]] = box
        feat_anchor[k["id"]] = (cx - 0.28 * k["kl"] * s, Y0 + bw / 2)
        feat_ref[k["id"]] = (X(sec["x0"]), X(a), sec)
    for t in spec["threads"]:
        sec = S.sec_of(spec, t["sec"])
        a, b = S.feat_interval(spec, t)
        r = sec["d"] * s / 2
        ratio = thread_minor_ratio(t, u)
        rm = r * ratio
        for sg in (1, -1):                               # thin continuous lines at the minor diameter
            ax.plot([X(a), X(b)], [Y0 + sg * rm] * 2, color="black", lw=0.6, zorder=5)
            P.add_seg((X(a), Y0 + sg * rm), (X(b), Y0 + sg * rm))
        xe = X(b) if t["end"] == "LEFT" else X(a)        # thick thread-end line where the full thread stops
        for sg in (1, -1):
            ax.plot([xe, xe], [Y0 + sg * rm, Y0 + sg * r], color="black", lw=lw + 0.6, zorder=5, solid_capstyle="butt")
        box = (X(a), Y0 - r, X(b), Y0 + r)
        drawn["threads"].append({"id": t["id"], "x0": a, "x1": b, "box": list(box), "minor_ratio": ratio})
        feat_box[t["id"]] = box
        feat_anchor[t["id"]] = (X(a) + 0.5 * (X(b) - X(a)), Y0 + r)
        feat_ref[t["id"]] = (X(a), X(b), sec)
    for g in spec["grooves"]:
        sec = S.sec_of(spec, g["sec"])
        a, b = S.feat_interval(spec, g)
        r = sec["d"] * s / 2
        gd = max(g["depth"] * s, 0.8)
        for sg in (1, -1):
            y0 = Y0 + sg * r - (gd if sg == 1 else 0)
            ax.add_patch(Rectangle((X(a), y0), (b - a) * s, gd, fc="white", ec="black", lw=lw - 0.3, zorder=5))
            P.add_poly([(X(a), y0), (X(b), y0), (X(b), y0 + gd), (X(a), y0 + gd)])
        box = (X(a), Y0 + r - gd, X(b), Y0 + r)
        drawn["grooves"].append({"id": g["id"], "x0": a, "x1": b, "w": g["w"], "depth": g["depth"], "box": list(box)})
        feat_box[g["id"]] = box
        feat_anchor[g["id"]] = ((X(a) + X(b)) / 2, Y0 + r - gd / 2)
        feat_ref[g["id"]] = (X(sec["x0"]), X(a), sec)
    for x in spec["cross"]:
        sec = S.sec_of(spec, x["sec"])
        a, b = S.feat_interval(spec, x)
        r = sec["d"] * s / 2
        for xv in (a, b):
            ax.plot([X(xv)] * 2, [Y0 - r, Y0 + r], color="black", lw=0.8, ls=(0, (4, 2)), zorder=5)
            P.add_seg((X(xv), Y0 - r), (X(xv), Y0 + r))
        ax.plot([X((a + b) / 2)] * 2, [Y0 - r - 3, Y0 + r + 3], color="black", lw=0.4, ls=CHAIN, zorder=5)
        P.add_seg((X((a + b) / 2), Y0 - r - 3), (X((a + b) / 2), Y0 + r + 3))
        box = (X(a), Y0 - r, X(b), Y0 + r)
        drawn["cross"].append({"id": x["id"], "x": (a + b) / 2, "d": x["d"], "box": list(box), "pxc": X((a + b) / 2)})
        feat_box[x["id"]] = box
        feat_anchor[x["id"]] = (X((a + b) / 2), Y0 + r)
        feat_ref[x["id"]] = (X(sec["x0"]), X((a + b) / 2), sec)

    # ---------- cutting-plane lines (one per keyway) ----------
    letters = [chr(ord("A") + i) for i in range(nk)]
    cut_x = []
    for k, lab in zip(spec["keyways"], letters):
        sec = S.sec_of(spec, k["sec"])
        a, b = S.feat_interval(spec, k)
        cx = X((a + b) / 2)
        r = sec["d"] * s / 2
        yt, yb = Y0 + r + 6.0, Y0 - r - 6.0
        ax.plot([cx, cx], [yb, yt], color="black", lw=0.5, ls=CHAIN, zorder=5.4)
        P.add_seg((cx, yb), (cx, yt))
        for sg in (1, -1):
            ye = Y0 + sg * (r + 6.0)
            ax.plot([cx, cx], [Y0 + sg * (r + 2.4), ye], color="black", lw=1.9, zorder=6, solid_capstyle="butt")
            ax.annotate("", xy=(cx + 5.5, ye), xytext=(cx, ye), arrowprops=dict(arrowstyle="-|>", lw=0.8, color="black", mutation_scale=7), zorder=6)
            ax.text(cx + 8.3, ye, lab, fontsize=fs, fontweight="bold", va="center", zorder=6)
            P.add_seg((cx, ye), (cx + 5.5, ye))
        cut_x.append(cx)

    # provisional boundary lines (the length chain is drawn below the position dimensions once their depth is known)
    NLEV = 7
    deep = Y0 - rmax - 8.0 - 7.0 * (NLEV - 1) - 14.0
    bounds = [secs[0]["x0"]] + [q["x1"] for q in secs]
    for xv in bounds:
        P.add_seg((X(xv), Y0 - rmax), (X(xv), deep))

    # ---------- notes ----------
    tx0 = VIEW_X0
    notes = rng.sample(SAFE_NOTES, rng.randint(1, 2))
    notes.insert(rng.randint(0, len(notes)), "ALL DIMENSIONS IN INCHES" if u == "inch" else rng.choice(["ALL DIMENSIONS IN mm", "DIMENSIONS IN MILLIMETRES"]))
    notes.append("BREAK SHARP EDGES ON ALL SHOULDERS")
    ny = 284.0
    ax.text(tx0, ny, "NOTES", fontsize=fs - 0.5, fontweight="bold", va="top")
    for i, n in enumerate(notes):
        ax.text(tx0, ny - 5.5 - i * 4.6, f"{i + 1}. {n}", fontsize=fs - 1.5, va="top")

    # ---------- one cross-section view per keyway, in a tidy row ----------
    section_views = []
    for i, (k, lab) in enumerate(zip(spec["keyways"], letters)):
        sec = S.sec_of(spec, k["sec"])
        a, b = S.feat_interval(spec, k)
        cx = X((a + b) / 2)
        ra = VIEW_R
        k_ratio = ra / (sec["d"] / 2)
        acx, acy = VIEW_X0 + 12.0 + 48.0 * i, VIEW_Y
        ax.add_patch(Circle((acx, acy), ra, fc="white", ec="black", lw=lw, zorder=3))
        nw, nd = k["b"] * k_ratio, k["t"] * k_ratio
        ax.add_patch(Rectangle((acx - nw / 2, acy + ra - nd), nw, nd + 0.5, fc="white", ec="black", lw=lw - 0.2, zorder=4))
        for dx, dy in ((ra + 4, 0), (0, ra + 4)):
            ax.plot([acx - dx, acx + dx], [acy - dy, acy + dy], color="black", lw=0.4, ls=CHAIN, zorder=5)
        ax.text(acx, acy - ra - 6.5, f"SECTION {lab}-{lab}", ha="center", va="center", fontsize=fs - 0.5, fontweight="bold")
        yb = acy + ra + 7.0
        for xe in (acx - nw / 2, acx + nw / 2):
            ax.plot([xe, xe], [acy + ra + 0.6, yb + 1.5], color="black", lw=0.5)
        for xs_, xe in ((acx - nw / 2 - 6, acx - nw / 2), (acx + nw / 2 + 6, acx + nw / 2)):
            ax.annotate("", xy=(xe, yb), xytext=(xs_, yb), arrowprops=dict(arrowstyle="-|>", lw=0.7, color="black", mutation_scale=6))
        b_txt = "b = " + G.fmt(k["b"], u)
        ax.text(acx, yb + 2.2, b_txt, ha="center", va="bottom", fontsize=fs - 1.0)
        xt = acx + max(nw / 2, 3.0) + 9.0
        y_top, y_bot = acy + ra, acy + ra - nd
        ax.plot([acx + 2.5, xt + 2], [y_top, y_top], color="black", lw=0.5)
        ax.plot([acx + nw / 2 + 0.6, xt + 2], [y_bot, y_bot], color="black", lw=0.5)
        for ya, yb2 in ((y_top + 5.0, y_top), (y_bot - 5.0, y_bot)):
            ax.annotate("", xy=(xt, yb2), xytext=(xt, ya), arrowprops=dict(arrowstyle="-|>", lw=0.7, color="black", mutation_scale=6))
        t_txt = "t = " + G.fmt(k["t"], u)
        ax.text(xt + 2.6, (y_top + y_bot) / 2 + 0.2, t_txt, ha="left", va="center", fontsize=fs - 1.0)
        section_views.append({"label": lab, "id": k["id"], "plane_x": cx, "b_text": b_txt, "t_text": t_txt,
                              "circle": [acx, acy, ra], "notch": [nw, nd], "title": f"SECTION {lab}-{lab}"})

    # ---------- title block ----------
    bx0, bx1, by0, by1 = 250.0, 404.0, 14.0, 62.0
    ax.add_patch(Rectangle((bx0, by0), bx1 - bx0, by1 - by0, fill=False, ec="black", lw=1.0))
    part_text = f"{spec['name']}  -  {task_id}"
    units_text = "mm" if u == "mm" else "INCH"
    rows = [("PART", part_text), ("MATERIAL", spec["material"]), ("PROCESS", "TURNED + MILLED"),
            ("GENERAL TOL.", "±0.1 UNLESS STATED" if u == "mm" else "±0.005 UNLESS STATED"),
            ("UNITS", units_text), ("NOTE", "DO NOT SCALE DRAWING")]
    rh = (by1 - by0) / len(rows)
    for i, (kk, v) in enumerate(rows):
        yy = by1 - (i + 1) * rh
        ax.plot([bx0, bx1], [yy, yy], color="black", lw=0.5)
        ax.text(bx0 + 2, yy + rh / 2, kk, fontsize=fs - 1.5, va="center", color="#444444")
        ax.text(bx0 + 44, yy + rh / 2, v, fontsize=fs - 0.5, va="center", fontweight="bold")
    ax.plot([bx0 + 42, bx0 + 42], [by0, by1], color="black", lw=0.5)
    ax.text(X0 - 14, 30.0, "SIDE VIEW", fontsize=fs + 1, fontweight="bold", va="center")

    # ---------- shop rules box (L4) ----------
    rule_lines = []
    if rules is not None:
        rule_lines = R.sheet_rule_lines(rules, "shaft")
        rx0, rx1, ry0 = 96.0, 246.0, 15.5
        line_h = 3.7
        head = "SHOP RULES (all limits in mm)" + ("  -  THIS DRAWING IS IN INCHES, 1 in = 25.4 mm" if u == "inch" else "")
        rh_total = 7 + line_h * len(rule_lines) + 2
        ax.add_patch(Rectangle((rx0, ry0), rx1 - rx0, rh_total, fill=False, ec="black", lw=1.0))
        ax.add_patch(Rectangle((rx0, ry0 + rh_total - 6), rx1 - rx0, 6, fc="#1f3864", ec="black", lw=0.8))
        ax.text(rx0 + 2, ry0 + rh_total - 3, head, color="white", fontsize=fs - 2, fontweight="bold", va="center")
        for i, (_, txt) in enumerate(rule_lines):
            ax.text(rx0 + 2, ry0 + rh_total - 6 - 2.4 - i * line_h, txt, fontsize=fs - 2.6, va="center")

    # ---------- dimensions: placed where nothing overlaps ----------
    P.absorb_texts()
    cfs, dfs = fs - 1.0, fs - 0.5
    levels = [Y0 - rmax - 8.0 - 7.0 * i for i in range(NLEV)]
    feats = sorted(S.all_features(spec), key=lambda f: S.feat_interval(spec, f)[0])
    todo = []
    for f in feats:
        fid = f["id"]
        if fid not in ann["pos"]:
            continue
        xf, xt_, sec = feat_ref[fid]
        todo.append((abs(xt_ - xf), fid, xf, xt_, Y0 - sec["d"] * s / 2 - 1.0))
    rec_pos = []
    for _, fid, xf, xt_, yref in todo:          # every extension line is an obstacle for every text, whatever the order
        P.add_seg((xf, yref), (xf, levels[-1] - 1.0))
        P.add_seg((xt_, yref), (xt_, levels[-1] - 1.0))
    for _, fid, xf, xt_, yref in sorted(todo, key=lambda t: t[0]):      # short dimensions nearest the part, long ones outside
        rec_pos.append(P.place_hdim(xf, xt_, yref, yref, levels, G.fmt(ann["pos"][fid], u), dfs))

    # ---------- length chain + overall length (below the part, under the position dimensions) ----------
    lowest = min([d["y"] for d in rec_pos] + [Y0 - rmax - 8.0])
    chain_y = lowest - 14.0
    record_chain = []
    for i, seg in enumerate(ann["chain"]):
        sec = secs[i]
        xa, xb = X(sec["x0"]), X(sec["x1"])
        ax.annotate("", xy=(xa, chain_y), xytext=(xb, chain_y), arrowprops=dict(arrowstyle="<|-|>", lw=0.7, color="black", mutation_scale=7))
        txt = G.fmt(seg["value"], u)
        ax.text((xa + xb) / 2, chain_y - 1.6 - (4.6 if i % 2 else 0.0), txt, ha="center", va="top", fontsize=fs, zorder=6)
        record_chain.append({"section": seg["section"], "text": txt})
    for j, xv in enumerate(bounds):
        bot = max([secs[i]["d"] * s / 2 for i in (j - 1, j) if 0 <= i < len(secs)])
        ax.plot([X(xv), X(xv)], [Y0 - bot - 1.0, chain_y - 3], color="black", lw=0.5, zorder=2)
    oy = chain_y - 17
    ax.annotate("", xy=(X(0), oy), xytext=(X(L), oy), arrowprops=dict(arrowstyle="<|-|>", lw=0.8, color="black", mutation_scale=8))
    otxt = G.fmt(ann["overall"], u)
    ax.text((X(L) + X(0)) / 2, oy - 1.6, otxt, ha="center", va="top", fontsize=fs + 1.5, fontweight="bold")
    for xv in (0, L):
        ax.plot([X(xv), X(xv)], [chain_y - 3, oy - 3], color="black", lw=0.5, zorder=2)

    # ---------- diameter dimensions ----------
    def sec_r(sid):
        b = sec_box[sid]
        return (b[3] - b[1]) / 2

    def cs_of(i):
        q = secs[i]
        c = (q.get("c") or 0) * s
        return c

    def dia_inside(sid, printed, box, i, rc, any_x=False):
        """Dimension line across the section (arrowheads on the top and bottom edge), text beside it, all inside."""
        w, h = P.size(printed, cfs)
        pad = 0.8
        rr = (box[3] - box[1]) / 2
        wbox = box[2] - box[0]
        lo = box[0] + (cs_of(i) if i == 0 else 0.0) + 1.0
        hi = box[2] - (cs_of(i) if i == len(secs) - 1 else 0.0) - 1.0
        bad = [(fb[0] - 1.2, fb[2] + 1.2) for fb in feat_box.values()] if not any_x else []
        bad += [(c_ - 3.0, c_ + 3.0) for c_ in cut_x]
        fr = [0.5, 0.35, 0.65, 0.22, 0.78, 0.12, 0.88, 0.05, 0.95]
        xs = [box[0] + f_ * wbox for f_ in fr]
        xs = [xv for xv in xs if lo <= xv <= hi and not any(a_ <= xv <= b_ for a_, b_ in bad)]
        for xv in xs:
            for side in (1, -1):
                tx = xv + side * (2.6 + w / 2)
                if tx - w / 2 < lo - 0.5 or tx + w / 2 > hi + 0.5:
                    continue
                for k_ in range(0, 4):
                    off = (h / 2 + pad + 0.4 + k_ * (h + 1.6))
                    if off + h / 2 + pad > rr:
                        break
                    for sg in (1, -1):
                        ty = Y0 + sg * off
                        tb = (tx - w / 2 - pad, ty - h / 2 - pad, tx + w / 2 + pad, ty + h / 2 + pad)
                        if not P.box_ok(tb, ignore_reserved=True):
                            continue
                        return _commit_dim(sid, printed, box, xv, tx, ty, tb, "in", (xv, box[3]), rc, 0)
        # tall narrow section: the text can also run along the dimension line (rotated)
        if rr * 2 > w + 6:
            for xv in sorted(xs, key=lambda v_: abs(v_ - (box[0] + box[2]) / 2)):
                for side in (1, -1):
                    tx = xv + side * (2.3 + h / 2)
                    if tx - h / 2 < lo - 0.5 or tx + h / 2 > hi + 0.5:
                        continue
                    for k_ in range(0, 3):
                        off = w / 2 + pad + 0.4 + k_ * 3.0
                        if off + w / 2 + pad > rr:
                            break
                        for sg in (1, -1):
                            ty = Y0 + sg * off
                            tb = (tx - h / 2 - pad, ty - w / 2 - pad, tx + h / 2 + pad, ty + w / 2 + pad)
                            if P.box_ok(tb, ignore_reserved=True):
                                return _commit_dim(sid, printed, box, xv, tx, ty, tb, "in", (xv, box[3]), rc, 90)
        return False

    def _commit_dim(sid, printed, box, xd, tx, ty, tb, side, anchor, rc, rot, ext=None):
        P.boxes.append(tb)
        ax.text(tx, ty, printed, fontsize=cfs, ha="center", va="center", zorder=7, rotation=rot)
        ax.annotate("", xy=(xd, box[1]), xytext=(xd, box[3]), arrowprops=dict(arrowstyle="<|-|>", lw=0.7, color="black", mutation_scale=6), zorder=7)
        P.add_seg((xd, box[1]), (xd, box[3]))
        for (a, b) in (ext or []):
            ax.plot([a[0], b[0]], [a[1], b[1]], color="black", lw=0.5, zorder=2)
            P.add_seg(a, b)
        rc.append({"id": sid, "text": ann["size"][sid], "printed": printed, "anchor": list(anchor), "at": [tx, ty], "style": "dim",
                   "dim": {"x": xd, "y0": box[1], "y1": box[3], "side": side}})
        return True

    def dia_outside(sid, printed, i, side, xd, rc):
        """Extension lines run from the top and bottom edge past the end of the part; dimension line and text out there.
        Returns the width taken by the text (for the stack) or None."""
        box = sec_box[sid]
        w, h = P.size(printed, cfs)
        pad = P.PAD
        if side > 0:
            xstart = box[2] - (cs_of(i) if i == len(secs) - 1 else 0.0)
            anchor = (xstart - 1.6, box[3])
            xend = xd + 2.0
        else:
            xstart = box[0] + (cs_of(i) if i == 0 else 0.0)
            anchor = (xstart + 1.6, box[3])
            xend = xd - 2.0
        ext = [((anchor[0], box[3]), (xend, box[3])), ((anchor[0], box[1]), (xend, box[1]))]
        if not all(P.seg_ok(a, b, crossing_leaders=True) for a, b in ext):
            return None
        for rot in (0, 90):
            tw, th = (w, h) if rot == 0 else (h, w)
            tx = xd + side * (2.4 + tw / 2)
            if tx - tw / 2 < P.xlim[0] + 1.0 or tx + tw / 2 > P.xlim[1] - 1.0:
                continue
            offs = [th / 2 + 1.5, -(th / 2 + 1.5)] if rot == 0 else [0.0]
            for ty_off in offs:
                ty = Y0 + ty_off
                tb = (tx - tw / 2 - pad, ty - th / 2 - pad, tx + tw / 2 + pad, ty + th / 2 + pad)
                if not P.box_ok(tb, ignore_reserved=True):
                    continue
                _commit_dim(sid, printed, box, xd, tx, ty, tb, "right" if side > 0 else "left", anchor, rc, rot, ext)
                return tw
        return None

    def put_diameters(rc):
        pending = []
        for i, q in enumerate(secs):
            sid = q["id"]
            if sid not in ann["size"]:
                continue
            printed = ann["size"][sid]
            if not dia_inside(sid, printed, sec_box[sid], i, rc):
                pending.append(i)
        stack = {1: X(L) + over + 4.0, -1: X(0) - over - 4.0}
        for side in (1, -1):                       # nearest the end first: nested stack, no extension line crosses a dimension line
            order = sorted([i for i in pending], key=lambda i_: -i_ if side > 0 else i_)
            for i in order:
                sid = secs[i]["id"]
                r = sec_r(sid)
                others = secs[i + 1:] if side > 0 else secs[:i]
                if any(sec_r(o["id"]) + 1.5 > r for o in others):
                    continue
                if i in done:
                    continue
                wd = dia_outside(sid, ann["size"][sid], i, side, stack[side], rc)
                if wd:
                    done.add(i)
                    stack[side] += side * (wd + 10.0)
        for i in pending:
            if i in done:
                continue
            sid = secs[i]["id"]
            if not dia_inside(sid, ann["size"][sid], sec_box[sid], i, rc, any_x=True):
                raise C.Crowded("diameter dimension " + sid)

    done = set()

    # ---------- callouts for keyway / thread / groove / cross hole and chamfers, above the part ----------
    steep = [1.15]

    def two_line(text):
        head, _, rest = text.partition(" ")
        return f"{head}\n{rest}" if head in ("KEYWAY", "GROOVE") else text

    def cands_for(ax_x, ax_y):
        """Text positions above the part, nearest first. Leaders stay steep (at least about 40 degrees)."""
        out = []
        for lane in range(LANES):
            ly = top + 11.0 + 6.6 * lane
            dxmax = max(6.0, (ly - ax_y) * steep[0])
            dx = 0
            while dx <= dxmax:
                for sg in ((1, -1) if dx else (1,)):
                    out.append((lane * 7.0 + dx, ax_x + sg * dx, ly))
                dx += 3
        out.sort()
        return [(x, y) for _, x, y in out]

    def put_features(rc):
        for f in feats:
            fid = f["id"]
            if fid not in ann["size"]:
                continue
            anchor = feat_anchor[fid]
            printed = two_line(ann["size"][fid])
            at, _ = P.place_callout(printed, anchor, cands_for(*anchor), cfs, own_id=fid)
            rc.append({"id": fid, "text": ann["size"][fid], "printed": printed, "anchor": list(anchor), "at": list(at), "style": "leader"})

    def put_chamfers(rch):
        for i, q in enumerate(secs):
            if q["id"] in ann["cham"]:
                c = q["c"] * s
                r = q["d"] * s / 2
                anchor = (X(q["x0"]) + c / 2, Y0 + r - c / 2) if i == 0 else (X(q["x1"]) - c / 2, Y0 + r - c / 2)
                txt = ann["cham"][q["id"]]
                at, _ = P.place_callout(txt, anchor, cands_for(*anchor), cfs, own_id=None)
                rch.append({"text": txt, "anchor": list(anchor), "at": list(at)})

    orders = [("d", "c", "f"), ("d", "f", "c"), ("f", "d", "c"), ("c", "f", "d")]
    snap = P.snapshot()
    last = None
    for st in (1.15, 2.6, 5.0):
        steep[0] = st
        for order in orders:
            rec_callouts, rec_cham = [], []
            done.clear()
            try:
                for step in order:
                    {"f": lambda: put_features(rec_callouts), "c": lambda: put_chamfers(rec_cham), "d": lambda: put_diameters(rec_callouts)}[step]()
                last = None
                break
            except C.Crowded as e:
                last = e
                P.restore(snap)
        if last is None:
            break
    if last is not None:
        plt.close(fig)
        raise last

    # ---------- balloons: the ids, in small circles beside the features ----------
    balloons = []
    bfs = fs - 2.6
    try:
        ids_secs = [q["id"] for q in secs]
        for sid in ids_secs:
            b = sec_box[sid]
            wb = b[2] - b[0]
            xs = [b[0] + f_ * wb for f_ in (0.5, 0.3, 0.7, 0.15, 0.85)]
            seeds = [((min(max(xv, b[0] + 1.8), b[2] - 1.8), b[3]), [(0, 1)]) for xv in xs]
            seeds += [((min(max(xv, b[0] + 1.8), b[2] - 1.8), b[1]), [(0, -1)]) for xv in xs[:3]]
            balloons.append(P.place_balloon(sid, seeds, bfs))
        for f in feats:
            fid = f["id"]
            b = feat_box[fid]
            wb = b[2] - b[0]
            seeds = []
            for f_ in (0.75, 0.5, 0.25):
                xv = b[0] + f_ * wb
                seeds.append(((xv, b[3]), [(0, 1)]))
                seeds.append(((xv, b[1]), [(0, -1)]))
            if fid[0] == "X":
                seeds = [((b[0] + 0.5 * wb, b[3]), [(0, 1)]), ((b[0] + 0.5 * wb, b[1]), [(0, -1)])]
            balloons.append(P.place_balloon(fid, seeds, bfs))
    except C.Crowded as e:
        plt.close(fig)
        raise e
    P.verify()

    printed_all = {t.get_text() for t in ax.texts}
    claimed = ([part_text, units_text, otxt] + [c["text"] for c in record_chain] + [c["printed"] for c in rec_callouts]
               + [c["text"] for c in rec_cham] + [d["text"] for d in rec_pos] + list(notes) + [t for _, t in rule_lines]
               + [b["text"] for b in balloons]
               + [v_[k_] for v_ in section_views for k_ in ("b_text", "t_text", "title")])
    missing = [c for c in claimed if c not in printed_all and not any(c in p_ for p_ in printed_all)]
    if missing:
        plt.close(fig)
        raise AssertionError(f"record and picture disagree: {missing[:3]}")
    fig.savefig(path, dpi=120, facecolor="white")
    plt.close(fig)
    return {
        "task_id": task_id, "family": "shaft", "units": u,
        "title_block": {"units_text": units_text, "part_text": part_text},
        "overall_text": otxt, "chain": record_chain, "callouts": rec_callouts, "chamfers": rec_cham,
        "pos_dims": rec_pos, "section_views": section_views, "drawn": drawn, "balloons": balloons, "centerline": centerline,
        "notes": notes, "shop_rules": [[c, t] for c, t in rule_lines],
    }
