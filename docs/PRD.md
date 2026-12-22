# Break My Server: PRD and architecture

Dec 20, 2026 · Sameer

## Summary

Break My Server is a public website where anyone can take down a live online shop and watch an AI agent bring it back. The visitor can also kill the agent halfway through, and it must pick up where it stopped.

The main user is a hiring manager or engineer with two minutes to spare. They should be able to press a button, understand what happened without reading anything, and find the code and real test results one click away.

**Version 1 is done when** a stranger can open the link, cause any of three disasters, kill the agent mid-repair, and see the shop recover, with the true success rate shown on the page.

## Similar projects and the gap

The basic idea is not new: at least three public projects let people break something and have AI repair it. The gap is a real backend, an agent that survives being killed, and honest published results.

| Project | What gets broken | What it leaves open |
| --- | --- | --- |
| [Break My Live Demo](https://github.com/karthik-men0n/break-my-live-demo) | The HTML, CSS and JavaScript of one web page, sabotaged by an event crowd | No databases, memory or releases; built for a live event |
| [AegisHeal](https://github.com/karthikrshet/aegisheal) | Seven faults in its own demo services, including crashes, leaks and bad deployments | Closest match. Its README lists no public demo, success rate or recovery if the agent crashes |
| [Self-healing bot](https://github.com/jhonpedro/self-healing-bot) | Buttons in a demo T-shirt shop | Its live demo has been off since 29 November 2026 |

**What makes this one different**

1. **Kill the agent.** Visitors attack the repairer as well as the shop.
2. **Lookalike disasters.** Three causes share one symptom, so the agent must find evidence.
3. **A scoreboard that shows losses,** next to a plain restart script doing the same job.
4. **It stays online,** because cost limits are part of the design.

The problem is also far from solved. In the [SREGym benchmark](https://arxiv.org/pdf/2605.07161), leading agents fixed between 40.4% and 78.5% of failures, in a much harder setting than version 1.

## Version 1 scope

Version 1 has one shop, three disasters and one agent. All three disasters look alike from outside (checkout fails or hangs), so the agent has to investigate instead of matching a symptom to a fix.

| Disaster | What really happens | Correct fix | The trap |
| --- | --- | --- | --- |
| Stuck database | An open transaction holds a lock on the orders table, so checkout hangs | End the blocking session | The API looks slow, but restarting it does not release the lock |
| Memory leak | A feature flag turns on code that keeps every cart in memory until the API is killed | Turn the flag off, then restart the API | A restart alone works for a short while, then it fails again |
| Bad release | A new API version returns errors at checkout | Roll back to the last good version | The database shows errors too, caused by the bad code |

**In version 1**

- Shop page, “Break it” menu and “Kill the agent” button
- Live log of what the agent reads, thinks is wrong, and does
- A short incident report after every run
- Public scoreboard that includes the failures

**Not in version 1**

- Kubernetes, several agents, visitor accounts or real payments
- Free-text attacks or visitor-supplied code
- The agent editing source code; it only uses approved actions

## Architecture

The thinking part (the agent) is kept apart from the acting part (the gateway) and the judging part (the checker). The agent can be wrong, or even killed, without breaking anything outside one sandbox.

![The agent can see the shop, but only the gateway can touch it (System architecture: control side above, one visitor's sandbox below)](images/prd-architecture.png)

*The agent can see the shop, but only the gateway can touch it (System architecture: control side above, one visitor's sandbox below)*

<details>
<summary>Diagram source (Mermaid, editable)</summary>

```mermaid
flowchart TB
  W["Website<br/>Next.js: shop view, buttons, live log"] --> C["Control API<br/>FastAPI: queue, limits, one sandbox per visitor"]
  C --> R[("Results database<br/>Postgres: every run, win or loss")]
  C -- break it --> F["Fault injector<br/>Breaks one sandbox; the choice is hidden from the agent"]
  C -- start repair --> A["Repair agent<br/>LLM inside a Temporal workflow; a new worker continues if killed"]
  M["Monitoring<br/>Prometheus and Loki; read-only for the agent"] -- logs, metrics --> A
  A -- ask for a fix --> G["Action gateway<br/>Approved actions only; ignores repeated requests"]
  H["Health checker<br/>Places real test orders and decides success"] -- pass or fail --> A
  subgraph S["Visitor sandbox: Docker, no internet, wiped after each run"]
    SW[Shop website]
    SA[Shop API]
    SD[(Shop database)]
  end
  F -- inject fault --> S
  G -- apply fix --> S
  H -- test order --> S
  S -- logs, metrics --> M
```

</details>

**Why these tools**

- **Temporal** saves each finished step, which is what makes “Kill the agent” possible. It may run an unfinished step again, so every action carries an ID and the gateway refuses duplicates.
- **Docker Compose** is enough for one server. Kubernetes would add weeks of work and nothing a visitor can see.
- **One agent worker per sandbox**, so killing yours never affects another visitor.
- **Server-sent events** carry the live log to the browser, because updates only flow one way.

## How the agent works

The agent gets one message, “checkout is failing”, and never learns which button was pressed. It must quote the evidence behind its diagnosis before it may act.

![A fix counts only when test orders go through (One incident, from failed order to win or loss)](images/prd-incident-flow.png)

*A fix counts only when test orders go through (One incident, from failed order to win or loss)*

<details>
<summary>Diagram source (Mermaid, editable)</summary>

```mermaid
flowchart LR
  A[Test order fails] --> B[Gather evidence] --> C[Name likely cause] --> D[Apply one fix] --> E{Orders work?}
  E -- yes --> W[Win: write report]
  E -- no --> U[Undo if possible]
  U -- "try again, up to 3 times" --> B
  U -- 3 tries used --> L[Loss: log, reset]
```

</details>

**What it can read:** service health, recent logs, metrics, database sessions and locks, release history, feature flags.

**What it can do:** restart a service, roll back a release, turn a flag off, end a database session. Nothing else exists for it to call.

**What happens when you kill it**

1. The worker process stops for real; nothing is faked on screen.
2. The control API starts a new worker, and Temporal hands it the saved steps.
3. If a fix was in progress, it asks the gateway whether that action ID already ran.
4. The log shows the gap in seconds, then the repair continues.

## Safety and cost

Strangers can press these buttons at any hour, so every limit is enforced in code and never left to the prompt. The numbers are starting values to adjust after testing.

| Risk | Control |
| --- | --- |
| A visitor reaches the host or another visitor | One sandbox each, no internet access, CPU and memory caps, wiped after every run |
| The agent does something harmful | It has no shell. It can only call the gateway’s approved actions, on its own sandbox |
| Log text tries to instruct the agent | Logs are passed as data, and the gateway rejects anything off the approved list |
| The AI bill runs away | 15 model calls and 5 minutes per incident, plus a daily spending cap |
| Bots hammer the button | 3 runs per visitor per hour, a queue, and a bot check if needed |
| The daily cap is reached | The page plays a past run, clearly labelled as a recording |
| The whole site goes down | An outside uptime check alerts you, and the README carries a demo video |

Docker access is close to full control of the machine, so few services have it. The gateway, fault injector and control API can only start and stop existing containers, through a limited proxy. Only a small sandbox manager can create them, from one fixed template. The model key lives only in the agent worker.

## Measuring success

A repair counts as a win only if test orders succeed for two full minutes after the fix. That wait catches the memory-leak trap, where a restart looks fine at first, so the leak must be tuned to return within it.

The test set is 80 automatic runs: 20 of each disaster, plus 20 with nothing broken but noisy logs. Rerun it after every change to the prompt, model or tools.

| Measure | Target for launch |
| --- | --- |
| Shop recovered | At least 54 of 60 |
| Correct cause named | At least 51 of 60 |
| Action taken when nothing was broken | At most 1 of 20 |
| Repairs finished after the agent is killed | At least 18 of 20 extra runs |
| Unapproved actions carried out | 0 |
| Time and AI cost per repair | Record first, then set a target |

**The comparison that matters:** run the same tests with a simple script that restarts every service. If the agent does not clearly beat it, the disasters are too easy or the agent is not good enough. Publish the result either way.

## Build plan

Build in this order and do not start a step until the one before passes its check. The public website comes late on purpose: the agent has to work before anyone sees it.

- [ ] **1. Shop and disasters.** Shop, API and database in Docker, plus a command that causes each disaster.

  Check: you can break and fix all three by hand, and explain why each fix works.
- [ ] **2. Monitoring and checker.** Prometheus, Loki and test orders.

  Check: the cause of each disaster can be found from the data alone.
- [ ] **3. Agent in the terminal.** Read tools, the gateway and the repair loop.

  Check: it fixes each disaster at least once without being told the cause.
- [ ] **4. Test set.** The 80 runs and the restart-script comparison.

  Check: one command prints the results table.
- [ ] **5. Kill the agent.** Move the loop into Temporal and add action IDs.

  Check: killing it at any step never runs a fix twice.
- [ ] **6. Public website.** Live log, buttons, sandboxes, limits and scoreboard.

  Check: three friends use it at once without help.
- [ ] **7. Launch.** README, 60-second video and a post about what failed.

  Check: the link works on a phone and a stranger understands it in 10 seconds.

If time runs short, steps 1 to 4 already make a strong repository with real numbers.

## Open decisions

- **Server size:** measure one sandbox’s memory in step 1, then decide how many visitors can play at once.
- **AI model:** compare two or three on the test set in step 4 and pick by results and cost.
- **Monthly budget:** set the most you are willing to spend before step 6.
- **Name:** “Break My Live Demo” is close, so check names and domains before launch.

## Second priority: question to animated lesson

This starts only after Break My Server is live. A student asks a Class 10 question and gets a short narrated Hindi video. The first version should cover one chapter, with every answer checked against the textbook.

## Sources

Checked on 20 December 2026: the READMEs of [Break My Live Demo](https://github.com/karthik-men0n/break-my-live-demo), [AegisHeal](https://github.com/karthikrshet/aegisheal) (copy from 11 November) and [Self-healing bot](https://github.com/jhonpedro/self-healing-bot), and the [SREGym paper](https://arxiv.org/pdf/2605.07161).
