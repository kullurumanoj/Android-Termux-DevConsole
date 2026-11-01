# Android Termux DevConsole — Product, UX and Engineering Audit

**Audit baseline:** `feature/offline-online-workspace` at `2f7b87bbd61534efc37e1d7d408366424dea0274`  
**Review date:** 2026-11-01  
**Scope:** Termux CLI, Python loopback server, mobile dashboard, offline recovery, updater, release-signing paths, tests and CI.

## Executive assessment

DevConsole has evolved beyond a terminal wrapper into a local-first Android build workspace. The six-step Studio flow, detached branch-specific worktrees, explicit Gradle network modes, server-side job polling and cancellation, cached offline recovery, keystore isolation and self-update path are meaningful strengths.

The most important gaps found in this review were consistency and product-polish issues: the reusable UI hard-coded a LocalVault/main-only release rule while project profiles already carried a release ref; the server accepted concurrent background jobs from separate tabs; and the UI relied heavily on native browser alerts while using a narrow, dense visual system. Those issues are addressed in this change.

## Findings and disposition

| Area | Finding | Priority | Disposition |
|---|---|---:|---|
| Product flow | The six-step Project → Branch → Sync → Mode → Build → Result flow already provides useful progressive disclosure. | Strength | Retained |
| Source safety | Branch sync uses detached worktrees and preserves dirty worktrees rather than resetting or cleaning them. | Strength | Retained |
| Branch discovery | Branches are sorted by latest commit date and show commit metadata. | Strength | Retained |
| Build experience | Live task, elapsed time, last-output time, logs, cancellation and reconnect behavior avoid invented percentage progress. | Strength | Retained |
| Offline recovery | A service worker caches a dedicated recovery page with Termux restart instructions. The page cannot start Termux automatically; that is an Android/browser boundary. | Strength / limitation | Retained |
| Credentials | Keystore files use private permissions; signing passwords travel through stdin and are redacted from logs. | Strength | Retained |
| Local exposure | The server is loopback-only, uses a per-process token, checks Host/Origin and exposes a fixed action allowlist rather than arbitrary shell execution. | Strength | Retained |
| Release policy | Dashboard code compared the selected branch to literal `main` and named LocalVault, although the server already exposed `GITHUB_RELEASE_REF`. | High | UI now reads the profile value; the build API enforces the same ref for Release dispatches. |
| Job concurrency | Separate tabs/requests could start overlapping Git, Gradle, settings or update jobs. Browser button disabling did not protect the server. | High | Server now atomically admits one queued/running operation at a time and returns HTTP 409 for a competing request. |
| Visual hierarchy | The previous 760px layout, compact typography and dense step controls underused wider screens and made the phone UI feel like a utility panel. | High | Refined width, type scale, contrast, spacing, surfaces, touch targets and responsive rules while preserving the six-step information architecture. |
| Feedback | Native `alert()` calls interrupt the workflow and look inconsistent with the product. | Medium | Replaced with in-app toast feedback and a product-styled confirmation dialog for update installation. |
| Accessibility | Keyboard focus, reduced-motion behavior and active-step semantics were inconsistent. | Medium | Added a skip link, visible focus treatment, reduced-motion support and `aria-current="step"`. Full WCAG verification remains outstanding. |
| Job durability | Job metadata is in server memory; logs persist, but a process restart can make final job state unavailable to the browser. | Medium | Not changed in this pass; see recommendations. |
| Browser QA | Current tests exercise HTTP APIs, shell actions, signing, updater behavior and installation, but do not run the real UI in an Android browser. | Medium | Added assertions for the new UI/API behavior; physical-device and browser automation remain necessary. |
| Repository governance | Default branch remains `main`, while the actively developed Studio implementation is on `feature/offline-online-workspace`. | Medium | Flagged for owner decision. This change is based on the active Studio branch and does not rewrite the default branch. |

## Recommendations for the next releases

### P1 — Make job state durable

Persist a small, structured job index (job ID, action, label, status, timestamps, exit code, log path and selected project/branch) beside the existing private logs. On server restart, mark orphaned `queued`/`running` jobs as `interrupted` rather than silently losing their status. Never persist password inputs, keystore bytes or secret environment values. This would extend the current reconnect experience across process restarts, not just page reloads.

### P1 — Add browser-level regression tests

Keep the current shell/API tests, and add a browser suite for six-step navigation, release-signing disclosure, branch search, busy-state handling, offline fallback, keyboard focus and narrow-screen layout. Run it against Chromium at phone and tablet/desktop viewports. Use screenshots as review artifacts, not as the only acceptance criterion.

### P1 — Reconcile the canonical branch

Decide whether `feature/offline-online-workspace` is the intended release line. If so, merge the completed work into `main` or change the repository default branch after reviewing the diff. Keep updater `UPDATE_BRANCH`, install instructions, badges and README clone/update commands consistent. This audit branch is based on the active Studio line so it does not downgrade the newer UI.

### P2 — Add durable artifact history

Show the last few builds per project with branch, commit, mode, outcome, duration, APK size and log link. Keep this metadata separate from credentials and allow users to clear history without deleting build outputs.

### P2 — Finish accessibility validation

Test TalkBack, keyboard-only navigation, 200% text scaling, landscape, color contrast and dialog focus return on actual Android browsers. Ensure status changes are announced once without flooding screen readers with every log line.

### P2 — Keep reusable policy in project profiles

Continue placing app-specific decisions in project profiles (release refs, workflow names, task names, package IDs and signing environment variables). Keep LocalVault-specific defaults and guidance out of generic UI logic.

### P3 — Consider an installable local web app

A web app manifest and product icon set could make Studio easier to launch from the Android home screen. This is optional; it must not become a dependency for Termux operation or offline recovery.

## Verification boundary

Repository CI can validate shell syntax, server behavior, API security, worktree handling, signing flows, network modes and updater safeguards. It cannot prove visual quality or Android installer hand-off on every device/browser. This audit does not claim physical-device validation; complete the recommended Android phone/tablet pass before calling the UI fully production-verified.
