"""All the work behind the window. No tkinter in here, so it can be tested without a screen.

The window passes in a `ui` object with three methods:
    ui.log(text)                  - add a line to the log box
    ui.progress(fraction, text)   - move the progress bar (fraction 0..1, or None for 'busy')
    ui.models(available, suggested_ids) - show the list of models to pick from
"""
import glob
import os

from . import evaluate as E
from . import models as M
from . import pipeline, report, rules, selftest, share


def list_runs(root):
    """Names of the drawing sets (Output/Run_* folders), newest first."""
    runs = sorted(glob.glob(os.path.join(root, "Output", "Run_*")), reverse=True)
    return [os.path.basename(r) for r in runs if os.path.isdir(r)]


def run_path(root, name):
    return os.path.join(root, "Output", name) if name else None


def saved_result_files(run_dir):
    if not run_dir:
        return []
    return sorted(glob.glob(os.path.join(run_dir, "results", "results_*.jsonl")))


def button_states(root, run_dir, models_listed, busy=False):
    """Which buttons may be pressed. Pure logic (no window): returns {button: True/False}.
    check/make/find - always, unless busy; report - the chosen drawing set has saved answers; github - any drawing set exists;
    run - models were listed (step 3) AND the chosen drawing set exists; stop - only while busy."""
    has_set = bool(run_dir) and os.path.exists(os.path.join(run_dir, "tasks.jsonl"))
    st = {
        "check": True, "make": True, "find": True,
        "report": bool(saved_result_files(run_dir)),
        "github": bool(list_runs(root)),
        "run": bool(models_listed) and has_set,
        "stop": False,
    }
    if busy:
        st = {k: False for k in st}
        st["stop"] = True
    return st


def disabled_reasons(root, run_dir, models_listed):
    """Plain-language reason for every button that is currently dormant (for the status line)."""
    st = button_states(root, run_dir, models_listed)
    why = []
    if not st["report"]:
        why.append("4 needs saved answers for this drawing set (step 3, then Run the test)")
    if not st["github"]:
        why.append("5 needs a drawing set (step 2)")
    if not st["run"]:
        if not (run_dir and os.path.exists(os.path.join(run_dir, "tasks.jsonl"))):
            why.append("Run needs a drawing set - press step 2 first")
        elif not models_listed:
            why.append("Run needs the model list - press step 3 first")
    return why


def popup(ui, title, msg):
    """Ask the window to show an error pop-up (it runs on the window's main thread). Harmless for a UI without popups."""
    fn = getattr(ui, "error_popup", None)
    if fn:
        fn(title, msg)


def info(ui, title, msg):
    """Ask the window to show a 'done' pop-up (main thread). Harmless for a UI without popups."""
    fn = getattr(ui, "info_popup", None)
    if fn:
        fn(title, msg)


class Controller:
    def __init__(self, root):
        self.root = root          # tool folder (hard-wired: the folder this tool sits in)
        self.client = None
        self.provider = None
        self.available = []
        self.stop = False

    # ---- helpers
    def latest_run(self):
        runs = sorted(glob.glob(os.path.join(self.root, "Output", "Run_*")))
        return runs[-1] if runs else None

    def _rules(self, ui):
        try:
            rs = rules.load_rules(self.root)
        except rules.RulesError as exc:
            ui.log("PROBLEM WITH THE RULES FILE:\n  " + str(exc))
            popup(ui, "Problem with the rules file", f"DFM_Rules.xlsx could not be used:\n\n{exc}\n\nFix the file (or put back the original) and try again.")
            return None
        ui.log(f"Rules loaded from {rules.RULES_FILENAME} (version {rs.fingerprint})")
        if rs.has_draft:
            ui.log("  Note: some rules are still marked Draft (not yet approved by an engineer).")
        return rs

    # ---- 1. check setup
    def check_setup(self, ui):
        rs = self._rules(ui)
        if rs is None:
            return False
        ui.progress(None, "Running the built-in checks ...")
        ok, _ = selftest.run_all(rs, say=lambda m: ui.log("  " + m))
        ui.progress(1.0, "Checks passed" if ok else "Checks FAILED")
        ui.log("ALL CHECKS PASSED - the tool is working." if ok else "A check failed - results cannot be trusted.")
        if ok:
            info(ui, "Step 1 done - checks passed", "All built-in checks passed.\n\nThe tool is working correctly on this computer.\n\nNext: press '2 Make drawings' (choose size, difficulty and part types first).")
        if not ok:
            popup(ui, "A built-in check failed", "One of the self-checks failed, so results cannot be trusted.\n\nOpen the log to see which line says FAIL and send it to the tool maintainer.")
        return ok

    # ---- 2. make drawings
    SIZES = {"small": {1: 3, 2: 3, 3: 6, 4: 10}, "standard": {1: 6, 2: 6, 3: 14, 4: 18},
             "large": {1: 12, 2: 12, 3: 28, 4: 36}}

    def make_drawings(self, ui, size="small", difficulty="standard", counts=None, seed=2026, families=("plate", "shaft")):
        rs = self._rules(ui)
        if rs is None:
            return None
        counts = counts or self.SIZES[size]
        ui.log(f"Making a {size} set ({sum(counts.values())} drawings), difficulty: {difficulty}")
        total = sum(counts.values())

        def prog(m):
            ui.log("  " + m)
            try:
                n = int(m.split()[1])
                ui.progress(n / total, f"Drawing {n} of {total}")
            except (ValueError, IndexError):
                pass
        ui.progress(0.0, "Making drawings ...")
        run_dir, tasks = pipeline.generate_run(self.root, counts, seed, rs, progress=prog, difficulty=difficulty, families=tuple(families))
        ui.progress(1.0, "Done")
        ui.log(f"{len(tasks)} drawings saved in {run_dir}")
        lv = {}
        for t in tasks:
            lv[t.get("level_name", "?")] = lv.get(t.get("level_name", "?"), 0) + 1
        info(ui, "Step 2 done - drawings made",
             f"{len(tasks)} drawings were created ({size} set, difficulty: {difficulty}).\n\n"
             + "\n".join(f"  {k}: {v}" for k, v in sorted(lv.items()))
             + f"\n\nSaved in: Output\\{os.path.basename(run_dir)}\n(images, tasks.csv, answers and the Human_Spot_Check sheet)\n\n"
               "Next: open the contact sheet to look at them, then press '3 Find models' to test an AI model.")
        return run_dir

    # ---- 3. test a model (two steps)
    def find_models(self, ui):
        try:
            key = M.read_key(self.root)
            self.provider = M.detect_provider(key)
            self.client = M.make_client(key, self.provider, base_url=os.environ.get("FACTORY_API_BASE"))
        except M.ModelError as exc:
            ui.log("STOPPED: " + str(exc))
            popup(ui, "Problem with the API key", f"{exc}\n\nOpen API_KEY.txt, paste the key (only the key, one line), save it, and press '3 Find models' again.")
            return False
        ui.log("Read the key from API_KEY.txt just now" + (" (an environment variable overrides the file)" if os.environ.get("FACTORY_API_KEY") else "") + ".")
        ui.log(f"Key recognised: {M.PROVIDER_NAME[self.provider]} ({M.PROVIDER_STATUS[self.provider].upper()}), "
               f"starts with '{key[:4]}...', {len(key)} characters")
        if M.PROVIDER_STATUS[self.provider] != "supported":
            ui.log("  Note: this provider is wired in but untested - check the first answers carefully.")
        ui.progress(None, "Asking the service which models you can use ...")
        try:
            self.available = self.client.list_models()
        except M.ModelError as exc:
            ui.log("STOPPED: " + str(exc))
            popup(ui, "Could not list the models", f"{exc}\n\nCheck the key in API_KEY.txt and the internet connection, then press '3 Find models' again.")
            return False
        sugg = M.suggest(self.provider, self.available)
        ui.models(self.available, [m for m, _ in sugg])
        ui.progress(1.0, f"{len(self.available)} models found - pick one or more, then press Run")
        info(ui, "Step 3 done - models found",
             f"{len(self.available)} models are available with this key ({M.PROVIDER_NAME[self.provider]}).\n\n"
             "What to do now:\n"
             "1. Pick one or more models in the list (Ctrl+click for several). Suggested ones are already selected.\n"
             "2. Choose 'Quick test' (8 drawings, a few minutes) or 'Full set' (every drawing, much longer).\n"
             "3. Check 'Drawing set' shows the set you want.\n"
             "4. Press 'Run the test'.\n\n"
             "Tip: if a model hits its daily limit, the answers so far are saved. Put a new key in API_KEY.txt, press 3 again, select the same model and Run - it continues where it stopped.")
        return True

    def run_test(self, ui, chosen, quick=True, run_dir=None, start_over=False):
        if not self.client or not chosen:
            ui.log("Pick at least one model first.")
            popup(ui, "Pick a model", "Press '3 Find models' first, then select one or more models in the list and press Run the test.")
            return False
        run_dir = run_dir or self.latest_run()
        if run_dir is None or not os.path.exists(os.path.join(run_dir, "tasks.jsonl")):
            ui.log("There is no drawing set yet. Press '2 Make drawings' first, then run the test.")
            popup(ui, "No drawing set", "There is no drawing set to test with yet.\n\nPress '2 Make drawings' first, then run the test.")
            return False
        tasks = E.load_tasks(run_dir)
        ids = E.quick_sample(tasks) if quick else None
        planned = set(ids) if ids else {t["task_id"] for t in tasks}
        n_each = len(planned)
        total = n_each * len(chosen)
        state = {"base": 0}
        self.stop = False
        ui.log(f"Drawing set: {os.path.basename(run_dir)}")
        for model in chosen:
            ui.log(f"--- {model} ---")
            path = E.results_path(run_dir, model)
            if start_over:
                if os.path.exists(path):
                    import shutil, time as _t
                    arch = os.path.join(os.path.dirname(path), "archive_" + _t.strftime("%Y%m%d_%H%M%S"))
                    os.makedirs(arch, exist_ok=True)
                    shutil.move(path, os.path.join(arch, os.path.basename(path)))
                ui.log(f"  Start over: earlier answers for {model} were moved to an archive_ folder inside results (kept, not deleted); every task is asked again.")
            else:
                have = sum(1 for tid, r in E.load_results(path).items() if tid in planned and not r.get("error"))
                if have:
                    ui.log(f"  Continuing: {have} of {n_each} answers are already saved, only the other {n_each - have} will be asked.")

            def prog(i, tot, t, rec, eta, model=model):
                status = "ERROR" if rec.get("error") else ("correct" if rec["correct"] else "wrong")
                ui.log(f"  [{i}/{tot}] {t['task_id']}  {t['level_name']:<22} {status}")
                ui.progress((state["base"] + i) / total, f"{model}: {i}/{tot}  about {E.fmt_duration(eta)} left")
            try:
                E.evaluate(run_dir, self.client, model, ids, progress=prog, should_stop=lambda: self.stop)
            except M.ModelError as exc:
                saved = sum(1 for tid, r in E.load_results(path).items() if tid in planned and not r.get("error"))
                ui.log("  STOPPED for this model: " + str(exc))
                low = str(exc).lower()
                popup(ui, f"The test stopped ({model})",
                      f"{exc}\n\n{saved} of {n_each} tasks are saved for this model."
                      + (" To carry on: put a new key into API_KEY.txt, press '3 Find models', select the same model and press Run the test (leave 'Start over' unticked)."
                         if ("daily" in low or "quota" in low) else " Fix the cause named above and press Run the test again; saved answers are kept."))
                if "daily" in low or "quota" in low:
                    ui.log(f"  {saved} of {n_each} tasks are saved for {model}. To carry on without losing them: put a new key into "
                           f"API_KEY.txt, press '3 Find models', select the same model and press Run the test again "
                           f"(leave 'Start over' unticked - it continues where it stopped).")
                else:
                    ui.log(f"  {saved} of {n_each} tasks are saved for {model}.")
                if exc.fatal and "daily" not in low and "quota" not in low and "key" in low:
                    break
            state["base"] += n_each
            if self.stop:
                ui.log("Stopped. Progress is saved.")
                break
        return self.build_report(ui, run_dir, title='Test finished - report ready')

    # ---- 4. report
    def build_report(self, ui, run_dir=None, title=None):
        run_dir = run_dir or self.latest_run()
        if run_dir is None:
            ui.log("No drawings yet.")
            popup(ui, "No drawing set", "There is no drawing set yet. Press '2 Make drawings' first.")
            return None
        if not os.path.exists(os.path.join(run_dir, "tasks.jsonl")) or not saved_result_files(run_dir):
            ui.log("There are no saved answers for this drawing set yet.")
            popup(ui, "No report yet", "There are no saved answers for this drawing set yet.\n\nPress '3 Find models', select a model and press Run the test first.")
            return None
        try:
            out = report.build_report(run_dir)
        except M.ModelError as exc:
            ui.log(str(exc))
            popup(ui, "No report yet", f"{exc}\n\nRun the test (step 3, then Run the test) so there are answers to report on.")
            return None
        ui.log("RESULTS")
        for s in out["stats"]:
            ui.log(f"  {s['model']:<32} {s['correct']}/{s['n']} correct ({s['acc']:.0%})")
        ui.log(f"Report: {out['html']}")
        ui.progress(1.0, "Report ready")
        info(ui, title or "Report ready",
             "\n".join(f"{s['model']}: {s['correct']}/{s['n']} correct ({s['acc']:.0%})" for s in out["stats"])
             + "\n\nThe report opens in your browser. A dated copy is kept in this drawing set's 'reports' folder, "
               "and earlier reports are never overwritten.\n\nNext: press '5 GitHub copy' when you are ready to publish.")
        ui.opened = out["html"]
        return out["html"]

    # ---- 5. clean copy for GitHub
    def clean_copy(self, ui, run_dir=None):
        dest = os.path.join(self.root, "For_GitHub")   # hard-wired: a folder next to the tool
        ui.progress(None, "Preparing the GitHub copy ...")
        try:
            share.make_clean_copy(self.root, dest, run_dir or self.latest_run())
        except RuntimeError as exc:
            ui.log("STOPPED: " + str(exc))
            popup(ui, "Could not make the GitHub copy", f"{exc}\n\nFix the cause named above and press '5 GitHub copy' again.")
            return None
        ui.log(f"Clean copy ready (API key removed, sample output included):\n  {dest}")
        ui.progress(1.0, "GitHub copy ready")
        info(ui, "Step 5 done - GitHub copy ready",
             f"A clean copy was made in:\n{dest}\n\nYour API key was removed and sample output was added.\n\n"
             "Next: upload the CONTENTS of that folder to your public GitHub repository (Add file > Upload files).")
        ui.opened = dest
        return dest
