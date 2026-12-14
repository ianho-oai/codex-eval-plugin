# Evaluation presentations

**When to read:** Creating, revising, exporting, or handing off a presentation about this repository.
**When to update:** Reusable presentation decisions, evidence requirements, or delivery limitations change.

## Explain the evaluation clearly

- Lead with a self-service automated evaluation framework for the customer's own software-development workflows.
- Name the actor: the agent discovers workflows and designs tasks; predefined CLI commands execute the approved plan and preserve evidence. The customer reviews tasks, configurations and run policy.
- Explain seamless operation as automated evaluation design. Scientific comparison holds task inputs, checks, versions, settings and execution policy as constant as practical. Native model-plus-harness comparisons are not model-only experiments; deterministic orchestration does not make inference deterministic or guarantee host isolation.
- Use the journey **Choose experiment → Discover → Design → Approve tasks → Prepare → Approve run → Execute → Compare**. Onboarding begins with the starter prompt, which guides installation and the first evaluation.
- Task design combines attributed public benchmark ideas with original scenarios authored by the agent from discovery. Adaptations are not official benchmark reproductions.
- Distinguish focused hard tasks (complex logic in a bounded component) from repository-reasoning hard tasks (interactions across modules). Follow current schemas and display-label policy for actual difficulty values.
- Prefer familiar workflows and concrete task artifacts over abstract descriptions. A password-reset example can show instructions, starting code, allowed paths, independent behavioral checks, and a known-good solution. Mark invented file names and snippets as illustrative; do not imply the example produced measured results.
- Explain that the agent validates both sides of the verifier: starting code fails for the intended reason, while valid solutions pass. Success comes from the fixed verifier, not the evaluated agent's own claim.

## Evidence and chart semantics

Use repository documentation and implementation for product claims; record the inspected revision/date in the presentation's source ledger. A historical presentation is not the current product specification.

For a recorded-results example:

1. Read through the repository's reporting/verification path. Preserve sealed inputs and evidence; creating a deck must not trigger paid evaluation runs.
2. Keep an explicit source ledger: source runs, tasks, filters, repeat aggregation, units, pricing basis, missing telemetry, incomplete task coverage and verification date. Keep private run identifiers and measurements in ignored local artifacts.
3. Reuse the reporting code's aggregation semantics. State whether a point is a task/configuration mean or a median across selected task/configuration averages. Calculate medians in original units before applying log positioning. Do not silently pool runs or effort levels.
4. Keep failures and unknown measurements visible in the relevant evidence or inspection views. Never fill missing coordinates with zero or invented points. Separately calculated cost and latency medians need not correspond to a single observed trial.
5. Plot native, editable chart elements when interaction is part of the story. Verify point counts, filter behavior, labels, keyboard inspection and coverage against the snapshot. Dense labels need unambiguous association with their markers.
6. A mathematical cost–latency Pareto frontier contains only nondominated points when both metrics are minimized; it can contain just one point. A connected provider-only boundary or convex envelope must be labeled as a visual outline, not a Pareto ranking. Decorative shading does not encode confidence or uncertainty.
7. Inside-axis arrows may indicate cheaper to the left and faster downward when axes increase rightward/upward. Reserve label space so annotations do not conceal measured points.

Do not describe a deck's custom SVG implementation as the current built-in dashboard. Dashboard behavior may evolve independently; disclose the snapshot date and presentation-specific labeling or outlines.

## Presentation and export conventions

- Use the OpenAI presentation skill for official fonts, assets and layout checks. Keep content editable. The established walkthrough uses a white canvas, restrained accents and a concise eight-slide narrative.
- Keep the journey on slides after the cover, with active stages highlighted. Give footer branding, centered repository link, navigation and page number consistent placement. Include a shortcut back to the cover.
- Use purposeful manual reveals. In the engine explanation, reveal process rows first and fixed/pinned/agreed/preserved controls last. Reduced motion and static exports must expose all content.
- A dark terminal panel can illustrate CLI commands while the surrounding slide remains white. Commands in explanatory slides are examples, not authorization to run evaluations.
- Prefer HTML for this interactive deck. A standalone HTML file must embed styles, scripts, fonts and images; test it directly from disk without network requests. External supporting links may still require network access and permissions.
- A portable folder/ZIP must retain relative assets; a supporting dashboard that fetches JSON may need a loopback HTTP server. Distinguish this package from a self-contained HTML file.
- PDF generation succeeding and the page count being correct do not establish formatting fidelity. Inspect actual exported PDF pages for clipping, fonts, fragment state, chart and footer placement. If a user reports broken formatting, mark that PDF unverified until repaired and visually rechecked.
- Validate affected slides for a local edit; broaden to all slides for shared layout/runtime changes. Record checks and unresolved limitations in local QA/handoff notes.

## Artifact ownership and handoff

Keep customer-derived snapshots, private decks, fonts/assets with distribution restrictions, screenshots and generated exports under ignored `local/` or evaluation directories. Tracked guidance must not include private result data.

The existing walkthrough's local entry point is `local/eval-deck/README.md`, with `HANDOFF.md`, `sources.md` and `QA.md` alongside it. These files are intentionally absent from a fresh clone. The separate `local/eval-site-source/` checkout owns hosted presentation source; it is not the parent evaluation repository.

A handoff should record editable source, packaged/offline and standalone exports, snapshot date, last known deployment receipt, current export limitations and rebuild steps. Treat deployment receipts as dated evidence, not a live availability or audience check. Preserve site access on updates; never put short-lived credentials in documentation or Git.
