# DevConsole Studio design system

This document defines the shared visual and interaction contract for the mobile dashboard. It is intended to prevent future screens from developing their own typography, spacing, button, card, disclosure and status conventions.

## Product principles

1. Task first. The default surface answers what the user can do next. Implementation details belong behind a clearly named disclosure.
2. Safety remains visible. Warnings about production signing, encryption passphrases, destructive actions, local network boundaries and irreversible restore behavior are never hidden behind generic technical details.
3. Progressive disclosure, not information deletion. Paths, revisions, Gradle output, restore internals and device-level commands remain available to users who need them.
4. One interaction language. A button, selector, status, disclosure or dialog should behave consistently across the five build stages and Workspace Tools.
5. Local-first and resilient. Dashboard delivery must not depend on remote fonts, scripts, icon libraries or API services. A missing dashboard must still fall back to the distinct offline recovery page.

## Visual tokens

The shared token layer is in web/studio.css under the --dc-* namespace. The older --bg/--surface/--glass-* names are compatibility aliases only; they resolve to the canonical --dc-* palette and must not define independent light/dark values. Components should reference canonical tokens rather than introduce per-screen hex values.

| Token | Purpose |
|---|---|
| --dc-canvas | App background |
| --dc-surface | Main panels and cards |
| --dc-surface-soft | Quiet inset surfaces and disclosure backgrounds |
| --dc-surface-muted | Secondary controls and low-emphasis states |
| --dc-line / --dc-line-strong | Standard and emphasized boundaries |
| --dc-ink / --dc-muted | Primary and secondary text |
| --dc-accent / --dc-accent-strong / --dc-accent-soft | Primary actions, focus and selection |
| --dc-shadow / --dc-shadow-soft | Page elevation and restrained control elevation |
| --dc-radius-xl / --dc-radius-lg / --dc-radius-md | Panel, card and control radii |
| --dc-glass-bg / --dc-glass-bg-strong | Translucent base and emphasized glass layers |
| --dc-glass-edge / --dc-glass-highlight | Glass edge definition and inset light |
| --dc-glass-shadow / --dc-glass-blur | Layer depth and backdrop treatment |

Light and dark theme values must be defined together in the single authoritative token block. Compatibility aliases must never carry a second palette. Status colors are semantic and should continue to distinguish success, warning, failure and neutral states rather than rely on accent color alone.\n\n### Glass surfaces\n\nThe dashboard uses a real layered-glass treatment, not simply dark translucent panels: the canvas has soft ambient color fields; primary panels use translucent gradients, backdrop blur and saturation; cards use a lighter secondary glass layer; borders include subtle edge highlights; and elevation uses broad soft shadows plus a restrained inset highlight. Dark mode must preserve the same depth hierarchy with low-opacity cool highlights and readable text. Controls and text fields remain more opaque than decorative surfaces for legibility. Always provide a solid-surface fallback when backdrop-filter is unavailable. Do not use blur as a substitute for contrast.

## Components and hierarchy

- Primary action: one per active task area whenever practical. Secondary, quiet and destructive actions must remain visibly distinct.
- Cards: use cards to group related tasks, not as decorative containers around every paragraph. Avoid cards nested inside cards unless the inner content has a real independent interaction.
- Status pills: keep text labels such as Ready, Running, Completed, Failed, Cancelled and Interrupted. Color alone is not a status label.
- Forms: labels stay visible above fields. Placeholder text is an example, not the only label. Sensitive inputs use appropriate autocomplete hints and are never written to browser storage.
- Disclosures: summary text describes the hidden content. Use disclosures for secondary information, never to conceal the action itself or essential safety warnings.
- Dialogs: destructive and signing confirmations retain explicit cancel paths, accessible titles/descriptions, keyboard focus behavior and focus return.
- Feedback: use the existing toast/status/live-region patterns. Do not use native alert() or duplicate the same progress output in multiple places.

## Workflow language

Keep the visible five-stage sequence and the same terms across the stepper, headings, guide and navigation: Project → Branch → Prepare → Build → Result.

- Project: describe a separate working copy and source protection in plain language. Keep profile paths in technical details.
- Branch: explain that this is the version of the project to build. Keep full commit metadata secondary.
- Prepare: describe preparing an isolated copy, not Git internals.
- Build: ask where the build runs first. Show Java settings only for local execution and workflow controls only for GitHub Actions. Release signing appears only when a signed Release is selected.
- Result: lead with build outcome and usable artifacts. Keep full paths and verbose logs in technical details.

## Workspace Tools

Use the same card, form, status and disclosure components as the main workflow. Specialist tools may expose more options, but the default view should still present a short purpose statement, primary action and concise safety note.

Backup & Restore is intentionally split into Create and Restore flows. Keep the encryption/passphrase warning visible. Full backup inventory, integrity checks, SDK restore mechanics, toolchain checks and fresh-install commands remain available through dedicated disclosures.

## Responsive and accessibility rules

- Design for narrow portrait first, then validate landscape, tablet/foldable widths and desktop.
- Interactive targets should generally be at least 44 CSS pixels high, including compact header, update-bar and disclosure controls.
- No horizontal page overflow at 320px or at 200% text scaling.
- The active stage exposes aria-current=step and the stepper announces the current stage.
- Controls require visible focus indicators, meaningful accessible names and keyboard operation.
- Dynamic status is announced once in a polite live region; streamed logs are not a continuously announced live region.
- Honor prefers-reduced-motion. Motion must never be needed to understand state or complete an action.
- Contrast and status semantics must be reviewed in both themes.
- Chromium tests are necessary but do not replace TalkBack and physical Android acceptance.\n- Glass layers must retain readable contrast in both themes and must not obscure focus rings, validation states or status labels.

## Dashboard runtime boundaries

- web/index.html owns semantic page structure and stable IDs used by the existing dashboard behavior/tests.
- web/studio.css owns the local visual system and responsive states.
- web/studio.js owns interactive behavior and talks only to the existing loopback API.
- web/server.py serves the three assets from fixed same-origin routes. It does not accept arbitrary asset paths.
- install.sh stages all runtime files within one rollback-aware installation transaction.
- web/update_support.py includes both assets in its required source archive, validates the HTML references and stylesheet, syntax-checks JavaScript where Node.js is present, and stages them in the same rollback-aware self-update.

Do not add CDN scripts, remote stylesheets or external icon dependencies. When changing an ID, API payload, local-storage key, profile field or operation state, update its API/browser regression before changing the UI markup.

## Required review set for UI changes

Capture or exercise Project, Branch, Prepare, Build, Result, Workspace Tools, Device Readiness, Build History, Advanced Settings and Backup & Restore in mobile/desktop and light/dark variants. Also cover 320px width, landscape, 200% text scaling, reduced motion, keyboard menus, dialog focus, empty/loading/error/success states, and the server's offline recovery boundary.
\n\n## Security boundary notes\n\nThe server is loopback-only and API requests require the per-start bearer token. Host and Origin validation remain mandatory; when browsers send Fetch Metadata, API requests must be same-origin. Responses include `Cross-Origin-Resource-Policy: same-origin`. This is defense in depth against cross-origin browser navigation, scripting and resource embedding, not an isolation boundary against another application running locally on the same Android device. A native local client may omit or forge browser Fetch Metadata headers and can attempt to read the token-bearing root response if it can reach the loopback listener. Treat all local processes with access to loopback as part of the local trust boundary; do not claim that the token bootstrap can distinguish the intended browser from a malicious local application. Physical Android validation from a separate application/process is still required to characterize the device-specific exposure.\n\n## Audit regression requirements\n\n- Keep the five stage labels identical in the stepper, stage headings and guide.\n- User-facing help must describe visible controls and must not promise metadata that is not rendered.\n- Signing password fields must be cleared after both successful and failed secret uploads.\n- Compact controls must preserve a 44 CSS pixel touch target.\n- The glass system must include light/dark layered surfaces, edge highlights, depth, readable form controls and a no-backdrop-filter fallback.\n- API Fetch Metadata, loopback peer checks, Host/Origin validation, token comparison and response resource policy must be regression checked.\n

## CSS maintenance contract

- Keep one authoritative light/dark token block in the unified product layer.
- Treat pre-unification variable names as aliases only; do not add a second palette.
- Keep the final touch-target rule after responsive component rules so compact styles cannot shrink the clickable area below 44 CSS pixels.
- Preserve legacy selector hooks while migrating component declarations into the unified product layer in focused, visually verified changes. Do not mechanically merge same-named selectors across media queries; their cascade and responsive order are behavior.
- New component rules belong in the unified product layer. New responsive rules should be grouped by breakpoint, and reduced-motion rules should remain explicit.


## Source and runtime bundle layout

The CLI is maintained as ordered shell fragments under `bin/cli-src/`, the Python server as ordered source sections under `web/server-src/`, and dashboard CSS and JavaScript as ordered source fragments under `web/styles/` and `web/studio-src/`. The Python server is assembled into one module so its existing runtime globals, locks and HTTP handler contract remain unchanged; CSS/JavaScript are concatenated into their existing single-file runtime assets. The build tool produces the existing runtime outputs: `bin/android-devconsole`, `web/server.py`, `web/studio.css` and `web/studio.js`.

Keep the generated bundles committed because the installer and self-updater intentionally retain their current single-file runtime contract. After changing source fragments, run `python3 tools/build-devconsole-assets.py --write`. Before committing, run `python3 tools/build-devconsole-assets.py --check` or the full `bash tools/devconsole-local-checks.sh` suite. The bundler preserves the CLI's executable mode and refuses symlinked or non-regular output paths. Do not hand-edit generated bundles.
