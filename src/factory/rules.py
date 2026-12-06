"""Shop (DFM) rules: defaults, the editable Excel workbook, the loader and the rule engine.

The engineering limits live in DFM_Rules.xlsx (yellow cells). Everything else is built in.
"""
import hashlib
import math
import os

# ---------------------------------------------------------------------------------------------
# Rule definitions.  (id, code, category, kind, words-template, default, unit, basis)
# kind: "min" = measured value must be >= limit, "max" = measured value must be <= limit
# ---------------------------------------------------------------------------------------------
DEFAULT_RULES = [
    ("R01", "EDGE_WEB", "Hole position", "min",
     "Material between a hole edge and the nearest plate edge must be at least {v} x the hole diameter.",
     1.0, "x hole dia", "ASSUMED - typical CNC shop practice. Engineer to confirm."),
    ("R02", "HOLE_SPACING", "Hole position", "min",
     "Material between the edges of two holes must be at least {v} x the diameter of the smaller hole.",
     1.0, "x hole dia", "ASSUMED - typical CNC shop practice. Engineer to confirm."),
    ("R03", "DEPTH_RATIO", "Hole depth", "max",
     "Hole depth divided by hole diameter must not exceed {v}. A THRU hole has depth equal to plate thickness T.",
     6.0, "depth / dia", "ASSUMED - standard twist-drill reach. Engineer to confirm."),
    ("R04", "MIN_HOLE_DIA", "Hole size", "min",
     "Hole diameter must be at least {v} mm.",
     2.0, "mm", "ASSUMED - smallest hole drilled without special tooling."),
    ("R05", "CORNER_RADIUS", "Pocket", "min",
     "Inside-corner radius of a pocket must be at least {v} mm (cutter radius).",
     1.5, "mm", "ASSUMED - smallest end mill used for pocket corners."),
    ("R06", "WALL_THICKNESS", "Wall", "min",
     "Wall between a slot or pocket and the plate edge, or between a slot/pocket and any other feature, must be at least {v} mm.",
     2.0, "mm", "ASSUMED - thin walls vibrate and deflect while cutting."),
    ("R07", "MIN_SLOT_WIDTH", "Slot", "min",
     "Slot width must be at least {v} mm.",
     3.0, "mm", "ASSUMED - smallest slot cutter in the shop."),
    ("R08", "TOLERANCE_LIMIT", "Tolerance", "min",
     "No stated tolerance may be tighter than +/-{v} mm.",
     0.02, "mm (+/-)", "ASSUMED - best tolerance expected from standard milling and drilling."),
    ("R09", "FLOOR_THICKNESS", "Depth", "min",
     "Material left under a pocket or a blind hole (plate thickness T minus depth) must be at least {v} mm.",
     2.0, "mm", "ASSUMED - thin floors bow and break through."),
    ("R10", "CHAIN_TOLERANCE", "Dimensioning", "max",
     "Chain dimensions along the top must add up to the overall width within {v} mm.",
     0.05, "mm", "Drawing-check rule (rounding allowance)."),
    ("R11", "SHAFT_SLENDER", "Shaft", "max",
     "Overall shaft length divided by the smallest section diameter must not exceed {v} (longer shafts bend away from the cutting tool).",
     12.0, "length / dia", "ASSUMED - typical turning practice without a steady rest. Engineer to confirm."),
    ("R12", "KEYWAY_DEPTH_RATIO", "Shaft", "max",
     "Keyway depth divided by the diameter of its shaft section must not exceed {v}.",
     0.15, "depth / dia", "ASSUMED - deeper keyways weaken the shaft."),
    ("R13", "KEYWAY_RUNOUT", "Shaft", "min",
     "A keyway must end at least {v} mm before either end of its shaft section (room for the cutter run-out).",
     2.0, "mm", "ASSUMED - cutter run-out allowance."),
    ("R14", "CROSS_HOLE_RATIO", "Shaft", "max",
     "A cross hole diameter must not exceed {v} x the diameter of its shaft section.",
     0.3, "x section dia", "ASSUMED - larger cross holes weaken the shaft."),
    ("R15", "THREAD_LENGTH", "Shaft", "max",
     "Thread length must not exceed {v} x the thread major diameter.",
     2.0, "x major dia", "ASSUMED - long threads need special tooling."),
    ("R16", "ADJACENT_STEP", "Shaft", "min",
     "The diameter step between two neighbouring shaft sections must be at least {v} mm.",
     1.0, "mm", "ASSUMED - very small steps cannot be turned or inspected reliably."),
]

CODES = [r[1] for r in DEFAULT_RULES]
KIND = {r[1]: r[3] for r in DEFAULT_RULES}
ID_OF = {r[1]: r[0] for r in DEFAULT_RULES}
TEMPLATE = {r[1]: r[4] for r in DEFAULT_RULES}
UNIT = {r[1]: r[6] for r in DEFAULT_RULES}

# Rules the shop-rule (L4) questions are about (R10 is a drawing-check rule used in L3).
DFM_CODES = [c for c in CODES[:9]]            # plate rules R01-R09 (kept under the old name)
SHAFT_CODES = ["SHAFT_SLENDER", "KEYWAY_DEPTH_RATIO", "KEYWAY_RUNOUT", "CROSS_HOLE_RATIO", "THREAD_LENGTH",
               "ADJACENT_STEP", "MIN_HOLE_DIA", "TOLERANCE_LIMIT"]
FAMILY_CODES = {"plate": DFM_CODES, "shaft": SHAFT_CODES}
NEW_CODES = {"SHAFT_SLENDER", "KEYWAY_DEPTH_RATIO", "KEYWAY_RUNOUT", "CROSS_HOLE_RATIO", "THREAD_LENGTH", "ADJACENT_STEP"}

RULES_FILENAME = "DFM_Rules.xlsx"


class RulesError(Exception):
    """Raised with a plain-language message when DFM_Rules.xlsx cannot be used."""


class RuleSet:
    def __init__(self, values, status=None, source="built-in defaults"):
        self.values = dict(values)
        self.status = status or {c: "Draft" for c in values}
        self.source = source
        self.notice = ""

    def __getitem__(self, code):
        return self.values[code]

    @property
    def has_draft(self):
        return any(s != "Approved" for s in self.status.values())

    @property
    def fingerprint(self):
        text = "|".join(f"{c}={self.values[c]:g}:{self.status.get(c, '')}" for c in CODES)
        return hashlib.sha1(text.encode()).hexdigest()[:8]

    def prompt_text(self, codes=None, family="plate"):
        """The rules exactly as shown to the model in L4 prompts."""
        lines = []
        for c in (codes or FAMILY_CODES[family]):
            lines.append(f"- {c}: " + TEMPLATE[c].format(v=f"{self.values[c]:g}"))
        return "\n".join(lines)


SHEET_TEMPLATE = {
    "EDGE_WEB": "Hole edge to plate edge >= {v} x hole dia",
    "HOLE_SPACING": "Gap between two holes >= {v} x smaller hole dia",
    "DEPTH_RATIO": "Hole depth / hole dia <= {v}  (THRU hole: depth = T)",
    "MIN_HOLE_DIA": "Hole dia >= {v} mm",
    "CORNER_RADIUS": "Pocket inside-corner radius >= {v} mm",
    "WALL_THICKNESS": "Wall from slot/pocket to any edge or feature >= {v} mm",
    "MIN_SLOT_WIDTH": "Slot width >= {v} mm",
    "TOLERANCE_LIMIT": "No stated tolerance tighter than +/-{v} mm",
    "FLOOR_THICKNESS": "Floor under pocket/blind hole (T - depth) >= {v} mm",
}


SHEET_TEMPLATE.update({
    "SHAFT_SLENDER": "Overall length / smallest section dia <= {v}",
    "KEYWAY_DEPTH_RATIO": "Keyway depth / its section dia <= {v}",
    "KEYWAY_RUNOUT": "Keyway end to its section end >= {v} mm",
    "CROSS_HOLE_RATIO": "Cross-hole dia <= {v} x its section dia",
    "THREAD_LENGTH": "Thread length <= {v} x thread major dia",
    "ADJACENT_STEP": "Dia step between neighbouring sections >= {v} mm",
})


def sheet_rule_lines(rs, family="plate"):
    """The rules exactly as printed on the drawing sheet: list of (code, text)."""
    return [(c, f"{c}: " + SHEET_TEMPLATE[c].format(v=f"{rs.values[c]:g}")) for c in FAMILY_CODES[family]]


def parse_sheet_rules(lines):
    """Read the rule limits back from the printed text (used by the independent audit)."""
    import re as _re
    out = {}
    for code, text in lines:
        m = _re.search(r"(?:>=|<=|\+/-)\s*(\d+(?:\.\d+)?)", text)
        out[code] = float(m.group(1)) if m else None
    return out


def default_ruleset():
    return RuleSet({r[1]: r[5] for r in DEFAULT_RULES}, source="built-in defaults")


# ---------------------------------------------------------------------------------------------
# Excel workbook
# ---------------------------------------------------------------------------------------------
def write_rules_workbook(path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side, Protection
    from openpyxl.worksheet.datavalidation import DataValidation

    font = "Arial"
    yellow = PatternFill("solid", fgColor="FFF2A8")
    grey = PatternFill("solid", fgColor="E7E6E6")
    head = PatternFill("solid", fgColor="1F3864")
    thin = Side(style="thin", color="999999")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap = Alignment(wrap_text=True, vertical="top")

    wb = Workbook()

    # ---- READ ME FIRST -------------------------------------------------------------------
    ws = wb.active
    ws.title = "READ ME FIRST"
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 3
    ws.column_dimensions["B"].width = 30
    ws.column_dimensions["C"].width = 95
    ws["B2"] = "DFM Rules - Drawing Task Factory"
    ws["B2"].font = Font(name=font, size=16, bold=True, color="1F3864")
    ws["B3"] = "These are the shop rules the tool uses to decide whether a drawn part can be machined."
    ws["B3"].font = Font(name=font, size=10, italic=True)

    rows = [
        ("WHAT THIS FILE IS", "One row per manufacturing rule on the 'Rules' tab. The tool reads this file every time it runs, so a change here changes the answers it treats as correct."),
        ("WHAT YOU MAY CHANGE", "Only the YELLOW cells: the Limit, the Basis/Source, the Status, Approved by and Approved on. Every other cell is locked on purpose (sheet protection has no password, but please leave it on)."),
        ("WHAT YOU MUST NOT CHANGE", "Rule IDs, codes and the rule wording. The tool and the answer format depend on them. To add a new kind of rule, ask the tool maintainer."),
        ("HOW TO CHANGE A LIMIT", "1) Type the new number in the yellow Limit cell.  2) Set Status to 'Approved' once an engineer has agreed it, and fill Approved by / Approved on.  3) Add a line on the 'Change Log' tab (what, why, who).  4) Save and close the file before running the tool."),
        ("STATUS: DRAFT vs APPROVED", "All starting values are marked DRAFT because they are assumptions. The tool still runs with Draft rules but prints a warning on every report until an engineer approves them."),
        ("UNITS", "All lengths are in millimetres. 'x hole dia' means a multiple of the hole diameter (1.0 = one diameter)."),
        ("IF THE TOOL SAYS A RULE IS INVALID", "It names the rule and the cell. The limit must be a plain number greater than zero (no text, no units)."),
        ("LIMITS OF THESE RULES", "Rules are guidelines for standard CNC milling/drilling of aluminium plate, not laws of physics. A real shop may accept or refuse differently. The tool judges drawings against THIS table only."),
    ]
    r = 5
    for k, v in rows:
        ws.cell(r, 2, k).font = Font(name=font, size=10, bold=True)
        c = ws.cell(r, 3, v)
        c.font = Font(name=font, size=10)
        c.alignment = wrap
        ws.cell(r, 2).alignment = wrap
        ws.row_dimensions[r].height = 46
        r += 1
    r += 1
    ws.cell(r, 2, "COLOUR KEY").font = Font(name=font, size=10, bold=True)
    ws.cell(r + 1, 2, "Yellow = you may edit").fill = yellow
    ws.cell(r + 2, 2, "Grey = locked").fill = grey
    for rr in (r + 1, r + 2):
        ws.cell(rr, 2).font = Font(name=font, size=10)
        ws.cell(rr, 2).border = box
    ws.protection.sheet = True

    # ---- Rules ---------------------------------------------------------------------------
    ws = wb.create_sheet("Rules")
    heads = ["Rule ID", "Code (used in answers)", "Category", "Rule in plain words (updates itself)",
             "LIMIT (edit)", "Unit", "Basis / source (edit)", "Status (edit)", "Approved by (edit)", "Approved on (edit)"]
    widths = [9, 22, 16, 70, 12, 12, 46, 12, 18, 16]
    for i, (h, w) in enumerate(zip(heads, widths), start=1):
        c = ws.cell(1, i, h)
        c.font = Font(name=font, bold=True, color="FFFFFF", size=10)
        c.fill = head
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        c.border = box
        ws.column_dimensions[c.column_letter].width = w
    ws.row_dimensions[1].height = 34

    for i, (rid, code, cat, kind, tmpl, val, unit, basis) in enumerate(DEFAULT_RULES, start=2):
        left, _, right = tmpl.partition("{v}")
        formula = '="' + left.replace('"', '""') + '"&E' + str(i) + '&"' + right.replace('"', '""') + '"'
        vals = [rid, code, cat, formula, val, unit, basis, "Draft", "", ""]
        for j, v in enumerate(vals, start=1):
            c = ws.cell(i, j, v)
            c.font = Font(name=font, size=10)
            c.border = box
            c.alignment = wrap
            editable = j in (5, 7, 8, 9, 10)
            c.fill = yellow if editable else grey
            c.protection = Protection(locked=not editable)
        ws.cell(i, 5).alignment = Alignment(horizontal="center", vertical="top")
        ws.cell(i, 5).font = Font(name=font, size=10, bold=True, color="0000FF")
        ws.cell(i, 5).number_format = "0.0##"
        ws.cell(i, 10).number_format = "dd-mmm-yyyy"
        ws.row_dimensions[i].height = 44
    last = len(DEFAULT_RULES) + 1
    dv = DataValidation(type="decimal", operator="greaterThan", formula1="0", allow_blank=False,
                        showErrorMessage=True, errorTitle="Invalid limit",
                        error="Type a plain number greater than zero (no units or text).")
    ws.add_data_validation(dv)
    dv.add(f"E2:E{last}")
    dv2 = DataValidation(type="list", formula1='"Draft,Approved"', allow_blank=False,
                         showErrorMessage=True, errorTitle="Invalid status", error="Choose Draft or Approved.")
    ws.add_data_validation(dv2)
    dv2.add(f"H2:H{last}")
    dv3 = DataValidation(type="date", operator="greaterThan", formula1="36526", allow_blank=True,
                         showErrorMessage=True, errorTitle="Invalid date", error="Enter a date, e.g. 06-Dec-2026.")
    ws.add_data_validation(dv3)
    dv3.add(f"J2:J{last}")
    ws.freeze_panes = "A2"
    ws.protection.sheet = True

    # ---- Change Log ----------------------------------------------------------------------
    ws = wb.create_sheet("Change Log")
    heads = ["Date", "Changed by", "Rule ID", "Old limit", "New limit", "Why (reason / source)"]
    widths = [14, 20, 10, 12, 12, 70]
    for i, (h, w) in enumerate(zip(heads, widths), start=1):
        c = ws.cell(1, i, h)
        c.font = Font(name=font, bold=True, color="FFFFFF", size=10)
        c.fill = head
        c.border = box
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[c.column_letter].width = w
    example = ["(example) 05-Dec-2026", "(example) A. Engineer", "R03", 6, 5,
               "(example row - delete or overwrite) Shop drill reach is shorter on this machine."]
    for i in range(2, 102):
        for j in range(1, 7):
            c = ws.cell(i, j, example[j - 1] if i == 2 else None)
            c.fill = yellow
            c.border = box
            c.font = Font(name=font, size=10, italic=(i == 2))
            c.protection = Protection(locked=False)
    ws.freeze_panes = "A2"
    ws.protection.sheet = True

    wb.save(path)


def _recalc_note():
    return "The plain-words column uses formulas; Excel fills them in when the file is opened."


def load_rules(folder, create_if_missing=True):
    """Read DFM_Rules.xlsx from `folder`. Returns a RuleSet. Raises RulesError with a plain message."""
    path = os.path.join(folder, RULES_FILENAME)
    if not os.path.exists(path):
        if not create_if_missing:
            raise RulesError(f"{RULES_FILENAME} was not found in the tool folder.")
        write_rules_workbook(path)
    try:
        from openpyxl import load_workbook
        wb = load_workbook(path, data_only=True)
    except PermissionError:
        raise RulesError(f"{RULES_FILENAME} could not be read. If it is open in Excel, save and close it, then try again.")
    except Exception as exc:  # corrupt file etc.
        raise RulesError(f"{RULES_FILENAME} could not be opened ({exc}). Delete it and run the tool again to get a fresh copy.")
    if "Rules" not in wb.sheetnames:
        raise RulesError(f"{RULES_FILENAME} has no 'Rules' tab. Delete the file and run the tool again to get a fresh copy.")
    ws = wb["Rules"]
    values, status = {}, {}
    seen = set()
    for row in range(2, ws.max_row + 1):
        rid = ws.cell(row, 1).value
        code = ws.cell(row, 2).value
        if not rid and not code:
            continue
        if code not in KIND:
            raise RulesError(f"Rules tab row {row}: unknown rule code '{code}'. Rule codes are locked - restore the original file.")
        raw = ws.cell(row, 5).value
        try:
            val = float(raw)
        except (TypeError, ValueError):
            raise RulesError(f"Rule {rid} ({code}): the limit must be a number greater than zero, but cell E{row} contains '{raw}'.")
        if not math.isfinite(val) or val <= 0:
            raise RulesError(f"Rule {rid} ({code}): the limit in cell E{row} must be greater than zero (found {raw}).")
        st = str(ws.cell(row, 8).value or "Draft").strip().title()
        values[code] = val
        status[code] = "Approved" if st == "Approved" else "Draft"
        seen.add(code)
    missing = [c for c in CODES if c not in seen]
    hard_missing = [c for c in missing if c not in NEW_CODES]
    if hard_missing:
        raise RulesError("These rules are missing from the Rules tab: " + ", ".join(hard_missing) +
                         ". Delete the file and run the tool again to get a fresh copy.")
    defaults = {r[1]: r[5] for r in DEFAULT_RULES}
    for c in missing:
        values[c] = defaults[c]
        status[c] = "Draft"
    rs = RuleSet(values, status, source=path)
    if missing:
        rs.notice = ("Your " + RULES_FILENAME + " is an older version without the shaft rules (" + ", ".join(missing) +
                     "). Built-in Draft values are used for them. Delete the file to get a fresh copy with all rules.")
    return rs


# ---------------------------------------------------------------------------------------------
# Rule engine (analytic).  Every feature is a "core" (axis-aligned rectangle, possibly a point or
# a line) grown by a radius rho:  hole = point + r,  slot = horizontal line + w/2,
# pocket = inner rectangle + corner radius.  Distances between such shapes are exact.
# ---------------------------------------------------------------------------------------------
def core(f):
    t = f["type"]
    if t == "hole":
        return (f["x"], f["y"], f["x"], f["y"]), f["d"] / 2.0
    if t == "slot":
        half = (f["L"] - f["Wd"]) / 2.0
        return (f["x"] - half, f["y"], f["x"] + half, f["y"]), f["Wd"] / 2.0
    if t == "pocket":
        hw = f["w"] / 2.0 - f["r"]
        hh = f["h"] / 2.0 - f["r"]
        return (f["x"] - hw, f["y"] - hh, f["x"] + hw, f["y"] + hh), f["r"]
    raise ValueError(f"unknown feature type {t}")


def rect_gap(a, b):
    dx = max(0.0, a[0] - b[2], b[0] - a[2])
    dy = max(0.0, a[1] - b[3], b[1] - a[3])
    return math.hypot(dx, dy)


def feature_gap(f, g):
    (ca, ra), (cb, rb) = core(f), core(g)
    return rect_gap(ca, cb) - ra - rb


def edge_wall(f, W, H):
    (c, rho) = core(f)
    return min(c[0] - rho, W - c[2] - rho, c[1] - rho, H - c[3] - rho)


def pair_key(ids):
    return "-".join(sorted(ids))


def _viol(rule, ids, value, limit, text):
    return {"rule": rule, "features": sorted(ids), "key": pair_key(ids), "value": round(value, 4),
            "limit": round(limit, 4), "message": text}


def check_part(spec, rs, margin=1.0):
    """Return the list of shop-rule violations. margin>1 makes every rule stricter by that factor
    (margin<1 more lenient); used to build clean parts with room to spare and to reject borderline cases."""
    W, H, T = spec["W"], spec["H"], spec["T"]
    out = []
    feats = spec["features"]
    for f in feats:
        i = f["id"]
        wall = edge_wall(f, W, H)
        if f["type"] == "hole":
            d = f["d"]
            lim = rs["EDGE_WEB"] * d
            if wall < lim * margin:
                out.append(_viol("EDGE_WEB", [i], wall, lim,
                                 f"{i}: material between hole and plate edge is {wall:.2f} mm; needs at least {lim:.2f} mm ({rs['EDGE_WEB']:g} x {d:g})."))
            if d < rs["MIN_HOLE_DIA"] * margin:
                out.append(_viol("MIN_HOLE_DIA", [i], d, rs["MIN_HOLE_DIA"],
                                 f"{i}: hole diameter {d:g} mm is below the {rs['MIN_HOLE_DIA']:g} mm minimum."))
            depth = T if f["depth"] is None else f["depth"]
            if depth / d > rs["DEPTH_RATIO"] / margin:
                out.append(_viol("DEPTH_RATIO", [i], depth / d, rs["DEPTH_RATIO"],
                                 f"{i}: depth/diameter is {depth:g}/{d:g} = {depth / d:.2f}; limit is {rs['DEPTH_RATIO']:g}."))
            if f["depth"] is not None and (T - f["depth"]) < rs["FLOOR_THICKNESS"] * margin:
                out.append(_viol("FLOOR_THICKNESS", [i], T - f["depth"], rs["FLOOR_THICKNESS"],
                                 f"{i}: floor under blind hole is {T - f['depth']:.2f} mm; needs at least {rs['FLOOR_THICKNESS']:g} mm."))
            if f.get("tol") is not None and f["tol"] < rs["TOLERANCE_LIMIT"] * margin:
                out.append(_viol("TOLERANCE_LIMIT", [i], f["tol"], rs["TOLERANCE_LIMIT"],
                                 f"{i}: tolerance +/-{f['tol']:g} is tighter than the +/-{rs['TOLERANCE_LIMIT']:g} limit."))
        else:
            if wall < rs["WALL_THICKNESS"] * margin:
                out.append(_viol("WALL_THICKNESS", [i], wall, rs["WALL_THICKNESS"],
                                 f"{i}: wall between feature and plate edge is {wall:.2f} mm; needs at least {rs['WALL_THICKNESS']:g} mm."))
            if f["type"] == "slot" and f["Wd"] < rs["MIN_SLOT_WIDTH"] * margin:
                out.append(_viol("MIN_SLOT_WIDTH", [i], f["Wd"], rs["MIN_SLOT_WIDTH"],
                                 f"{i}: slot width {f['Wd']:g} mm is below the {rs['MIN_SLOT_WIDTH']:g} mm minimum."))
            if f["type"] == "pocket":
                if f["r"] < rs["CORNER_RADIUS"] * margin:
                    out.append(_viol("CORNER_RADIUS", [i], f["r"], rs["CORNER_RADIUS"],
                                     f"{i}: pocket corner radius R{f['r']:g} is below the R{rs['CORNER_RADIUS']:g} minimum."))
                if (T - f["depth"]) < rs["FLOOR_THICKNESS"] * margin:
                    out.append(_viol("FLOOR_THICKNESS", [i], T - f["depth"], rs["FLOOR_THICKNESS"],
                                     f"{i}: floor under pocket is {T - f['depth']:.2f} mm; needs at least {rs['FLOOR_THICKNESS']:g} mm."))
    for a in range(len(feats)):
        for b in range(a + 1, len(feats)):
            f, g = feats[a], feats[b]
            gap = feature_gap(f, g)
            if f["type"] == "hole" and g["type"] == "hole":
                lim = rs["HOLE_SPACING"] * min(f["d"], g["d"])
                if gap < lim * margin:
                    out.append(_viol("HOLE_SPACING", [f["id"], g["id"]], gap, lim,
                                     f"{f['id']}-{g['id']}: material between the two holes is {gap:.2f} mm; needs at least {lim:.2f} mm."))
            else:
                lim = rs["WALL_THICKNESS"]
                if gap < lim * margin:
                    out.append(_viol("WALL_THICKNESS", [f["id"], g["id"]], gap, lim,
                                     f"{f['id']}-{g['id']}: wall between the two features is {gap:.2f} mm; needs at least {lim:g} mm."))
    out.sort(key=lambda v: (v["rule"], v["key"]))
    return out


def violation_set(violations):
    return {(v["key"], v["rule"]) for v in violations}


def is_stable(spec, rs, delta=0.03):
    """True if the verdict does not change when every limit moves by +/-delta (rejects borderline cases)."""
    return violation_set(check_part(spec, rs, 1 + delta)) == violation_set(check_part(spec, rs, 1 - delta))
