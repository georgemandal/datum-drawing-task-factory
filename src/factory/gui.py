"""The window (tkinter, ships with Python). All real work is in gui_logic.Controller."""
import os
import queue
import threading
import traceback
import tkinter as tk
from tkinter import messagebox, ttk

from . import rules as _rules
from . import gui_logic
from .gui_logic import Controller

NAVY, BG = "#1F3864", "#F4F6FA"


class _QueueUI:
    """Lets the worker thread talk to the window safely: it only puts messages on a queue."""
    def __init__(self, q):
        self.q = q
        self.opened = None

    def log(self, t):
        self.q.put(("log", t))

    def progress(self, frac, text):
        self.q.put(("progress", frac, text))

    def models(self, available, sugg):
        self.q.put(("models", available, sugg))

    def error_popup(self, title, msg):
        self.q.put(("error", title, msg))

    def info_popup(self, title, msg):
        self.q.put(("info", title, msg))


class App:
    def __init__(self, root_dir):
        self.dir = root_dir
        self.ctl = Controller(root_dir)
        self.q = queue.Queue()
        self.ui = _QueueUI(self.q)
        self.busy = False
        self.models_listed = False
        self._runs_before = None
        self.wrappers = []          # labels whose wrap width follows the window width
        self.win = tk.Tk()
        self.win.title("Drawing Task Factory")
        self.win.geometry("1040x800")
        self.win.minsize(980, 700)
        self.win.configure(bg=BG)
        self._build()
        self.win.bind("<Configure>", self._on_resize)
        self.win.bind("<FocusIn>", lambda e: self._refresh_all() if e.widget is self.win else None)
        self._refresh_runs(select_newest=True)
        self._refresh_states()
        self.win.after(100, self._poll)

    def _wrap(self, label, margin=40):
        self.wrappers.append((label, margin))
        return label

    def _on_resize(self, event):
        if event.widget is self.win:
            for lab, margin in self.wrappers:
                lab.configure(wraplength=max(260, event.width - margin))

    def _build(self):
        w = self.win
        head = tk.Frame(w, bg=NAVY)
        head.pack(fill="x")
        tk.Label(head, text="Drawing Task Factory", fg="white", bg=NAVY, font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=16, pady=(10, 0))
        self._wrap(tk.Label(head, text="Makes engineering drawings with known-correct answers, then tests how well an AI model reads them.",
                            fg="#D6DEF0", bg=NAVY, font=("Segoe UI", 10), justify="left", anchor="w"), 32).pack(fill="x", padx=16, pady=(0, 10))
        self.banner = self._wrap(tk.Label(w, text="", font=("Segoe UI", 10, "bold"), anchor="w", justify="left", padx=16, pady=6), 32)
        self.banner.pack(fill="x")
        self._rules_banner()
        # the five main buttons: one grid row, equal weights, short labels
        bar = tk.Frame(w, bg=BG)
        bar.pack(fill="x", padx=16, pady=(10, 4))
        self.buttons = {}
        for i, (key, label, fn) in enumerate([
                ("check", "1  Check", self._check), ("make", "2  Make drawings", self._make),
                ("find", "3  Find models", self._find), ("report", "4  Show report", self._report),
                ("github", "5  GitHub copy", self._clean)]):
            b = ttk.Button(bar, text=label, command=fn)
            b.grid(row=0, column=i, padx=4, sticky="ew")
            bar.columnconfigure(i, weight=1, uniform="mainbtn")
            self.buttons[key] = b
        # options for step 2 (a wrapped hint sits on its own line below)
        opt = tk.Frame(w, bg=BG)
        opt.pack(fill="x", padx=16)
        tk.Label(opt, text="Size:", bg=BG).pack(side="left")
        self.size = tk.StringVar(value="standard")
        ttk.Combobox(opt, textvariable=self.size, values=["small", "standard", "large"], width=9, state="readonly").pack(side="left", padx=(4, 14))
        tk.Label(opt, text="Difficulty:", bg=BG).pack(side="left")
        self.diff = tk.StringVar(value="mixed")
        ttk.Combobox(opt, textvariable=self.diff, values=["standard", "hard", "mixed"], width=9, state="readonly").pack(side="left", padx=(4, 14))
        tk.Label(opt, text="Part types:", bg=BG).pack(side="left")
        self.fam = tk.StringVar(value="both")
        ttk.Combobox(opt, textvariable=self.fam, values=["both", "plates only", "shafts only"], width=11, state="readonly").pack(side="left", padx=4)
        self._wrap(tk.Label(w, text="Used by step 2: small = 22, standard = 44, large = 88 drawings. Every press of step 2 makes a NEW drawing set folder.",
                            bg=BG, fg="#555555", anchor="w", justify="left"), 32).pack(fill="x", padx=16, pady=(2, 0))
        # which drawing set steps 3, 4, 5 and Run use
        setrow = tk.Frame(w, bg=BG)
        setrow.pack(fill="x", padx=16, pady=(6, 0))
        tk.Label(setrow, text="Drawing set:", bg=BG, font=("Segoe UI", 9, "bold")).pack(side="left")
        self.setvar = tk.StringVar(value="")
        self.setbox = ttk.Combobox(setrow, textvariable=self.setvar, values=[], width=30, state="readonly")
        self.setbox.pack(side="left", padx=(6, 6))
        self.setbox.bind("<<ComboboxSelected>>", lambda e: self._refresh_states())
        ttk.Button(setrow, text="Refresh", width=8, command=self._refresh_all).pack(side="left", padx=(0, 6))
        tk.Label(setrow, text="(re-reads drawing sets and DFM_Rules.xlsx)", bg=BG, fg="#555555").pack(side="left")
        # models + the test panel. The panel is packed FIRST on the right, so it can never be pushed off screen.
        mid = tk.Frame(w, bg=BG)
        mid.pack(fill="both", expand=True, padx=16, pady=(6, 0))
        side = tk.Frame(mid, bg=BG, width=250)
        side.pack(side="right", fill="y", padx=(10, 0))
        left = tk.Frame(mid, bg=BG)
        left.pack(side="left", fill="both", expand=True)
        tk.Label(left, text="Models (step 3 fills this list; select one or more):", bg=BG, font=("Segoe UI", 9, "bold")).pack(anchor="w")
        row = tk.Frame(left, bg=BG)
        row.pack(fill="both", expand=True)
        self.lb = tk.Listbox(row, selectmode="extended", height=6, exportselection=False)
        sb = ttk.Scrollbar(row, command=self.lb.yview)
        self.lb.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.lb.pack(side="left", fill="both", expand=True)
        self.mode = tk.StringVar(value="quick")
        ttk.Radiobutton(side, text="Quick test (8 drawings)", variable=self.mode, value="quick").pack(anchor="w")
        ttk.Radiobutton(side, text="Full set", variable=self.mode, value="full").pack(anchor="w")
        self.startover = tk.BooleanVar(value=False)
        so = tk.Checkbutton(side, text="Start over (ignore saved answers for the selected models)", variable=self.startover, bg=BG,
                            anchor="w", justify="left", wraplength=230)
        so.pack(fill="x", pady=(6, 0))
        self.run_btn = ttk.Button(side, text="Run the test", command=self._run)
        self.run_btn.pack(fill="x", pady=(8, 2))
        self.stop_btn = ttk.Button(side, text="Stop", command=self._stop)
        self.stop_btn.pack(fill="x")
        self.why = tk.StringVar(value="")
        self._wrap(tk.Label(w, textvariable=self.why, bg=BG, fg="#8A5A00", anchor="w", justify="left", font=("Segoe UI", 9)), 32).pack(fill="x", padx=16, pady=(4, 0))
        self.status = tk.StringVar(value="Ready. Start with step 1.")
        self._wrap(tk.Label(w, textvariable=self.status, bg=BG, anchor="w", justify="left", font=("Segoe UI", 10)), 32).pack(fill="x", padx=16, pady=(4, 0))
        self.pb = ttk.Progressbar(w, mode="determinate", maximum=100)
        self.pb.pack(fill="x", padx=16, pady=4)
        self.log = tk.Text(w, height=10, wrap="word", font=("Consolas", 9), state="disabled")
        self.log.pack(fill="both", expand=True, padx=16, pady=(4, 16))

    # ---- drawing-set chooser and button states
    def _chosen_run(self):
        return gui_logic.run_path(self.dir, self.setvar.get())

    def _refresh_runs(self, select_newest=False, before=None):
        names = gui_logic.list_runs(self.dir)
        self.setbox.configure(values=names)
        cur = self.setvar.get()
        new = [n for n in names if before is not None and n not in before]
        if new:
            self.setvar.set(new[0])
        elif select_newest or cur not in names:
            self.setvar.set(names[0] if names else "")

    def _refresh_all(self, event=None):
        if getattr(self, "busy", False):
            return
        try:
            self._rules_banner()
            self._noticed = False
            self._refresh_runs()
            self._refresh_states()
        except Exception as exc:
            messagebox.showerror("Refresh failed", str(exc))

    def _refresh_states(self):
        st = gui_logic.button_states(self.dir, self._chosen_run(), self.models_listed, self.busy)
        for key, b in self.buttons.items():
            b.state(["!disabled"] if st[key] else ["disabled"])
        self.run_btn.state(["!disabled"] if st["run"] else ["disabled"])
        self.stop_btn.state(["!disabled"] if st["stop"] else ["disabled"])
        why = [] if self.busy else gui_logic.disabled_reasons(self.dir, self._chosen_run(), self.models_listed)
        self.why.set("Dormant buttons: " + "; ".join(why) if why else "")

    def _rules_banner(self):
        try:
            rs = _rules.load_rules(self.dir)
        except Exception as exc:
            self.banner.configure(text="RULES FILE PROBLEM: " + str(exc), bg="#F8D7DA", fg="#721C24")
            self.draft = False
            return
        self.draft = rs.has_draft
        if rs.has_draft:
            self.banner.configure(bg="#FFE8B3", fg="#6B4500", text=(
                "SHOP RULES = DRAFT ASSUMPTIONS. The limits in DFM_Rules.xlsx are not yet approved by an engineer. "
                "Drawings and reports made now are for demonstration only."))
        else:
            self.banner.configure(bg="#D4EDDA", fg="#155724", text="Shop rules: all APPROVED (see DFM_Rules.xlsx).")

    def _draft_notice(self):
        """One pop-up per session, shown before the first piece of work, when any rule is still Draft."""
        if getattr(self, "draft", False) and not getattr(self, "_noticed", False):
            self._noticed = True
            return messagebox.askokcancel(
                "Shop rules are NOT approved",
                "The shop rules (DFM_Rules.xlsx) are currently DRAFT ASSUMPTIONS.\n\n"
                "They have not been reviewed or signed off by an engineer, so every 'correct answer' about "
                "manufacturability depends on them. This is fine for demonstrating the concept, but do not use "
                "the results for real manufacturing decisions.\n\n"
                "To approve a rule: open DFM_Rules.xlsx, review the limit and set its Status to Approved.\n\n"
                "Continue?")
        return True

    # ---- plumbing
    def _write(self, t):
        self.log.configure(state="normal")
        self.log.insert("end", t + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _poll(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == "log":
                    self._write(m[1])
                elif m[0] == "progress":
                    if m[1] is None:
                        self.pb.configure(mode="indeterminate")
                        self.pb.start(12)
                    else:
                        self.pb.stop()
                        self.pb.configure(mode="determinate", value=m[1] * 100)
                    self.status.set(m[2])
                elif m[0] == "error":
                    messagebox.showerror(m[1], m[2])
                elif m[0] == "info":
                    messagebox.showinfo(m[1], m[2])
                elif m[0] == "models":
                    self.models_listed = bool(m[1])
                    self._refresh_states()
                    self.lb.delete(0, "end")
                    for i, mod in enumerate(m[1]):
                        self.lb.insert("end", mod["id"])
                        if mod["id"] in m[2]:
                            self.lb.selection_set(i)
                elif m[0] == "finished":
                    self.busy = False
                    self.pb.stop()
                    self._refresh_runs(before=self._runs_before)
                    self.startover.set(False)
                    self._refresh_states()
                    if self.ui.opened:
                        self._open(self.ui.opened)
                        self.ui.opened = None
        except queue.Empty:
            pass
        self.win.after(100, self._poll)

    def _open(self, path):
        try:
            os.startfile(path)
        except Exception:
            pass

    def _start(self, fn, *args, **kw):
        if self.busy:
            return
        if not self._draft_notice():
            self._noticed = False
            return
        self.busy = True
        self._runs_before = gui_logic.list_runs(self.dir)
        self._refresh_states()

        def work():
            try:
                fn(self.ui, *args, **kw)
            except Exception:
                tb = traceback.format_exc()
                self.q.put(("log", "Something went wrong. Please send this text to the tool maintainer:\n" + tb))
                self.q.put(("error", "Something went wrong",
                            "The step stopped because of an unexpected error:\n\n" + tb.strip().splitlines()[-1]
                            + "\n\nThe full text is in the log at the bottom of the window. Please send it to the tool maintainer."))
                self.q.put(("progress", 0.0, "Error"))
            self.q.put(("finished",))
        threading.Thread(target=work, daemon=True).start()

    def _check(self):
        self._start(self.ctl.check_setup)

    def _make(self):
        fam = {"both": ("plate", "shaft"), "plates only": ("plate",), "shafts only": ("shaft",)}[self.fam.get()]
        self._start(self.ctl.make_drawings, self.size.get(), self.diff.get(), None, 2026, fam)

    def _find(self):
        self._start(self.ctl.find_models)

    def _report(self):
        self._start(self.ctl.build_report, run_dir=self._chosen_run())

    def _clean(self):
        self._start(self.ctl.clean_copy, run_dir=self._chosen_run())

    def _run(self):
        chosen = [self.lb.get(i) for i in self.lb.curselection()]
        if not chosen:
            messagebox.showinfo("Pick a model", "Press '3 Find models' first, then select one or more models in the list.")
            return
        if self.startover.get() and not messagebox.askyesno(
                "Start over?", "This DELETES the saved answers of the selected model(s) for the drawing set '" + self.setvar.get()
                + "' and asks every task again.\n\nTo carry on where it stopped, answer No and untick 'Start over'.\n\nDelete and start over?"):
            return
        self._start(self.ctl.run_test, chosen, self.mode.get() == "quick", run_dir=self._chosen_run(), start_over=self.startover.get())

    def _stop(self):
        self.ctl.stop = True

    def run(self):
        self.win.mainloop()


def main(root_dir):
    App(root_dir).run()
