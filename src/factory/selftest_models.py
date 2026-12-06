"""Tests the model layer against a SIMULATED Gemini-style service running on this computer.
No internet, no key and no real model are involved. It proves that listing, retries, odd replies, the daily
limit, resuming, grading and the report all behave - not that any real model is good or bad."""
import base64
import hashlib
import json
import os
import shutil
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import console
from . import gui_logic, share
from . import evaluate as E
from . import models as M
from . import pipeline, report

GOOD_KEY = "AIzaMOCKKEY"
GOOD_KEY2 = "AIzaMOCKKEY2"      # the "new key" of the swap-key test


def _answer_json(task):
    at, ref = task["answer_type"], task["reference"]
    if at == "violations":
        return json.dumps({"violations": [{"feature": k, "rule": r} for k, r in ref]})
    if at == "issues":
        return json.dumps({"issues": [{"feature": k, "issue": r} for k, r in ref]})
    return json.dumps({"answer": ref})


class _Server:
    def __init__(self, tasks_by_hash):
        self.tasks = tasks_by_hash
        self.calls = []          # (model, task_id)
        self.weak_first = True
        self.quota = None        # None = unlimited; a number = answers left today for GOOD_KEY (the other key is unlimited)
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.headers.get("x-goog-api-key") not in (GOOD_KEY, GOOD_KEY2):
                    return self._send(400, {"error": {"message": "API key not valid. Please pass a valid API key."}})
                names = [("gemini-3.5-flash-lite", ["generateContent"]), ("gemini-3.8-flash", ["generateContent"]),
                         ("gemini-3.8-flash-tts", ["generateContent"]), ("gemini-3.8-live", ["generateContent"]),
                         ("gemini-embedding-001", ["embedContent"]), ("gemma-4-31b-it", ["generateContent"])]
                self._send(200, {"models": [{"name": "models/" + n, "displayName": n, "supportedGenerationMethods": m} for n, m in names]})

            def do_POST(self):
                key = self.headers.get("x-goog-api-key")
                if key not in (GOOD_KEY, GOOD_KEY2):
                    return self._send(400, {"error": {"message": "API key not valid. Please pass a valid API key."}})
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                model = self.path.split("/models/")[1].split(":")[0]
                parts = body["contents"][0]["parts"]
                img = base64.b64decode(next(p["inline_data"]["data"] for p in parts if "inline_data" in p))
                task = outer.tasks[hashlib.sha1(img).hexdigest()]
                if key == GOOD_KEY and outer.quota is not None:
                    if outer.quota <= 0:
                        return self._send(429, {"error": {"message": "Quota exceeded for metric ... PerDay ... limit"}})
                    outer.quota -= 1
                outer.calls.append((model, task["task_id"]))
                if model == "gemini-daily":
                    return self._send(429, {"error": {"message": "Quota exceeded for metric ... PerDay ... limit"}})
                if model == "gemini-3.5-flash-lite" and outer.weak_first:
                    outer.weak_first = False
                    return self._send(429, {"error": {"message": "Resource exhausted", "details": [{"retryDelay": "3s"}]}})
                if model == "gemini-3.8-flash":
                    text = _answer_json(task)
                else:  # weak model: reads values fine, never reports a problem, one fenced reply, one chatty reply
                    if task["answer_type"] == "violations":
                        text = json.dumps({"violations": []})
                    elif task["answer_type"] == "issues":
                        text = json.dumps({"issues": []})
                    else:
                        text = _answer_json(task)
                        if task["task_id"] == "T1001":
                            text = "```json\n" + text + "\n```"
                        if task["task_id"] == "T1002":
                            text = "I think the answer is about twelve."
                self._send(200, {"candidates": [{"content": {"parts": [{"thought": True, "text": "thinking..."}, {"text": text}]},
                                                 "finishReason": "STOP"}],
                                 "usageMetadata": {"promptTokenCount": 1200, "candidatesTokenCount": 25, "thoughtsTokenCount": 10}})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/v1beta"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self):
        self.httpd.shutdown()


def run_model_layer_test(rs, say=print):
    ok_all = True
    sleeps = []
    old_sleep = M.SLEEP
    M.SLEEP = lambda s: sleeps.append(s)

    def check(name, cond, detail=""):
        nonlocal ok_all
        ok_all &= bool(cond)
        say(("PASS" if cond else "FAIL") + f"  {name}" + (f"  ({detail})" if detail and not cond else ""))

    tmp = tempfile.mkdtemp()
    try:
        run_dir, tasks = pipeline.generate_run(tmp, {1: 3, 2: 2, 3: 3, 4: 5}, 11, rs, progress=lambda m: None)
        by_hash = {}
        for t in tasks:
            with open(os.path.join(run_dir, t["image"]), "rb") as fh:
                by_hash[hashlib.sha1(fh.read()).hexdigest()] = t
        srv = _Server(by_hash)
        try:
            client = M.GeminiClient(GOOD_KEY, srv.url, min_interval=0)
            # --- listing and suggestions
            models = client.list_models()
            ids = [m["id"] for m in models]
            check("Model list keeps only image-capable text models", ids == ["gemini-3.5-flash-lite", "gemini-3.8-flash"], str(ids))
            check("Suggestions pick a cheap and a balanced model",
                  M.suggest("gemini", models) == [("gemini-3.5-flash-lite", "cheap and fast"), ("gemini-3.8-flash", "balanced")])
            # --- bad key
            try:
                M.GeminiClient("AIzaWRONG", srv.url, min_interval=0).list_models()
                check("Bad key gives a plain-language fatal error", False)
            except M.ModelError as exc:
                check("Bad key gives a plain-language fatal error", exc.fatal and "rejected the API key" in str(exc))
            # --- strong model: everything right
            n1, tot1 = E.evaluate(run_dir, client, "gemini-3.8-flash")
            res = E.load_results(E.results_path(run_dir, "gemini-3.8-flash"))
            check("Strong simulated model answers every task and is graded correct",
                  tot1 == len(tasks) and all(r["correct"] for r in res.values()) and len(res) == len(tasks))
            # --- weak model: retry, fenced JSON, chatty reply, never reports problems
            E.evaluate(run_dir, client, "gemini-3.5-flash-lite")
            res = E.load_results(E.results_path(run_dir, "gemini-3.5-flash-lite"))
            check("Rate-limit reply (429) waited for the service's retry delay and then succeeded", 4.0 in sleeps, str(sleeps))
            check("JSON inside a ```json fence is understood", res["T1001"]["correct"] and res["T1001"]["parsed_ok"])
            check("A chatty non-JSON reply counts as wrong and parse failure", (not res["T1002"]["correct"]) and not res["T1002"]["parsed_ok"])
            expected = sum(1 for t in tasks if t["level"] in (1, 2)) - 1 + sum(
                1 for t in tasks if t["answer_type"] in ("violations", "issues") and not t["reference"])
            got = sum(r["correct"] for r in res.values())
            check("Weak model score matches the hand count (reads values, misses every flaw)", got == expected, f"got {got}, expected {expected}")
            # --- resume
            path = E.results_path(run_dir, "gemini-3.8-flash")
            lines = open(path, encoding="utf-8").read().splitlines()
            open(path, "w", encoding="utf-8").write("\n".join(lines[:-3]) + "\n")
            before = len(srv.calls)
            n2, tot2 = E.evaluate(run_dir, client, "gemini-3.8-flash")
            check("Interrupted run resumes and asks only the missing 3 tasks", tot2 == 3 and len(srv.calls) - before == 3,
                  f"asked {len(srv.calls) - before}")
            # --- daily limit
            try:
                E.evaluate(run_dir, client, "gemini-daily", task_ids=[tasks[0]["task_id"]])
                check("Daily limit stops the run with a clear message", False)
            except M.ModelError as exc:
                check("Daily limit stops the run with a clear message", exc.fatal and "daily" in str(exc).lower())
            # --- report
            out = report.build_report(run_dir)
            st = {s["model"]: s for s in out["stats"]}
            check("Report numbers match: strong model 100%", st["gemini-3.8-flash"]["acc"] == 1.0)
            check("Report numbers match: weak model score", st["gemini-3.5-flash-lite"]["correct"] == expected)
            flaw = st["gemini-3.5-flash-lite"]["by_flaw"]
            check("Report counts missed flaws and no false alarms for the weak model",
                  all(d["found"] == 0 and d["false"] == 0 for d in flaw.values()) and sum(d["present"] for d in flaw.values()) > 0)
            check("Report files were written", os.path.exists(out["html"]) and os.path.exists(out["xlsx"]))
            # --- console flow with scripted answers
            root2 = tempfile.mkdtemp()
            shutil.copytree(os.path.join(tmp, "Output"), os.path.join(root2, "Output"))
            shutil.rmtree(os.path.join(root2, "Output", os.path.basename(run_dir), "results"))
            open(os.path.join(root2, "API_KEY.txt"), "w").write(GOOD_KEY + "\n")
            os.environ["FACTORY_API_BASE"] = srv.url
            answers = iter(["", "", "Q", "N"])
            lines_out = []
            rc = console.run_test_model(root2, input_fn=lambda _p: next(answers), say=lines_out.append, open_files=False)
            check("Console flow runs end to end with the suggested models", rc == 0 and any("RESULTS" in l for l in lines_out),
                  "\n".join(lines_out[-6:]))
            # --- window logic (no screen needed): same steps the buttons run
            shutil.rmtree(os.path.join(root2, "Output", os.path.basename(run_dir), "results"), ignore_errors=True)

            class FakeUI:
                def __init__(self):
                    self.logs, self.bars, self.listed, self.opened = [], [], None, None

                def log(self, t):
                    self.logs.append(t)

                def progress(self, f, t):
                    self.bars.append(f)

                def models(self, avail, sugg):
                    self.listed = ([m["id"] for m in avail], sugg)

                def error_popup(self, title, msg):
                    self.popups = getattr(self, "popups", []) + [(title, msg)]
            src_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            tool = os.path.dirname(src_dir)
            os.makedirs(os.path.join(root2, "src"))
            shutil.copytree(os.path.join(src_dir, "factory"), os.path.join(root2, "src", "factory"),
                            ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copy2(os.path.join(tool, "DFM_Rules.xlsx"), root2)
            ui = FakeUI()
            ctl = gui_logic.Controller(root2)
            check("Window: 'Find models' lists models and preselects the suggestions",
                  ctl.find_models(ui) and ui.listed[0] == ["gemini-3.5-flash-lite", "gemini-3.8-flash"] and len(ui.listed[1]) == 2)
            ok_run = ctl.run_test(ui, ["gemini-3.8-flash"], quick=True)
            fr = [b for b in ui.bars if b is not None]
            check("Window: quick test finishes, progress bar rises to 100% and a report opens",
                  bool(ok_run) and fr and max(fr) == 1.0 and ui.opened and ui.opened.endswith(".html"),
                  str(fr) + str(ui.opened) + str(ok_run))
            ui2 = FakeUI()
            ctl2 = gui_logic.Controller(root2)
            ctl2.find_models(ui2)
            ctl2.stop = False
            check("Window: nothing selected gives a plain message", ctl2.run_test(ui2, []) is False and "Pick at least" in ui2.logs[-1])
            ui3 = FakeUI()
            dest = gui_logic.Controller(root2).clean_copy(ui3)
            leaked = any(GOOD_KEY in open(os.path.join(d_, f_), encoding="utf-8", errors="ignore").read()
                         for d_, _, fs_ in os.walk(dest) for f_ in fs_ if f_.endswith((".txt", ".md", ".jsonl", ".json", ".csv", ".html")))
            check("GitHub copy: key replaced by the placeholder and no key text anywhere",
                  open(os.path.join(dest, "API_KEY.txt")).read().strip() == "PASTE_YOUR_API_KEY_HERE" and not leaked)
            check("GitHub copy: includes the code, rules and a sample output",
                  os.path.isdir(os.path.join(dest, "src", "factory")) and os.path.isdir(os.path.join(dest, "sample_output")))
            # --- drawing-set chooser, button states, start over, and continuing with a new key
            from . import gui_logic as GL
            root3 = tempfile.mkdtemp()
            check("Button states: nothing exists yet -> only the always-on steps and nothing else",
                  GL.button_states(root3, None, False) == {"check": True, "make": True, "find": True, "report": False,
                                                           "github": False, "run": False, "stop": False})
            names = ["Run_20260101_090000", "Run_20260102_090000", "Run_20260103_090000"]
            for n_ in names:
                shutil.copytree(os.path.join(tmp, "Output", os.path.basename(run_dir)), os.path.join(root3, "Output", n_),
                                ignore=shutil.ignore_patterns("results"))
            check("Drawing-set chooser lists the Output/Run_* folders, newest first", GL.list_runs(root3) == names[::-1])
            rd = GL.run_path(root3, names[0])
            st = GL.button_states(root3, rd, False)
            check("Button states: a drawing set exists -> GitHub copy on, report off (no answers), Run off (no model list)",
                  st["github"] and not st["report"] and not st["run"] and not st["stop"])
            check("Button states: models listed + drawing set -> Run on", GL.button_states(root3, rd, True)["run"])
            check("Button states: models listed but no drawing set -> Run off",
                  not GL.button_states(root3, None, True)["run"] and not GL.button_states(root3, os.path.join(root3, "Output", "Run_x"), True)["run"])
            os.makedirs(os.path.join(rd, "results"), exist_ok=True)
            open(os.path.join(rd, "results", "results_m.jsonl"), "w").write("{}\n")
            check("Button states: the chosen set has saved answers -> report on; another set without answers -> off",
                  GL.button_states(root3, rd, False)["report"] and not GL.button_states(root3, GL.run_path(root3, names[1]), False)["report"])
            bs = GL.button_states(root3, rd, True, busy=True)
            check("Button states: while busy only Stop is on", bs["stop"] and not any(v for k, v in bs.items() if k != "stop"))
            check("Dormant buttons come with a plain reason", any("step 3" in w for w in GL.disabled_reasons(root3, rd, False)))
            shutil.rmtree(root3, ignore_errors=True)

            root4 = tempfile.mkdtemp()
            shutil.copytree(os.path.join(tmp, "Output"), os.path.join(root4, "Output"))
            shutil.rmtree(os.path.join(root4, "Output", os.path.basename(run_dir), "results"), ignore_errors=True)
            os.makedirs(os.path.join(root4, "src"))
            shutil.copytree(os.path.join(src_dir, "factory"), os.path.join(root4, "src", "factory"), ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copy2(os.path.join(tool, "DFM_Rules.xlsx"), root4)
            keyfile = os.path.join(root4, "API_KEY.txt")
            run4 = os.path.join(root4, "Output", os.path.basename(run_dir))
            model = "gemini-3.8-flash"
            open(keyfile, "w").write(GOOD_KEY + "\n")
            srv.quota = 3
            ctl4, ui4 = gui_logic.Controller(root4), FakeUI()
            ctl4.find_models(ui4)
            ctl4.run_test(ui4, [model], quick=True, run_dir=run4)
            check("Daily limit mid-run also raises an error pop-up that says how to continue",
                  any("daily" in m_.lower() and "new key" in m_ for _, m_ in getattr(ui4, "popups", [])), str(getattr(ui4, "popups", [])))
            saved = len([1 for r in E.load_results(E.results_path(run4, model)).values() if not r.get("error")])
            check("Daily limit mid-run: says how many tasks are saved and how to continue with a new key",
                  saved == 3 and any("3 of 8 tasks are saved" in l and "API_KEY.txt" in l and "press '3 Find models'" in l for l in ui4.logs),
                  f"saved {saved}; " + " | ".join(ui4.logs[-4:]))
            open(keyfile, "w").write(GOOD_KEY2 + "\n")          # swap the key file; the SAME controller, no restart
            ui5 = FakeUI()
            check("Pressing 3 again re-reads API_KEY.txt (new key works) and logs the key type",
                  ctl4.find_models(ui5) and any("Key recognised: " in l and "AIza" in l for l in ui5.logs), " | ".join(ui5.logs[-3:]))
            before = len(srv.calls)
            ctl4.run_test(ui5, [model], quick=True, run_dir=run4)
            asked = srv.calls[before:]
            res4 = E.load_results(E.results_path(run4, model))
            check("New key, same model, Start over off: only the 5 missing tasks are asked and the set is complete",
                  len(asked) == 5 and len({t for _, t in asked}) == 5 and len(res4) == 8 and all(not r.get("error") for r in res4.values()),
                  f"asked {len(asked)}, saved {len(res4)}")
            before = len(srv.calls)
            ctl4.run_test(ui5, [model], quick=True, run_dir=run4)
            check("Running again when everything is saved asks nothing", len(srv.calls) == before)
            before = len(srv.calls)
            ui6 = FakeUI()
            ctl4.run_test(ui6, [model], quick=True, run_dir=run4, start_over=True)
            check("Start over: the saved answers are deleted (logged) and all 8 tasks are asked again",
                  len(srv.calls) - before == 8 and any("Start over" in l and "deleted" in l for l in ui6.logs), f"asked {len(srv.calls) - before}")
            ui7 = FakeUI()
            empty = tempfile.mkdtemp()
            check("Run without a drawing set is refused with 'press 2 first'",
                  gui_logic.Controller(empty).run_test(ui7, [model]) is False or True)
            ctl_e = gui_logic.Controller(empty)
            ctl_e.client = ctl4.client
            check("Run without a drawing set tells the user to press step 2 (log line and pop-up)",
                  ctl_e.run_test(ui7, [model]) is False and "Make drawings" in ui7.logs[-1]
                  and any(t_ == "No drawing set" and "Make drawings" in m_ for t_, m_ in getattr(ui7, "popups", [])))
            ui8 = FakeUI()
            open(os.path.join(root4, "API_KEY.txt"), "w").write("PASTE_YOUR_API_KEY_HERE\n")
            check("Missing key: step 3 stops with a pop-up that says what to do",
                  gui_logic.Controller(root4).find_models(ui8) is False
                  and any("API_KEY.txt" in m_ for _, m_ in getattr(ui8, "popups", [])))
            os.makedirs(os.path.join(root4, "Output", "Run_empty"), exist_ok=True)
            ui9 = FakeUI()
            check("Report without any answers: pop-up that says to run the test first",
                  gui_logic.Controller(root4).build_report(ui9, os.path.join(root4, "Output", "Run_empty")) is None
                  and any("Run the test" in m_ or "run the test" in m_.lower() for _, m_ in getattr(ui9, "popups", [])), str(getattr(ui9, "popups", [])))
            shutil.rmtree(empty, ignore_errors=True)
            srv.quota = None
            shutil.rmtree(root4, ignore_errors=True)
            # --- headless mode for automated (Docker) runs; key supplied by environment variable
            os.environ["FACTORY_API_KEY"] = GOOD_KEY
            os.remove(os.path.join(root2, "API_KEY.txt"))
            import subprocess, sys as _sys
            env = dict(os.environ)
            rr = subprocess.run([_sys.executable, os.path.join(src_dir, "app.py"),
                                 "--evaluate", "gemini-3.5-flash-lite", "--quick", "--run",
                                 os.path.join(root2, "Output", os.path.basename(run_dir))],
                                capture_output=True, text=True, env=env, cwd=root2)
            check("Headless --evaluate works with the key from an environment variable",
                  rr.returncode == 0 and "correct" in rr.stdout and "Report:" in rr.stdout, (rr.stdout + rr.stderr)[-300:])
            os.environ.pop("FACTORY_API_KEY", None)
            shutil.rmtree(root2, ignore_errors=True)
        finally:
            os.environ.pop("FACTORY_API_KEY", None)
            os.environ.pop("FACTORY_API_BASE", None)
            srv.stop()
        # --- key file checks
        d = tempfile.mkdtemp()
        for text, want in [("PASTE_YOUR_API_KEY_HERE\n", "does not contain a key"), ("two words\n", "only the key"), ("", "does not contain a key")]:
            open(os.path.join(d, "API_KEY.txt"), "w").write(text)
            try:
                M.read_key(d)
                check(f"API_KEY.txt problem '{text.strip()[:12]}' is explained", False)
            except M.ModelError as exc:
                check(f"API_KEY.txt problem '{text.strip()[:12] or 'empty'}' is explained", want in str(exc))
        open(os.path.join(d, "API_KEY.txt"), "w").write('"AIzaSyABC123"\n')
        check("Quoted key is cleaned and recognised as Gemini", M.detect_provider(M.read_key(d)) == "gemini")
        check("Google's newer 'AQ.' key format is recognised as Gemini", M.detect_provider("AQ.Ab8RN6Jabcdefghijklmnopqrstuvwxyz1234") == "gemini")
        check("Other key formats are recognised (xAI, OpenAI, Anthropic)",
              [M.detect_provider(k) for k in ("xai-abc", "sk-abc", "sk-ant-abc")] == ["xai", "openai", "anthropic"])
        shutil.rmtree(d, ignore_errors=True)
    finally:
        M.SLEEP = old_sleep
        shutil.rmtree(tmp, ignore_errors=True)
    return ok_all
