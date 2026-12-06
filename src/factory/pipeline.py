"""Generate a run: drawings + tasks + reference answers, each independently audited."""
import csv
import datetime
import json
import os
import time
import random

from . import audit as A
from . import callouts as CO
from . import generator as G
from . import questions as Q
from . import render as RN
from . import rules as R
from . import shaft_audit as SA
from . import shaft_gen as SG
from . import shaft_questions as SQ
from . import shaft_render as SR

PLATE_NAMES = ["MOUNTING PLATE", "BRACKET BASE", "COVER PLATE", "MOTOR MOUNT PLATE", "FLANGE PLATE", "CLAMP PLATE", "BASE PLATE"]
FAMILIES = ("plate", "shaft")

DEFAULT_COUNTS = {1: 6, 2: 6, 3: 14, 4: 18}
DFM_FLAWS = ["EDGE_WEB", "HOLE_SPACING", "DEPTH_RATIO", "MIN_HOLE_DIA", "CORNER_RADIUS",
             "WALL_THICKNESS", "MIN_SLOT_WIDTH", "TOLERANCE_LIMIT", "FLOOR_THICKNESS"]


def _make_l4_spec(rng, rs, units):
    hard = G.MODE["hard"]
    n = rng.choices([0, 1, 2, 3], weights=[0.1, 0.25, 0.35, 0.3])[0] if hard else rng.choices([0, 1, 2], weights=[0.2, 0.5, 0.3])[0]
    severity = "subtle" if hard else rng.choice(["obvious", "subtle"])
    if n == 0:
        spec = G.make_clean_spec(rng, rs, n_total=(7, 10) if hard else (4, 7), decoys=4 if hard else 2, units=units)
        return spec, [], [], "none", "clean"
    t0 = time.time()
    for _ in range(30):
        if n > 1 and time.time() - t0 > 6.0:      # this many flaws together will not fit: ask for one fewer
            n -= 1
            t0 = time.time()
        flaws = rng.sample(DFM_FLAWS, n)
        try:
            spec, viol = G.make_flawed_spec(rng, rs, flaws, severity, units=units)
            return spec, viol, flaws, severity, "flawed"
        except G.Fail:
            continue
    raise G.Fail("L4 spec")


def _make_l3_annotations(rng, rs, spec):
    ann = G.build_annotations(spec)
    hard = G.MODE["hard"]
    n = rng.choices([0, 1, 2, 3], weights=[0.1, 0.3, 0.35, 0.25])[0] if hard else rng.choices([0, 1, 2], weights=[0.2, 0.55, 0.25])[0]
    severity = "subtle" if hard else rng.choice(["obvious", "subtle"])
    avoid, flaws = set(), []
    for fl in rng.sample(G.DIM_FLAWS, min(n, 3)):
        got = G.inject_dimension_flaw(ann, spec, rng, fl, severity, avoid)
        if got:
            flaws.append((fl, got))
    return ann, flaws, severity if flaws else "none"


def pick_family(seed, level, index, families):
    """Which part family a task uses: fixed by (seed, level, index) so runs are repeatable; about 40% shafts when both are on."""
    if len(families) == 1:
        return families[0]
    return "shaft" if random.Random(f"fam-{seed}-{level}-{index}").random() < 0.4 else "plate"


def _make_shaft_parts(level, rng, rs, units, hard):
    """Spec + annotations for a shaft task. Returns (spec, ann, dim_flaws, severity, flaws)."""
    flaws, dim_flaws, severity = [], [], "none"
    if level in (1, 2):
        spec = SG.make_clean_shaft(rng, rs, units, n_sec=(4, 6) if hard else (3, 5), n_feat=(4, 7) if hard else (2, 4),
                                   decoys=0, hard=hard)
        ann = SG.build_annotations(spec)
    elif level == 3:
        spec = SG.make_clean_shaft(rng, rs, units, n_sec=(4, 6) if hard else (3, 5), n_feat=(5, 8) if hard else (2, 4),
                                   decoys=3 if hard else 1, hard=hard)
        ann = SG.build_annotations(spec)
        n = rng.choices([0, 1, 2, 3], weights=[0.1, 0.3, 0.35, 0.25])[0] if hard else rng.choices([0, 1, 2], weights=[0.2, 0.55, 0.25])[0]
        severity = "subtle" if hard else rng.choice(["obvious", "subtle"])
        avoid = set()
        for fl in rng.sample(SG.SHAFT_DIM_FLAWS, min(n, 3)):
            got = SG.inject_dimension_flaw(ann, spec, rng, fl, severity, avoid)
            if got:
                dim_flaws.append((fl, got))
        if not dim_flaws:
            severity = "none"
    else:
        n = rng.choices([0, 1, 2, 3], weights=[0.1, 0.25, 0.35, 0.3])[0] if hard else rng.choices([0, 1, 2], weights=[0.2, 0.5, 0.3])[0]
        severity = "subtle" if hard else rng.choice(["obvious", "subtle"])
        if n == 0:
            spec = SG.make_clean_shaft(rng, rs, units, n_sec=(4, 6) if hard else (3, 5), n_feat=(5, 8) if hard else (2, 4),
                                       decoys=4 if hard else 2, hard=hard)
            severity = "none"
        else:
            for _ in range(30):
                flaws = rng.sample(SG.SHAFT_FLAWS, n)
                try:
                    spec, _ = SG.make_flawed_shaft(rng, rs, flaws, severity, units=units, hard=hard)
                    break
                except G.Fail:
                    continue
            else:
                raise G.Fail("L4 shaft spec")
        ann = SG.build_annotations(spec)
    return spec, ann, dim_flaws, severity, flaws


def make_task(level, index, seed, rs, run_dir, attempt_limit=60, stats=None, inch_share=0.4, difficulty="standard", families=FAMILIES):
    """Build one task. A task whose independent audit disagrees with the generator is thrown away and retried."""
    task_id = f"T{level}{index:03d}"
    G.MODE["hard"] = (difficulty == "hard")
    hard = G.MODE["hard"]
    family = pick_family(seed, level, index, tuple(families))
    for attempt in range(attempt_limit):
        rng = random.Random(f"{seed}-{level}-{index}-{attempt}")
        try:
            flaws, severity, shop_viol, dim_flaws = [], "none", [], []
            units = "inch" if rng.random() < inch_share else "mm"
            if family == "shaft":
                spec, ann, dim_flaws, severity, flaws = _make_shaft_parts(level, rng, rs, units, hard)
                truth_shop = R.violation_set(SG.check_shaft(spec, rs))
                truth_dim = set(SG.check_dimensioning(spec, ann, rs))
                if level == 3 and truth_dim != {g for _, g in dim_flaws}:
                    raise G.Fail("dimension truth mismatch")
                q = SQ.build_question(level, spec, rs, rng, truth_shop, truth_dim)
            elif level in (1, 2):
                spec = G.make_clean_spec(rng, rs, n_total=((6, 8) if hard else (3, 5)) if level == 1 else ((7, 9) if hard else (4, 6)), units=units)
                ann = G.build_annotations(spec)
            elif level == 3:
                spec = G.make_clean_spec(rng, rs, n_total=(7, 10) if hard else (4, 6), decoys=3 if hard else 1, units=units)
                ann, dim_flaws, severity = _make_l3_annotations(rng, rs, spec)
            else:
                spec, shop_viol, flaws, severity, _ = _make_l4_spec(rng, rs, units)
                ann = G.build_annotations(spec)
            if family == "plate":
                truth_shop = R.violation_set(R.check_part(spec, rs))
                truth_dim = set(G.check_dimensioning(spec, ann, rs))
                if level == 3 and truth_dim != {g for _, g in dim_flaws}:
                    raise G.Fail("dimension truth mismatch")
                q = Q.build_question(level, spec, rs, rng, truth_shop, truth_dim)
        except G.Fail:
            continue
        img_rel = os.path.join("images", f"{task_id}.png")
        try:
            if family == "shaft":
                rec = SR.render(spec, ann, os.path.join(run_dir, img_rel), task_id, rng, rules=rs if level == 4 else None)
            else:
                spec["name"] = random.Random(f"{seed}-{task_id}-name").choice(PLATE_NAMES)
                rec = RN.render(spec, ann, os.path.join(run_dir, img_rel), task_id, rng, rules=rs if level == 4 else None)
        except CO.Crowded:          # no overlap-free layout for this part: draw a different one
            import matplotlib.pyplot as _plt
            _plt.close("all")
            if stats is not None:
                stats["crowded_layouts_redrawn"] = stats.get("crowded_layouts_redrawn", 0) + 1
            continue
        au = A.audit_record(rec, rs)

        notes = []
        if level == 4 or level in (1, 2):
            if au["shop_violations"] is None or au["shop_violations"] != truth_shop:
                notes.append(f"shop rules disagree: generator {sorted(truth_shop)} vs audit {au['shop_violations']}")
        if level == 4 and au["rules_match"] is not True:
            notes.append("rules printed on the drawing differ from the rule sheet")
        if set(au["dimension_issues"]) != truth_dim:
            notes.append(f"dimension issues disagree: generator {sorted(truth_dim)} vs audit {au['dimension_issues']}")
        if not truth_dim and au["geometry_agrees"] is not True:
            notes.append("dimensions do not reproduce the drawn geometry")
        ref_audit = A.derive_answer(q["kind"], q["params"], au)
        ref_gen = q["reference"]
        if q["answer_type"] in ("violations", "issues"):
            same = sorted(map(tuple, ref_gen)) == sorted(tuple(x) for x in ref_audit)
        elif q["answer_type"] == "number":
            same = abs(float(ref_gen) - float(ref_audit)) < 0.011
        else:
            same = ref_gen == ref_audit
        if not same:
            notes.append(f"reference answer disagrees: generator {ref_gen} vs audit {ref_audit}")
        if notes:
            if stats is not None:
                stats["rejected_by_audit"] += 1
            os.remove(os.path.join(run_dir, img_rel))
            continue

        flaw_list = ([f"{k}:{r}" for k, r in sorted(truth_shop)] if level == 4
                     else [f"{k}:{r}" for k, r in sorted(truth_dim)] if level == 3 else [])
        if level == 4:
            rationale = [v["message"] for v in (SG.check_shaft(spec, rs) if family == "shaft" else R.check_part(spec, rs))] or ["No rule is violated; every feature passes every rule."]
        elif level == 3:
            rationale = [f"{g[0]}: {g[1]}" for _, g in dim_flaws] or ["Drawing is completely and consistently dimensioned."]
        else:
            rationale = [f"Read directly from the drawing: {q['reference']}"]
        with open(os.path.join(run_dir, "records", f"{task_id}.json"), "w", encoding="utf-8") as fh:
            json.dump(rec, fh, indent=1)
        return {
            "task_id": task_id, "level": level, "level_name": Q.LEVEL_NAMES[level], "kind": q["kind"],
            "answer_type": q["answer_type"], "prompt": q["text"], "question": Q.short_question(q["text"]), "reference": q["reference"],
            "units": units, "difficulty": difficulty, "answer_tol": q["answer_tol"],
            "image": img_rel, "flaws": flaw_list, "flaw_codes": [x.split(":")[1] for x in flaw_list],
            "severity": severity, "family": family,
            "n_features": (len(spec["sections"]) + len(SG.all_features(spec))) if family == "shaft" else len(spec["features"]),
            "feature_types": ("".join(sorted({f["id"][0] for f in SG.all_features(spec)})) if family == "shaft"
                              else "".join(sorted({f["type"][0].upper() for f in spec["features"]}))),
            "plate_mm": (f"L{spec['L']:.1f} shaft, {len(spec['sections'])} sections" if family == "shaft"
                         else f"{spec['W']:.1f}x{spec['H']:.1f}x{spec['T']:.1f}"),
            "rationale": rationale, "audit_ok": True, "attempts": attempt + 1,
        }
    raise G.Fail(f"could not build task {task_id}")


def generate_run(root, counts=None, seed=2026, rs=None, progress=print, inch_share=0.4, difficulty="standard", families=FAMILIES):
    counts = counts or dict(DEFAULT_COUNTS)
    rs = rs or R.default_ruleset()
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = os.path.join(root, "Output", f"Run_{stamp}")
    os.makedirs(os.path.join(run_dir, "images"), exist_ok=True)
    os.makedirs(os.path.join(run_dir, "records"), exist_ok=True)
    stats = {"rejected_by_audit": 0}
    tasks = []
    total = sum(counts.values())
    done = 0
    for level in (1, 2, 3, 4):
        for i in range(1, counts.get(level, 0) + 1):
            tasks.append(make_task(level, i, seed, rs, run_dir, stats=stats, inch_share=inch_share,
                                   difficulty=("hard" if (difficulty == "mixed" and i % 2 == 0) else "standard" if difficulty == "mixed" else difficulty),
                                   families=families))
            done += 1
            progress(f"Drawing {done} of {total} done  ({tasks[-1]['task_id']})")
    write_outputs(run_dir, tasks, rs, seed, counts, stats)
    return run_dir, tasks


def write_outputs(run_dir, tasks, rs, seed, counts, stats):
    with open(os.path.join(run_dir, "tasks.jsonl"), "w", encoding="utf-8") as fh:
        for t in tasks:
            fh.write(json.dumps(t) + "\n")
    cols = ["task_id", "family", "level_name", "kind", "question", "units", "image", "flaws", "severity", "n_features", "plate_mm", "reference", "audit_ok"]
    with open(os.path.join(run_dir, "tasks.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for t in tasks:
            w.writerow([json.dumps(t[c]) if isinstance(t[c], (list, dict)) else t[c] for c in cols])
    info = {
        "tool_version": "0.9.1", "created": datetime.datetime.now().isoformat(timespec="seconds"),
        "seed": seed, "counts": counts, "rules_source": rs.source, "rules_fingerprint": rs.fingerprint,
        "rules_all_approved": not rs.has_draft, "rules": rs.values,
        "tasks": len(tasks), "audit_agreed": sum(t["audit_ok"] for t in tasks),
        "rejected_by_audit_and_regenerated": stats["rejected_by_audit"],
        "crowded_layouts_redrawn": stats.get("crowded_layouts_redrawn", 0),
        "variety": variety(tasks),
    }
    with open(os.path.join(run_dir, "run_info.json"), "w", encoding="utf-8") as fh:
        json.dump(info, fh, indent=1)
    make_review_sheet(run_dir, tasks)
    make_contact_sheet(run_dir, tasks)


def variety(tasks):
    def count(key):
        out = {}
        for t in tasks:
            vals = t[key] if isinstance(t[key], list) else [t[key]]
            for v in vals:
                out[str(v)] = out.get(str(v), 0) + 1
        return out
    return {"by_level": count("level_name"), "by_question_kind": count("kind"), "by_flaw": count("flaw_codes"),
            "by_units": count("units"), "by_family": count("family"), "by_difficulty": count("difficulty"), "by_severity": count("severity"), "by_feature_count": count("n_features"),
            "by_feature_mix": count("feature_types")}


def make_review_sheet(run_dir, tasks):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ws = wb.active
    ws.title = "Human spot-check"
    heads = ["Task ID", "Level", "Image file (open from the images folder)", "Question asked", "What the tool says is correct",
             "Why (rule maths)", "Your verdict", "Your comment"]
    for i, h in enumerate(heads, start=1):
        c = ws.cell(1, i, h)
        c.font = Font(name="Arial", bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3864")
        c.alignment = Alignment(wrap_text=True, vertical="center")
    widths = [10, 22, 26, 50, 44, 70, 14, 40]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = w
    yellow = PatternFill("solid", fgColor="FFF2A8")
    for r, t in enumerate(tasks, start=2):
        ref = t["reference"]
        ref_txt = json.dumps(ref) if isinstance(ref, (list, dict)) else str(ref)
        vals = [t["task_id"], f"{t['level_name']} ({t['family']})", os.path.basename(t["image"]), t["question"], ref_txt, "\n".join(t["rationale"]), "", ""]
        for c, v in enumerate(vals, start=1):
            cell = ws.cell(r, c, v)
            cell.font = Font(name="Arial", size=10)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        for c in (7, 8):
            ws.cell(r, c).fill = yellow
    dv = DataValidation(type="list", formula1='"Agree,Disagree,Unsure"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"G2:G{len(tasks) + 1}")
    ws.freeze_panes = "A2"
    wb.save(os.path.join(run_dir, "Human_Spot_Check.xlsx"))


def make_contact_sheet(run_dir, tasks, cols=4, thumb_w=520):
    from PIL import Image, ImageDraw
    imgs = []
    for t in tasks:
        im = Image.open(os.path.join(run_dir, t["image"])).convert("RGB")
        h = int(im.height * thumb_w / im.width)
        imgs.append((t, im.resize((thumb_w, h), Image.LANCZOS)))
    if not imgs:
        return
    th = imgs[0][1].height + 22
    rows = (len(imgs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * thumb_w, rows * th), "white")
    d = ImageDraw.Draw(sheet)
    for i, (t, im) in enumerate(imgs):
        x, y = (i % cols) * thumb_w, (i // cols) * th
        sheet.paste(im, (x, y + 22))
        d.text((x + 6, y + 5), f"{t['task_id']} {t['family']} {t['level_name']}  {','.join(t['flaw_codes']) or '-'}", fill="black")
    sheet.save(os.path.join(run_dir, "contact_sheet.jpg"), quality=85)
