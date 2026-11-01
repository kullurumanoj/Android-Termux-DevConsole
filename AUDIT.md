# Android Termux DevConsole — Product, UX and Engineering Audit

**Audit baseline:** `main` at `d415913b4f0a33188c798816f802d372f0fff309`  
**Review date:** 2026-11-01  
**Scope:** Termux CLI, Python loopback server, mobile dashboard, offline recovery, updater, release-signing paths, tests and CI.

## Executive assessment

DevConsole has evolved beyond a terminal wrapper into a local-first Android build workspace. The six-step Studio flow, detached branch-specific worktrees, explicit Gradle network modes, server-side job polling and cancellation, cached offline recovery, keystore isolation and self-update path are meaningful strengths.

The most important gaps found in the original review were consistency and product-polish issues: release-ref policy was not profile-driven in the UI, the server accepted overlapping operations from separate tabs, and native alerts and a dense visual system interrupted the build flow. The current `main` line now contains the profile-driven release policy, server-side job admission, persistent build history, responsive Studio UI, and browser smoke coverage. This follow-up hardens GitHub run correlation, improves remote artifact navigation, reconciles stale branch instructions, and closes additional automated accessibility/offline test gaps.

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
| Visual hierarchy | The previous 760px layout, compact typography and dense step controls underused wider screens and made the phone UI feel like a utility panel. | High | Replaced the old color treatment with a restrained evergreen/ivory palette, stronger text contrast, warmer neutral background, consistent surfaces, larger touch targets and responsive spacing. Added bundled inline SVG action and workflow icons without a remote icon dependency. |
| Feedback | Native `alert()` calls interrupt the workflow and look inconsistent with the product. | Medium | Replaced with in-app toast feedback and a product-styled confirmation dialog for update installation. |
| Accessibility | Keyboard focus, reduced-motion behavior and active-step semantics were inconsistent. | Medium | Added a skip link, visible focus treatment, reduced-motion support and `aria-current="step"`. Full WCAG verification remains outstanding. |
| Job durability | Job metadata is in server memory; logs persist, but a process restart can make final job state unavailable to the browser. | Medium | Implemented: private atomic job index, bounded 60-build retention, restart recovery as `interrupted`, and a Recent Builds view with artifact metadata and saved logs. |
| Browser QA | API tests alone did not exercise the real dashboard interactions or responsive layout. | Medium | Added a Chromium Playwright smoke workflow at phone and desktop widths, testing all six steps, build completion, history and overflow, with screenshots uploaded as CI artifacts. Physical-device/TalkBack validation remains necessary. |
| Repository governance | Documentation still pointed users to the older `feature/offline-online-workspace` line even though GitHub's default branch is `main` and contains the newer Studio implementation. | High | Corrected README bootstrap and offline-recovery instructions to `main`. Older Studio branches were not merged because they are behind/diverged from the canonical line. |
| Remote run correlation | The monitor could select the newest workflow/branch run even when it predated the current dispatch; history retained the run ID but not a navigable, verified URL. | High | Snapshot prior run IDs, match only a new post-dispatch `workflow_dispatch` run for the selected branch, validate the canonical URL, persist it, and expose an accessible Open run link in Recent Builds. |

## Recommendations for the next releases

### P1 — Expand durable job and artifact history

The server now persists bounded job metadata beside the existing private logs, recovers active jobs as `interrupted`, and presents Recent Builds with branch, commit, mode, duration, outcome, available local artifact names/sizes and saved logs. Local artifact downloads revalidate paths against the recorded build worktree. GitHub Actions artifacts remain hosted by GitHub and should be opened from their workflow run rather than copied into local storage.

### P1 — Keep browser regression coverage current

A Playwright Chromium suite exercises the six-step path, responsive layout, artifact/history panel and overflow at phone and desktop widths. It now also verifies offline recovery, profile-driven Release-ref disclosure, confirmation-dialog keyboard focus, reduced motion, landscape and 200% text scaling. Screenshots are review artifacts, not the only acceptance criterion. TalkBack and device-specific behaviors remain manual.

### P1 — Reconcile the canonical branch

GitHub confirms `main` is the default branch and its head is newer than the older Studio feature branches. Keep `main` as the release line; do not merge older branches back into it. README first-update instructions and the cached offline recovery instructions now use `main`. Revisit branch deletion separately; this implementation does not delete user-visible branches.

### P2 — Complete artifact lifecycle on-device

The history list exposes downloads for validated local APK/AAB outputs and now links to the exact correlated GitHub Actions run when available. Verify Android's download location and package-installer hand-off on a physical phone before release; remote artifacts remain on GitHub.

### P2 — Finish accessibility validation

CI now checks keyboard entry, confirmation-dialog focus containment/return, reduced motion, 200% text scaling and landscape reflow in Chromium. Complete the manual device checks in `docs/DEVICE-ACCEPTANCE.md`: TalkBack announcements, actual Android browser focus return, text scaling, contrast in light/dark themes and screen-reader status behavior.

### P2 — Keep reusable policy in project profiles

Continue placing app-specific decisions in project profiles (release refs, workflow names, task names, package IDs and signing environment variables). Keep LocalVault-specific defaults and guidance out of generic UI logic.

### P3 — Validate the installable local web app

A web app manifest, product SVG icon and service-worker cache support are now included and shipped by both installer and self-updater. Confirm the Android browser's actual Add to Home screen presentation during physical-device testing using `docs/DEVICE-ACCEPTANCE.md`; the shortcut is still a client launch aid and cannot wake Termux automatically.

## Verification boundary

Repository CI can validate shell syntax, server behavior, API security, worktree handling, signing flows, network modes and updater safeguards. It cannot prove visual quality or Android installer hand-off on every device/browser. This audit does not claim physical-device validation; complete the recommended Android phone/tablet pass before calling the UI fully production-verified.
