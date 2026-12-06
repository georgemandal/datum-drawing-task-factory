# Drawing Task Factory  (build 0.9.3)

Generates synthetic engineering drawings of two part families - machined PLATES and turned SHAFTS (keyways, threads, grooves, cross holes, steps, section view), in millimetre AND inch - each with a question
whose correct answer is known and independently re-checked. Built for the Innodata AI Hackathon 2026, Track 2.

## How tasks are made (and why they are valid)
Everything is created by the program, not by an AI model: the part, the drawing, the question and the answer.
Drawn to normal drafting conventions, all dimensions are printed ON the drawing. Shafts: a Ø dimension (extension lines, dimension line with arrowheads, text such as `Ø22.0 ±0.05`) on every section - inside the section where it fits, otherwise outside the profile; a full-length chain-dotted centre line; threads drawn the standard way (thin lines at the minor diameter d - 1.0825 x pitch, thick thread-end line, callout `M20 x 1.5` and its length dimensioned); keyway callouts with leaders (`KEYWAY 6.0 x 4.0 x 31.5`) and their position; and one cross-section view per keyway (A-A, B-B, ...) with a cutting-plane line on the side view and the width b and depth t. Plates: hole, slot and pocket callouts with leaders plus chain and ordinate dimensions. The ids (S1, K1, T1, G1, X1, H1, P1 ...) are printed only as small circled balloon tags beside the features, never inside a dimension text. The audit ties every callout and every balloon to its feature by the geometry of the leader tip or extension line on the sheet, and checks the centre line, the section views and the thread drawing, never trusting the generator. A callout is only accepted at a position where it overlaps no other text or line; otherwise the part is redrawn.
The AI model under test only answers. Every question can be answered from the drawing alone: for L4 the shop rules
are printed in a SHOP RULES box on the sheet, and the independent audit reads the rules back from that box.
Runs are repeatable (fixed seed) and nothing is corrected by hand.

## Run it (Windows)
Double-click **START HERE.bat**. First time only, a setup window with a progress bar installs the helper libraries
(internet needed once). Then the main window opens:
1. **Check the tool** - runs the built-in self-tests (hand-calculated cases, 249 plate + 324 shaft deliberate-error mutations, 11 hand-calculated shaft cases, model-layer checks).
2. **Make drawings** - choose a size (small 22 / standard 44 / large 88) a difficulty (standard / hard / mixed) and the part types (both / plates only / shafts only). Hard mode uses bigger plates, 7+ features, near-limit decoys and up to 3 subtle flaws. Every press creates a NEW folder in `Output/`.
3. **Find models** - reads `API_KEY.txt`, asks the service which models the key can use, pre-selects suggestions.
   Select one or more, choose Quick or Full, press **Run the test**.
4. **Show report** - `Findings_Report.html` and `Findings_Numbers.xlsx`.
5. **Copy for GitHub** - builds `For_GitHub/` with the API key removed and a sample output included.
If a window cannot open on the computer, START HERE.bat falls back to a text version automatically.
Put the key (key only) in `API_KEY.txt`. Gemini keys (AIza... or the newer AQ....) are supported; xAI / OpenAI / Anthropic keys are recognised but UNTESTED.

## Drawing set, continuing with a new key, starting over
**Drawing set chooser.** The drop-down *Drawing set* lists every `Output/Run_*` folder, newest first; the newest is chosen after step 2. Run the test, *4 Show report* and *5 GitHub copy* all use the set shown there. Buttons that cannot work yet are greyed out and the line under the model list says why (4 needs saved answers for the chosen set, 5 needs any drawing set, Run needs the model list from step 3 and a drawing set - press step 2 first if there is none, Stop only while something is running).

**Continue with a new key.** Every answer is saved the moment it arrives, per model. If a daily or quota limit stops a run, the log says how many tasks are saved. To continue: put the new key into `API_KEY.txt`, press *3 Find models* again (the key file is re-read every time, no restart needed), select the SAME model and press *Run the test* with *Start over* unticked - only the tasks that are still missing are asked.

**Start over.** Tick *Start over (ignore saved answers for the selected models)* to delete the saved answers of the selected models for the chosen drawing set and ask every task again (the window asks you to confirm; the box unticks itself afterwards). Other models' answers and the drawings are never touched.

Whenever a step fails, a pop-up window explains in plain words what failed and what to do; the same text is in the log.

## Run it without a window (judges / Docker / Linux / Mac)
```
pip install -r requirements.txt
python src/app.py --selftest                       # all checks
python src/app.py --no-open --counts 6 6 14 18 --difficulty mixed [--families plate,shaft]   # make drawings into Output/
FACTORY_API_KEY=... python src/app.py --evaluate gemini-3.8-flash --quick   # test a model, write the report
docker build -t factory . && docker run --rm factory
```

## Folder
```
START HERE.bat        double-click this
README.md             this file
API_KEY.txt           your key (key only); the GitHub copy replaces it with a placeholder
DFM_Rules.xlsx        the shop rules (edit only the yellow cells; read the first tab)
Output/               created automatically, one sub-folder per run
src/                  the program (no need to open): app.py, bootstrap.pyw, factory/
docs/                 technical explanation and validation evidence
Dockerfile, requirements.txt, .gitignore, .dockerignore   standard repository files
```
Text-only version: `python src/app.py --test-model`.

## What a run produces (in `Output/Run_<date_time>/`)
- `images/` the drawings (PNG) - `contact_sheet.jpg` one-page overview of all drawings
- `tasks.csv` / `tasks.jsonl` every question, the exact prompt, the reference answer
- `Human_Spot_Check.xlsx` sheet for an engineer to agree/disagree with a sample of answers
- `run_info.json` seed, rule-set version, audit statistics, variety counts
- `results/` each model's answers (after a model test) - `Findings_Report.html`, `Findings_Numbers.xlsx`
- `records/` what was printed on each drawing (the independent audit reads only these)

## Difficulty levels
L1 read a value - L2 count and locate - L3 check the dimensioning (missing / inconsistent) - L4 check manufacturability against the shop rules.

## How the answers are verified
1. By construction: each drawing is drawn from a part description, so the truth is known.
2. Independent audit: re-reads only what is printed on the sheet (text + shapes), adds up the chain
   dimensions, parses the sizes, measures distances numerically on sampled outlines, and re-applies the rules.
   A task is thrown away and regenerated if the audit disagrees.
3. Hand-calculated golden cases and a mutation test (`python src/app.py --selftest`).
4. Human spot-check sheet.

## Seed
`--seed N` reproduces the same drawings (default 2026).

## Refresh, start over and report history (v0.9.3)
- **Refresh** (next to Drawing set) re-reads the drawing-set folders and `DFM_Rules.xlsx` without closing the tool. It also happens automatically when you click back into the window.
- **Start over** no longer deletes anything: earlier answers move to `results\archive_<time>\`.
- Every press of 4 saves a dated copy in the drawing set's `reports\` folder (`Findings_Report_<time>.html`, `Findings_Numbers_<time>.xlsx`), so earlier reports stay for comparison. `Findings_Report.html` is always the latest.

## Pop-ups (v0.9.3)
Each step ends with a pop-up saying it is done and what to do next: 1 (checks passed), 2 (how many drawings, where), 3 (what to do with the model list), the test run / 4 (results per model) and 5 (where the GitHub copy is). Errors show a red pop-up with what to fix.
