# Project plan

The shared memory for this project: what is done, what is next, and what was decided. Read **Now** at the start of a session and update this file before ending one.

## Now

- **Current step:** 2, Monitoring and health checker
- **Next task:** 2.3 ([#11](https://github.com/ThePlator/break-my-server/issues/11))
- **In progress:** nothing
- **Blocked:** nothing

## How to use this file

1. Pick the first unticked task whose dependencies are ticked. Its GitHub issue has the full “done when” list.
2. Put it under **In progress** above.
3. Work on a branch named `<task id>-<short name>`, for example `1.2-shop-database`. Put `Closes #<issue>` in the pull request.
4. When every “done when” item is true, tick the task here in the same pull request and update **Now**.
5. Add a line to **Decisions** for any choice a later session needs to know, and to **Log** for what was finished.
6. Do not start a step until the check of the step before it passes.

If a task turns out to be wrong or missing, change it here and in its issue together.

**Who:** `main` means the main session writes it. `implementer` means it can be handed over with a clear brief. See `CLAUDE.md`.

## Tasks

### Step 1: Shop and disasters

**Check:** All three disasters can be caused and fixed by hand, and you can explain why each fix works.

| Done | Task | Issue | Who | Needs |
| --- | --- | --- | --- | --- |
| [x] | 1.1 Set up the repository and tooling | [#1](https://github.com/ThePlator/break-my-server/issues/1) | implementer | none |
| [x] | 1.2 Create the shop database and seed data | [#2](https://github.com/ThePlator/break-my-server/issues/2) | implementer | 1.1 |
| [x] | 1.3 Build shop API v1 | [#3](https://github.com/ThePlator/break-my-server/issues/3) | implementer | 1.2 |
| [x] | 1.4 Add the memory leak and shop API v2 | [#4](https://github.com/ThePlator/break-my-server/issues/4) | implementer | 1.3 |
| [x] | 1.5 Build the shop website | [#5](https://github.com/ThePlator/break-my-server/issues/5) | implementer | 1.3 |
| [x] | 1.6 Write the sandbox Compose template | [#6](https://github.com/ThePlator/break-my-server/issues/6) | implementer | 1.4, 1.5 |
| [x] | 1.7 Write inject and reset commands for each disaster | [#7](https://github.com/ThePlator/break-my-server/issues/7) | implementer | 1.6 |
| [x] | 1.8 Fix every disaster by hand and measure memory | [#8](https://github.com/ThePlator/break-my-server/issues/8) | main | 1.7 |

### Step 2: Monitoring and health checker

**Check:** The cause of each disaster can be found from the data alone.

| Done | Task | Issue | Who | Needs |
| --- | --- | --- | --- | --- |
| [x] | 2.1 Build the health checker | [#9](https://github.com/ThePlator/break-my-server/issues/9) | implementer | 1.8 |
| [x] | 2.2 Set up Prometheus, Loki and Alloy | [#10](https://github.com/ThePlator/break-my-server/issues/10) | implementer | 1.8 |
| [ ] | 2.3 Tune the leak and prove the evidence is enough | [#11](https://github.com/ThePlator/break-my-server/issues/11) | main | 2.1, 2.2 |

### Step 3: Agent in the terminal

**Check:** The agent repairs each disaster at least once without being told the cause.

| Done | Task | Issue | Who | Needs |
| --- | --- | --- | --- | --- |
| [ ] | 3.1 Create the platform database | [#12](https://github.com/ThePlator/break-my-server/issues/12) | main | 2.3 |
| [ ] | 3.2 Add shared settings and message types | [#13](https://github.com/ThePlator/break-my-server/issues/13) | implementer | 1.1 |
| [ ] | 3.3 Build the gateway's read tools and token checks | [#14](https://github.com/ThePlator/break-my-server/issues/14) | main | 3.1, 3.2 |
| [ ] | 3.4 Lock down Docker access with the socket proxy | [#15](https://github.com/ThePlator/break-my-server/issues/15) | main | 1.6 |
| [ ] | 3.5 Run gateway actions exactly once | [#16](https://github.com/ThePlator/break-my-server/issues/16) | main | 3.3, 3.4 |
| [ ] | 3.6 Write the agent's tools, prompt and diagnosis checks | [#17](https://github.com/ThePlator/break-my-server/issues/17) | main | 3.2 |
| [ ] | 3.7 Run the repair loop in the terminal | [#18](https://github.com/ThePlator/break-my-server/issues/18) | main | 3.5, 3.6 |

### Step 4: Test set

**Check:** One command prints the results table.

| Done | Task | Issue | Who | Needs |
| --- | --- | --- | --- | --- |
| [ ] | 4.1 Build the evaluation command and comparison agents | [#19](https://github.com/ThePlator/break-my-server/issues/19) | implementer | 3.7 |
| [ ] | 4.2 Run the full test set and choose a model | [#20](https://github.com/ThePlator/break-my-server/issues/20) | main | 4.1 |

### Step 5: Kill the agent

**Check:** Killing the agent at any step never runs a fix twice.

| Done | Task | Issue | Who | Needs |
| --- | --- | --- | --- | --- |
| [ ] | 5.1 Move the whole run into a Temporal workflow | [#21](https://github.com/ThePlator/break-my-server/issues/21) | main | 4.2 |
| [ ] | 5.2 Move the agent loop into its own workflow | [#22](https://github.com/ThePlator/break-my-server/issues/22) | main | 5.1 |
| [ ] | 5.3 Kill and restart the agent | [#23](https://github.com/ThePlator/break-my-server/issues/23) | main | 5.2 |
| [ ] | 5.4 Run the kill test suite | [#24](https://github.com/ThePlator/break-my-server/issues/24) | implementer | 5.3 |

### Step 6: Public website

**Check:** Three friends use it at once without help.

| Done | Task | Issue | Who | Needs |
| --- | --- | --- | --- | --- |
| [ ] | 6.1 Build the sandbox manager | [#25](https://github.com/ThePlator/break-my-server/issues/25) | main | 5.4 |
| [ ] | 6.2 Build run creation, queue, limits and budget | [#26](https://github.com/ThePlator/break-my-server/issues/26) | main | 6.1 |
| [ ] | 6.3 Add live events, the kill button route and the shop proxy | [#27](https://github.com/ThePlator/break-my-server/issues/27) | main | 6.2 |
| [ ] | 6.4 Build the run page | [#28](https://github.com/ThePlator/break-my-server/issues/28) | implementer | 6.3 |
| [ ] | 6.5 Build the scoreboard and replays | [#29](https://github.com/ThePlator/break-my-server/issues/29) | implementer | 6.4 |
| [ ] | 6.6 Deploy the platform to a server | [#30](https://github.com/ThePlator/break-my-server/issues/30) | main | 6.3 |
| [ ] | 6.7 Test isolation and run a three-person trial | [#31](https://github.com/ThePlator/break-my-server/issues/31) | main | 6.5, 6.6 |

### Step 7: Launch

**Check:** The link works on a phone and a stranger understands it in 10 seconds.

| Done | Task | Issue | Who | Needs |
| --- | --- | --- | --- | --- |
| [ ] | 7.1 Automate releases and backups | [#32](https://github.com/ThePlator/break-my-server/issues/32) | implementer | 6.6 |
| [ ] | 7.2 Add dashboards and alerts | [#33](https://github.com/ThePlator/break-my-server/issues/33) | implementer | 6.6 |
| [ ] | 7.3 Launch | [#34](https://github.com/ThePlator/break-my-server/issues/34) | main | 6.7, 7.1, 7.2 |

## Decisions

| Date | Decision | Why |
| --- | --- | --- |
| 2026-12-26 | The shop API reports its own memory; there is no cAdvisor | One number does not justify a tool that can read the whole host |
| 2026-12-26 | Error rate and response time are given per route | A checkout that always fails is only 2% of all requests |
| 2026-12-26 | Injector and checker logs never get the `sandbox` label | The agent may search everything that has it |
| 2026-12-24 | Health decisions use the time of each test order, not the clock | A dead health checker must never count as a failed repair |
| 2026-12-24 | The health checker is a command for now, and becomes a service with the control API | Nothing exists yet that would call the service |
| 2026-12-24 | Shop traffic comes from the health checker, not the injector | It then runs in every run, before anything breaks |
| 2026-12-22 | The LLD wins where it differs from the HLD | Working out the details exposed 11 problems, listed in LLD section 1 |
| 2026-12-22 | A small sandbox manager is the only service that can create containers | The gateway and injector must not be able to |
| 2026-12-22 | One fix attempt is one diagnosis with up to two actions | The memory leak needs two |
| 2026-12-22 | Python 3.14, with `uv.lock` committed and CI actions pinned to exact commits | Every machine and CI run uses the same versions |
| 2026-12-22 | Folders are created by the task that first needs them | Git does not keep empty folders |
| 2026-12-22 | The shop website is a static page served by nginx, not Next.js | It is one page, and nginx needs far less than the 128 MB cap |
| 2026-12-22 | Product drawings belong to the website, keyed by seed product ID | The shop API and database stay as they are, so the disasters do not change |
| 2026-12-22 | One codebase builds both shop API versions | They differ in one statement, and two copies would drift apart |
| 2026-12-23 | At most 4 sandboxes on an 8 GB server | 4 fit even at their caps; the platform is not measured yet |
| 2026-12-23 | Docker checks container health every 15 s after startup, not every 2 s | The checks used a third of a CPU core per idle shop |
| 2026-12-23 | Turning the leak flag off without a restart counts as a fix | It passes verification, so the outcome is what is judged |
| 2026-12-23 | Disasters run from a container on the sandbox network, one per sandbox | The network is sealed, and something must stay alive to hold the lock |
| 2026-12-23 | One reset for every disaster | It works whatever the agent has already repaired |
| 2026-12-23 | Sandbox networks are `isolated` as well as `internal` | `internal` alone let a container reach services on the host |
| 2026-12-23 | The sandbox template has no agent container until step 5 | Its image does not exist yet, and Compose would fail to create it |
| 2026-12-22 | The disaster never enters workflow history | Agent workers can reach Temporal |

## Still to decide

| Question | Settled by task |
| --- | --- |
| Can the server run more than 4 sandboxes? | 6.6 |
| Leak size per cart | 2.3 |
| Which model, and the daily spending cap | 4.2 |
| Server provider and size | 6.6 |
| Final name and domain | 7.3 |

## Measurements

Real numbers go here as they are measured, replacing the start values in the LLD.

| What | Start value | Measured |
| --- | --- | --- |
| Memory per sandbox | 0.8 GB | Shop: 120 MB normally, 310 MB at the peak of a leak. Agent worker: not yet |
| CPU per sandbox | none | 4% of a core idle, 8% with shop traffic |
| Time for the leak to fill memory | 75 s | 76 s; the alert comes 86 s after the inject |
| Memory of Prometheus, Loki and Alloy | 1 GB, with Grafana | 200 MB with one shop, without Grafana |
| Agent resume time after a kill | 5 to 8 s | not yet |
| Cost per run | unknown | not yet |

## Log

Newest first. One line per finished task or important event.

- 2026-12-26: 2.2 finished. `infra/monitoring.sh start` collects metrics and logs from every sandbox, with the injector’s logs kept apart.
- 2026-12-24: 2.1 finished. `uv run checker` places a test order every 5 s, and four functions decide from the results when the shop is ready, broken, recovered and proven fixed.
- 2026-12-23: 1.8 finished, and with it step 1. Ten right and wrong fixes behave as designed on real sandboxes (`disasters/prove.py`).
- 2026-12-23: 1.7 finished. `uv run disaster inject` and `reset` cause and undo all four cases on a real sandbox.
- 2026-12-23: 1.6 finished. `infra/sandbox.sh start` runs a sealed shop in about 15 s, and three ran side by side without clashing.
- 2026-12-22: Shop website redesigned after 1.5: illustrated shelves, search, an editable bill, repeat orders, and a shutter that stays down when the shop cannot load.
- 2026-12-22: 1.5 finished. Visitors can order from the shop page on a desktop or phone, and a stuck or broken shop shows a clear failure.
- 2026-12-22: 1.4 finished. The leak crashes the shop API after 76 s at 10 carts a second, using 270 kB a cart (the first guess was 235 kB). `v2` fails only at checkout.
- 2026-12-22: 1.3 finished. The shop API takes orders, and a locked database stops checkout but not browsing. Startup measured at 11.8 s.
- 2026-12-22: 1.2 finished. The shop database image runs under the sandbox limits, and its logins are tested on a real container.
- 2026-12-22: 1.1 finished. Workspace, checks and CI work, and Docker Compose 2.40.3 is installed.
- 2026-12-22: PRD, HLD, LLD and README written. Project split into 34 issues across 7 milestones.
