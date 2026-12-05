# Agent guide

A three-button Keybow Mini controller for PiKVM Switch ports, running on a
Raspberry Pi Zero W.

Never commit `.env`, real PiKVM addresses, credentials, or the rendered
`systemd/pikvm-keybow.service`.

## Rules

| Mistake | Check |
| --- | --- |
| A `noqa` names a rule `ruff.toml` does not enable | `tests/test_noqa.py` |
| `keybow` is imported outside `main()` | `tests/test_tls.py` |
| TLS verification is disabled | `tests/test_tls_policy.py` |

## Pull requests and review

Finish and test a coherent change locally, then run a local code and security
review before asking for remote review. The owner requests Codex review for
the exact pushed head (`@codex review <full head SHA>`), one request at a
time. Address every finding on the same pull request and resolve its thread.
After three rounds that still find substantive issues, stop and reconsider the
change. Merge only a qualified head.

Required checks are `quality` and `review-gate`. `review-gate` comes from
`.github/workflows/review-gate-trusted.yml` (`pull_request_target`). It runs
the default branch's copy with a read-only token and never runs pull request
code, so a pull request cannot rewrite it. Protection pins the check to the
GitHub Actions app, not that workflow, so a pull request could still add a
same-named job. Merge only through the owner's qualification tooling, which
counts the trusted run alone.

The files in `.github/scripts/` are vendored. Do not edit them here. Change
them at their source and re-vendor.

### Review guidelines

Reviewers (Codex, Claude Code, humans) apply these to every pull request.

- Failure here means: TLS certificate or hostname verification weakened or
  bypassed; credentials logged, committed, or sent anywhere but the configured
  PiKVM; a button press that switches to the wrong port or sends an ATX or
  power action; the service failing to start or recover on the Pi; tests or
  CI that import `keybow` or contact a real PiKVM; CI that runs pull request
  code with secrets or write tokens. Prioritize these.
- Report only issues the change introduces or makes worse. Mark pre-existing
  problems as pre-existing.
- Every finding needs file:line evidence and a concrete failure scenario.
- At most three nitpicks per review. Skip what ruff and shellcheck enforce.
- Skip vendored files in `.github/scripts/`. Always check tests and fixtures
  for real addresses, credentials, or private content.
- Start the summary with the number of findings. Say plainly when nothing
  needs fixing.
