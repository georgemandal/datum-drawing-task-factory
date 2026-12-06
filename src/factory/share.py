"""Makes a clean copy of the tool for GitHub: the API key is left out and a sample run is included."""
import os
import shutil

KEEP_TOP = ["requirements.txt", "README.md", "START HERE.bat", "DFM_Rules.xlsx", ".gitignore", "Dockerfile", ".dockerignore"]


def make_clean_copy(root, dest, latest_run=None):
    if os.path.exists(dest):
        shutil.rmtree(dest)
    os.makedirs(dest)
    for name in KEEP_TOP:
        src = os.path.join(root, name)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(dest, name))
    for folder in ("src", "docs"):
        if os.path.isdir(os.path.join(root, folder)):
            shutil.copytree(os.path.join(root, folder), os.path.join(dest, folder),
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    with open(os.path.join(dest, "API_KEY.txt"), "w", encoding="utf-8") as fh:
        fh.write("PASTE_YOUR_API_KEY_HERE\n")
    if latest_run and os.path.isdir(latest_run):
        size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(latest_run) for f in fs)
        if size < 60 * 1024 * 1024:
            shutil.copytree(latest_run, os.path.join(dest, "sample_output", os.path.basename(latest_run)))
    # safety check: no key-looking text may be copied
    bad = []
    for d, _, fs in os.walk(dest):
        for f in fs:
            if f.lower().endswith((".py", ".txt", ".md", ".bat", ".json", ".jsonl", ".csv", ".html")):
                try:
                    text = open(os.path.join(d, f), encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                import re
                if re.search(r"AIza[0-9A-Za-z_\-]{30,}|sk-ant-[0-9A-Za-z_\-]{20,}|xai-[0-9A-Za-z]{30,}|sk-[0-9A-Za-z]{40,}", text):
                    bad.append(os.path.join(d, f))
    if bad:
        shutil.rmtree(dest)
        raise RuntimeError("A file that looks like it contains an API key was found, so nothing was copied: " + ", ".join(bad))
    return dest
