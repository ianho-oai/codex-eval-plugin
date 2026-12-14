# Product walkthrough

**Begin with the [customer starter prompt](CUSTOMER_STARTER_PROMPT.md).** It contains installation instructions and the prompt to paste into a new Codex task. The workflow happens in Codex chat; the dashboard is for results.

The shared [evaluation workflow](plugins/codex-eval-plugin/skills/evaluate/WORKFLOW.md) is authoritative for both the installed skill and direct repository use. This page is a product overview. The plugin packages the guide, CLI and dashboard; it does not add a separate execution engine or require installation for repository users.

## Customer experience and implementation

| Stage | Customer experience | Underlying functionality |
| --- | --- | --- |
| Start | Choose Codex + Claude Code, Codex + GitHub Copilot, or all three. Follow the starter prompt to install from this repository and invoke `$evaluate`. | One exportable plugin bundles one skill, the CLI, task references, schemas, and dashboard. No repository clone is required for customer installation. |
| Choose an experiment | Create an experiment or select an existing one, then choose or add a task set. | An experiment index links suites and runs in place. Each run retains its own approval and evidence. |
| Discover | Combine a conversation, selected local sessions from the last 90 days, or selected repositories/PRs/MRs. Ask to build the proposal whenever ready. | The agent asks follow-ups; CLI helpers extract consented evidence into ignored customer files. The CLI does not independently infer workflows. |
| Approve tasks | Review three Basic and five Hard tasks per workflow, plain-language summaries, acceptance checks, and source links. | The skill adapts examples from the local benchmark catalog or explains an original design. Tasks are freshly authored, not official benchmark reproductions. |
| Prepare | Review self-contained tasks using available lightweight test runners. | Each task has instructions, baseline files, allowed changes, a separate grader, and a known-good solution. Validation checks that baseline fails and solution passes. Environment preparation precedes timed execution. |
| Approve execution | Review exact model/effort combinations, repeats, versions, pricing, and any limits. Configure credentials securely; Copilot uses a separate explicit account or dedicated token. | A sealed approval binds tasks, settings, pricing, and engine inputs. Doctor checks local prerequisites and known model minimum CLI versions; model access still requires live verification. Changed inputs require renewed validation and approval. |
| Run | Let the CLI complete the approved matrix and report actionable blockers. | A five-worker queue refills immediately. Each attempt gets a fresh workspace, native Codex, Claude Code, or GitHub Copilot execution, separate grading, and saved evidence. An automatic edit-and-test gate checks the actual launch environment first. Explicit rate-limit/capacity errors receive bounded retries with a shared provider cooldown. |
| Compare | Explore cost, latency, and tokens for all selected providers in one dashboard, or scope a dashboard to each workflow. | The dashboard reads saved artifacts and refreshes every 15 seconds. Each point averages repeats within the same run/task/model/effort. Raw attempts remain available. |

## Current defaults

- All cataloged GPT-5.6 models and GPT-6 Astra, plus Claude Fable/Opus/Sonnet/Haiku, at every supported single-agent effort level.
- One iteration per task/model/effort first. After reviewing results and costs, the agent asks before two additional rounds for consistency and averaging.
- Five concurrent attempts, with a shared pool available across batches.
- No spend stop. Optional thresholds stop new dispatch; active calls can overshoot them.
- Local execution, bundled fixtures, and existing simple frameworks. Docker is an explicitly requested advanced option. Native-app workflows test representative logic without requiring GUI automation or platform simulators.

The objective is achievable tasks with verified correctness, followed by comparison of time, cost, and tokens. Genuine failures are retained; graders are not weakened to force success.

The agent audits grader requirements and checks an independent valid alternative before paid execution. While running, `reflect` flags infrastructure errors and per-task failure clusters for host-agent diagnosis. A defective task is repaired in a separate validated, approved revision with all affected configurations rerun; the old evidence and costs remain. Genuine coding failures stay recorded. Review pauses drain active work, and `review-clear` records the decision before resuming unchanged inputs. See [task-quality review](plugins/codex-eval-plugin/skills/evaluate/references/task-review.md).

## What is deterministic

Task snapshots, settings, seeded schedule, orchestration code, and behavioral checks are fixed. Concurrent completion order, model outputs, cache behavior, and observed timing can vary. Codex, Claude Code, and Copilot have different native harnesses, prompts, and tokenizers, so this compares product/model configurations.

Completion requires successful provider execution, allowed changes, and a passing separate grader. Agent assertions alone never count. Infrastructure errors are distinguished from scorable task failures; missing metrics remain null. Copilot credits and credit-derived usage value are separate from unknown invoice cost. Claude cost comes from native telemetry; OpenAI run/accounting cost is estimated from frozen rates and available usage, with uncertainty retained. The dashboard recalculates Codex estimates from the packaged rate card on refresh, preserving recorded costs and pricing provenance in exports; signed results and static reports remain unchanged.

Local mode runs trusted fixtures on the customer's host. It does not enforce grader secrecy or host isolation. Difficulty should come from software behavior and interacting modules, with setup already prepared.

## Dashboard

Choose an experiment, then filter tasks and models. The CSV follows those selections. The dashboard flags missing or invalid runs and excludes them from totals.

Both axis dropdowns keep the same options for every provider. New views start with task cost versus latency; saved selections persist. Average score and cost per verified success are available on either axis and force grouped mode. Task cost displays Copilot native dollar usage valuation with an explicit non-invoice label; missing measurements remain visible.

The chart comes first, with provider/model and difficulty/task checkbox groups, select-all controls, toggleable model labels, and independent logarithmic axes. Hover details show model/effort, task, difficulty, pass count, cost, and end-to-end latency. The task table uses short workflow descriptions. In Median focus, choose model × effort or model grouping, with providers kept separate. Ordinary metrics use medians of measured task/configuration averages; score uses passed/completed runs and cost per verified success uses total completed cost divided by passes. The top-right Median focus switch fades task points and emphasizes these diamonds; hover shows sample coverage and the selected-axis medians.

Codex is blue, Claude orange, and Copilot purple when at least one repeat passes; groups with no successful repeat are grey. A point averages only its own run/task/model/effort group, including failed attempts. Missing metrics and pending attempts remain explicit. Combining separate runs does not establish that their settings are comparable.

## Files and ownership

| Location | Purpose |
| --- | --- |
| [Customer starter prompt](CUSTOMER_STARTER_PROMPT.md) | Customer entry point and kickoff instructions |
| `plugins/codex-eval-plugin/` | Complete standalone plugin |
| `evaluations/<customer>/` | Ignored discovery, tasks, suites, receipts, and run evidence |
| `.env.local` | Ignored provider keys; exported values take precedence |
| `tests/` | Offline tests and native-protocol emulators |
| `dist/` | Standalone versioned ZIPs and checksums |

## Validation and limitations

See [the validation guide](VALIDATION.md) for offline, browser, and live-provider checks. Passing offline tests does not establish model availability. [Provider troubleshooting](docs/TROUBLESHOOTING.md) explains CLI compatibility, model-access errors, and recovery. Setup errors are distinct from failures to implement the software task.

Use the [CLI reference](docs/CLI_REFERENCE.md) for manual operation, selectors, retries, and dashboard commands. Use the [starter prompt](CUSTOMER_STARTER_PROMPT.md) to begin a customer evaluation.

During evaluation runs in Codex desktop, the skill uses the available visualize/live skills to show checkpoint progress in the task sidebar. `./eval progress RUN_DIR [RUN_DIR ...]` supplies finished/remaining attempts, active-at-checkpoint slots, and pass/fail/error counts. The host agent refreshes the view while observing the run; CLI/text progress remains available without visualization skills. No extra dependencies enter the evaluated agents.
