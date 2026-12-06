# Drawing Task Factory - Technical Explanation

Team **Datum** (George Pritish Mandal, Harshita Chaudhary, Seena John) - Innodata AI Hackathon 2026, Track 2: Visual Task Factory.

## 1. Problem and image family
Multimodal AI models can describe pictures, but how accurately do they understand what they see? We chose **engineering drawings of machined parts** as the image family. This is a real-world need: customers' drawings must be checked for missing dimensions and for manufacturability before CNC work starts.

## 2. What the pipeline does
For every task the program (not an AI model) creates, in this order:
1. **A part** from exact numbers: a flat plate (holes, slots, pockets) or a turned shaft (stepped diameters, keyways, threads, grooves, cross holes, chamfers), in millimetres or inches.
2. **A drawing** (A3 sheet): views, dimension lines, callouts with leaders, hidden lines, centre lines, keyway cross-sections, thread representation, title block. For manufacturability tasks the shop rules are printed in a SHOP RULES box on the sheet, so the question and the answer can both be found on the image.
3. **A question** with a **reference answer** that is known by construction.
4. **An independent audit**: a separate program re-reads *only the finished drawing record* (printed texts and drawn shapes), rebuilds positions from the dimension chain, measures distances numerically, re-applies the rules and re-derives the answer. If it disagrees with the generator, the task is thrown away and regenerated. Disagreements are counted in `run_info.json`.
5. **Evaluation**: the drawings are sent to a multimodal model; replies are graded automatically (numbers within a unit-aware tolerance, exact ids and counts, exact sets of flaws with precision and recall); a findings report (HTML and Excel) shows where the model succeeds and fails by level, flaw type, part family, units and difficulty.

Nothing is hard-coded: runs are seeded and repeatable, and no output is corrected by hand.

## 3. Task levels
| Level | What the model must do | Example |
|---|---|---|
| L1 Read | Read a printed value | "What is the diameter of hole H3?" |
| L2 Count and locate | Count or locate features | "Which feature is closest to the left edge?" |
| L3 Dimension check | Find missing or inconsistent dimensions | Missing hole size; length chain that does not add up to the overall length |
| L4 Manufacturability | Check the part against shop rules printed on the sheet | Hole too close to an edge; keyway ending too close to a shoulder |

## 4. Task variation strategy
- Two part families (plates, turned shafts) with different geometry, views and rules.
- Millimetre and inch drawings (rules stay in mm and the question says so).
- 15 shop rules and 2 dimensioning checks (17 issue types); 0 to 3 flaws per part.
- Obvious and subtle flaws; clean parts with near-limit "decoy" features that must NOT be flagged.
- Standard and hard difficulty (bigger parts, 7+ features, up to 3 subtle flaws, more decoys).
- Randomised sizes, positions, feature mixes, part names, materials and processes.

## 5. Validation evidence
- **Construction truth plus independent audit**: 0 audit rejections in five seeded mixed runs of 44 tasks each (run time 15-67 s per run).
- **Hand-calculated golden cases**: 9 plate cases and 11 shaft cases (mm and inch), each checked against hand arithmetic.
- **Mutation testing**: deliberately damaged drawings (dropped dimension, changed diameter, shifted chain, shrunken runout, thickened cross hole, changed printed rule, ...). The audit caught **249 of 249 plate mutations and 324 of 324 shaft mutations**.
- **Model-layer tests against a simulated service**: bad key, retries, daily limit, resume, chatty or fenced replies, report numbers.
- **Human spot-check**: `Human_Spot_Check.xlsx` (question, tool answer, rule arithmetic, Agree/Disagree/Unsure) filled in by a team member.
- Run everything with `python src/app.py --selftest` (no internet or API key needed).
- **Manual fixes**: none.

## 6. Model choices and findings
Models evaluated (declared): Google Gemini - gemini-3.5-flash-lite (all 22 tasks), gemini-4-hydrogen (19 of 22 tasks; its daily limit stopped the last 3 L4 tasks) and gemini-3.8-flash (2 of 22, excluded from comparison because its daily limit and slow replies stopped it). Any other model can be tested by placing its API key in `API_KEY.txt`; xAI, OpenAI and Anthropic keys are recognised but **untested**.

Result on one 22-drawing set (seed 2026, all 22 reference answers confirmed by the independent audit). On the 19 tasks both models answered:
| Level | gemini-3.5-flash-lite | gemini-4-hydrogen |
|---|---|---|
| L1 Read (3) | 67% | 100% |
| L2 Count and locate (3) | 100% | 100% |
| L3 Dimension check (6) | 33% | 100% |
| L4 Manufacturability (7) | 14% | 71% |
| All 19 | 42% (8/19) | 89% (17/19) |

flash-lite on all 22 tasks: 45% (10/22); it found 0 of 3 missing dimensions and solved 0 of 4 parts with several subtle flaws. hydrogen's weakest class was subtle parts with two or more flaws (2 of 4). Both models read and count well; the stronger model also handles dimension checks, and shop-rule checking with several flaws is where both fail. This is a small sample (22 tasks), so the numbers show a pattern, not a precise ranking.

## 7. Core assumptions
- Drawings are simplified but follow standard conventions (diameter dimensions, centre lines, sections, thread representation, first-angle note).
- **Shop-rule limits in `DFM_Rules.xlsx` are DRAFT working assumptions**, not approved by a shop engineer. A banner and a pop-up say so at every run; each rule has a Status column.
- For L3 and L4 the answer is derived from what is printed and drawn on the sheet (it is not written on it as a single value).

## 8. Reused components and tools declared
- Python libraries: matplotlib, NumPy, openpyxl, Pillow; tkinter (window); standard-library urllib for model APIs. No code from other repositories.
- **Claude (Anthropic) was used as a coding and documentation assistant** under the team's direction.
- Images are generated by code, not by AI image models.

## 9. Limitations and roadmap
Plates and shafts only; no assemblies, 3D views, GD&T symbols or tolerance stack-ups. Non-Gemini providers untested. The window was tested on Windows only by the team. Roadmap: more part families (brackets, flanges, gear blanks), threaded holes and sections on plates, assemblies, a standalone executable, shop-engineer approval of the rules.
