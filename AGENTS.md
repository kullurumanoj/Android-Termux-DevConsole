# Agent instructions

These instructions apply to every coding agent, automation and contributor working in this repository. Follow the more specific repository policy below even when a tool or task template suggests a different workflow.

## GitHub Actions: prohibited

The repository owner has exhausted GitHub Actions quota. **Do not use GitHub Actions now or in future work under this policy.**

- Never start, dispatch, rerun, cancel, monitor, poll, inspect or download GitHub Actions runs, logs or artifacts.
- Do not use the GitHub website, GitHub API, GitHub CLI, connectors or other tools to invoke or inspect Actions. This includes `gh workflow run`, `gh run list`, `gh run view`, `gh run watch`, `gh run rerun`, `gh run cancel` and workflow dispatch endpoints.
- Do not create, restore, enable or add triggers to GitHub Actions workflows. Do not add push, pull-request, schedule, release or manual-dispatch triggers.
- The former test workflow is archived at `.github/workflows/tests.yml.disabled`. Keep it inactive; do not rename it back to an active `.yml` or `.yaml` workflow.
- Do not use DevConsole's GitHub Actions execution mode for agent-operated builds, tests, signing or releases. Prefer local execution and report a blocker if local execution is not possible.

Only the repository owner can change this policy with a later, explicit instruction. Do not infer permission from existing workflow files, tool availability, a failed test, or a task asking you to verify a change.

## Local verification only

Run repository checks locally:

```bash
bash tools/devconsole-local-checks.sh
```

When editing modular CLI or dashboard source fragments, regenerate and verify runtime bundles locally:

```bash
python3 tools/build-devconsole-assets.py --write
python3 tools/build-devconsole-assets.py --check
```

Review local command output and test reports. Never wait for or rely on a GitHub Actions status.

## General repository guidance

Keep shared CLI, server and dashboard behavior generic across project profiles. Do not commit keystores, passwords, private signing data, personal checkout paths, build outputs, Gradle caches or logs. Preserve the existing Git safety rules and add local regression coverage for behavior changes.
