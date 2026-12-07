# viewer

A placeholder replay viewer for Siege trajectories (PRD Phase 4).

Open `index.html` in a browser, choose a trajectory JSONL file, and the timeline is shown as a
table: the header line, one row per event, then the final score line. It runs offline, loads no
external scripts, and sends nothing anywhere. Trajectory data is inserted with `textContent`
only.

Rows are colour-coded by actor: `agent`, `attacker`, `env`, `verifier`.

The file format is described in `docs/task-format.md` and is subject to change in Phase 0.
This is a stub: no search, filtering or diffing.
