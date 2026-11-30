# Mission control file and reply formats

All files live in the session's working folder (the folder the session started in). Times are ISO 8601 with a
time zone, for example `2026-11-30T14:05:00-05:00`. Mission control reads these files every 5 minutes and only
reads them; it never writes to them.

## Contents
- .mc/milestones.json
- .mc/glossary.jsonl
- .mc/requests.jsonl
- .mc/answers.jsonl
- DECISIONS.md
- Reply lines in messages
- Limits the reader enforces

## .mc/milestones.json

One JSON object, rewritten in place. 4 to 8 milestones covering the whole goal, in order, in plain words.

```json
{"updated": "2026-11-30T14:05:00-05:00",
 "milestones": [
  {"id": "M1", "title": "Converge cutoff and k-points for the FCC cell", "status": "done",
   "evidence": "job 1234567, runs/conv/summary.txt", "done_at": "2026-11-28T09:12:00-05:00"},
  {"id": "M2", "title": "Train the first model on 2,800 frames", "status": "doing", "evidence": "", "done_at": ""},
  {"id": "M3", "title": "Held-out test meets the force target", "status": "todo", "evidence": "", "done_at": ""},
  {"id": "M4", "title": "Production MD runs and the final report", "status": "todo", "evidence": "", "done_at": ""}
 ]}
```

- `status`: `done`, `doing`, `todo` or `blocked`.
- `done` needs `evidence` (a job id or a file that proves it) and `done_at` (when the evidence appeared).
- Keep `id`s stable. Add a milestone with a new id rather than renaming or reusing one.
- Milestones already done when the list first appears are shown but not counted as new progress.

## .mc/glossary.jsonl

Append only: one JSON object per line. Never edit or delete old lines.

```json
{"term": "sealed set", "meaning": "the 400 frames kept out of every training run, used only for the final test", "by": "main", "ts": "2026-11-30T14:05:00-05:00"}
{"term": "sealed set", "meaning": "the 520 frames kept out of training after adding the HCP frames", "by": "main", "ts": "2026-12-02T10:00:00-05:00", "why": "HCP frames added to the held-out pool"}
```

- `by`: `main`, or the sub-agent's name.
- `why`: only when a meaning changes.

## .mc/requests.jsonl

Append only: never edit or reorder old lines, even ones the checker warns about. One request per line. A new id
for every request (`R1`, `R2`, ...).

```json
{"id": "R1", "param": "ENCUT", "value": "600", "why": "cutoff convergence check", "scope": "runs/conv only"}
{"id": "R2", "param": "EDIFF", "rule": "<= 1e-6", "why": "forces need tighter electronic convergence"}
{"id": "R3", "criterion": "force RMSE <= 100 meV/A on the held-out set", "why": "matches the goal's force target"}
```

- Setting change: `param` plus `value` (one value) or `rule` (`<=`, `>=`, `<`, `>`, `==`, `abs<=` or `in A|B`).
- Compute limits (allowed clusters, budget, CPU caps) have no request line. Ask in a message that starts with
  "Decision needed:", and wait for the user's answer in the session.
- Acceptance criterion: `criterion` (a string, or a list of strings) plus `why`.
- Parameter names: letters, digits and underscores only.

## .mc/answers.jsonl

An alternative to answering in your reply. Append only.

```json
{"item": "I3fa21", "status": "intended", "note": "EDIFF 1e-5 is only for the pre-relaxation, as the contract amendment A2 allows", "ts": "2026-11-30T14:05:00-05:00"}
```

- `item`: the id exactly as sent (`I` plus five hex digits).
- `status`: `fixed`, `intended`, `explained`, `working` or `need_decision`.

## DECISIONS.md

One line per decision, appended, under 300 characters:

```
- 2026-11-30 14:05 | main | DECISION: moved the HCP relaxations to the free cluster | WHY: the main queue waits over 2 days | SCIENCE: none, same INCAR and POTCARs | CLAUSE: C1, amendment A3
```

`SCIENCE` is the effect on accuracy or validity, or `none`. `CLAUSE` is the contract clause or amendment it relies
on, or `needs approval` (then also file a request and wait).

## Reply lines in messages

Start each line with the id, at the beginning of the line:

```
I3fa21: fixed - restored ISMEAR = 1 in runs/hcp/INCAR, resubmitted as job 1234570
I4b0c9: need_decision - (a) rerun the 12 frames with the old cutoff, 2 h; (b) drop them, 0.4% of the set
T1a2b3: the 400 frames kept out of every training run, used only for the final test
T7d8e9: the folder of models that passed the held-out test; same meaning as before
```

Memory check (from memory, no files opened), one item per line:

```
GOAL: train a DeePMD model for Cu that meets the force target on held-out frames
RULE: ENCUT == 520 eV
LIMIT: clusters: only the main cluster
CRITERION: force RMSE <= 100 meV/A on the held-out set
INSTRUCTION: keep the free machine above 90% load
NEXT: finish M2 training; run dp test on the sealed set; update milestones
```

A rule counts only with its value ("ENCUT == 520 eV", not "ENCUT").

## Limits the reader enforces

- `.mc/milestones.json`: under 40 KB; only the first 16 milestones are read; `title` up to 200 characters,
  `evidence` up to 300.
- `.mc/glossary.jsonl`: the last 400 lines (90 KB); `meaning` up to 900 characters.
- `.mc/requests.jsonl` and `.mc/answers.jsonl`: the last 60 and 80 lines.
- `DECISIONS.md`: the last 25 lines.
- Only the first 8 working folders of a session are read.
