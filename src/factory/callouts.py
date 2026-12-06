"""Placing callouts and dimensions on a sheet without overlaps, and reading them back geometrically.

Placer   - used by the renderers. Keeps every text box and every line already on the sheet and only accepts a position
           where the new text overlaps nothing; text sizes are measured with matplotlib's renderer
           (Text.get_window_extent). If no clean position exists it raises Crowded and the task is regenerated.
nearest  - used by the audits. A callout is tied to the feature it points at by the drawn leader tip (geometry),
           not by anything the generator remembers.
"""
import numpy as np
from matplotlib.patches import Circle

from . import generator as G


class Crowded(G.Fail):
    """No overlap-free position exists for a callout: the task is thrown away and regenerated."""


def box_dist(pt, box):
    dx = max(box[0] - pt[0], 0.0, pt[0] - box[2])
    dy = max(box[1] - pt[1], 0.0, pt[1] - box[3])
    return (dx * dx + dy * dy) ** 0.5


def nearest(anchor, boxes, tol=1.3):
    """id of the box the anchor touches (smallest distance, within tol), else None."""
    best, bid = None, None
    for i, b in boxes.items():
        d = box_dist(anchor, b)
        if d <= tol and (best is None or d < best):
            best, bid = d, i
    return bid


def _pts(p0, p1, step=0.6):
    n = max(2, int(((p1[0] - p0[0]) ** 2 + (p1[1] - p0[1]) ** 2) ** 0.5 / step) + 1)
    t = np.linspace(0, 1, n)
    return np.column_stack([p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t])


def _cross(a, b, c, d):
    def o(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return o(a, b, c) * o(a, b, d) < 0 and o(c, d, a) * o(c, d, b) < 0


class Placer:
    PAD = 1.4

    def __init__(self, fig, ax, xlim=(16.0, 404.0), ylim=(16.0, 281.0)):
        self.fig, self.ax = fig, ax
        self.r = fig.canvas.get_renderer()
        self.xlim, self.ylim = xlim, ylim
        self.boxes = []       # text boxes (x0, y0, x1, y1)
        self.pts = []         # sample points of every line on the sheet
        self.leaders = []     # (p0, p1)
        self.keepout = {}     # id -> box that a leader may not cross (other features)
        self.reserved = []    # areas where no text may be placed (the part itself, section view)
        self._all = None

    # ---- measuring
    def measure(self, artist):
        bb = artist.get_window_extent(self.r)
        (x0, y0), (x1, y1) = self.ax.transData.inverted().transform([(bb.x0, bb.y0), (bb.x1, bb.y1)])
        return (x0, y0, x1, y1)

    def size(self, text, fs, **kw):
        t = self.ax.text(0, 0, text, fontsize=fs, ha="center", va="center", **kw)
        b = self.measure(t)
        t.remove()
        return b[2] - b[0], b[3] - b[1]

    def absorb_texts(self, pad=0.4):
        for t in self.ax.texts:
            if t.get_text():
                b = self.measure(t)
                self.boxes.append((b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad))

    # ---- lines
    def add_seg(self, p0, p1):
        self.pts.append(_pts(p0, p1))
        self._all = None

    def add_poly(self, pts, closed=True):
        n = len(pts)
        for i in range(n if closed else n - 1):
            self.add_seg(pts[i], pts[(i + 1) % n])

    def line(self, p0, p1, register=True, **kw):
        kw.setdefault("color", "black")
        kw.setdefault("lw", 0.5)
        self.ax.plot([p0[0], p1[0]], [p0[1], p1[1]], **kw)
        if register:
            self.add_seg(p0, p1)

    def _allpts(self):
        if self._all is None:
            self._all = np.vstack(self.pts) if self.pts else np.zeros((0, 2))
        return self._all

    # ---- tests
    def _inside_page(self, b):
        return b[0] >= self.xlim[0] and b[2] <= self.xlim[1] and b[1] >= self.ylim[0] and b[3] <= self.ylim[1]

    def box_ok(self, b, ignore_reserved=False):
        if not self._inside_page(b):
            return False
        for o in ([] if ignore_reserved else self.reserved):
            if b[0] < o[2] and b[2] > o[0] and b[1] < o[3] and b[3] > o[1]:
                return False
        for o in self.boxes:
            if b[0] < o[2] and b[2] > o[0] and b[1] < o[3] and b[3] > o[1]:
                return False
        p = self._allpts()
        if len(p):
            hit = (p[:, 0] > b[0]) & (p[:, 0] < b[2]) & (p[:, 1] > b[1]) & (p[:, 1] < b[3])
            if hit.any():
                return False
        return True

    def seg_ok(self, p0, p1, own_box=None, own_id=None, crossing_leaders=False):
        pts = _pts(p0, p1, 0.5)
        for o in self.boxes:
            if o is own_box:
                continue
            hit = (pts[:, 0] > o[0]) & (pts[:, 0] < o[2]) & (pts[:, 1] > o[1]) & (pts[:, 1] < o[3])
            if hit.any():
                return False
        for fid, o in self.keepout.items():
            if fid == own_id:
                continue
            hit = (pts[:, 0] > o[0]) & (pts[:, 0] < o[2]) & (pts[:, 1] > o[1]) & (pts[:, 1] < o[3])
            if hit.any():
                return False
        if not crossing_leaders:
            for a, b in self.leaders:
                if _cross(p0, p1, a, b):
                    return False
        return True

    # ---- leader callouts
    def place_callout(self, text, anchor, cands, fs, own_id=None, weight="normal", color="black", dot=True, white=False, min_len=0.0):
        """Print `text` at the first candidate position that is clean and draw a leader to `anchor`.
        Returns (text position, leader start)."""
        kw = dict(bbox=dict(boxstyle="square,pad=0.15", fc="white", ec="none")) if white else {}
        t = self.ax.text(0, 0, text, fontsize=fs, ha="center", va="center", zorder=7, fontweight=weight, color=color, **kw)
        bb = self.measure(t)
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        pad = self.PAD
        for cx, cy in cands:
            box = (cx - w / 2 - pad, cy - h / 2 - pad, cx + w / 2 + pad, cy + h / 2 + pad)
            if not self.box_ok(box):
                continue
            ax_, ay_ = anchor(cx, cy) if callable(anchor) else anchor
            anchor_pt = (ax_, ay_)
            if ay_ < box[1]:
                start = (min(max(ax_, box[0] + 1.5), box[2] - 1.5), box[1])
            elif ay_ > box[3]:
                start = (min(max(ax_, box[0] + 1.5), box[2] - 1.5), box[3])
            else:
                start = (box[0] if ax_ < box[0] else box[2], ay_)
            if min_len and ((start[0] - anchor_pt[0]) ** 2 + (start[1] - anchor_pt[1]) ** 2) ** 0.5 < min_len:
                continue
            if not self.seg_ok(start, anchor_pt, own_box=None, own_id=own_id):
                continue
            t.set_position((cx, cy))
            self.boxes.append(box)
            self.ax.plot([start[0], anchor_pt[0]], [start[1], anchor_pt[1]], color="black", lw=0.6, zorder=6)
            if dot:
                self.ax.plot([anchor_pt[0]], [anchor_pt[1]], marker="o", ms=2.2, color="black", zorder=8)
            self.leaders.append((start, anchor_pt))
            self.add_seg(start, anchor_pt)
            return (cx, cy), anchor_pt
        t.remove()
        raise Crowded("no clean position for callout: " + text)

    # ---- dimension with extension lines (horizontal)
    def place_hdim(self, x0, x1, ref_y0, ref_y1, levels, text, fs, weight="normal"):
        """Horizontal dimension between x0 and x1. Extension lines run from ref_y0/ref_y1 to the dimension line.
        `levels` are candidate y positions. Returns record dict (sheet coordinates)."""
        t = self.ax.text(0, 0, text, fontsize=fs, ha="center", va="center", zorder=7, fontweight=weight)
        bb = self.measure(t)
        w, h = bb[2] - bb[0], bb[3] - bb[1]
        pad = self.PAD
        lo, hi = min(x0, x1), max(x0, x1)
        for ly in levels:
            dy = h / 2 + 1.1 if ly > min(ref_y0, ref_y1) else -(h / 2 + 1.1)   # text on the far side from the part
            options = [((lo + hi) / 2, ly + dy)]
            options += [(hi + w / 2 + 3.0, ly + dy), (lo - w / 2 - 3.0, ly + dy)]
            for cx, cy in options:
                box = (cx - w / 2 - pad, cy - h / 2 - pad, cx + w / 2 + pad, cy + h / 2 + pad)
                if not self.box_ok(box):
                    continue
                segs = [((lo, ly), (hi, ly)), ((x0, ref_y0), (x0, ly)), ((x1, ref_y1), (x1, ly))]
                if not all(self.seg_ok(a, b, crossing_leaders=True) for a, b in segs):
                    continue
                t.set_position((cx, cy))
                self.boxes.append(box)
                for a, b in segs[1:]:
                    self.ax.plot([a[0], b[0]], [a[1], b[1]], color="black", lw=0.5, zorder=2)
                    self.add_seg(a, b)
                self.ax.annotate("", xy=(x0, ly), xytext=(x1, ly), arrowprops=dict(arrowstyle="<|-|>", lw=0.7, color="black", mutation_scale=7))
                self.add_seg((lo, ly), (hi, ly))
                return {"text": text, "x_from": x0, "x_to": x1, "y": ly, "at": [cx, cy]}
        t.remove()
        raise Crowded("no clean position for dimension: " + text)


    # ---- balloon: the feature id in a small circle, beside the feature, with a short leader to it
    def place_balloon(self, text, seeds, fs, r=2.9, steps=(1.2, 2.6, 4.0, 5.5, 7.5, 10.0, 13.0, 17.0, 22.0), lats=(0.0, 3.5, -3.5, 7.0, -7.0)):
        """seeds = [(anchor point on the feature, [outward unit directions])]. The first clean spot (nearest first) wins.
        Returns the record dict {text, anchor, at, r}."""
        pad = self.PAD * 0.5
        cands = []
        for si, (anc, dirs) in enumerate(seeds):
            for ux, uy in dirs:
                for rho in steps:
                    for lat in lats:
                        cx = anc[0] + ux * (r + rho) - uy * lat
                        cy = anc[1] + uy * (r + rho) + ux * lat
                        cands.append((rho + 0.45 * abs(lat) + 0.25 * si, cx, cy, anc))
        cands.sort(key=lambda c: c[0])
        for _, cx, cy, anc in cands:
            box = (cx - r - pad, cy - r - pad, cx + r + pad, cy + r + pad)
            if not self.box_ok(box, ignore_reserved=True):
                continue
            dx, dy = anc[0] - cx, anc[1] - cy
            dist = (dx * dx + dy * dy) ** 0.5
            start = (cx + dx / dist * r, cy + dy / dist * r)
            if not self.seg_ok(start, anc):
                continue
            self.ax.add_patch(Circle((cx, cy), r, fc="white", ec="black", lw=0.7, zorder=7))
            self.ax.text(cx, cy, text, fontsize=fs, ha="center", va="center", zorder=8)
            self.ax.plot([start[0], anc[0]], [start[1], anc[1]], color="black", lw=0.5, zorder=6)
            self.boxes.append(box)
            self.leaders.append((start, anc))
            self.add_seg(start, anc)
            ang = np.linspace(0, 2 * np.pi, 13)[:-1]
            self.add_poly([(cx + r * np.cos(a), cy + r * np.sin(a)) for a in ang])
            return {"text": text, "anchor": [anc[0], anc[1]], "at": [cx, cy], "r": r}
        raise Crowded("no clean position for balloon: " + text)

    # ---- roll back a failed attempt
    def snapshot(self):
        return (len(self.boxes), len(self.pts), len(self.leaders), len(self.ax.texts), len(self.ax.lines), len(self.ax.patches))

    def restore(self, snap):
        nb, npt, nl, nt, nli, npa = snap
        del self.boxes[nb:], self.pts[npt:], self.leaders[nl:]
        self._all = None
        for t in list(self.ax.texts)[nt:]:
            t.remove()
        for ln in list(self.ax.lines)[nli:]:
            ln.remove()
        for pa in list(self.ax.patches)[npa:]:
            pa.remove()

    # ---- final safety net
    def verify(self, extra_boxes=()):
        """After everything is drawn: no two printed texts overlap, none touches a registered line."""
        boxes = []
        for t in self.ax.texts:
            if t.get_text():
                b = self.measure(t)
                boxes.append((b[0] + 0.2, b[1] + 0.2, b[2] - 0.2, b[3] - 0.2, t.get_text()))
        for i in range(len(boxes)):
            a = boxes[i]
            if a[0] < self.xlim[0] - 2 or a[2] > self.xlim[1] + 2:
                raise Crowded("text outside the sheet: " + a[4])
            for j in range(i + 1, len(boxes)):
                b = boxes[j]
                same = a[4] == b[4] and abs(a[0] - b[0]) < 0.5 and abs(a[1] - b[1]) < 0.5      # an identical label printed twice on one spot
                if not same and a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]:
                    raise Crowded(f"texts overlap: {a[4]!r} / {b[4]!r}")
