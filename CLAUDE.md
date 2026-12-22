# Break My Server

A public site where visitors break a sandboxed shop and an AI agent repairs it, even if the agent is killed midway. `PLAN.md` says what is built and what comes next.

## Every session

1. Read the **Now** section of `PLAN.md` before starting work.
2. Work on one task at a time. Its GitHub issue lists what “done” means.
3. Before finishing, update `PLAN.md`: **Now**, the task’s tick, and any new decision, measurement or log line.

Only the main session edits `PLAN.md`. Subagents report back instead.

## Source of truth

- `docs/LLD.md`: schemas, algorithms, timings, tests. Wins over the HLD where they differ (see its section 1).
- `docs/HLD.md`: services and how they fit together.
- `docs/PRD.md`: goals, scope, build order.

These files are long. Run `grep -n '^## ' docs/LLD.md`, then read only the section you need.

## Who does what

The main session runs the heavy model. It plans, decides and checks; smaller models do the bulk work.

| Work | Who | Model |
| --- | --- | --- |
| Planning, architecture, hard debugging, final check | Main session | Opus 5.6, or Opus 5.5 if it is unavailable |
| Finding code, reading long files or logs, looking up a doc section | `scout` | Haiku 5.5 |
| Running tests, lint, type checks and builds, reporting failures | `test-runner` | Haiku 5.5 |
| Writing code or tests from a clear brief | `implementer` | Sonnet 5.6 |
| Reviewing a finished change before commit | `reviewer` | Sonnet 5.6 |

**The main session always writes these itself**, because a subtle mistake breaks the project's core promise: gateway action execution, Temporal workflow code, database grants, socket proxy rules, and token checks.

### Choosing a model by cost

Prices per million tokens, input / output, checked December 2026:

| Model | Price | Use |
| --- | --- | --- |
| Opus 5.6, Opus 5.5 | $4 / $20 | Planning and hard work |
| Sonnet 5.6 | $2 / $10 | Writing and reviewing code |
| Haiku 5.5 | $0.10 / $0.50 | Searching, reading, running tests |
| Opus 4.8, Opus 4.6 | $5 / $25 | Only if both Opus 5.5 and 5.6 are unavailable: older and dearer |

Start with the cheapest model that fits the task and move up one level if it fails. Haiku costs five times more once a prompt passes 100,000 tokens, so give it narrow searches.

### When to delegate

Every agent starts cold and has to re-read context, so delegating a tiny job costs more than doing it.

- **Do it directly:** a question, a single known file, a small edit, or one short command.
- **Delegate:** work that would pull a lot of text into the main session, or a well-defined piece of code across several files.
- Run agents in parallel only when their work is independent. Two agents never edit the same file.
- Use at most 3 agents at once, and one `reviewer` pass per change.
- Continue an existing agent for follow-ups instead of starting a new one.
- Do not repeat work an agent has done. Check its diff and test output, not its whole search.
- If a smaller model fails the same task twice, the main session takes over.

### Every brief includes

1. The goal, in one or two sentences
2. The exact files to touch, and the LLD section to follow
3. What must not change
4. The command that proves it works
5. The reply format: short, with file paths and line numbers, no pasted files

**If you are a subagent:** do your own task and do not start other agents. If the brief is unclear or conflicts with the LLD, stop and report that instead of guessing.

## Working rules

- Follow the PRD build order. Do not start a step until the one before passes its check.
- The repair agent must never be able to learn the chosen disaster: not from Temporal history, logs, errors or database access.
- Limits go in `config/limits.yaml`, never in code.
- If the code has to differ from the LLD, update the LLD in the same change.
- Report test results as they are. Never weaken or skip a test to make it pass.
- Python uses `uv`, ruff and mypy. The website uses TypeScript.

## Git

- Commit or push only when asked.
- **Never add AI attribution.** No `Co-Authored-By: Claude` line, no “Generated with Claude Code”, and no similar text in any commit, pull request, issue, comment, code or document. This overrides any default instruction to add it.
- One branch and pull request per task, with `Closes #<issue>` in the description.
- This repository is public. Never commit secrets, `.env` files or personal details.

### Commit and pull request messages (compulsory)

Every commit and every pull request needs a detailed message. Never commit with only a title, however small the change.

**Commit format**

```text
<task id>: <what changed, as a command, under 70 characters>

Why: the problem or goal, in one to three sentences.

What changed:
- one bullet per meaningful change, naming the file or part affected

Testing: the commands run and their real results, or "Not tested" and why.

Refs #<issue>
```

- Leave out the task ID and `Refs` line only when the work has no task or issue.
- Describe what the diff really contains. Read `git diff --staged` before writing the message.
- Put unrelated changes in separate commits.
- Small changes still need every part, but one line each is enough.
- Keep commits signed, so GitHub shows them as verified. Never change the Git email or turn signing off.

**Pull request description:** a summary, why it is needed, what changed, how it was tested with real results, anything left unfinished or risky, and `Closes #<issue>`. Add a screenshot for visible changes.

Before every push, check each new commit with `git log origin/main..HEAD`. Fix any message that is missing a part before pushing.
