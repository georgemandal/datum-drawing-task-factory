"""First-run setup + launcher. Double-clicked through START HERE.bat.

Uses only what ships with Python. If the libraries are missing it shows a progress bar while it installs
them (needs internet, first run only). Then it opens the main window.
"""
import os
import subprocess
import sys

SRC = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SRC)          # the tool folder: holds API_KEY.txt, DFM_Rules.xlsx and Output/
sys.path.insert(0, SRC)
PACKAGES = [("matplotlib", "matplotlib"), ("numpy", "numpy"), ("openpyxl", "openpyxl"), ("PIL", "Pillow")]


def missing():
    out = []
    for mod, pkg in PACKAGES:
        try:
            __import__(mod)
        except Exception:
            out.append(pkg)
    return out


def setup_window(todo):
    import threading
    import tkinter as tk
    from tkinter import ttk
    win = tk.Tk()
    win.title("Drawing Task Factory - first-time setup")
    win.geometry("520x210")
    win.configure(bg="#F4F6FA")
    tk.Label(win, text="First-time setup", font=("Segoe UI", 16, "bold"), bg="#F4F6FA", fg="#1F3864").pack(pady=(16, 0))
    tk.Label(win, text="Installing the helper libraries. This happens once and needs internet.",
             bg="#F4F6FA").pack()
    msg = tk.StringVar(value="Starting ...")
    tk.Label(win, textvariable=msg, bg="#F4F6FA").pack(pady=(14, 4))
    pb = ttk.Progressbar(win, length=440, maximum=len(todo))
    pb.pack()
    state = {"done": False, "error": None, "i": 0, "name": todo[0]}

    def work():
        for i, pkg in enumerate(todo):
            state["i"], state["name"] = i, pkg
            r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", pkg],
                               capture_output=True, text=True)
            if r.returncode != 0:
                state["error"] = f"Could not install {pkg}.\n{(r.stderr or r.stdout)[-400:]}"
                break
        else:
            state["i"] = len(todo)
        state["done"] = True

    def tick():
        pb.configure(value=state["i"])
        msg.set(f"Installing {state['name']}  ({min(state['i'] + 1, len(todo))} of {len(todo)})")
        if state["done"]:
            win.destroy()
        else:
            win.after(200, tick)
    threading.Thread(target=work, daemon=True).start()
    tick()
    win.mainloop()
    return state["error"]


def show_error(text):
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("Drawing Task Factory", text)
    except Exception:
        print(text)


def main():
    try:
        import tkinter  # noqa: F401
    except Exception:
        # no window toolkit: use the text version
        import runpy
        sys.argv = [os.path.join(SRC, "app.py")]
        runpy.run_path(os.path.join(SRC, "app.py"), run_name="__main__")
        return
    todo = missing()
    if todo:
        err = setup_window(todo)
        if err or missing():
            show_error(err or "Setup did not finish. Please check the internet connection and try again.")
            return
    try:
        from factory import gui
        gui.main(ROOT)
    except Exception:
        import traceback
        show_error("Something went wrong:\n\n" + traceback.format_exc()[-1200:])


if __name__ == "__main__":
    main()
