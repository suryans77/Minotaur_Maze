# Human-only tasks

These tasks need people. None of them has been done or recorded by this
review, and none is marked complete anywhere. Each has a procedure and an
evidence checklist, so the result can be written into
[PHASE6_GATE.md](PHASE6_GATE.md) afterwards.

| Task | Depends on | Status |
|---|---|---|
| H1 classmate playtest | A3, A4, A9 (all done 2026-12-11) | **HUMAN TASK**, ready to start |
| H2 three cross-explain sessions | nothing | **HUMAN TASK** (0 of 3) |
| H3 two rehearsals without a manual fix | A1 to A10 (all done 2026-12-11) | **HUMAN TASK** (0 of 2), ready to start |
| H4 three-minute recorded demo | H3 | **NOT REQUIRED** (project owner's decision, 2026-12-14) |
| H5 commits by every member | A1 (done) | **Reported complete by the project owner** (2026-12-14); not checked by this review |
| H6 screenshots of every pipeline stage | A3, A4, A10 (all done) | **HUMAN TASK**, deferred to the report. Builds to capture: `minotaur-model` #5 (promote, SUCCESS) and #6 (blocked by the quality gate); the latest `minotaur-maze` SUCCESS |

The live system is ready for these tasks as of 2026-12-14. After a WSL or
Docker Desktop restart, run the start-up steps in
[OPERATIONS.md](OPERATIONS.md) first.

Change a status only when the evidence checklist below is complete, and
write the date and the evidence location next to it.

## H1. Independent classmate playtest (Build Plan Phase 6, Dev A)

**Why.** Every balance number so far comes from bots. Path prediction is
tuned to bots that take shortest routes (PHASE4_GATE, Phase 4c decision 2).
Only humans can tell whether 56.7 % holds for people.

**Before.**

- G1 is done: the cluster serves `model-p4c-r2` and the Phase 4c build
  (APPROVALS A3/A4).
- ELK is up (A9): human games are tagged `source: human` (FR-M-17).
- The game is reachable at `http://<laptop-ip>:8081/` on the shared network,
  or via the ngrok URL if the team agrees to expose the game.

**Procedure.**

1. Recruit at least 5 classmates **outside the team**. Note each one only
   as P1…Pn; no names are needed.
2. Each plays at least 6 games. Brief them only: arrow keys to move, Shift
   to run, reach the highlighted exit.
3. Do not coach routes. Note confusion about the UI or controls.
4. Afterwards, ask:
   - Was it winnable?
   - Did the Minotaur feel fair?
   - Did you notice it anticipating you?
5. In Kibana Gameplay, filter `source: human` for the session window.
   Export:
   - games;
   - win/loss;
   - catch rate;
   - escape-time distribution;
   - the catch heatmap.

**Evidence checklist.**

- [ ] Date, time window, number of players and games
- [ ] Human catch rate vs the bots' 56.7 %; inside 40–60 %? (report it; do
      not re-balance without a team decision)
- [ ] Kibana screenshots: Gameplay with the `source: human` filter, and the
      model dashboard's human/bot accuracy split
- [ ] The feedback notes, anonymised
- [ ] Any defects found, as issues (no fix during the session)

## H2. Cross-explain sessions (Build Plan Phase 6, everyone)

**Goal.** Each person can explain the whole system without notes (Phase 6
exit gate).

**Procedure.** Three sessions of about 30 minutes. In each, one person
explains the two layers they did **not** build:

| Session | Explains | Using |
|---|---|---|
| 1 | Dev A explains pipeline/infra and ML | [ARCHITECTURE.md](ARCHITECTURE.md) §3–4, [PHASE5_GATE.md](PHASE5_GATE.md) |
| 2 | Dev B explains game and ML | §1, §4, [PHASE4_GATE.md](PHASE4_GATE.md) Phase 4c |
| 3 | Dev C explains game and pipeline/infra | §1–3 |

The other two then ask 5 questions each from [DEMO.md](DEMO.md#viva-questions-and-answers).

**Evidence checklist (per session).**

- [ ] Date, explainer, listeners
- [ ] Questions asked; which were answered without notes
- [ ] Gaps found, and who closes each gap by when

## H3. Two full demo rehearsals (Build Plan Phase 6, everyone)

**Before.** The [live-demo checklist](DEMO.md#live-demo-checklist) is
complete.

**Procedure.**

1. Run SRS §10.3 steps 1–10 end to end, timed. Use bots in place of
   classmates if none are available; the Build Plan allows this.
2. Note every manual fix needed. A rehearsal counts only if it ran **end to
   end without a manual fix**.
3. After each rehearsal, record:
   - total time;
   - per-step time;
   - failures;
   - fixes made afterwards.

**Evidence checklist (per rehearsal).**

- [ ] Date, who ran each step
- [ ] Total time (target about 10 min); the step over its budget
- [ ] Manual fixes needed (must be none for it to count)
- [ ] Jenkins build numbers and `ops/out/` directories produced
- [ ] A short retrospective: what changes before the next run

## H4. Final recorded demo (Build Plan Phase 6 exit gate)

**Procedure.**

1. Record the [three-minute script](DEMO.md#three-minute-script-recorded-video)
   with a screen recorder at 1080p. Use real runs only. Cut idle waiting.
2. Do not stage numbers. Every value on screen comes from the live system
   or an archived build.
3. Store the video outside Git (it is large). Link it from the README.

**Evidence checklist.**

- [ ] Video file and its link
- [ ] The Jenkins builds and Kibana time range it shows
- [ ] Checked by a second team member against the script

## H5. Commit history by every member (FR-D-02, CR-01)

**Procedure.** Each member commits their own Phase 5/6 work in their own
name: see the suggested grouping in the final report. Merge by PR.

**Evidence.** GitHub Insights → Contributors for the project period.

## H6. Screenshots of every pipeline stage (Build Plan Phase 6, Dev B)

**Procedure.** After A4 (app) and A3/A10 (model), screenshot:

- the stage view;
- the Gates stage log;
- the gate verdict of the blocked build;
- the Trivy and notification artifacts.

**Evidence.** The images in a shared folder, listed in
[PHASE6_GATE.md](PHASE6_GATE.md).
