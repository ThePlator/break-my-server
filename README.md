# Break My Server

Take down a live online shop, then watch an AI agent bring it back. You can kill the agent halfway through, and it has to pick up where it stopped.

> **Status: the shop, its disasters, the health checker and the monitoring work. The repair agent is not built yet.** There is no live demo and there are no results so far. This page describes the plan for version 1.

## How it works

1. You get your own throwaway copy of a small shop and pick a disaster.
2. The agent is told only that checkout is failing, not what you broke.
3. It reads logs, metrics and database state, names a cause with evidence, and applies a fix.
4. A separate health checker places test orders. The repair counts only if every order succeeds for two minutes.
5. Press **Kill the agent** at any point during the repair. The process really dies, and a new one continues from the last saved step.

![One incident, from failed order to win or loss](docs/images/prd-incident-flow.png)

## The three disasters

All three make checkout fail or hang, so the agent has to investigate rather than match a symptom to a fix.

| Disaster | What really happens | Correct fix |
| --- | --- | --- |
| Stuck database | An open transaction locks the orders table | End the blocking session |
| Memory leak | A feature flag keeps every cart in memory until the API is killed | Turn the flag off, then restart the API |
| Bad release | A new API version asks for a database column that does not exist | Roll back to the last good version |

## Design in brief

- **The agent thinks, the gateway acts, the checker judges.** The agent has no shell. It can only request four actions: restart a service, roll back a release, turn a flag off, or end a database session.
- **Killing the agent is safe.** Temporal saves each finished step. Every action carries an ID, so a repeated step never runs a fix twice.
- **Each visitor is isolated.** Every sandbox has its own network with no internet access, and is wiped after each run.
- **Losses are published.** The scoreboard will show failures, next to a plain script that just restarts everything.

![One server, three trust zones, one network per sandbox](docs/images/hld-deployment.png)

**Planned stack:** Python and FastAPI, Temporal, Postgres, Next.js, Docker Compose, Prometheus, Loki and Grafana.

## Launch targets

These are goals, not results. Measured numbers will replace them once the test set has run.

| Measure | Target |
| --- | --- |
| Shop recovered | At least 54 of 60 |
| Correct cause named | At least 51 of 60 |
| Action taken when nothing was broken | At most 1 of 20 |
| Repairs finished after the agent is killed | At least 18 of 20 |
| Unapproved actions carried out | 0 |

## Roadmap

- [x] 1. Shop and disasters
- [ ] 2. Monitoring and health checker
- [ ] 3. Agent in the terminal
- [ ] 4. Test set and restart-script comparison
- [ ] 5. Kill the agent
- [ ] 6. Public website
- [ ] 7. Launch

## Development

You need:

- [uv](https://docs.astral.sh/uv/), which also installs the right Python version
- Docker 28 or newer, with the Compose plugin 2.40 or newer (check with `docker version` and `docker compose version`)
- `curl` and `jq`, for searching the logs

```bash
uv sync
```

Run the same checks as CI:

```bash
uv run ruff check
uv run ruff format --check
uv run mypy
uv run pytest
```

The tests build and start real containers, so Docker must be running.

Start the shop and open http://127.0.0.1:8080:

```bash
infra/sandbox.sh start devbox 8080
```

In a second terminal, place a test order every 5 seconds and watch the shop fail and recover. The memory leak also needs this, because it sends the shop its traffic:

```bash
uv run checker devbox
```

Break it with `db_lock`, `memory_leak`, `bad_release` or `nothing_wrong`, then undo it:

```bash
uv run disaster inject db_lock devbox
```

```bash
uv run disaster reset devbox
```

Collect its metrics and logs, then open Prometheus at http://127.0.0.1:9090 or search the logs of `web`, `api` or `db`:

```bash
infra/monitoring.sh start
```

```bash
infra/monitoring.sh logs devbox api
```

Remove the shop and the monitoring when you are done:

```bash
infra/sandbox.sh wipe devbox
```

```bash
infra/monitoring.sh stop
```

The repair agent comes next. [PLAN.md](PLAN.md) shows what is done and what comes next.

## Documents

- [Product requirements (PRD)](docs/PRD.md): what is being built, for whom, and how success is measured
- [High-level design (HLD)](docs/HLD.md): services, workflows, data model, APIs, security and deployment
- [Low-level design (LLD)](docs/LLD.md): schemas, algorithms, workflow logic, tool definitions, timings and tests
