# Sources

Read on 9 Dec 2026 unless stated. Patterns were borrowed; no code or text was copied.

- Anthropic, "Building strong safety evaluations": https://www.anthropic.com/research/building-strong-safety-evaluations
  (fetched with curl). Quoted: "A grader should agree with experts about as often as experts agree with each other."
  Also: have humans label "without seeing the grader's verdicts", report chance-corrected agreement, and preregister
  analysis "before you see them". Used: model kappa compared with rater kappa; blind packets; gate config committed first.
- Anthropic, "Define success criteria and build evaluations": https://platform.claude.com/docs/en/test-and-evaluate/develop-tests
  (search extract only). Pattern: task-specific measures, edge cases where humans cannot agree. Used: `ambiguous` code.
- @r33_vopono on X, 3 Dec 2026: https://x.com/r33_vopono/status/2128475845350363455 (text via the X API). Quoted in the
  README. Used: one prompt builder for eval and production, prompt hash in every trace.
- @an0th3racc0unt (Martin Vaclav) on X, 4 Dec 2026: https://x.com/an0th3racc0unt/status/2128708068372271541. Pattern:
  shadow deployment, a candidate runs on real traffic and its output is thrown away. Used: release is shadow only.
- @mardehaym on X, 7 Dec 2026: https://x.com/mardehaym/status/2129886891575275864. Pattern: an explicit abstention
  policy and confidence-threshold escalation. Used: abstain below a dev-chosen threshold.
- Anthropic pricing: https://platform.claude.com/docs/en/about-claude/pricing (fetched with curl). Haiku 4.5 $1 / $5 per MTok.
- GitHub metadata only (no code read): HumanSignal/label-studio (Apache-2.0, release 1.23.2, 29 Sep 2026),
  argilla-io/argilla (Apache-2.0). Mentioned as swap options.
- Original inspiration: https://lnkd.in/p/eJhCh6P5 (reference only; the repo linked in its comments was not inspected).
- My own earlier slices: revenue-signal-router, signal-outcome-feedback-loop, signal-joint-lift-estimator.
