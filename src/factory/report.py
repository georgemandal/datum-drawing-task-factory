"""Turns graded results into a findings report (HTML for viewing, Excel for the numbers)."""
import glob
import html
import json
import os
import re

from . import evaluate as E
from . import models as M

LEVELS = ["L1 Read", "L2 Count and locate", "L3 Dimension check", "L4 Manufacturability"]


def collect(run_dir):
    tasks = {t["task_id"]: t for t in E.load_tasks(run_dir)}
    results = {}
    for path in sorted(glob.glob(os.path.join(run_dir, "results", "results_*.jsonl"))):
        res = E.load_results(path)
        if not res:
            continue
        model = next(iter(res.values()))["model"]
        results[model] = {k: v for k, v in res.items() if not v.get("error") and k in tasks}
    info = {}
    p = os.path.join(run_dir, "run_info.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as fh:
            info = json.load(fh)
    return tasks, results, info


def _pct(c, n):
    return None if not n else c / n


def _f1(r):
    p, rc = r.get("precision"), r.get("recall")
    if p is None or rc is None:
        return None
    return 0.0 if (p + rc) == 0 else 2 * p * rc / (p + rc)


def stats_for(model, res, tasks):
    s = {"model": model, "n": len(res), "correct": 0, "parse_fail": 0, "seconds": 0.0, "tin": 0, "tout": 0,
         "by_level": {}, "by_kind": {}, "by_class": {}, "by_flaw": {}, "f1": [], "clean_n": 0, "clean_overflag": 0,
         "by_unit": {}, "by_diff": {}, "by_family": {}}
    for tid, r in res.items():
        t = tasks[tid]
        ok = bool(r.get("correct"))
        s["correct"] += ok
        s["parse_fail"] += (not r.get("parsed_ok"))
        s["seconds"] += r.get("seconds") or 0
        s["tin"] += r.get("tokens_in") or 0
        s["tout"] += r.get("tokens_out") or 0
        for bucket, key in (("by_level", t["level_name"]), ("by_kind", t["kind"]), ("by_unit", t.get("units", "mm")), ("by_diff", t.get("difficulty", "standard")), ("by_family", t.get("family", "plate"))):
            c = s[bucket].setdefault(key, [0, 0])
            c[0] += ok
            c[1] += 1
        if t["answer_type"] in ("violations", "issues"):
            ref = {(k, c) for k, c in t["reference"]}
            got = {(k, c) for k, c in (r.get("answered") or [])}
            cls = "clean (no flaw)" if not ref else (f"{t['severity']}, 1 flaw" if len(ref) == 1 else f"{t['severity']}, 2+ flaws")
            c = s["by_class"].setdefault(cls, [0, 0])
            c[0] += ok
            c[1] += 1
            f1 = _f1(r)
            if f1 is not None:
                s["f1"].append(f1)
            if not ref:
                s["clean_n"] += 1
                s["clean_overflag"] += bool(got)
            for key, code in ref:
                d = s["by_flaw"].setdefault(code, {"present": 0, "found": 0, "false": 0})
                d["present"] += 1
                d["found"] += (key, code) in got
            for pair in got - ref:
                d = s["by_flaw"].setdefault(pair[1], {"present": 0, "found": 0, "false": 0})
                d["false"] += 1
    s["acc"] = _pct(s["correct"], s["n"])
    s["avg_seconds"] = s["seconds"] / s["n"] if s["n"] else 0
    s["cost"] = M.estimate_cost(model, s["tin"], s["tout"])
    s["mean_f1"] = sum(s["f1"]) / len(s["f1"]) if s["f1"] else None
    return s


def findings(st):
    """Plain-language findings generated from the numbers only (no model involved)."""
    out = []
    lv = {k: _pct(*v) for k, v in st["by_level"].items() if v[1]}
    if lv:
        best, worst = max(lv, key=lv.get), min(lv, key=lv.get)
        if lv[best] == lv[worst]:
            out.append(f"Overall {st['correct']} of {st['n']} correct ({st['acc']:.0%}); the same score on every level in this sample.")
        else:
            out.append(f"Overall {st['correct']} of {st['n']} correct ({st['acc']:.0%}). Strongest: {best} ({lv[best]:.0%}); "
                       f"weakest: {worst} ({lv[worst]:.0%}).")
    miss = [(code, d) for code, d in st["by_flaw"].items() if d["present"] >= 2]
    miss.sort(key=lambda x: x[1]["found"] / x[1]["present"])
    if miss:
        code, d = miss[0]
        if d["found"] == d["present"]:
            out.append("Every flaw type with two or more examples was found every time in this sample.")
        else:
            out.append(f"Hardest flaw to spot: {code}, found {d['found']} of {d['present']} times.")
            easy = max(miss, key=lambda x: x[1]["found"] / x[1]["present"])
            if easy[0] != code and easy[1]["found"] > d["found"]:
                out.append(f"Easiest flaw to spot: {easy[0]}, found {easy[1]['found']} of {easy[1]['present']} times.")
    if st["clean_n"]:
        out.append(f"On clean parts (no flaw) the model reported a problem {st['clean_overflag']} of {st['clean_n']} times (false alarms).")
    sub, obv = st["by_class"].get("subtle, 1 flaw"), st["by_class"].get("obvious, 1 flaw")
    if sub and obv and sub[1] and obv[1]:
        out.append(f"Obvious single flaws: {obv[0]}/{obv[1]} correct; subtle single flaws: {sub[0]}/{sub[1]} correct.")
    if st["parse_fail"]:
        out.append(f"{st['parse_fail']} reply(ies) were not in the requested JSON format and counted as wrong.")
    return out


# ------------------------------------------------------------------------------------------
CSS = """
body{font-family:Arial,Helvetica,sans-serif;margin:0;background:#f4f6fa;color:#1c2333}
.wrap{max-width:1100px;margin:0 auto;padding:24px 16px 60px}
h1{font-size:24px;margin:0 0 4px;color:#1f3864}h2{font-size:18px;margin:32px 0 10px;color:#1f3864}
.sub{color:#555;font-size:13px}.card{background:#fff;border:1px solid #d9deea;border-radius:8px;padding:14px 16px;margin:10px 0}
.sc{overflow-x:auto;margin:8px 0}table{border-collapse:collapse;width:100%;font-size:13px;background:#fff}th,td{border:1px solid #d9deea;padding:6px 8px;text-align:left}
th{background:#1f3864;color:#fff;font-weight:600}td.n{text-align:right}
.bar{background:#e6eaf3;border-radius:4px;height:14px;width:90px;display:inline-block;vertical-align:middle;margin-right:6px}
.bar>span{display:block;height:14px;border-radius:4px;background:#2f6fd0}
.warn{background:#fff6dd;border:1px solid #e8c766;border-radius:6px;padding:8px 12px;font-size:13px}
.ok{color:#1a7f37;font-weight:700}.no{color:#c62828;font-weight:700}
@media (prefers-color-scheme: dark){body{background:#12151c;color:#e6e9f0}.card,table{background:#1a1f2b}th,td{border-color:#2d3446}
.bar{background:#2d3446}.sub{color:#9aa3b8}.warn{background:#3a3220;border-color:#7a6528}h1,h2{color:#9db8f0}}
"""


def _bar(p):
    if p is None:
        return "-"
    return f'<span class="bar"><span style="width:{p * 100:.0f}%"></span></span>{p:.0%}'


def _cell(v):
    return "-" if not v or not v[1] else f"{_bar(v[0] / v[1])} <span class='sub'>({v[0]}/{v[1]})</span>"


def build_report(run_dir):
    tasks, results, info = collect(run_dir)
    if not results:
        raise M.ModelError("There are no model results in this run yet. Run a model test first.")
    stats = [stats_for(m, r, tasks) for m, r in results.items()]
    stats.sort(key=lambda s: -(s["acc"] or 0))
    e = html.escape
    rules_note = ""
    if info and not info.get("rules_all_approved", True):
        rules_note = ('<div class="warn"><b>Rules are still DRAFT.</b> The shop-rule limits used to decide the correct '
                      'answers have not yet been approved by an engineer.</div>')
    parts = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
             f"<title>Drawing Task Factory - Findings</title><style>{CSS}</style></head><body><div class='wrap'>",
             "<h1>Where do multimodal models struggle with engineering drawings?</h1>",
             f"<div class='sub'>Run: {e(os.path.basename(run_dir))} &middot; tasks in run: {info.get('tasks', len(tasks))} &middot; "
             f"seed {info.get('seed', '?')} &middot; rule-set version {e(str(info.get('rules_fingerprint', '?')))} &middot; "
             f"every reference answer was re-derived by an independent audit ({info.get('audit_agreed', '?')} of {info.get('tasks', '?')} agreed)</div>",
             rules_note, "<h2>Model comparison</h2><div class='sc'><table><tr><th>Model</th><th>Tasks answered</th><th>Overall</th>"
             + "".join(f"<th>{e(l)}</th>" for l in LEVELS) + "<th>Avg seconds</th><th>Approx. cost (USD)</th></tr>"]
    for s in stats:
        cost = "free tier / unknown" if s["cost"] is None else f"{s['cost']:.3f}"
        parts.append(f"<tr><td><b>{e(s['model'])}</b></td><td class='n'>{s['n']} of {len(tasks)}{' <b style="color:#c62828">(INCOMPLETE - not comparable)</b>' if s['n'] < len(tasks) else ''}</td><td>{_bar(s['acc'])}</td>"
                     + "".join(f"<td>{_cell(s['by_level'].get(l))}</td>" for l in LEVELS)
                     + f"<td class='n'>{s['avg_seconds']:.1f}</td><td class='n'>{cost}</td></tr>")
    parts.append("</table></div><div class='sub'>Cost is estimated from token counts and a price list that may be out of date; "
                 "free-tier use costs nothing.</div>")
    for s in stats:
        parts.append(f"<h2>{e(s['model'])}</h2><div class='card'><b>Findings</b><ul>"
                     + "".join(f"<li>{e(x)}</li>" for x in findings(s)) + "</ul></div>")
        parts.append("<table><tr><th>Flaw / issue type</th><th>Times present</th><th>Found</th><th>Recall</th><th>False alarms</th></tr>")
        for code, d in sorted(s["by_flaw"].items(), key=lambda kv: kv[0]):
            rec = _pct(d["found"], d["present"])
            parts.append(f"<tr><td>{e(code)}</td><td class='n'>{d['present']}</td><td class='n'>{d['found']}</td>"
                         f"<td>{_bar(rec) if d['present'] else '-'}</td><td class='n'>{d['false']}</td></tr>")
        parts.append("</table>")
        parts.append("<table><tr><th>Task class</th><th>Correct</th></tr>"
                     + "".join(f"<tr><td>{e(k)}</td><td>{_cell(v)}</td></tr>" for k, v in sorted(s["by_class"].items()))
                     + "</table>")
        parts.append("<table><tr><th>Question type</th><th>Correct</th></tr>"
                     + "".join(f"<tr><td>{e(k)}</td><td>{_cell(v)}</td></tr>" for k, v in sorted(s["by_kind"].items()))
                     + "</table>")
        if len(s["by_diff"]) > 1:
            parts.append("<table><tr><th>Difficulty</th><th>Correct</th></tr>"
                         + "".join(f"<tr><td>{e(k)}</td><td>{_cell(v)}</td></tr>" for k, v in sorted(s["by_diff"].items()))
                         + "</table>")
        if len(s["by_family"]) > 1:
            parts.append("<table><tr><th>Part family</th><th>Correct</th></tr>"
                         + "".join(f"<tr><td>{e(k)}</td><td>{_cell(v)}</td></tr>" for k, v in sorted(s["by_family"].items()))
                         + "</table>")
        if len(s["by_unit"]) > 1:
            parts.append("<table><tr><th>Drawing units</th><th>Correct</th></tr>"
                         + "".join(f"<tr><td>{e(k)}</td><td>{_cell(v)}</td></tr>" for k, v in sorted(s["by_unit"].items()))
                         + "</table>")
    parts.append("<h2>Task by task</h2><table><tr><th>Task</th><th>Level</th><th>Question</th><th>Reference answer</th>"
                 + "".join(f"<th>{e(s['model'])}</th>" for s in stats) + "</tr>")
    for tid in sorted(tasks):
        t = tasks[tid]
        ref = json.dumps(t["reference"]) if isinstance(t["reference"], (list, dict)) else str(t["reference"])
        row = f"<tr><td>{tid}</td><td>{e(t['level_name'])}</td><td>{e(t.get('question') or t['kind'])}</td><td>{e(ref)}</td>"
        for s in stats:
            r = results[s["model"]].get(tid)
            row += "<td>-</td>" if not r else ("<td class='ok'>correct</td>" if r["correct"] else f"<td class='no'>wrong</td>")
        parts.append(row + "</tr>")
    parts.append("</table></div></body></html>")
    html_path = os.path.join(run_dir, "Findings_Report.html")
    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write("".join(parts))
    xlsx_path = _write_excel(run_dir, tasks, results, stats, info)
    # keep a dated copy of every report so earlier ones can be compared later
    import shutil, time as _t
    keep = os.path.join(run_dir, "reports")
    os.makedirs(keep, exist_ok=True)
    stamp = _t.strftime("%Y%m%d_%H%M%S")
    shutil.copy2(html_path, os.path.join(keep, f"Findings_Report_{stamp}.html"))
    shutil.copy2(xlsx_path, os.path.join(keep, f"Findings_Numbers_{stamp}.xlsx"))
    return {"html": html_path, "xlsx": xlsx_path, "stats": stats}


def _write_excel(run_dir, tasks, results, stats, info):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    head = PatternFill("solid", fgColor="1F3864")

    def sheet(ws, headers, rows, widths=None):
        ws.append(headers)
        for c in ws[1]:
            c.font = Font(name="Arial", bold=True, color="FFFFFF")
            c.fill = head
            c.alignment = Alignment(wrap_text=True, vertical="center")
        for r in rows:
            ws.append(r)
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.font = Font(name="Arial", size=10)
        for i, w in enumerate(widths or [], start=1):
            ws.column_dimensions[ws.cell(1, i).column_letter].width = w
        ws.freeze_panes = "A2"

    ws = wb.active
    ws.title = "Summary"
    sheet(ws, ["Model", "Tasks answered", "Correct", "Accuracy"] + LEVELS + ["Mean F1 (list tasks)", "Avg seconds", "Tokens in", "Tokens out", "Approx cost USD"],
          [[s["model"], s["n"], s["correct"], round(s["acc"], 3) if s["acc"] is not None else None]
           + [round(s["by_level"][l][0] / s["by_level"][l][1], 3) if l in s["by_level"] else None for l in LEVELS]
           + [round(s["mean_f1"], 3) if s["mean_f1"] is not None else None, round(s["avg_seconds"], 1), s["tin"], s["tout"],
              None if s["cost"] is None else round(s["cost"], 4)] for s in stats],
          [28, 12, 10, 10, 14, 18, 18, 20, 14, 12, 10, 10, 14])
    for row in ws.iter_rows(min_row=2, min_col=4, max_col=8):
        for c in row:
            c.number_format = "0%"
    ws2 = wb.create_sheet("By flaw type")
    rows = []
    for s in stats:
        for code, d in sorted(s["by_flaw"].items()):
            rows.append([s["model"], code, d["present"], d["found"], round(d["found"] / d["present"], 3) if d["present"] else None, d["false"]])
    sheet(ws2, ["Model", "Flaw / issue type", "Times present", "Found", "Recall", "False alarms"], rows, [28, 22, 14, 10, 10, 14])
    ws3 = wb.create_sheet("Task results")
    hdr = ["Task", "Level", "Question type", "Question asked", "Severity", "Reference answer"] + [f"{s['model']} correct" for s in stats] + [f"{s['model']} answered" for s in stats]
    rows = []
    for tid in sorted(tasks):
        t = tasks[tid]
        row = [tid, t["level_name"], t["kind"], t.get("question", ""), t["severity"], json.dumps(t["reference"])]
        row += [("yes" if results[s["model"]][tid]["correct"] else "no") if tid in results[s["model"]] else "" for s in stats]
        row += [json.dumps(results[s["model"]][tid].get("answered")) if tid in results[s["model"]] else "" for s in stats]
        rows.append(row)
    sheet(ws3, hdr, rows, [10, 22, 18, 60, 10, 40] + [22] * (2 * len(stats)))
    path = os.path.join(run_dir, "Findings_Numbers.xlsx")
    wb.save(path)
    return path
