# DevConsole Studio design system

This document defines the shared visual and interaction contract for the mobile dashboard. It is intended to prevent future screens from developing their own typography, spacing, button, card, disclosure and status conventions.

## Product principles

1. Task first. The default surface answers what the user can do next. Implementation details belong behind a clearly named disclosure.
2. Safety remains visible. Warnings about production signing, encryption passphrases, destructive actions, local network boundaries and irreversible restore behavior are never hidden behind generic technical details.
3. Progressive disclosure, not information deletion. Paths, revisions, Gradle output, restore internals and device-level commands remain available to users who need them.
4. One interaction language. A button, selector, status, disclosure or dialog should behave consistently across the five build stages and Workspace Tools.
5. Local-first and resilient. Dashboard delivery must not depend on remote fonts, scripts, icon libraries or API services. A missing dashboard must still fall back to the distinct offline recovery page.

## Visual tokens

The shared token layer is in web/studio.css under the --dc-* namespace. Components should reference tokens rather than introduce per-screen hex values.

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

Light and dark theme values must be defined together. Status colors are semantic and should continue to distinguish success, warning, failure and neutral states rather than rely on accent color alone.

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
- Interactive targets should generally be at least 44 CSS pixels high.
- No horizontal page overflow at 320px or at 200% text scaling.
- The active stage exposes aria-current=step and the stepper announces the current stage.
- Controls require visible focus indicators, meaningful accessible names and keyboard operation.
- Dynamic status is announced once in a polite live region; streamed logs are not a continuously announced live region.
- Honor prefers-reduced-motion. Motion must never be needed to understand state or complete an action.
- Contrast and status semantics must be reviewed in both themes.
- Chromium tests are necessary but do not replace TalkBack and physical Android acceptance.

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
