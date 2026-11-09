# LocalVault vs DevConsole parity audit

- **Review snapshot:** 2026-11-09
- **Status:** In progress — source audit and first focused implementation committed; visual/device and runtime verification are outstanding.
- **Target repository:** `kullurumanoj/Android-Termux-DevConsole` (private)
- **Working branch:** `audit/localvault-devconsole-parity-20261109`
- **Target main head at discovery:** `25dd927333a4245d0dbd12e9bee054ecbd31de08`
- **Implementation/test source head before audit-document commits:** `03db5ddd0b842960bf6281e00b95a7950a17682f`
- **Audit-document commits:** `68838cca46e689a01dae6398eaa48f519b99bedc` (audit report), `45f1cd79ba9b077107a1f09cc64b962a227f9356` (documentation index at first report update)
- **LocalVault reference:** `kullurumanoj/LocalVault`, branch `audit/ui-consistency-20261108`, head `e0ee31bfcb3cb618be8d803996a7711a6f8bfa3c`
- **LocalVault main comparison point:** `7931c5325fe15bb082fe9487a4a6023eb4246ad5`
- **LocalVault glass-refresh branch:** `ui/glassmorphism-refresh-2026-11-07`, head `b15e25102209f2dc36c8d5f9c62fcd6b2b247cd4`

> This report deliberately distinguishes static source review from execution and visual verification. A source change is not a passing test, and a Chromium screenshot is not physical-device acceptance.

## 1. Repository and product boundary

The requested target resolves to **Android Termux DevConsole Studio**, a separate, local-first Termux tool with a mobile-browser dashboard. It is **not** an Android application module, is not embedded in LocalVault, and has no Jetpack Compose screen tree, Android manifest/build variants, or host-app navigation boundary in this repository.

The checked repository tree contains the following runtime boundary:

| Layer | Verified source | Responsibility |
|---|---|---|
| CLI / launcher | `bin/android-devconsole` | Install-time entry, dashboard launch/stop, legacy terminal menu, non-interactive action dispatch |
| Browser UI | `web/index.html` | Single-page responsive workflow, appearance picker, custom dropdowns, operation feedback, utility views and dialogs |
| Local API/runtime | `web/server.py` | Loopback HTTP server, auth/CSP, project/profile state, job execution, log/history endpoints, update and action routes |
| GitHub import helper | `web/project_import.py` | Repository discovery/import integration |
| Source updater | `web/update_support.py` | Installed DevConsole branch/commit discovery and safe self-update |
| Offline experience | `web/offline.html`, `web/sw.js`, manifest/icon | Static offline recovery surface and its restricted cache |
| Configuration | `profiles/localvault.example.conf` | Example consumer profile only; not a DevConsole dependency on LocalVault |
| Verification | `tests/`, `tools/devconsole-local-checks.sh` | Python/shell/API/behavior checks and optional Playwright/Chromium suite |

The GitHub repository metadata advertises the canonical clone URL `https://github.com/kullurumanoj/Android-Termux-DevConsole.git`. The connector exposes repository metadata and refs, but this audit did not inspect a checked-out working directory or run `git remote -v`; therefore the machine-local configured remote, local uncommitted changes and local checkout branch cannot be claimed as verified.

### Target branches discovered from GitHub refs

| Branch | Head SHA | Notes |
|---|---|---|
| `main` | `25dd927333a4245d0dbd12e9bee054ecbd31de08` | Canonical baseline at discovery |
| `audit/localvault-devconsole-parity-20261109` | `03db5ddd0b842960bf6281e00b95a7950a17682f` | Isolated audit/implementation branch created from target main |

No other target branches were returned by the repository's matching-head-refs query at this snapshot. This is a remote-ref inventory, not a claim about locally deleted or unpushed branches.

## 2. Architecture and runtime flow

1. `install.sh` deploys the CLI and web runtime into the Termux installation locations.
2. `bin/android-devconsole` starts `web/server.py` on loopback (`127.0.0.1:8765`) and opens the browser dashboard. The legacy terminal menu remains available separately.
3. `web/index.html` reads a per-tab project selection, loads profile/device/workflow state through the authenticated API and owns the client-side view state.
4. The browser sends action/build requests to the local server. Server routes validate inputs, scope project jobs to profiles, and run CLI workers.
5. The CLI carries out Git, Gradle, signing, export and optional GitHub CLI actions. Its stdout is streamed back through the server job model.
6. The server bounds in-memory/live output and durable logs, maintains bounded job history, and returns status/output/artifact metadata to the dashboard.
7. The UI places the operation dock next to the operation's owning context and provides result/history-specific log inspection.

The browser page contains the main workflow and utility surfaces in one document. The separate API/data layer is in Python; there is no Compose ViewModel/repository layer to retrofit. Keep business operations in CLI/server code and presentation changes in the browser UI.

## 3. Complete discovered screen and route inventory

| Screen / surface | Responsibilities and meaningful content | Source location | Source-review status |
|---|---|---|---|
| Global header | DevConsole identity, app context, Appearance selector, workspace-tools entry and refresh | `web/index.html` | AUDITED |
| Studio updates bar | Installed DevConsole source branch, branch menu, check/update action, update diagnostics | `web/index.html`, `web/update_support.py` | AUDITED |
| Step 1 — Project | Profile selection/summary, import, remove-project confirmation, device readiness | `#step1` and nested cards in `web/index.html` | AUDITED |
| Step 2 — Branch | Branch search/list, local/remote status, fetch feedback and diagnostics | `#step2` | AUDITED |
| Step 3 — Sync | Source/build-worktree state, fetch/prepare action and sync status | `#step3` | AUDITED |
| Step 4 — Build & execution | Local Offline, Local Online, GitHub Actions, build kind, workflows, Release signing and progress | `#step4` | AUDITED |
| Step 4 live output | Collapsible live Gradle output while the build is running | `#progressPanel`, `#liveLogDetails`, `#buildLog` | AUDITED |
| Step 5 — Result | Build result, Debug/Release artifact state, install/copy actions and full build log | `#step5`, `#resultLogDetails`, `#resultLog` | AUDITED |
| Workspace tools home | Utility navigation hub | `#utilityHome` | AUDITED |
| How to use Studio | Setup, workflow, signing, results, workspace tools, updates and troubleshooting guide sections | `#guideView` and `#guide-*` | AUDITED |
| Pre-build checks | Device/tool/storage readiness and APK hand-off diagnostics | `#deviceChecksView` | AUDITED |
| Build history | Recent builds/operations, refresh, clear-history confirmation, artifacts and expandable saved logs | `#historyView` | AUDITED |
| Advanced settings | Concurrency settings, GitHub signing-secret upload, SSH diagnostics/actions and related maintenance controls | `#advancedView`, `#settings` | AUDITED |
| Operation dock | Contextual queued/running/failed operation status, elapsed time, output disclosure, contextual copy and dismissal | `#operationDock` | AUDITED |
| Confirmation dialog | Destructive/important-action confirmation | `#confirmDialog` | AUDITED |
| Release-password dialog | Masked local signing password entry | `#releaseDialog` | AUDITED |
| Toast/notification region | Transient success/error/warning/information messages | `#toastRegion` | AUDITED |
| Offline recovery page | Static unavailable/restart instructions and copyable commands | `web/offline.html` | AUDITED |
| Service worker | Cache/update behavior for the static offline experience | `web/sw.js` | AUDITED |

No separate in-app network inspector, general-purpose event browser, independent diagnostics route, or arbitrary JSON explorer was found in the current route/screen inventory. API state and device checks are displayed in their own workflow/tool contexts instead.

## 4. Reusable component inventory

| Component family | Current implementation / usage | Main review notes |
|---|---|---|
| Main workflow panel | `.panel` with step-specific content | Clear primary hierarchy; dense technical steps need their own inset treatment |
| Standard cards | `.card`, `.artifact-entry`, `.utility-option`, history items | Shared border/radius/surface principles exist, but stylesheet overrides need consolidation |
| Compact statistics | `.stat`, `.stats` | Information-dense and appropriate for build/device metadata |
| Five-step navigation | `.stepper`, `.stepmark` | Strong progress hierarchy; narrow layouts reduce labels and must continue to be checked at larger text scales |
| Buttons | `.btn` variants and `.iconbtn` | Primary, secondary, ghost, danger and small variants exist; keep touch sizing and focus semantics |
| Form controls | Inputs, native selects, file controls, radio/mode cards | Theme-aware rules exist; custom selects need portal/keyboard/dismissal coverage |
| Studio select | `.studio-select-trigger`, portalled `.studio-select-menu`, options and selected state | Fixed-position viewport-aware menu and keyboard interaction are implemented; focus-leave dismissal was missing and is now addressed on the audit branch |
| Source branch picker | `.branch-picker-trigger`, `.branch-picker-menu`, `.branch-option` | Separate component from project-branch selector; keyboard and outside-pointer dismissal exist; focus-leave dismissal added |
| Status chips | `.pill`, operation status, history status | Semantic states exist for success, warning, danger, cancelled/interrupted |
| Technical logs | `.log`, `.history-log pre`, `.operation-log` | High-contrast dark inset surface; monospace is used for diagnostic content rather than all UI text |
| Progress | `.progress`, `.progress-activity`, operation rail | Status feedback is separated from output inspection |
| Expandable content | `details.learn-more`, diagnostic disclosures, settings | Appropriate progressive disclosure; ensure focus and expanded semantics remain synchronized |
| Dialogs | Native `<dialog>` with shared `.modal` treatment | Focus-entry/return and escape behavior have existing browser coverage |
| Toasts | `.toast-region` and semantic toast classes | Limited queue, live region and transient dismissal |
| Icon system | One inline SVG symbol sprite and consistent stroke-based icon rules | More coherent than mixing arbitrary icon packs; verify new icons against the existing family |
| Empty/error notices | `.history-empty`, `.notice`, feedback/diagnostic regions | Semantic treatments exist; ensure data-specific actions stay adjacent |

## 5. LocalVault design-system observations

Reviewed the requested LocalVault reference branch's `GlassDesignSystem.kt`, `VaultTheme.kt`, `NextGenUi.kt`, `VaultBottomNavigation.kt`, `VaultShell.kt` and `SettingsScreens.kt`. The inspected UI source shows these transferable principles:

- **Background atmosphere is restrained and layered.** `GlassBackdrop` uses a light/dark linear base and two soft radial ambient sources. The light/dark bases include `#EAF1FA` and `#07111F`; the blue/teal light sources remain low-alpha background accents.
- **Glass is a material hierarchy, not a universal card skin.** `GlassPanel` uses a theme-aware translucent Material surface (alpha 0.78 light / 0.74 dark), a subtle gradient rim, border and modest elevation. It does not imply that dense technical content should also be translucent.
- **Semantic colours are stable across surfaces.** LocalVault has explicit Material 3 light/dark schemes, including semantic primary/secondary/tertiary, backgrounds, surface containers and outlines. Example light background/surface: `#EAF1FA` / `#F8FBFF`; dark: `#07111F` / `#142237`.
- **Typography is role-based.** `VaultTheme.kt` centralises Material typography, and components choose roles rather than inventing new arbitrary sizes.
- **Components preserve meaningful variants.** Icon badges, status pills, setting rows, floating navigation and appearance choices have reusable semantics and size/density behavior. Touch bounds are preserved even when visual density changes.
- **Appearance is a real user-facing system.** Settings exposes System/Light/Dark and other icon/density choices with selected-state feedback; it is not just a decorative palette toggle.

DevConsole should borrow the disciplined layering, semantic tokens, readable hierarchy and carefully finished controls. It should **not** inherit LocalVault branding, vault metaphors, its mobile navigation structure, or a translucent treatment for logs/code. LocalVault is a native Android app; DevConsole is a browser-based technical control panel.

## 6. DevConsole current visual system and parity assessment

The target already contains a substantial visual refresh. Source review found:

- Light and dark semantic CSS palettes in `web/index.html`, with persisted `system | light | dark` preference under `devconsole.colorTheme`.
- System preference changes are observed while System mode is selected.
- Shared glass tokens such as `--glass-panel`, `--glass-card`, `--glass-raised`, `--glass-border`, `--glass-rim`, `--glass-shadow`, `--glass-accent` and `--glass-blur`.
- Different surface roles: primary panel, card, raised menus, statistics, technical log inset, modal and toast.
- A readable, restrained green/teal technical accent rather than competing neon hues.
- A system sans-serif stack for UI and monospace for log/output blocks.
- Reduced-motion overrides, mobile/tablet breakpoints, safe-area padding, 44–46px key touch controls and focus-visible rules.
- A custom select menu that is portalled to `document.body`, positioned fixed, constrained to the visual viewport and tested for glass alpha/backdrop, viewport bounds, Escape and arrow-key selection.
- A separate source branch menu with its own focus/selection model.

**Main design-system debt:** `web/index.html` has accumulated multiple successive style layers inside one large inline stylesheet. Shared token rules are followed by further overrides for glass treatment, dark mode, mobile layout, focus, menu layering and operation surfaces. The final appearance is intentional in many places, but the cascade is harder to reason about than a consolidated token/component layer. This is a maintainability risk and increases the chance of regressions when one selector is adjusted.

Do not replace this with a wholesale CSS rewrite. First map computed styles and preserve the behavior already covered by the browser suite; then consolidate duplicated declarations in small, screenshot-compared changes.

## 7. Screen-by-screen findings

| Area | Current implementation | Difference / risk | Required improvement | Severity | Status |
|---|---|---|---|---|---|
| Header / theme | Shared header, theme control, project/workspace context | Existing selector dismissal was pointer/Escape aware but did not close consistently when keyboard focus left a portalled menu | Added global focus-leave dismissal; retain visual viewport positioning and selected-state behavior | Medium | IMPLEMENTED |
| Studio updates | Separate source branch picker and update operation | Menu was pointer/Escape dismissible but did not dismiss on Tab/focus departure | Added focus-leave dismissal without changing branch selection/update semantics | Medium | IMPLEMENTED |
| Project selection | Profile selector, summary, import/remove actions | Dense profile metadata can contain long paths/repo identifiers | Preserve wrapping/ellipsis and verify narrow widths/large font scaling | Low | AUDITED |
| Branch selection | Search and selection list with local/remote metadata | Large branch sets and empty/no-match states need continued viewport/scroll review | Retain bounded rendering, search, selection semantics and explicit no-results feedback | Medium | AUDITED |
| Sync | Worktree state and operation feedback | Must not let a global operation surface obscure sync-specific diagnostics | Operation dock is anchored next to sync feedback; preserve this contextual placement | Low | AUDITED |
| Build | Mode and build-kind controls, signing panel, progress | Dense configuration form is inherently more technical than LocalVault settings | Keep clear sections and distinguish primary build action from secondary signing/diagnostic actions | Low | AUDITED |
| Live output | Collapsible technical output disclosure | Live streams should not steal scroll/focus; user-driven output inspection should be stable | Retain `aria-live=off`, bounded server output and no forced auto-scroll unless details are open | Medium | AUDITED |
| Result | Artifact-specific install/copy and expandable full log | Result actions are numerous but relate to artifacts/logs on this screen | Keep artifact actions beside each artifact and log actions beside the full build log | Low | AUDITED |
| Workspace tools | Dedicated utility home and subviews | Multiple utility routes exist outside the five-step workflow | Keep navigation context and back-to-workflow action consistent | Low | AUDITED |
| History | Bounded job list, refresh/clear, saved logs/artifacts | Clear-history is destructive and should remain history-context-only | Preserve confirmation and ensure clear does not become a global toolbar control | Low | AUDITED |
| Advanced settings | Concurrency, signing secret, SSH controls | Sensitive actions need high contextual clarity | Preserve explicit confirmation, password fields and no-secret-in-logs behavior | High | AUDITED |
| Offline recovery | Separate offline page, not the live glass dashboard | This is an outage/recovery state, so glass is not appropriate | Keep explicit offline warning and clear restart/copy commands | Low | AUDITED |

## 8. Dedicated theme selector, dropdown and popup audit

### Existing implementation observed

- The hidden native `select` remains the state source; the enhanced `.studio-select` supplies the custom visual UI.
- The popup menu is appended to `document.body`, uses fixed positioning and z-index 1101 to avoid header/card stacking-context clipping, and is resized/repositioned on scroll, resize and visual-viewport events.
- Menu styling uses the target's raised glass surface and visible border; the theme variant has a deliberately larger minimum width, radius and row height.
- Arrow keys, Enter, Escape, outside pointer and focus restoration already have browser assertions.
- Theme persistence is localStorage-backed; System tracks `prefers-color-scheme`.
- The source branch menu is a separate absolute menu with a high stacking context on the update bar and its own arrow-key navigation.

### Finding and implementation

The global custom-select handler listened for pointer-down, Escape, visibility change, resize and scroll, but not `focusin`. Because the custom options are portalled outside the trigger's DOM subtree, keyboard Tab could leave a menu without a pointer event. The source branch menu had the same keyboard focus-leave gap.

**Implemented on this audit branch:** a document-level `focusin` handler now closes each open custom selector when focus is outside both its trigger wrapper and its portalled menu, and closes the source branch menu when focus leaves its picker. It does not close the menu while focus is moving between the trigger and its portalled options. Regression assertions were added for both the Appearance menu and source branch picker.

**Not yet verified by execution:** the added Playwright assertions have not been run in Chromium in this review environment. The menu's actual Samsung/Android browser appearance and behavior have not been inspected on a device.

## 9. Contextual action placement audit

The target's operation dock is dynamically moved beside the operation it represents (`mountOperationDock`). The source routes it to branch-fetch, sync, Studio update, GitHub import, device readiness, artifact install/copy or the active utility/workflow context. This is a good existing design decision and should not be replaced with a fixed global action strip.

| Action | Actual intended context | Conditional behavior found | Assessment |
|---|---|---|---|
| View output | Operation dock / associated operation | Hidden unless output exists and is not already surfaced by an inline diagnostic panel | Correctly contextual |
| Copy logs | Expanded operation details | Hidden unless output exists, the dock is inspectable and the details disclosure is open | Correctly contextual |
| Dismiss | Failed/unknown operation notice | Hidden for non-terminal states and operations whose diagnostics are shown inline | Correctly contextual |
| Copy branch-fetch log | Branch-fetch diagnostic disclosure in Step 2 | Sits in the fetch output panel | Correctly contextual |
| Copy install log | Transfer diagnostic panel on Result screen | Sits alongside transfer output | Correctly contextual |
| Copy/share build logs | Result/full-build-log context | Available on result/history data rather than every route | Correctly contextual |
| Clear history | History view | Separate history management action, with confirmation | Correctly contextual |
| Refresh | Refreshable branch/device/history/workflow context | Dedicated to the data being refreshed | Contextually separated |
| Retry | Failed operation/build/artifact context | Existing recovery actions are attached to their failure/result | Retain and verify |
| Expand/collapse | The corresponding disclosure/log/technical-details content | Native `details` or explicit output control | Contextually separated |

The current implementation therefore does **not** support a blanket claim that View Output, Copy Logs and Dismiss are displayed on every screen. Those controls are visibility-gated and the operation dock is mounted into its relevant host. Verify this with screenshots before changing it.

## 10. Logs, output and large-volume behavior

### Observed safeguards

- Log/output surfaces use a high-contrast dark inset surface, fixed-width font and wrapping/overflow rules; general UI typography remains sans-serif.
- Live output and durable logs have explicit bounds in `web/server.py`: 4,000 output lines, 1 MiB live/returned output cap and 4 MiB durable log cap with explicit truncation markers.
- History is bounded to 60 build records and 40 operation records, with a bounded history index.
- The browser uses `<pre>` output regions and collapsible disclosures. Live log regions use `aria-live="off"` to avoid announcing every line.
- The full saved log endpoint is used for copying/exporting rather than treating a visible live tail as the only source.
- Operation copy is only exposed when output is present and the user has expanded the details.
- Existing job-history tests exercise log truncation and bounded memory/disk retention.

### Gaps / follow-up

- No standalone arbitrary log-search/filter/level-selector UI or syntax-aware JSON viewer was found. Do not add these without a product need; current use is build/operation output.
- The global UI does not parse every arbitrary Gradle/plugin output line into structured timestamp/severity/source fields. This is a terminal build-output viewer, not a structured logging platform.
- Do not claim generic secret redaction for all project output. The CLI explicitly redacts local Release keystore/private-key passwords in its Gradle output pipeline, but arbitrary user Gradle tasks and plugin logs may still print sensitive values. Review redaction coverage before expanding export/persistence or adding new diagnostics.
- Keep scroll position stable when new output arrives; only scroll the operation detail pane when it is already open. Re-check this under sustained real Gradle output.

## 11. Accessibility, responsiveness and motion

Source and test review found:

- Accessible labels and expanded/selected states for custom selectors and operation controls.
- Escape handling and focus restoration for menus/dialogs, and focus entry for the confirmation/password dialogs.
- Focus-visible styles, skip link, labeled notification region and status live regions.
- Key controls are designed around 44px touch targets; browser tests measure key control bounds.
- CSS includes portrait/mobile, desktop, short-landscape and safe-area handling.
- `prefers-reduced-motion: reduce` disables or near-zeroes nonessential animation/scroll behavior.
- The existing Chromium suite includes 320px/200% text and landscape overflow assertions.

Remaining: execute the expanded test suite; inspect TalkBack/keyboard behavior on actual Android; verify Android browser viewport, keyboard, status/navigation bars, system text scale and OEM rendering. Browser assertions do not replace device acceptance.

## 12. Security and privacy review

### Positive controls observed

- The web server refuses non-loopback bind addresses.
- API authorization checks loopback client address, Host, Origin (when present) and a per-process random token using constant-time comparison.
- A nonce-based Content Security Policy is generated for page scripts/styles.
- Signing passwords are sent to the CLI via standard input, not shell command-line arguments. The release dialog describes that values are not saved in a profile/log.
- The CLI explicitly redacts local Release passwords from Gradle output.
- Signing-state, history index and job log paths are permission-restricted (700 directories / 600 files where created).
- Job-history metadata is allowlisted and bounded; raw output/process handles are excluded from the persistent index.
- API/action inputs are validated and bounded; artifact paths are constrained to the build worktree.

### Risk boundary

- This is not a complete data-loss-prevention or universal log-secret scanner. Arbitrary project/plugin output can still contain data a project chooses to print. Export/copy intentionally exposes diagnostic text to the user's clipboard/downloads.
- Keep the loopback-only server and per-process authorization intact. Do not add remote binding, persistent browser tokens, raw secrets in state/history or sensitive values in toasts.
- The web dashboard is a local Termux utility, not an Android production APK with build variants. Production/debug exposure needs to be judged at the installer/CLI runtime boundary, not invented Android Gradle flavors.

## 13. Performance and implementation quality

- The server uses bounded queues/output retention and persistent history pruning; this is a strong baseline for live Gradle logs.
- Browser UI has a relatively large single inline HTML/CSS/JS file. It is a manageable current delivery model but its growing cascade/monolithic script increases regression and maintenance risk.
- Avoid adding per-card blur, continuous animation or expensive filters. The existing glass treatment is applied as shared material layers and should be retained with readable opaque fallbacks.
- Further source-level performance review should measure DOM updates during sustained output, not assume that server-side bounded logs prove browser rendering performance.
- No recomposition/ViewModel findings apply because the target is not Compose.

## 14. Finding register

The mandatory finding fields are retained below. “LocalVault observation” means a transferable design principle, not a demand to duplicate the LocalVault screen layout.

| Area | Current implementation | LocalVault/reference observation | Difference | Required improvement | Source location | Severity | Verification status |
|---|---|---|---|---|---|---|---|
| Architecture boundary | Termux CLI + Python loopback server + responsive browser SPA | Native Compose app with Material 3 theme and shared components | Different product/runtime, no embedding boundary | Keep audit and implementation web/CLI-specific; do not invent Compose integration | `bin/android-devconsole`, `web/server.py`, `web/index.html` | Critical to scope | SOURCE VERIFIED |
| Glass/surface hierarchy | Multiple glass semantic tokens and distinct panel/card/log/menu/modal surfaces | Theme-aware translucent GlassPanel with rim, shadow and layered backdrop | Principle already largely adopted; CSS cascade is fragmented | Consolidate tokens/rules incrementally after screenshot baseline | `web/index.html` CSS | Medium | AUDITED |
| Colour semantics | Light/dark tokens and success/warning/danger variants | Centralized Material light/dark scheme and semantic roles | Target tokens are present but scattered across late overrides | Consolidate semantic tokens; test every status in both themes | `web/index.html` | Medium | AUDITED |
| Typography | System sans-serif plus monospace logs | Centralized Material type scale | Target lacks one explicit CSS type scale for every role | Define/centralize role variables without changing technical density unnecessarily | `web/index.html` | Low | AUDITED |
| Appearance selector | Custom portalled fixed menu; pointer/Escape/viewport support | Theme-aware appearance choices integrated into a coherent component system | Focus-leave dismissal gap in target | Add focus-leave close and regression assertions | `web/index.html`, `tests/dashboard-browser-test.py` | Medium | IMPLEMENTED |
| Source branch selector | Separate keyboard menu with outside pointer/Escape handling | Menus share the same surface/interaction standards | Focus-leave dismissal gap in target | Apply the same focus-boundary behavior | `web/index.html`, `tests/dashboard-browser-test.py` | Medium | IMPLEMENTED |
| Contextual operation actions | Dock is reparented beside operation host; buttons are conditional | Shared components keep actions tied to the object/context | No confirmed global action-strip defect in current source | Preserve existing contextual behavior; verify screenshots | `mountOperationDock`, `syncOperationControls` in `web/index.html` | High if regressed | SOURCE VERIFIED |
| Logs / output | Dark inset `pre`, expandable disclosures, bounded output | Distinct surfaces should preserve foreground contrast | No structured log parsing/search; arbitrary output may contain secrets | Keep technical surface opaque/high-contrast; review generic redaction risk | `web/index.html`, `web/server.py`, `bin/android-devconsole` | High | AUDITED |
| History | Bounded job history and saved log disclosures | Grouped, scannable content with clear states | No evidence of unbounded history | Retain limits and verify under a large result set | `web/server.py`, `web/index.html`, `tests/job-history-test.py` | Medium | SOURCE VERIFIED |
| Accessibility | Focus states, labels, modal focus handling, responsive and reduced motion CSS | Consistent accessible touch targets/density behavior | Device/TalkBack verification not yet performed | Run Chromium suite then actual Android TalkBack and font-scale acceptance | `web/index.html`, `tests/dashboard-browser-test.py`, `docs/DEVICE-ACCEPTANCE.md` | High | AUDITED |
| Privacy | Loopback/token/CSP, private signing/history/log files, explicit Release password redaction | Sensitive state should not leak through presentation or action surfaces | No universal sanitization of all arbitrary project output | Avoid overclaiming; extend redaction only with specific tests and safe semantics | `web/server.py`, `bin/android-devconsole` | High | SOURCE VERIFIED |
| Offline recovery | Separate non-glass warning page | Surface styling should reflect the actual state/purpose | Deliberately differs from app glass UI | Keep the clear outage-specific warning | `web/offline.html` | Low | AUDITED |

## 15. Implementation log

| Change | Files | Result | Status |
|---|---|---|---|
| Dismiss custom select menus when keyboard focus moves outside both trigger and portal | `web/index.html` | Added global `focusin` close behavior without disrupting focus transfer into portalled options | IMPLEMENTED |
| Dismiss source branch picker when keyboard focus leaves its picker | `web/index.html` | Uses the existing close helper and preserves selection/update behavior | IMPLEMENTED |
| Add theme-picker keyboard focus-leave regression coverage | `tests/dashboard-browser-test.py` | Added Tab-leaves-popup assertions and expanded-state check | IMPLEMENTED |
| Add source-branch picker keyboard focus-leave regression coverage | `tests/dashboard-browser-test.py` | Added focus-leaves-menu assertions, then reopens to complete existing selection test | IMPLEMENTED |
| Consolidate design tokens / CSS cascade | Not started | Deferred until visual baseline and browser execution are available; broad edits now would be guesswork | NOT STARTED |
| Screen-wide visual refinements | Not started | Existing UI already has several mature design layers; next changes should be based on screenshots and measured findings | NOT STARTED |

## 16. Screenshot and visual evidence

The existing Playwright suite writes desktop and mobile light/dark screenshots under `artifacts/` when it is run. The test source includes screenshot calls for:

- `studio-mobile-dark.png`
- `studio-mobile-light.png`
- `studio-mobile.png`
- `studio-desktop.png`

These filenames are **existing test outputs**, not screenshots produced by this audit. No before/after screenshots, image overlays, pixel-difference reports or screenshot review were generated in this session. No pixel dimensions are asserted in this report unless covered by source/test code; screenshot measurement remains outstanding.

Required next visual pass:

1. Run the updated Chromium suite on mobile and desktop viewports, with System/Light/Dark and open picker states.
2. Capture baseline and updated source-branch screenshots, including the new keyboard focus-leave behavior.
3. Review the main workflow, each utility view, log/result/history, dialogs, source picker and Appearance menu side by side.
4. Compare with LocalVault on the same emulator only where that can be built/launched; compare material craftsmanship, not layout parity.
5. Record real device density/version/font/navigation settings before any physical measurement is reported.

## 17. Test and build results

| Check | Result in this audit | Notes |
|---|---|---|
| Source inspection | Completed for the listed target/reference files and repository tree | Static review only |
| Branch/commit refs | Verified through GitHub repository refs | No local Git checkout was inspected |
| Python unit/API/integration tests | NOT RUN | Requires local repository/test runtime |
| Shell syntax checks | NOT RUN | Requires local shell runtime |
| JavaScript syntax check | NOT RUN | Requires Node.js/local runtime |
| Playwright/Chromium suite | NOT RUN | Test assertions were added but not executed |
| Screenshot capture/review | NOT RUN | Existing screenshot calls were inspected only |
| Android Gradle debug/release build | NOT APPLICABLE to this repository | DevConsole is not an Android Gradle application; the separate LocalVault APK was not built in this audit |
| GitHub Actions CI workflow | NOT AVAILABLE in inspected main snapshot | `.github/workflows/tests.yml` lookup returned 404 and `.github` was absent from the inspected recursive tree; the docs index had a stale link |
| Android emulator | NOT RUN | No emulator session was available through the repository source interface |
| Physical Android/Samsung device | NOT RUN | Must be performed on-device |
| TalkBack / Android keyboard / font scale | NOT RUN | Device acceptance outstanding |

## 18. Acceptance checklist

Status labels mean exactly what was observed. They do not imply a later verification level.

- [x] Actual target repository and main head identified from GitHub metadata.
- [x] Working branch created from target `main`; its latest remote head verified.
- [ ] Local machine `git remote -v`, checkout status and uncommitted changes verified.
- [x] Target repository tree and runtime boundaries inspected.
- [x] DevConsole screens/routes and major shared UI components inventoried from source.
- [x] LocalVault requested reference branch and named design-system files inspected.
- [x] Contextual operation action logic traced in source.
- [x] Theme/dropdown implementation and existing interaction tests inspected.
- [x] First focus-leave defect implemented on isolated branch.
- [x] Regression test source added for custom and source-branch pickers.
- [x] Stale GitHub Actions workflow reference checked; no `.github/workflows/tests.yml` was present on target `main` at discovery.
- [ ] Updated regression tests executed successfully.
- [ ] Complete before/after screenshot audit reviewed.
- [ ] CSS/design-token consolidation implemented and visually verified.
- [ ] All major screens reviewed in executed light/dark screenshot states.
- [ ] Android browser/emulator verification completed.
- [ ] Physical-device/TalkBack/font-scale checks completed.
- [ ] Full local test suite and optional Chromium suite passed.
- [ ] No remaining critical/high-severity issues.

## 19. Remaining work before completion

1. Run `bash tools/devconsole-local-checks.sh` in a real checkout with its required tools installed; make sure the newly expanded browser test runs with Playwright and Chromium rather than being skipped. No runnable GitHub Actions workflow was found in the inspected target `main` snapshot.
2. Inspect the generated screenshots and correct any real layout, menu, dialog, output or responsive defects.
3. Complete a token/cascade consolidation plan; only implement it after before/after screenshots and browser tests are available.
4. Review long output, active log scrolling, no-results states, large history and all contextual action states under actual browser execution.
5. Complete the Android device acceptance checklist, including TalkBack, system theme, font scale, keyboard, safe areas and APK/export behavior where applicable.
6. Update this report with actual test output, screenshot evidence, implementation commit SHAs and final branch head. Do not mark complete until each acceptance item has its evidence.

**Current conclusion:** DevConsole already has a coherent technical visual direction, a responsive dashboard and meaningful glass/surface variants. The clearest defect confirmed and fixed in this pass was keyboard focus leaving portalled pickers without dismissing them. The next largest source-level debt is the accumulated CSS cascade; the biggest verification gap is the absence of executed browser screenshots and real Android device acceptance. LocalVault intentionally remains more atmospheric and consumer-oriented, while DevConsole should keep a denser, more opaque technical log surface and workflow-first navigation.

## 20. Continued implementation pass — 2026-11-09

This section supersedes the earlier statement in section 17 that no CI workflow was available. The repository did not have an active workflow at the audit baseline; a workflow has now been added on this branch.

### Implemented

| Change | Files | Evidence / behavior | Status |
|---|---|---|---|
| Add automated verification on branch pushes, pull requests and manual dispatch | `.github/workflows/tests.yml` | Uses read-only repository permissions, provisions Python 3.12, Node 22 and Java 17/keytool, installs Playwright plus Chromium, then runs the repository's single local verification script | IMPLEMENTED; workflow execution pending |
| Preserve visual evidence from CI | `.github/workflows/tests.yml` | Uploads `artifacts/*.png` as `devconsole-dashboard-screenshots` for seven days, including after a failed test run | IMPLEMENTED; artifact generation pending |
| Remove contributor-test drift | `CONTRIBUTING.md` | One documented command now runs the exact full suite used by CI | IMPLEMENTED |
| Correct CI and screenshot documentation | `README.md`, `docs/DOCUMENTATION-INDEX.md` | Docs now describe actual workflow triggers, tool provisioning and screenshot artifact retention | IMPLEMENTED |
| Keep picker focus-leave remediation | `web/index.html`, `tests/dashboard-browser-test.py` | Portalled Appearance and source-branch menus close when keyboard focus leaves; existing selection/focus behavior is retained | IMPLEMENTED; execution pending |

### Contextual controls — decision

A further trace of `mountOperationDock` and `syncOperationControls` confirmed that the operation dock is reparented into the active operation's host (branch fetch, source sync, Studio update, project import, device readiness, artifact transfer or relevant workspace context). The output, log-copy and dismiss controls are also conditional on operation state and existing inline diagnostics. They are not a permanent toolbar across all screens. No relocation was made; changing this would reduce context and regress a sound existing pattern.

### Verification state after this pass

| Gate | State |
|---|---|
| Source review and branch comparison | COMPLETE — audit branch remains based on current `main` without behind commits at the last compare |
| Picker behavior fix and regression source | IMPLEMENTED |
| CI workflow and screenshot-artifact step | IMPLEMENTED; no passing run is claimed yet |
| Contributor/README/index synchronization | IMPLEMENTED |
| Python/shell/JavaScript/integration execution | PENDING first CI run |
| Playwright/Chromium execution and screenshot review | PENDING first CI run and artifact inspection |
| Android emulator / Samsung browser / TalkBack / Downloads hand-off | NOT RUN; must be tested on a device |
| CSS cascade consolidation | DEFERRED until screenshots provide a visual baseline; a blind rewrite is not an acceptable substitute for comparison |

The GitHub connector can inspect and commit repository content but does not provide a checked-out shell, browser session or Android emulator. Consequently, local `git status`, direct shell execution and device acceptance cannot be truthfully reported from this environment. The new workflow is intended to provide the missing repeatable browser and source-level evidence once GitHub Actions processes this branch.

## 21. CI-driven corrections and screenshot review — 2026-11-09

The new workflow has now executed several times against the draft PR. These results are recorded rather than treating a red run as a pass.

### Defects exposed and corrected by execution

| Finding | Evidence | Correction |
|---|---|---|
| Timestamp regression assertion described an older formatter | First workflow run failed in `tests/dashboard-test.py` while the UI uses `Intl.DateTimeFormat` with medium date/time styles | Updated the assertion to verify the actual formatted timestamp, machine-readable `datetime`, and ISO tooltip |
| Project-import test omitted its subprocess import | First full test run reached `test_matching_checkout_is_not_deleted_when_project_detection_fails` and raised `NameError` | Added the missing standard-library import |
| Gradle absent-checksum handling kept an empty string instead of `None` | Offline/no-cache test returned a generic missing-verified-archive message and online mode could skip official checksum discovery | Normalize an empty profile checksum to `None` before sidecar/official checksum lookup; retain explicit offline guidance |
| Native wrapper cache test queried a hit before creating its cache | The test called `native_wrapper_distribution` before creating the marker and executable it requires | Construct the documented default Gradle Wrapper cache layout, create the marker/launcher, then assert the helper recognizes the existing installation |
| Selected workflow tooltip omitted its file path | Browser test selected **Release QA**, but the custom selector copied only option text even though the native option had a path title | Preserve the option's descriptive title in the displayed selector value, without changing the visible concise workflow name |
| Browser test expected the pre-glass dark warning colour | The final glass layer intentionally uses translucent semantic warning surfaces in dark mode | Updated the test to assert the current translucent warning surface and semantic foreground colour |
| Mobile baseline screenshot captured in-progress entrance motion and a transient success toast | The image artifact showed an incomplete/faded view and the settings-save toast overlapping the footer | Wait for workflow entrance classes to clear and the toast region to empty before taking the mobile baseline screenshot |

### Executed test evidence

- On the completed run that reached browser testing (workflow run **42665682907**, run number 468), shell/Python/JavaScript syntax, AAPT2 compatibility, installer/startup, signing safety, Gradle network modes, profile repair, device setup, dashboard API/concurrency, project import, operation progress, updater, GitHub-run correlation and history/log-retention tests all passed. The Gradle distribution suite exposed two failures, fixed as described above.
- On completed run **42666181421**, all the same non-browser checks passed, including all **12 Gradle distribution tests**. Chromium progressed into the workflow/release-screen portion and exposed the workflow-tooltip and stale glass-palette assertions; both have been corrected.
- Screenshot artifact **13697860347** was generated by run 42666549176. I inspected the mobile light, dark and workflow baseline images. The light/dark material hierarchy is coherent and readable; the last workflow image had a transient settings toast over the footer, so a clean screenshot timing assertion has now been added. This was a partial screenshot set: the browser suite stopped before the desktop screenshot and the remaining full-route review.
- A subsequent rerun after these last browser-test corrections is tracked separately. It must finish green before this report can claim full Chromium acceptance.

### Latest status

The core server/CLI integration and security suites now pass in CI. The remaining automation gate is to get the full Chromium suite green, inspect its complete desktop/mobile artifact set, and then implement only measured visual fixes. Android browser, TalkBack, device text scaling, Downloads and Package Installer acceptance remain separate manual checks.

