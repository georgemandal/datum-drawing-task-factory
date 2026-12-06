"""Step-by-step console flow for testing models (used by TEST A MODEL.bat)."""
import glob
import os
import sys
import webbrowser

from . import evaluate as E
from . import models as M
from . import pipeline, report, rules

LINE = "=" * 66


def _open(path):
    try:
        if hasattr(os, "startfile"):
            os.startfile(path)
        else:
            webbrowser.open("file://" + path)
    except Exception:
        pass


def _ask(input_fn, text, default=""):
    ans = input_fn(text).strip()
    return ans if ans else default


def latest_run(root):
    runs = sorted(glob.glob(os.path.join(root, "Output", "Run_*")))
    return runs[-1] if runs else None


def run_test_model(root, input_fn=input, say=print, open_files=True):
    say(LINE)
    say("  DRAWING TASK FACTORY  -  TEST A MODEL")
    say(LINE)
    try:
        rs = rules.load_rules(root)
    except rules.RulesError as exc:
        say("\nPROBLEM WITH THE RULES FILE:\n  " + str(exc))
        return 1

    # 1. which set of drawings
    run_dir = latest_run(root)
    if run_dir:
        n = len(E.load_tasks(run_dir))
        say(f"\nNewest set of drawings: {os.path.basename(run_dir)}  ({n} tasks)")
        if _ask(input_fn, "Press Enter to use it, or type N to make a new set: ").upper() == "N":
            run_dir = None
    if not run_dir:
        say("\nMaking a standard set of drawings (about a minute) ...")
        run_dir, _ = pipeline.generate_run(root, None, 2026, rs, progress=lambda m: say("  " + m))
    tasks = E.load_tasks(run_dir)

    # 2. key and provider
    try:
        key = M.read_key(root)
        provider = M.detect_provider(key)
        client = M.make_client(key, provider, base_url=os.environ.get("FACTORY_API_BASE"))
    except M.ModelError as exc:
        say("\nSTOPPED: " + str(exc))
        return 1
    say(f"\nKey recognised: {M.PROVIDER_NAME[provider]}  ({M.PROVIDER_STATUS[provider].upper()})")
    if M.PROVIDER_STATUS[provider] != "supported":
        say("  NOTE: this provider is wired in but has not been tested yet - please check the first answers carefully.")

    # 3. which models
    say("\nAsking the service which models this key can use ...")
    try:
        available = client.list_models()
    except M.ModelError as exc:
        say("\nSTOPPED: " + str(exc))
        return 1
    if not available:
        say("The service returned no usable models. You can still type a model name below.")
    sugg = M.suggest(provider, available)
    ids = [m["id"] for m in available]
    say("\nSuggested models (one per price tier):")
    for mid, tier in sugg:
        say(f"   * {mid:<34} {tier}")
    say("\nAll models that accept images and text:")
    for i, mid in enumerate(ids, start=1):
        say(f"  {i:>3}. {mid}")
    pick = _ask(input_fn, "\nType the numbers to test, separated by commas.\n"
                          "Enter = the suggested models, M = type a model name yourself: ")
    chosen = []
    if pick == "":
        chosen = [m for m, _ in sugg] or ids[:1]
    elif pick.upper() == "M":
        chosen = [_ask(input_fn, "Model name: ")]
    else:
        for tok in pick.replace(" ", "").split(","):
            if tok.isdigit() and 1 <= int(tok) <= len(ids):
                chosen.append(ids[int(tok) - 1])
            elif tok:
                chosen.append(tok)
    chosen = [c for c in chosen if c]
    if not chosen:
        say("No model chosen.")
        return 1
    say("\nWill test: " + ", ".join(chosen))

    # 4. quick or full
    quick_ids = E.quick_sample(tasks)
    mode = _ask(input_fn, f"\nQ = quick test ({len(quick_ids)} drawings, about 1-2 minutes per model)\n"
                          f"F = full set ({len(tasks)} drawings)\nChoose Q or F (Enter = Q): ", "Q").upper()
    ids_to_run = None if mode == "F" else quick_ids

    def run_models(task_ids):
        for model in chosen:
            say(f"\n--- {model} ---")

            def prog(i, total, t, rec, eta):
                status = "ERROR" if rec.get("error") else ("correct" if rec["correct"] else "wrong")
                say(f"  [{i}/{total}] {t['task_id']}  {t['level_name']:<22} {status:<8} time left about {E.fmt_duration(eta)}")
            try:
                done, total = E.evaluate(run_dir, client, model, task_ids, progress=prog)
            except M.ModelError as exc:
                say("  STOPPED for this model: " + str(exc))
                if exc.fatal and "daily" not in str(exc).lower() and "key" in str(exc).lower():
                    return False
            except KeyboardInterrupt:
                say("  Stopped by you. Progress is saved.")
                return False
        return True

    try:
        run_models(ids_to_run)
        if ids_to_run is not None and _ask(input_fn, "\nRun the full set for these models now? (Y/N, Enter = N): ").upper() == "Y":
            run_models(None)
    except KeyboardInterrupt:
        say("\nStopped by you. Progress is saved.")

    # 5. report
    try:
        out = report.build_report(run_dir)
    except M.ModelError as exc:
        say("\n" + str(exc))
        return 1
    say("\n" + LINE)
    say("RESULTS")
    for s in out["stats"]:
        say(f"  {s['model']:<32} {s['correct']}/{s['n']} correct ({s['acc']:.0%})")
        for f in report.findings(s)[1:3]:
            say("      - " + f)
    say(f"\nReport:  {out['html']}\nNumbers: {out['xlsx']}")
    if open_files:
        _open(out["html"])
    return 0
