# Android Termux DevConsole — Product, UX and Engineering Audit

**Original audit baseline:** `main` at `8fbc220f1fe13a19ccae4c6b2e3b101b36f08bca` (2026-11-02)  
**Current follow-up code checkpoint:** `fix/build-progress-state-and-ui-audit` at `5fea575c2166ba6bc92b01e204cbabffb7be4cd5` (2026-11-07)  
**Documentation synchronization commit:** `fdeedfdb5acfbb42e60cc82564ec5a5a10ad6578` (2026-11-07)  
**Branch relation at final review:** 12 commits ahead of `main` at `cfac017415c3ab1359ed21441bb897cc17fbd3d5`; 0 commits behind. No open pull request.  
**Latest CI:** [code checkpoint run 42382772223](https://github.com/kullurumanoj/Android-Termux-DevConsole/actions/runs/42382772223) and [documentation synchronization run 42384567262](https://github.com/kullurumanoj/Android-Termux-DevConsole/actions/runs/42384567262) both completed successfully.  
**Review date:** 2026-11-07  
**Scope:** Termux CLI, Python loopback server, mobile dashboard, offline recovery, updater, release-signing paths, tests, documentation and CI.

## Executive assessment

DevConsole has evolved beyond a terminal wrapper into a local-first Android build workspace. The five-step Studio flow, detached branch-specific worktrees, explicit Gradle network modes, server-side job polling and cancellation, cached offline recovery, keystore isolation and self-update path are meaningful strengths.

The most important gaps found in the original review were consistency and product-polish issues: release-ref policy was not profile-driven in the UI, the server accepted overlapping operations from separate tabs, and native alerts and a dense visual system interrupted the build flow. The current `main` line now contains the profile-driven release policy, server-side job admission, persistent build history, responsive Studio UI, and browser smoke coverage. This follow-up hardens GitHub run correlation, improves remote artifact navigation, reconciles stale branch instructions, and closes additional automated accessibility/offline test gaps.

## Findings and disposition

| Area | Finding | Priority | Disposition |
|---|---|---:|---|
| Product flow | The five-step Project → Branch → Sync → Build & execution → Result flow already provides useful progressive disclosure. | Strength | Retained |
| Source safety | Branch sync uses detached worktrees and preserves dirty worktrees rather than resetting or cleaning them. | Strength | Retained |
| Branch discovery | Branches are sorted by latest commit date and show commit metadata. | Strength | Retained |
| Build experience | Live task, elapsed time, last-output time, logs, cancellation and reconnect behavior avoid invented percentage progress. | Strength | Retained |
| Offline recovery | A service worker caches a dedicated recovery page with Termux restart instructions. The page uses a prominent red/orange `OFFLINE · DEVCONSOLE UNAVAILABLE` banner, a **Copy command** action for `android-devconsole --web`, and **Copy all commands** for the update/reinstall sequence. It cannot start Termux automatically; that is an Android/browser boundary. | Strength / limitation | Retained and covered by browser tests |
| Credentials | Keystore files use private permissions; signing passwords travel through stdin and are redacted from logs. | Strength | Retained |
| Local exposure | The server is loopback-only, uses a per-process token, checks Host/Origin and exposes a fixed action allowlist rather than arbitrary shell execution. | Strength | Retained |
| Release policy | Dashboard code compared the selected branch to literal `main` and named LocalVault, although the server already exposed `GITHUB_RELEASE_REF`. | High | UI now reads the profile value; the build API enforces the same ref for Release dispatches. |
| Job concurrency | Separate tabs/requests could start overlapping Git, Gradle, settings or update jobs. Browser button disabling did not protect the server. | High | Server now atomically admits one queued/running operation at a time and returns HTTP 409 for a competing request. |
| Visual hierarchy | The previous 760px layout, compact typography and dense step controls underused wider screens and made the phone UI feel like a utility panel. | High | Replaced the old color treatment with a restrained evergreen/ivory palette, stronger text contrast, warmer neutral background, consistent surfaces, larger touch targets and responsive spacing. Added bundled inline SVG action and workflow icons without a remote icon dependency. |
| Feedback | Native `alert()` calls interrupt the workflow and look inconsistent with the product. | Medium | Replaced with in-app toast feedback and a product-styled confirmation dialog for update installation. |
| Accessibility | Keyboard focus, reduced-motion behavior and active-step semantics were inconsistent. | Medium | Added a skip link, visible focus treatment, reduced-motion support and `aria-current="step"`. Full WCAG verification remains outstanding. |
| Job durability | Job metadata is in server memory; logs persist, but a process restart can make final job state unavailable to the browser. | Medium | Implemented: private atomic job index, bounded 60-build retention, restart recovery as `interrupted`, and a Recent Builds view with artifact metadata and saved logs. |
| Browser QA | API tests alone did not exercise the real dashboard interactions or responsive layout. | Medium | Added a Chromium Playwright smoke workflow at phone and desktop widths, testing all five steps, build completion, history and overflow, with screenshots uploaded as CI artifacts. The suite also verifies the in-app usage guide can be opened, navigated and read without mobile horizontal overflow. Physical-device/TalkBack validation remains necessary. |
| In-app help | Core workflow and advanced controls were discoverable but lacked a single detailed usage reference inside the dashboard. | Medium | Added **Workspace tools → How to use Studio**, covering setup, all five steps, signing, APK hand-off, history, updates, offline recovery and troubleshooting; mirrored the guide in `docs/USAGE-GUIDE.md`. |
| Repository governance | Documentation still pointed users to the older `feature/offline-online-workspace` line even though GitHub's default branch is `main` and contains the newer Studio implementation. | High | Corrected README bootstrap and offline-recovery instructions to `main`. Older Studio branches were not merged because they are behind/diverged from the canonical line. |
| Remote run correlation | The monitor could select the newest workflow/branch run even when it predated the current dispatch; history retained the run ID but not a navigable, verified URL. | High | Snapshot prior run IDs, match only a new post-dispatch `workflow_dispatch` run for the selected branch, validate the canonical URL, persist it, and expose an accessible Open run link in Recent Builds. |

## Recommendations for the next releases

### P1 — Expand durable job and artifact history

The server now persists bounded job metadata beside the existing private logs, recovers active jobs as `interrupted`, and presents Recent Builds with branch, commit, mode, duration, outcome, available local artifact names/sizes and saved logs. Local artifact downloads revalidate paths against the recorded build worktree. GitHub Actions artifacts remain hosted by GitHub and should be opened from their workflow run rather than copied into local storage.

### P1 — Keep browser regression coverage current

A Playwright Chromium suite exercises the five-step path, responsive layout, artifact/history panel and overflow at phone and desktop widths. It now also verifies offline recovery, profile-driven Release-ref disclosure, confirmation-dialog keyboard focus, reduced motion, landscape and 200% text scaling. Screenshots are review artifacts, not the only acceptance criterion. TalkBack and device-specific behaviors remain manual.

### P1 — Reconcile the canonical branch

GitHub confirms `main` is the default branch and its head is newer than the older Studio feature branches. Keep `main` as the release line; do not merge older branches back into it. README first-update instructions and the cached offline recovery instructions now use `main`. Revisit branch deletion separately; this implementation does not delete user-visible branches.

### P2 — Complete artifact lifecycle on-device

The history list exposes downloads for validated local APK/AAB outputs and now links to the exact correlated GitHub Actions run when available. Verify Android's download location and package-installer hand-off on a physical phone before release; remote artifacts remain on GitHub.

### P2 — Finish accessibility validation

CI now checks keyboard entry, confirmation-dialog focus containment/return, reduced motion, 200% text scaling and landscape reflow in Chromium. Complete the manual device checks in `docs/DEVICE-ACCEPTANCE.md`: TalkBack announcements, actual Android browser focus return, text scaling, contrast in light/dark themes and screen-reader status behavior.

### P2 — Keep the user guide synchronized

The detailed help reference is available both inside Studio at **Workspace tools → How to use Studio** and in `docs/USAGE-GUIDE.md`. Update both when workflow steps, profile settings, signing or artifact behavior changes; the Chromium suite checks that the in-app guide remains accessible.

### P2 — Keep reusable policy in project profiles

Continue placing app-specific decisions in project profiles (release refs, workflow names, task names, package IDs and signing environment variables). Keep LocalVault-specific defaults and guidance out of generic UI logic.

### P3 — Validate the installable local web app

A web app manifest, product SVG icon and service-worker cache support are now included and shipped by both installer and self-updater. Confirm the Android browser's actual Add to Home screen presentation during physical-device testing using `docs/DEVICE-ACCEPTANCE.md`; the shortcut is still a client launch aid and cannot wake Termux automatically.

## Verification boundary

Repository CI can validate shell syntax, server behavior, API security, worktree handling, signing flows, network modes and updater safeguards. It cannot prove visual quality or Android installer hand-off on every device/browser. This audit does not claim physical-device validation; complete the recommended Android phone/tablet pass before calling the UI fully production-verified.


## 2026-11-02 hardening pass — present on `main`

The following source-level remediations are included in the canonical `main` branch at `8fbc220f1fe13a19ccae4c6b2e3b101b36f08bca`.

| Area | Change |
|---|---|
| Browser security | Replaced `unsafe-inline` script/style allowances with per-response nonces for the dashboard and offline page; added `frame-ancestors 'none'`, `form-action 'self'` and disabled inline event/style attributes. |
| Signing uploads | The temporary native-picker upload is removed after the local-key configuration attempt, on success or failure. Unused picker uploads older than 24 hours are cleaned on the next upload. Permanent signing copies are not removed. |
| Build history | Orphaned `dashboard-<job-id>.log` files are removed whenever bounded history is persisted. Clearing history removes those logs while preserving APK/AAB outputs. |
| Remote cancellation | A cancellation received before GitHub exposes the run ID keeps polling; once the matching run appears, Studio cancels it. If GitHub never exposes it, the job log warns that manual cancellation may still be required. |
| Updater | Failed self-updates now remove files newly created during the failed install, and check dashboard/service-worker JavaScript syntax when Node.js is available. Repository CI remains the mandatory syntax gate. |
| Profile safety | APK/AAB paths must remain relative to the build worktree; Gradle task lists are constrained to task-name tokens. |
| Dashboard/PWA | Removed the portrait-only manifest restriction, refreshed offline recovery styling to match Studio's neutral/evergreen palettes, and removed a duplicate `/api/jobs` handler. |
| CI/repository hygiene | Push CI now runs on every branch; duplicate ignore patterns were consolidated. Regression tests cover nonce CSP, temporary keystore cleanup, history-log retention, updater rollback and delayed remote cancellation. |

### Repository setting requiring an owner action

GitHub reports `main` as unprotected (`protected: false`) as of 2026-11-02. A repository owner should enable the rules described in [docs/BRANCH-PROTECTION.md](docs/BRANCH-PROTECTION.md), including the required `shell-tests` status check. The guide documents the required action; it does not enable protection automatically.

The hardening changes are already present on `main`. The associated GitHub Actions run completed successfully: [DevConsole tests — run 41465666316](https://github.com/kullurumanoj/Android-Termux-DevConsole/actions/runs/41465666316). Physical Android acceptance remains a separate manual gate; complete [docs/DEVICE-ACCEPTANCE.md](docs/DEVICE-ACCEPTANCE.md) before describing the release as device-verified.


---

## Full audit follow-up — 2026-11-04

**Audit scope:** web/server.py, web/index.html, web/update_support.py, bin/android-devconsole, CI workflows, tests, Termux install/upgrade instructions, build/signing/installer flows, history retention, Git worktree handling, and mobile dashboard UX.

**Audit baseline:** the tested branch-selector implementation at fix/branches-pruning-latest-auto-select-and-commit-time, commit fb0f1136e7bad00f2d36f1d5a760f010394a94ab. The audit implementation was reconciled onto integration/audit-refresh-and-ux from the then-current main baseline. The integration preserves the source-branch updater and metadata fixes subsequently delivered by PRs #9, #10 and #11, plus the reviewed custom mobile branch picker and first-page-only updates bar. The integrated changes are delivered through the CI-validated pull request rather than by merging this historical audit ref directly.

### Findings and disposition

| Priority | Area | Finding | Disposition |
|---|---|---|---|
| P1 · owner action | Repository governance | GitHub reported main as unprotected (protected: false) when checked on 2026-11-04. Changes can therefore bypass the documented pull-request/status-check discipline. | **Open.** Repository owner should activate the ruleset in [BRANCH-PROTECTION.md](docs/BRANCH-PROTECTION.md), require the shell-tests check, block force pushes, and restrict deletion. This is a GitHub repository setting, not a source-code change. |
| P1 · release gate | Physical Android validation | CI can exercise Chromium and mocked Termux/Git/Gradle integrations, but cannot certify Android's document picker, shared Downloads, Package Installer, external-app permission, or TalkBack behavior on the actual device. | **Open manual gate.** Complete [DEVICE-ACCEPTANCE.md](docs/DEVICE-ACCEPTANCE.md) on a physical phone before calling a release device-verified. |
| P1 · fixed in audit branch | Release signing | Local Release signing previously relied on a profile flag for signature verification; a generic profile could select Local signing yet leave this check disabled. The CLI also inferred signature/metadata defaults from the LocalVault application ID, coupling a reusable tool to one consumer. | Removed the LocalVault package special case, made profile defaults explicit, and made Local-signed Release validation require a verified APK signature. The LocalVault example profile continues to opt into signature and metadata validation. |
| P2 · fixed in audit branch | Branch sync | The branch API intentionally lists local-only branches, but sync always attempted to fetch the branch from the configured remote. Selecting a legitimate local-only branch therefore failed. | Sync now fetches an available remote ref, otherwise uses the verified local branch ref; it fails clearly if neither exists. Added an integration regression test. |
| P2 · fixed in audit branch | Build history retention | The old 60-entry cap applied to every DevConsole operation, not just builds. Branch fetches, profile switches and settings actions could evict build records before the UI's stated 60-build history limit. | Retention is now split into 60 build records and 40 non-build operation records, with matching log pruning. Added a mixed-record retention test. |
| P2 · fixed in audit branch | Clear history | The history page's confirmation implied that logs would remain, while the endpoint actually removed every completed operation and its logs. | The action now clears only terminal build records and their matching logs. Non-build operation records/logs and APK/AAB outputs are preserved. Copy and confirmation wording now match server behavior. |
| P2 · fixed in audit branch | Documentation correctness | The publishing guide called this private repository public and suggested unauthenticated HTTPS cloning. Branch docs also named a dated LocalVault feature branch as an enduring instruction. | Publishing now uses authenticated GitHub CLI cloning. Branch instructions are generic and describe local-only refs and date/time display. |
| P3 · fixed in audit branch | Mobile UI density | Explanatory paragraphs were always visible throughout the five-step workflow and setup screens, including the build screen. | Replaced repetitive prose with native, keyboard-accessible Learn more disclosures. Core actions, current state, and safety-critical warnings remain visible by default. Browser tests check disclosure state and interaction. |
| P2 · follow-up recommended | Log storage | Live output is bounded in memory and log responses are limited to the last 1 MiB, but the on-disk log writer has no per-job byte ceiling. A very verbose or stuck job can consume Termux storage. | **Open.** Add bounded on-disk logging/rotation with an explicit truncation marker and regression tests. Preserve enough tail output for diagnostics. |
| P2 · follow-up recommended | Manual installer atomicity | install.sh replaces the CLI and each web runtime file sequentially. An interruption or late filesystem error can leave a mixed-version installation, unlike the self-updater which stages files and rolls them back on failure. | **Open.** Stage all install targets, back up existing files and roll back on any error; atomically update install-state only after all files are installed. Add interruption/failure tests. |
| P3 · minor | Optional Termux utility dependency | install.sh treats termux-open as mandatory even though it is only needed for direct Android installer hand-off; APK export to Downloads and local/GitHub builds can work without it. | **Open.** Keep Git/Python/etc. mandatory, but make termux-tools/termux-open an optional capability detected in Device readiness, or make the hand-off command report a clear optional dependency. |
| P2 · follow-up recommended | Maintainability | The CLI, HTTP server, and dashboard are large single-file modules. This makes future feature work and review harder, though the current test suite exercises the main workflow. | **Open.** Split only in a dedicated refactor with no behavior changes, retain the updater's staged rollback model, and keep source/installed file mapping explicit. |
| P2 · follow-up recommended | Accessibility | Chromium covers responsive layout, reduced motion, keyboard focus for key dialogs, and 200% text scaling. This is not a substitute for screen-reader testing on Android. | **Open manual gate.** Verify TalkBack labels, focus order, dynamic status announcements, landscape, and native picker flows on-device. |

### Additional areas reviewed

- **Local build safety:** the source checkout is kept separate from build worktrees; dirty worktrees are not reset or cleaned; worktree sync uses fast-forward-only updates and preserves diverged/dirty worktrees.
- **API/browser security:** dashboard binds to loopback only, authenticates API requests with a per-server token, applies a nonce CSP, restricts actions to a fixed allowlist, validates artifact paths, and does not expose the private keystore path to browser state.
- **Credentials:** passwords are passed through standard input or transient environment variables; they are not intended to be persisted in profiles, signing-state files, job-history metadata, or logs. Transient native-picker uploads are removed after the local-key action.
- **Updater:** uses the authenticated GitHub CLI credential in process memory, strips authorization on cross-host redirects, bounds downloads, validates staged files, and has rollback tests.
- **APK handling:** validates ZIP integrity and Android package structure; local and GitHub-signed Release builds now require signature verification; APK export and installer hand-off canonicalize artifact paths, allow symlinks only when their final target remains inside the selected build worktree, and reject links that escape it; downloads are byte-compared before being finalized; installer hand-off does not claim that Android completed installation.
- **Installation/update behavior:** the self-updater uses staged replacements and rollback, while the shell installer still has the manual-install atomicity gap listed above.
- **CI coverage:** syntax, shell, updater, dashboard API, branch/worktree, history, signing, and Chromium browser tests run in GitHub Actions. These are automated checks, not physical-device certification.

### Audit recommendation

The reconciled audit implementation was integrated into `main` by PR #14 on 2026-11-04 (`0196a6c5996520f1b3cfc5618dae48a3019f354d`). The PR and post-merge `main` CI runs passed, including the mobile/desktop Chromium suite. The original audit ref was not merged directly because it predated the updater fixes; PR #14 reconciled those changes with the then-current `main` baseline and retained the newer branch-picker work. Before the next production release, activate main branch protection and complete the physical Android acceptance checklist. Keep the open log-size, installer-atomicity, optional-dependency and modularization work as separate follow-ups.


---

## Glass UI refinement — 2026-11-07

### Visual treatment

The dashboard now uses a shared glass-surface token set for the workflow panel, project cards, update bar, step navigation, settings/history panels, branch and form selectors, notices, dialogs, and transient feedback. Light and dark themes each define translucent fills, readable borders, inner rim highlights, and restrained shadows. The background uses soft theme-matched color blooms to make the translucency perceptible without reducing contrast.

Backdrop blur is progressively enhanced with a stronger opaque fallback when `backdrop-filter` is unavailable. Structural surfaces draw their blur on an isolated pseudo-element rather than the container itself, so fixed-position selectors keep their viewport-relative positioning. Warning/success/error notices, history status chips, transient toasts, and artifact-readiness hints keep their established semantic theme fills and text colours; the glass rim does not dilute status contrast. Form fields also retain solid theme-aware fills with a glass rim, rather than becoming translucent, to preserve text clarity across input and password entry. Dense branch/history rows retain their established theme surfaces for legibility and to avoid unnecessary GPU work on phones. The build log remains a deliberately opaque high-contrast surface. No workflow, API, storage, update, or signing behavior was changed.

### Regression coverage

The Chromium browser suite checks the shared glass pseudo-layers and floating overlays in both Light and Dark themes for active backdrop filters, translucent fills, and inner rim highlights; the existing narrow-viewport keyboard test protects fixed menu positioning. It also captures a light-theme mobile screenshot in addition to the existing dark mobile and desktop screenshots. Physical Android validation remains necessary for actual browser/GPU rendering, OLED contrast, and scroll performance.

---

## UI audit follow-up — 2026-11-07

**Baseline:** `main` at `cfac017415c3ab1359ed21441bb897cc17fbd3d5`.

### Findings and fixes

| Area | Root cause | Remediation |
|---|---|---|
| Build restoration across tabs | `restoreBuildProgress()` previously trusted the per-tab remembered job ID before querying server-side jobs. A remembered terminal failure could therefore mask a newer queued/running build started in another tab. | Query server-side jobs first, select the newest active local/GitHub build by start time, and use the remembered ID only when no active build exists. |
| New-attempt progress | The new attempt changed the status text but did not centrally reset all previous run state and status styling before the POST. A stale failure tone, exit code, notice, elapsed time, log or job ID could remain visible during submission or after a failed submission. | Reset the shared build presentation and remembered ID before submitting; present a distinct “Build was not started” state when the API rejects the new request before returning a job ID. |
| Release dialog accessibility | The release-password dialog did not associate its visible title and explanatory paragraph with the dialog element. | Add `aria-labelledby` and `aria-describedby` references and verify dialog naming, description, initial focus and focus return. |
| Offline recovery touch target | Copy controls were 38px high, below the 44px minimum used for primary mobile controls. | Raise copy-button height to 44px and suppress active transform feedback for reduced-motion users. |
| Branch-fetch readiness | Continue could remain enabled against a previously cached branch while a remote fetch was still running, or after the fetch failed. | Lock Continue as soon as Fetch branches starts. Require both a successful fetch job and a successful branch-list refresh before unlocking; keep it locked after failure until retry succeeds. |
| Worktree-sync readiness | A prior successful sync could leave Continue enabled while a new sync was in progress or after the new sync failed. | Invalidate readiness at sync start, disable Continue through queued/running states, and unlock only after refreshed profile data confirms the selected branch's build worktree is ready. |
| Mobile Appearance selector | The small-screen rule .theme-control span { display:none } hid nested selected-value and option-label spans as well as the decorative Appearance label. | Narrow the rule to the direct label only; preserve and test visible System/Light/Dark labels and System-mode response to Android color-scheme changes. |
| Source picker behind glass workflow surface | The new isolated glass surface made the Studio Updates bar its own stacking context, so the branch popup's local z-index could not rise above the next workflow panel. | Raise the update bar stacking level only while its source menu is open, then remove the state on every close path; the browser suite verifies the menu remains clickable and that the stack promotion is cleared after selection. |

### Regression coverage

The Chromium browser suite now covers stale per-tab failure versus a newer active server job, failure followed by a new queued/running/completed build, failed branch-fetch followed by a successful retry, failed source sync followed by a successful retry, Continue-button gating during asynchronous operations, visible mobile theme option labels, System-mode response to OS theme changes, SVG sprite reference and fixed-size consistency, release dialog accessible name/description/focus return, and offline recovery copy-button touch size/reduced-motion behavior.

### Documentation synchronization — 2026-11-07

- Inventoried all tracked Markdown guides and reviewed the README, audit, contribution/publishing guidance, branch-protection guide, device checklist and standalone usage guide against the current source.
- Checked the two user-facing documentation surfaces separately: the in-dashboard **Workspace tools → How to use Studio** guide in `web/index.html`, and the cached offline recovery page in `web/offline.html`.
- Added `docs/DOCUMENTATION-INDEX.md` so maintainers can find each maintained document, the in-dashboard guide, the offline page, the CLI help entry point and the tests that cover them.
- Synchronized the README and both copies of the Studio usage guide with the red/orange offline status banner, the launch-command copy button and the update/reinstall copy button. Clarified that the page cannot start Termux by itself.
- Expanded the Chromium browser test to check the offline banner treatment and the exact text written by both copy actions, in addition to the existing 44px touch-target and reduced-motion checks.
- Historical audit/release notes remain historical; current implementation and CI status are recorded separately rather than rewriting dated findings.

### Verification boundary and remaining work

The original UI code checkpoint `5fea575c2166ba6bc92b01e204cbabffb7be4cd5` passed [GitHub Actions run 42382772223](https://github.com/kullurumanoj/Android-Termux-DevConsole/actions/runs/42382772223). The documentation and browser-test synchronization commit `fdeedfdb5acfbb42e60cc82564ec5a5a10ad6578` also passed [GitHub Actions run 42384567262](https://github.com/kullurumanoj/Android-Termux-DevConsole/actions/runs/42384567262). Physical Android acceptance remains mandatory for TalkBack, OEM keyboard/viewport behavior, clipboard behavior in the target browser, downloads, native file picker, Package Installer, visual contrast, and the performance/appearance of the glass surfaces on the target browser/GPU.


---

## Comprehensive source-level audit follow-up — 2026-11-07

**Scope revisited:** repository governance, Termux installer, CLI dependency handling, Python server/job lifecycle, dashboard state restoration, PWA/offline recovery, signing and artifact handling, all maintained Markdown, in-dashboard help, CI and automated tests.

### Source-level findings addressed in this pass

| Area | Audit finding | Change and evidence |
|---|---|---|
| New workflow state | An explicit **Start new workflow** selection left the previous terminal build ID in `sessionStorage`, so reload/refresh could reopen the old result. | Clear the current tab's resume pointer and stale in-memory state; keep the old job, APKs and logs in Build history. A browser regression covers same-tab reload and Refresh. |
| Job-log storage | Job log files had no per-job byte ceiling, and one very long output line could inflate the in-memory API response. | Cap each saved log at 4 MiB with explicit truncation; cap live output/API memory at 1 MiB and 4,000 lines; mark truncated downloads. `tests/job-history-test.py` covers disk and memory bounds. |
| Installer consistency | Manual `install.sh` replaced runtime files sequentially without rollback if a later replacement failed. | Stage runtime files, generated wrappers, shortcut and install-state beside destinations; replace via same-filesystem rename and restore prior files on ordinary replacement failure. `tests/smoke-test.sh` injects a mid-transaction failure and verifies the prior CLI, server and dashboard remain byte-identical. This is not a power-loss/SIGKILL recovery journal. |
| Optional Termux tools | The installer treated OpenSSH and `termux-open` as required although SSH and direct APK hand-off are optional. | Require only the core Git/Python/coreutils/findutils tools. Report OpenSSH and termux-tools as optional; builds and APK Downloads export do not depend on them. README, maintainer guide, standalone guide, in-app help and device checklist now align. |

### Repository-wide review summary

- Rechecked all tracked Markdown guides, in-dashboard help, the offline recovery page, CLI help/installer output, shell/Python test inventory, CI workflow and source entry points.
- Confirmed offline recovery remains a separate static page with manual Termux restart instructions; it cannot wake Termux or display cached job/profile data.
- Confirmed Release signing remains profile-driven and secrets are not written to profiles/history; artifact routes remain worktree-constrained and downloads are size-bounded.
- Confirmed source sync retains its non-destructive Git safeguards and the server admits only one queued/running operation across tabs.
- Kept README, usage guide and in-dashboard help synchronized with the optional installer integration boundary.

### Remaining release gates

1. **Repository owner action:** verify and enable the `main` branch ruleset in [BRANCH-PROTECTION.md](docs/BRANCH-PROTECTION.md), requiring `shell-tests`, blocking force pushes and restricting branch deletion. The source changes do not enable repository settings.
2. **Physical Android acceptance:** complete [DEVICE-ACCEPTANCE.md](docs/DEVICE-ACCEPTANCE.md) on the target phone. TalkBack, OEM browser/keyboard behavior, 200% scaling, GPU glass rendering, clipboard, Termux storage, APK hand-off, Package Installer and offline shortcut behavior cannot be fully proven by CI.
3. **Maintainability refactor:** the CLI, server and dashboard remain large single-file modules. Keep modularization as a dedicated behavior-preserving project with parity tests rather than mixing it into a bug-fix release.
4. **Hard interruption boundary:** installer rollback covers ordinary failed replacements and handled termination signals; sudden power loss or forced process kill during the multi-file rename sequence is outside this transaction's guarantee.

Do not describe the product as fully device-verified until the repository owner and physical-device release gates are recorded as passed.


---

## Glass depth and motion refinement — 2026-11-07

### Changes made

- Extended the shared surface system with stronger but restrained panel elevation, inner highlights, richer card/history depth and consistent interaction timing.
- Added one motion vocabulary for workflow and workspace-tool entrances, card arrivals, selector/dialog openings, stepper state, hover/pressed feedback and keyboard focus.
- Added a dedicated build-activity rail. It remains indeterminate while queued/running and settles to distinct completed, failed, cancelled or interrupted states. It intentionally does not fabricate a Gradle percentage.
- Reduced backdrop blur on narrow phones, tightened the short-landscape layout and retained the existing opaque build-log surface.
- Preserved the existing light/dark semantic palettes, glass fallback when backdrop-filter is unavailable, fixed-position menu stacking, mobile touch sizing and reduced-motion preference behavior.
- Synchronized README, standalone usage guidance, in-app help, documentation index and physical-device checklist.

### Regression coverage added

The Chromium browser suite now asserts that workflow step navigation starts the expected entrance motion, a completed build turns off the indeterminate rail and presents its terminal state, and workspace-view entrance animation is suppressed under reduced-motion emulation. Existing browser tests continue to cover theme contrast, glass surfaces, offline recovery, narrow viewports, 200% text scaling, landscape width, keyboard navigation, touch targets, build lifecycle, history and artifact downloads.

### Remaining work and verification boundary

- The incoming workflow/view and component entrance paths are covered. A dedicated animated page-exit choreography is not yet implemented; navigation currently prioritizes immediate focus/ARIA state changes and does not delay hiding the outgoing screen. Add exit motion only with a regression-safe focus/visibility design.
- Browser CI validates Chromium behavior with a mocked local API. It does not validate the target phone's Android System WebView version, TalkBack announcements, frame pacing, OLED rendering, thermal behavior or long-running GPU cost.
- Run the device acceptance checklist after installing this branch on the target Android/Termux environment. Do not call the UI/device acceptance complete based on CI screenshots alone.


## Content-first dashboard UX pass — 2026-11-08

### Audit findings

The mobile dashboard exposed operational diagnostics at the same hierarchy as primary workflow actions. The main examples were absolute checkout/worktree paths in the project summary, raw commit identifiers in branch/sync/update metadata, Gradle task and job state strings, visible build logs, verbose device setup copy, and absolute APK paths plus transfer output in the result screen. These details are useful during troubleshooting but add noise to routine build/install flows.

### Changes applied to main

- Reworked the result screen into separate Debug and Release APK cards. The default view now shows readiness, APK filename and file size, with direct Install and Copy to Downloads actions. Full build paths are preserved in per-artifact Technical details and can be copied directly.
- Moved project checkout, isolated worktree, repository/profile path and branch configuration into a collapsed Technical details section. The project summary now leads with the configured project, target branch and worktree-isolation state.
- Collapsed live Gradle output, transfer output and saved build logs. Copy/share-log actions remain available; no diagnostic output was discarded.
- Humanized build/sync/branch-fetch statuses and common Gradle task labels. Short commit identifiers remain visible where useful; full revisions and exit code are available in technical disclosures.
- Simplified pre-build readiness states and APK export guidance while preserving the necessary storage permission command and Termux hand-off explanation.
- Simplified branch-fetch failure messaging; the full fetch error is preserved in a collapsed Fetch diagnostics panel. GitHub workflow selectors now show workflow names rather than `.github/workflows/...` paths, with the selected path under Workflow file details.
- Simplified build-history summaries and source-update messages. Commit identifiers and update errors are separated from the normal update headline.
- Kept advanced settings and the detailed help guide available as deliberate troubleshooting/configuration surfaces.

### Regression coverage updated

- Updated Playwright assertions for project paths now residing in technical details, human-readable progress statuses/task labels, and the simplified branch-fetch notice.
- Added assertions that project paths, APK technical details and result logs are collapsed by default.
- Existing build cancellation/resume, history artifact-download, branch selection, storage readiness, release-signing and responsive-layout tests were preserved.

### Verification boundary

The HTML/JavaScript source and test selectors were reviewed for unique element IDs and matching new controls. The Playwright suite was updated but **not executed in this editing session** because no repository checkout/browser runner was available through the connected GitHub interface. The latest commit did not report any GitHub combined status checks. Run `python tests/dashboard-browser-test.py` in the DevConsole development environment, then complete the physical Android acceptance checks for the target browser and Termux installation before calling this UI pass device-verified.


## 2026-11-08 follow-up — theme selector and workflow consistency

The canonical `main` dashboard uses the shared searchable-select component for Appearance, styled with the same translucent glass surface as the rest of Studio. While open, the menu is portalled to `document.body` and positioned against the trigger using the visual viewport, so header/card stacking contexts cannot trap it. It closes on selection, outside pointer input, Escape, page visibility changes, and workflow navigation. Browser coverage exercises touch, keyboard, outside-click dismissal, viewport bounds and glass rendering; physical-device/TalkBack confirmation remains a manual gate.

The workflow panel IDs now follow the visible five-stage order (`step1` through `step5`). Navigation, build resume, result navigation, operation placement and browser selectors use the same numbering; the former offset mapping and legacy `step6`/`continue5` identifiers are removed. README, audit, documentation index and device acceptance checklist describe the combined **Build & execution** stage consistently.


## 2026-11-08 follow-up — glass Appearance menu

The Android-native Appearance sheet was visually inconsistent with Studio's glass UI. Appearance now uses the shared custom selector, but its open menu is mounted at the document root rather than under the glass header. It remains fixed to the trigger, accounts for visual-viewport changes, uses the theme's translucent glass tokens and closes on selection/outside tap/Escape/navigation. The native select remains the source of truth for `system`, `light` and `dark` values and local-storage persistence. Automated touch/keyboard/portal assertions are included; Android browser rendering still needs device confirmation.


## 2026-11-08 follow-up — contextual operation actions

The operation dock's three controls were visually noisy when displayed together on every operation. `View output` is now hidden until non-empty diagnostic output exists. `Copy logs` lives inside the expanded output panel, so it appears only while the user is inspecting output. `Dismiss` is a compact close affordance in the status header and is shown only after an operation reaches a terminal state. The dock remains mounted within the panel that launched the operation; browser regressions cover action visibility, expansion, dismissal and hiding the dock after navigating away from its origin step.


## 2026-11-08 follow-up — operation feedback belongs to its screen

The shared operation dock is now a transient progress indicator, not a second diagnostics toolbar. Branch fetch, APK install and APK copy already have dedicated screen-level diagnostics and copy-log controls, so the generic dock is hidden as soon as those jobs become terminal; their own branch/transfer feedback remains the source of truth. Successful operations also leave their contextual success state on the originating screen and automatically hide the generic dock (the Studio self-update keeps its short restart state until reload). For operations without a dedicated diagnostics surface, **View output** appears only when non-empty output exists, **Copy logs** is shown only inside expanded output, and **Dismiss** is shown only for a terminal failure/unknown result. This prevents completed Copy APK cards from displaying a duplicate View output / Copy logs / Dismiss row above the existing Transfer output section.


---

## 2026-11-11 — Product-wide Studio UX overhaul

**Implementation branch:** `feat/studio-11-out-of-10-ux-overhaul`  
**Base:** `main` at `9a09cf9ff333eb0a98dcdc40c7577b38936f6f1a`  
**Scope:** all five build stages, header/update controls, project management, Java selection, Workspace Tools, Backup & Restore, dashboard asset delivery, installer/self-updater integration and browser regressions.

### Product and visual changes

- Replaced the tall Studio Updates panel with a compact source-status row. Branch selection, update checks, last-updated information and technical update details now live inside an expandable **Manage** surface.
- Moved project removal out of the primary project actions and into a clearly labelled **Project actions** disclosure. The existing confirmation, active-job guard and non-destructive removal behavior remain unchanged.
- Reworded the Project, Branch, Prepare and Build stages in task-oriented language. Project safety is explained as a separate working copy rather than leading with Git worktree terminology.
- Reduced the workflow stepper height and added a progress track whose accessible label announces the current step.
- Reframed the three execution modes around where the build runs. The Java panel is hidden for GitHub Actions and loaded only when a local execution mode is selected. Java compatibility diagnostics remain available on demand.
- Rebuilt Backup & Restore into separate expandable Create and Restore flows. The default view now prioritizes encryption/passphrase safety and the user action. Backup inventory, restore internals, toolchain verification and fresh-install recovery instructions are progressive disclosures; all existing input IDs and API actions are retained.
- Applied one product-level visual language across surfaces, typography, controls, cards, status states, spacing, responsive layouts, dialogs, focus treatments and reduced-motion behavior in both themes.

### Runtime and delivery changes

- Extracted the dashboard's stylesheet into `web/studio.css` and its runtime into `web/studio.js`; `web/index.html` now owns semantic layout and references those versioned assets.
- Added loopback-server routes for both assets with explicit MIME types and no-cache headers. The server continues to expose only fixed static asset paths and the existing API allowlist.
- Updated the installer to stage CSS and JavaScript with the rest of the runtime in the same rollback-aware transaction.
- Updated the self-updater's required archive manifest, validation and staging map so the new assets are validated and rolled back with the server and dashboard.
- Restricted per-response CSP nonces to inline script/style tags; the same-origin external runtime is allowed by the existing `'self'` policy without a needless nonce.

### Regression coverage

- Added browser checks for the JDK panel's visibility when switching between local and GitHub build modes.
- Added mobile and desktop Backup & Restore navigation, default disclosure state, passphrase field visibility, inventory expansion, restore expansion, development-tool disclosure and horizontal-overflow checks, with additional screenshots.
- Added server tests for separately served CSS/JS MIME types, cache policy, CSP and HTML references.
- Extended installer smoke checks to prove both assets are installed and restored by a failed staged upgrade.
- Extended updater fixtures and rollback/installation assertions to include both assets.
- Updated local verification to syntax-check the external dashboard runtime directly.

### Verification boundary

Repository-level checks are being run against this branch after the complete file and test updates. CI/browser screenshots do not certify actual Android rendering, TalkBack, APK hand-off or restore-on-device behavior. Complete `docs/DEVICE-ACCEPTANCE.md` on the target Termux device before calling this release device-verified.


# Security hardening implementation follow-up — 14 November 2026

This section records the implementation state on `security-hardening/phase-1-to-6` after the six-phase handover. It supersedes any implication in earlier audit notes that source-level presence alone proves end-to-end acceptance.

## Phase disposition

| Phase | State | Implemented in source | Remaining acceptance / limitations |
|---|---|---|---|
| 1 — Trust boundary and signing | **Partially complete** | Repository/branch/commit/worktree trust gate; first-run consent; reset on changed identity; untracked regular-file contents and symlink target fingerprinting; bounded fingerprint work; sanitized Gradle child environment; explicit local Release signing consent; secret cleanup/redaction paths. | Termux does not sandbox same-user imported code. Trusted Gradle-side signing still exposes the signing file and requested signing values to project code for that explicitly consented operation. Post-build DevConsole signing is not the universal path. Device threat-model acceptance is outstanding. |
| 2 — Gradle, artifact integrity and provenance | **Implemented in source; runtime verification pending** | Central verified Gradle launcher; Release requires supported verified distribution; job-scoped output snapshots and hashes; shared APK/AAB validator; server artifact collection invokes it; Release validation fails closed; download API and UI use recorded validation state; terminal CLI validates Release APK and AAB outputs; optional Release signer fingerprint is checked; AAB validation requires a profile-pinned bundletool SHA-256. | No real APK/AAB build or certificate verification was executed in this handover. Bundletool updates require the owner to independently verify and refresh the profile hash. Device and Play Console acceptance remain outstanding. |
| 3 — Transactional restore and archive limits | **Partially complete** | Preflight, staging, journal and rollback for DevConsole-managed filesystem roots; archive member, per-file and aggregate expanded-size limits; actual extracted-byte checks; duplicate/path/symlink/conflict checks; compressed input, path length/depth and compression-ratio limits. | Package-manager reinstalls, Java alternatives and other external installer side effects are not part of one globally reversible filesystem transaction. The recovery report must be followed on-device; interruption/low-storage acceptance remains outstanding. |
| 4 — Bounded jobs and logs | **Implemented in source; runtime verification pending** | Bounded worker/queue admission and duplicate guard; server streaming log cap/tail marker; CLI streaming writer retains a 4 MiB tail, uses private file permissions and rejects symlink destinations. Regression tests were added for queue/log behavior. | The tests have not been run in this environment. The CLI and server use separate implementations with the same bounded-retention goal rather than one shared writer module. |
| 5 — Metadata, diagnostics, CI and governance | **Source implementation substantially complete; external acceptance pending** | Diagnostics redaction and preview; user-selectable inclusion of logs, history and repository metadata; immutable workflow action pins; branch triggers and least-privilege workflow policy; offline static-check script; static project module/application-ID and literal defaultConfig version source/confidence; declared flavor/build-type candidate lists; validated, profile-scoped manual overrides for application ID, version name/code, product flavor and build type; JDK resolver marks conflicting/out-of-table AGP as unknown rather than guessing. | Dynamic Gradle model discovery is deliberately not executed automatically; manual values must be checked against the trusted project or release artifact. CI has not produced a usable test result in this handover. No repository ruleset/settings were changed. |
| 6 — UI, resilience and modularization | **Partially complete** | Offline exponential backoff/manual retry; trust state and artifact validation/provenance status in the UI; static metadata confidence/source shown in Project details; existing glass fallback/reduced-motion patterns retained. | The broad source/CSS modularization and accessibility/responsive polish items are not all completed. Browser and target-device/TalkBack visual acceptance have not been run. |

## Additional changes in this follow-up

- Trust fingerprints now include contents of untracked regular files and symlink targets, with bounded file count/size and fail-closed handling.
- The server runs the common APK/AAB validation helper before recording build outputs; Release outputs are not accepted/downloadable if validation is invalid or incomplete.
- The terminal CLI validates Release APKs and requested/produced Release AABs. AAB validation requires a profile-configured bundletool executable and SHA-256 pin; Release signer pinning remains available through `RELEASE_EXPECTED_SIGNER_SHA256`.
- Diagnostics exports can omit logs, saved history and repository/build identifiers independently.
- CLI logs are streamed through a 4 MiB bounded-tail writer.
- Backup restore rejects compressed inputs above 1.9 GB, paths above 1,024 UTF-8 bytes or 32 components, and declared expansion ratios above 500:1.
- Static import also detects only unambiguous literal `defaultConfig.versionName` and numeric `versionCode`, and exposes declared flavor/build-type candidates without selecting variants. Studio accepts validated, profile-scoped manual overrides for application ID, version name/code, product flavor and build type, recording their user-verified provenance. Unknown or conflicting AGP versions do not inherit stale compatibility rows; automatic JDK selection/installation pauses until the user verifies official requirements and makes an explicit manual choice.

## Verification boundary

No local test command was executed during this GitHub-connected implementation session: this session had repository read/write access through the GitHub integration but did not have a local checkout/runtime in which to execute `bash tools/devconsole-local-checks.sh`. The test files and local script were updated, but they are **not reported as passing**.

GitHub Actions run 43562513687 was created for commit `56cf3cf73952ca0fcd452036209afd7991c116df`, but its `shell-tests` job completed with a failure before any steps were recorded. GitHub returned no job steps and the job log was unavailable, so this is **not evidence that the test suite ran or that source assertions failed**. CI remains unverified. No APK/AAB was built, no signature was checked with real Android SDK tools, no Play Console operation was performed, and no browser/device/TalkBack test was run. Complete `docs/DEVICE-ACCEPTANCE.md` on a disposable test project and target Termux device before treating this branch as release-verified.

The base `main` was `a0d8b6021dfe27f70b1fb7ac973e978f0d9097e4` at the start of this work. This follow-up was committed only to the implementation branch; `main` was not modified and no merge was performed.


---

## 2026-11-14 implementation delta — current branch follow-up

**Branch:** \`security-hardening/phase-1-to-6\`  
**Base:** \`main\` at \`a0d8b6021dfe27f70b1fb7ac973e978f0d9097e4\`  
**Implementation head before this audit update:** \`e2af24a535e909db7fa5f9f06006dd73b0fc84e5\`  
**Relation to main:** 54 commits ahead, 0 behind. Main was not modified.

### Source changes added after the six-phase handover

- **Gradle Wrapper cache integrity:** the fast path that trusted Gradle's extracted directory and \`.ok\` marker was removed. The retained native Wrapper ZIP is now only reused after it matches the project's pinned or official SHA-256, is copied into DevConsole's private cache, and is passed through DevConsole's safe ZIP validation and extraction. Offline mode without a verifiable digest fails closed. Added regressions for an unverified native cache and a verified ZIP reuse.
- **Restore transaction boundary:** generated shell/Gradle configuration (\`~/.bashrc\`, \`~/.config/android-devconsole/android-sdk-env.sh\` and \`~/.gradle/gradle.properties\`) is now snapshotted in the same write-ahead restore transaction. These files are written before the filesystem transaction commits; a failure in the post-extraction configuration callback rolls back both archive entries and generated settings. Added a late-callback failure regression. Termux package installation, Java alternatives, the DevConsole installer and the final doctor remain post-commit operations and cannot be claimed as globally atomic.
- **Expected Release signer workflow:** Studio now exposes a profile-scoped SHA-256 publisher pin. Adding, rotating or clearing the pin requires explicit confirmation; each change is recorded in a private, bounded per-profile rotation history. Local Release validation uses the configured pin for APK/AAB publisher matching. Added normalization, path/symlink, audit-history and AAB matching/mismatch tests.
- **Delivery integration:** the installer now deploys \`web/signer_policy.py\`; the self-updater's required-file manifest, syntax validation, staged install map and rollback tests include both \`project_security.py\` and \`signer_policy.py\`.
- **Verification script:** the new signer-policy regression is included in \`tools/devconsole-local-checks.sh\`.

### CI and runtime verification

GitHub Actions run [43602678148](https://github.com/kullurumanoj/Android-Termux-DevConsole/actions/runs/43602678148) was created for commit \`e2af24a535e909db7fa5f9f06006dd73b0fc84e5\`. Its \`shell-tests\` job failed before a runner was assigned: GitHub reported runner ID \`0\`, an empty step list, and no retrievable job log. This is **not evidence that the test suite executed**, and it is not being reported as a source-test failure or a pass. The local verification script was not executed in this GitHub-connected session.

No real APK/AAB build, real certificate inspection, Play Console upload, Android device/browser/TalkBack validation, restore-on-device interruption test or repository ruleset change was performed. These remain acceptance gates. The six-phase disposition above therefore remains partially complete where it already says runtime, device, external-setting or threat-model acceptance is outstanding.

---

## 2026-11-14 source follow-up — signer-history safety and verification coverage

### Fixes completed

- **Signer-history path safety:** rotation-history reads and writes now walk absolute directory paths with directory file descriptors and refuse symlinked path components. History files are opened with no-follow semantics, checked for regular-file ownership, private permissions and size limits, and written through a same-directory temporary file plus descriptor-relative atomic replacement. Malformed timestamps and action/fingerprint mismatches are rejected.
- **Signer-history regression coverage:** added checks for a symlinked configuration root, a symlinked history directory, a symlinked history file, malformed timezone-free timestamps, permission modes, and a missing profile history file when the shared directory already exists.
- **Smoke-test correction:** the installer smoke test previously passed `tools/keystore-manager.sh` to Python's bytecode compiler even though it is a Bash script. It now syntax-compiles every `.py` file under `web/`, `tools/` and `tests/`, plus the extensionless Python AAPT2 compatibility wrapper, and separately checks deployed security/runtime helper files after installation.
- **Local verification coverage:** the local script now syntax-checks every maintained Bash script and compiles every maintained Python module/test plus the extensionless Python AAPT2 wrapper. Removed a duplicate diagnostics-redaction test invocation.

### Verification boundary

These are source and test-harness changes. The test suites were not executed during this repository-editing pass, so no new test pass is claimed. The remaining non-source acceptance boundaries are unchanged: physical Android/TalkBack and APK hand-off tests, real APK/AAB/certificate validation, restore interruption and post-commit package-manager behavior, and the repository owner's branch-protection settings. The larger behavior-preserving CLI/server/dashboard modularization remains a separate refactor rather than a mixed-in security patch.


---

## 2026-11-14 staged server modularization — first extraction

- Extracted diagnostic-export sanitization into `web/diagnostics_export.py`. The module owns secret-key detection, token/URL/path redaction, recursive JSON sanitization and optional repository-metadata removal. The regression suite now imports and tests that module directly instead of loading the full HTTP server.
- Extracted GitHub Actions run-URL validation and post-dispatch run correlation into `web/workflow_runs.py`. These pure functions remain imported under the server's existing private names, preserving call sites and the server API. The integration test now exercises the extracted functions while retaining its handler-level delayed-cancellation scenario.
- Added both modules to installer staging, updater required-file validation/compilation/staging, updater rollback/installation fixtures and clean-install smoke assertions. The documentation index now records the modules.
- This is a behavior-preserving first cut, not the entire modularization backlog. The request handler/job lifecycle, profile state, CLI command groups, and dashboard state/rendering are still coupled to shared runtime state and require separate extraction slices. The CSS and dashboard JavaScript are still single runtime assets.
- No local test suite was run in this repository-editing pass. Source checks are included in `tools/devconsole-local-checks.sh`, but the changes are not marked test-passing until that script is run in a development environment.


## 2026-11-14 generated source-module architecture

- Split the CLI implementation into ordered shell fragments under `bin/cli-src/`, the Python server into ten ordered source sections under `web/server-src/`, dashboard CSS into ordered fragments under `web/styles/`, and dashboard JavaScript into ordered feature sections under `web/studio-src/`.
- Added `tools/build-devconsole-assets.py` to concatenate the source sections deterministically into the existing `bin/android-devconsole`, `web/server.py`, `web/studio.css` and `web/studio.js` files. The build tool supports atomic `--write` and stale-bundle `--check` modes. The local verification script now runs the bundle parity test; the existing installer/updater still deploy their previous single-file runtime assets.
- Extracted diagnostics redaction and GitHub Actions run correlation into standalone server helper modules. The server uses them when installed, with an inline compatibility fallback for one-step upgrades from older updaters whose file manifests do not yet know these module names. The installer, current updater and rollback tests deploy the standalone modules.
- The CLI, server, and dashboard now have ordered maintainable source sections while preserving their existing runtime entry points. The HTTP handler and job lifecycle remain in one Python module/class to preserve shared process state, but its project/profile, artifact/provenance, history, scheduling, read-route, write-route, worker and startup sections can be maintained separately and are parity-checked against the shipped server bundle.
- The build parity checks and regression tests are committed, but this session did not execute them. No test-pass claim is made.


## 2026-11-14 progress estimate — source completion vs acceptance

The percentages below are engineering estimates based on the six-phase disposition above, not automated coverage measurements.

| Phase | Estimated source implementation | Main remaining work |
|---|---:|---|
| 1 — Trust boundary and signing | 80% | Android threat-model acceptance; verify same-user execution and signing-consent boundaries on a disposable Termux project |
| 2 — Gradle, artifacts and provenance | 90% | Real APK/AAB builds, installed SDK signing checks, certificate comparison, bundletool version/hash verification and release-platform acceptance |
| 3 — Transactional restore | 85% | On-device interruption/low-storage tests; package-manager/JDK/installer effects remain post-commit and are not globally atomic |
| 4 — Jobs and logs | 90% | Exercise the regression suite against a real local Termux runtime and sustained build output |
| 5 — Metadata, diagnostics and governance | 85% | Validate diagnostic exports and manual metadata overrides; repository owner must confirm branch-protection/ruleset settings |
| 6 — UI, resilience and modularization | 85% | Complete TalkBack, Android browser/GPU, responsive and visual acceptance; the source is now split into ordered CLI, server, CSS and JavaScript sections, while the server preserves one runtime module for shared state |

**Overall source implementation estimate: approximately 85%.** The CLI and dashboard now have ordered source sections with a deterministic bundle checker; the server has separately maintained diagnostics-export and workflow-run helpers with an upgrade compatibility path. The remaining server request/job lifecycle is still stateful and has not been fully decomposed.

**End-to-end release acceptance estimate: approximately 60%.** This is lower because the local regression suite has not been executed in this editing environment, and real Android SDK signing/builds, Play Console behavior, restore interruption, physical-device accessibility and owner-controlled repository settings cannot be certified from source edits alone. These are release gates, not unfinished UI/source tasks.

## 2026-11-14 updater validation correction

- A device update attempt on commit `9f69f8e` was correctly stopped during archive validation because `tools/termux_backup.py` contained a malformed exception/function boundary: `except BackupError:` was followed by the joined token `radef _restore_roots`. No staged source replacement occurred; the updater's validation gate prevented installation of the malformed archive.
- Restored the intended `raise` statement and separated `_restore_roots` into a top-level function.
- Added an updater regression test that injects malformed Python in `tools/termux_backup.py` and asserts that validation rejects it before replacing installed files or writing a new install-state SHA.
- The fix and regression are committed to `security-hardening/phase-1-to-6`. The local verification suite and browser tests have not been executed in this session; the regression is present but is not reported as passing.

## 2026-11-14 dashboard JavaScript validation correction

- A second on-device updater attempt on commit `bed9ab2` was correctly stopped because the dashboard bundle contained two malformed empty-string fallbacks in `web/studio-src/00-core.js`. The source had literal backslashes before the quote characters in `catch(()=>\\"\\")`, which made the downloaded JavaScript invalid.
- Corrected both fallbacks to `catch(()=>"")` and regenerated `web/studio.js` from the ordered source fragments. The generated bundle was verified to be an exact concatenation of the maintained fragments.
- Added an updater regression that feeds the same escaped-quote corruption to the JavaScript syntax validator and expects rejection.
- The update validator had prevented the malformed JavaScript from being installed. The corrected files and regression are committed to `security-hardening/phase-1-to-6`.
- No local test suite or device update was run in this editing pass. The device should retry the update against the new branch head; successful install is not yet claimed.

## 2026-11-14 second dashboard JavaScript syntax correction

- The next device-reported syntax error pinpointed an extra closing parenthesis in both fetch-error fallback expressions in `web/studio-src/00-core.js`. The prior fix removed the escaped quote characters but retained the original extra parenthesis, leaving `catch(()=>\\"\\"));` rather than the valid `catch(()=>"")`.
- Removed the extra parenthesis in both expressions and regenerated `web/studio.js` from all nine ordered Studio source fragments.
- Parsed the complete regenerated dashboard bundle with the V8 JavaScript parser. Also confirmed that a negative fixture containing the extra parenthesis is rejected by that parser.
- Updated the updater regression fixture to cover the actual extra-parenthesis failure observed on the device.
- The source fix is committed to `security-hardening/phase-1-to-6`. Full updater/device installation and the broader regression suite remain unverified in this session.

## 2026-11-14 Android Termux signer-history path traversal fix

- The Termux runtime log showed `PermissionError: [Errno 13] Permission denied: '/'` in `signer_policy._open_absolute_directory` while `GET /api/state` built the project profile payload. The helper attempted to open filesystem root with `O_RDONLY | O_DIRECTORY | O_NOFOLLOW`, which Android's app sandbox denied even though the app-owned HOME directory was accessible.
- Updated secure directory traversal to use app-owned anchors when the configured signer-history root is below Termux HOME or its temporary directory (with the Termux prefix as another supported anchor). Every descendant is still opened component-by-component with `O_NOFOLLOW` using the existing directory descriptor; absolute paths outside those anchors retain filesystem-root traversal.
- The helper now also verifies the opened configuration root is owned by the current user.
- Added a regression test simulating an inaccessible filesystem root while confirming signer-history read/write succeeds from HOME and symlinked HOME descendants remain rejected.
- This fix addresses the reported `/api/state` connection drop without changing project profiles, trust records, signer pins, keystores or build files. The Termux device and full local suite have not yet been rerun after the fix.


## 2026-11-14 Studio UI density and progressive-disclosure pass

- Removed the heavy outer Workspace tools panel background and flattened nested settings blocks so the individual actions remain the visual focus.
- Moved the Gradle/module/application-ID pre-build estimate into a closed-by-default project-details disclosure; kept branch, build-copy and trust state visible with shorter labels.
- Reduced Java settings to a compact readiness row. Manual selection and compatibility diagnostics are behind a disclosure, which opens automatically when custom selection or a JDK repair/install is needed.
- Simplified validation help so routine build screens no longer print internal Gradle task names.
- Made configured Release signing compact and collapsible; the setup form opens automatically when no keystore is configured or replacement is in progress. Publisher fingerprint and key-rotation history are grouped under a separate disclosure inside Release signing, and an invalid pin opens it for review.
- Updated the generated Studio JS/CSS bundles alongside their source fragments. No Android build or device-side UI test was run for this presentation-only pass.


## 2026-11-16 backup and restore cancellation

- Added a Cancel control to the shared operation dock for local/GitHub backup and local/GitHub restore jobs. It appears only while the exact job is queued or running, requires a confirmation, requests cancellation through the existing per-job API, and remains in a **Stopping…** state until the process reaches a terminal state. The minimized progress bubble can be expanded to access the control.
- Backup interruption now removes partial encrypted output. Restore interruption is handled by the restore helper's write-ahead transaction: a cancellation during live-file apply triggers rollback. The server deliberately does not escalate backup/restore cancellation to SIGTERM/SIGKILL while that cleanup is in progress. Package installation and DevConsole reinstall steps occur after the file transaction commits and are not globally reversible.
- Added server-side cancellation coverage for all four backup/restore actions, a browser interaction test for backup and restore Cancel confirmations, and a restore-transaction regression that injects KeyboardInterrupt during file application. Added a backup-encryption interruption regression to verify partial output cleanup.
- Regenerated the ordered server and Studio runtime bundles and checked their parity with the maintained source fragments. The local test suite and real Android device cancellation/rollback behavior still require execution on the target Termux installation; no CI run was started during this editing pass.

## 2026-11-23 — Dashboard lifecycle supervision and outage evidence

### Finding

The server already recorded Python exceptions and SIGTERM/SIGINT in `dashboard-runtime.log`, while the launcher redirected stdout/stderr into `dashboard-server.log`. Neither component independently observed the server process. An abrupt worker exit had no durable record of its exit status or terminating signal; if Android removed the entire Termux process group, no in-process final event could be written. The previous diagnostics ZIP did not include a lifecycle journal, process heartbeat or last process snapshot.

### Changes applied on `feature/dashboard-lifecycle-observability`

- Added `web/dashboard_supervisor.py` as a parent process for the HTTP worker. It records an append-only JSONL lifecycle journal, supervisor/server PIDs, a five-second heartbeat, boot ID, last HTTP health result, process memory/thread state and OOM score when `/proc` exposes them.
- The supervisor records the worker's exact exit code and signal when the supervisor survives. It probes `/api/health` every five seconds, records degradation after repeated failed probes, requests an all-thread Python fault snapshot with SIGUSR1, and records recovery when health returns. It intentionally does not auto-restart a failed worker, avoiding an unsafe restart while Gradle work may be active.
- On the next launch, a still-active previous state with missing processes is recorded as an unclean session with heartbeat age and the last process/system sample. A changed Linux boot ID is distinguished as a reboot. This cannot prove whether Android killed the app for memory pressure or the user force-stopped it; that distinction may require Android system diagnostics.
- Updated the CLI start/stop path, installer and updater so the supervisor is installed and survives future self-updates. A legacy server that is still running without the supervisor is not killed automatically; finish active jobs, run `android-devconsole --web-stop`, then `android-devconsole --web` once to activate monitoring.
- Added lifecycle journal, supervisor state and separate `dashboard-faults.log` to the diagnostics export. Added local regression tests for clean stop, non-zero child exit, SIGKILL capture, stale-session recovery, installation, updater rollback and diagnostic export.

### Verification boundary

Source changes and regression tests are committed to the feature branch. The local verification suite and Android/Termux device acceptance have not been run from this editing environment. GitHub Actions remain prohibited by repository policy. The physical-device check must confirm `--web` starts the supervisor, `--web-stop` shuts both processes down cleanly, a simulated child SIGKILL is recorded as SIGKILL, and the redacted diagnostics ZIP contains the lifecycle journal and state. Android process-group termination remains an explicit observability limit: the next launch can establish an unclean disappearance and last heartbeat, but not always the OS reason.
