"""Asks a model every task in a run, grades the replies, and saves progress after every answer
(so an interrupted or rate-limited run continues where it stopped)."""
import datetime
import json
import os
import re
import time

from . import models as M
from . import questions as Q


def safe_name(model):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", model)


def load_tasks(run_dir):
    with open(os.path.join(run_dir, "tasks.jsonl"), encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def results_dir(run_dir):
    d = os.path.join(run_dir, "results")
    os.makedirs(d, exist_ok=True)
    return d


def results_path(run_dir, model):
    return os.path.join(results_dir(run_dir), f"results_{safe_name(model)}.jsonl")


def load_results(path):
    out = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    r = json.loads(line)
                    out[r["task_id"]] = r  # later lines replace earlier ones (retries)
    return out


def fmt_duration(sec):
    """Under a minute: '45 s'. Otherwise minutes and seconds ('3 min 20 s'), with hours when long ('1 h 14 min')."""
    sec = max(0, int(round(sec)))
    if sec < 60:
        return f"{sec} s"
    if sec < 3600:
        return f"{sec // 60} min {sec % 60:02d} s"
    return f"{sec // 3600} h {(sec % 3600) // 60:02d} min"


def quick_sample(tasks, n=8):
    """A small, balanced sample for a first try: spread over the levels, hardest levels get the most."""
    want = {1: 1, 2: 1, 3: 3, 4: 3}
    ids = []
    for level, k in want.items():
        ids += [t["task_id"] for t in tasks if t["level"] == level][:k]
    return ids[:n]


def evaluate(run_dir, client, model, task_ids=None, progress=None, should_stop=None):
    """Returns (answered_count, total_count). Raises ModelError for fatal problems."""
    tasks = load_tasks(run_dir)
    if task_ids is not None:
        keep = set(task_ids)
        tasks = [t for t in tasks if t["task_id"] in keep]
    path = results_path(run_dir, model)
    done = {tid for tid, r in load_results(path).items() if not r.get("error")}
    todo = [t for t in tasks if t["task_id"] not in done]
    started = time.time()
    failures_in_row = 0
    answered = 0
    for i, t in enumerate(todo, start=1):
        if should_stop and should_stop():
            break
        with open(os.path.join(run_dir, t["image"]), "rb") as fh:
            png = fh.read()
        rec = {"task_id": t["task_id"], "model": model, "provider": client.provider,
               "when": datetime.datetime.now().isoformat(timespec="seconds")}
        try:
            resp = client.ask(model, t["prompt"], png)
        except M.ModelError as exc:
            if exc.fatal:
                raise
            rec["error"] = str(exc)
            failures_in_row += 1
        else:
            failures_in_row = 0
            g = Q.grade(t, resp["text"])
            rec.update({"reply": (resp["text"] or "")[:4000], "parsed_ok": g["parsed_ok"], "correct": g["correct"],
                        "precision": g["precision"], "recall": g["recall"], "detail": g["detail"],
                        "answered": g["answered"], "seconds": resp["seconds"], "tokens_in": resp["tokens_in"],
                        "tokens_out": resp["tokens_out"], "finish": resp["finish"]})
            answered += 1
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        if progress:
            elapsed = time.time() - started
            eta = elapsed / i * (len(todo) - i)
            progress(i, len(todo), t, rec, eta)
        if failures_in_row >= 3:
            raise M.ModelError("Three questions in a row failed, so the run was stopped. Progress is saved; "
                               "check the internet connection and the model name, then run again.", fatal=True)
    return answered, len(todo)
