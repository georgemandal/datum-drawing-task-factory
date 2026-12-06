"""Drawing Task Factory - launcher.

Double-click START HERE.bat.  This build makes sample drawings, checks them with the independent
audit and opens the results folder.  (The model-testing window comes in the next build.)
"""
import argparse
import os
import sys
import traceback

SRC = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SRC)          # the tool folder: holds API_KEY.txt, DFM_Rules.xlsx and Output/
sys.path.insert(0, SRC)


def headless_evaluate(args):
    """No window, no questions - for automated environments such as Docker."""
    import glob
    from factory import evaluate as E, models as M, pipeline, report, rules
    rs = rules.load_rules(ROOT)
    run_dir = args.run or (sorted(glob.glob(os.path.join(ROOT, "Output", "Run_*"))) or [None])[-1]
    if not run_dir:
        run_dir, _ = pipeline.generate_run(ROOT, None, args.seed, rs, progress=lambda m: print("  " + m))
    try:
        key = M.read_key(ROOT)
        client = M.make_client(key, M.detect_provider(key), base_url=os.environ.get("FACTORY_API_BASE"))
        tasks = E.load_tasks(run_dir)
        ids = E.quick_sample(tasks) if args.quick else None
        E.evaluate(run_dir, client, args.evaluate, ids,
                   progress=lambda i, n, t, rec, eta: print(f"  [{i}/{n}] {t['task_id']} {'correct' if rec.get('correct') else 'wrong/error'}  (time left about {E.fmt_duration(eta)})"))
        out = report.build_report(run_dir)
    except M.ModelError as exc:
        print("STOPPED: " + str(exc))
        return 1
    for s in out["stats"]:
        print(f"{s['model']}: {s['correct']}/{s['n']} correct ({s['acc']:.0%})")
    print("Report:", out["html"])
    return 0


def main():
    ap = argparse.ArgumentParser(description="Drawing Task Factory")
    ap.add_argument("--selftest", action="store_true", help="run the built-in self-tests only")
    ap.add_argument("--counts", nargs=4, type=int, metavar=("L1", "L2", "L3", "L4"),
                    help="number of tasks per level (default 3 3 6 10)")
    ap.add_argument("--seed", type=int, default=2026, help="random seed (default 2026)")
    ap.add_argument("--families", default="plate,shaft", help="part families: plate, shaft or plate,shaft (default both)")
    ap.add_argument("--difficulty", choices=["standard", "hard", "mixed"], default="standard", help="drawing difficulty (default standard)")
    ap.add_argument("--no-open", action="store_true", help="do not open the results folder")
    ap.add_argument("--test-model", action="store_true", help="step-by-step model testing (needs API_KEY.txt)")
    ap.add_argument("--evaluate", metavar="MODEL", help="headless: test MODEL on the newest (or --run) drawings; key from FACTORY_API_KEY or API_KEY.txt")
    ap.add_argument("--quick", action="store_true", help="with --evaluate: only the 8-drawing quick sample")
    ap.add_argument("--run", metavar="PATH", help="with --evaluate: a specific Output/Run_... folder")
    args = ap.parse_args()

    if args.evaluate:
        return headless_evaluate(args)

    if args.test_model:
        from factory import console
        return console.run_test_model(ROOT, open_files=not args.no_open)

    from factory import pipeline, rules, selftest

    print("=" * 66)
    print("  DRAWING TASK FACTORY")
    print("=" * 66)
    try:
        rs = rules.load_rules(ROOT)
    except rules.RulesError as exc:
        print("\nPROBLEM WITH THE RULES FILE:\n  " + str(exc))
        return 1
    print(f"Rules loaded from {rules.RULES_FILENAME}  (version {rs.fingerprint})")
    if rs.has_draft:
        print("  NOTE: some rules are still marked DRAFT (not yet approved by an engineer).")

    print("\nStep 1 of 2 - self-test")
    ok, _ = selftest.run_all(rs, say=lambda m: print("  " + m))
    if args.selftest:
        return 0 if ok else 1
    if not ok:
        print("\nStopping: the self-test failed, so the results could not be trusted.")
        return 1

    counts = dict(zip((1, 2, 3, 4), args.counts)) if args.counts else {1: 3, 2: 3, 3: 6, 4: 10}
    print(f"\nStep 2 of 2 - making {sum(counts.values())} drawings")
    run_dir, tasks = pipeline.generate_run(ROOT, counts, args.seed, rs, progress=lambda m: print("  " + m), difficulty=args.difficulty, families=tuple(x for x in args.families.split(",") if x in ("plate","shaft")) or ("plate","shaft"))
    print(f"\nDone. {len(tasks)} tasks written to:\n  {run_dir}")
    print("Open contact_sheet.jpg for an overview of every drawing.")
    if not args.no_open and hasattr(os, "startfile"):
        os.startfile(run_dir)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        print("\nSomething went wrong. Please send this text to the tool maintainer:\n")
        traceback.print_exc()
        sys.exit(1)
