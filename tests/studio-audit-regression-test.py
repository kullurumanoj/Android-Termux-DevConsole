#!/usr/bin/env python3
"""Source-level regression checks for the DevConsole Studio audit fixes."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class StudioAuditRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "web/index.html").read_text(encoding="utf-8")
        cls.js = (ROOT / "web/studio.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "web/studio.css").read_text(encoding="utf-8")
        cls.server = (ROOT / "web/server.py").read_text(encoding="utf-8")
        cls.design = (ROOT / "docs/STUDIO-DESIGN-SYSTEM.md").read_text(encoding="utf-8")

    def test_workflow_stepper_uses_prepare(self):
        self.assertIn('data-step="3"', self.html)
        self.assertIn('<span class="stepname">Prepare</span>', self.html)
        self.assertNotIn('<span class="stepname">Sync</span>', self.html)

    def test_help_copy_matches_visible_branch_metadata(self):
        self.assertIn("Search your available local and remote branches", self.html)
        self.assertNotIn("last commit date and short SHA", self.html)
        self.assertNotIn("original checkout and separate build-worktree path", self.html)
        self.assertNotIn("Set <code>GRADLE_VALIDATE_TASKS</code>", self.html)
        self.assertIn("Studio only shows the settings needed for the selected build", self.html)

    def test_signing_passwords_clear_in_finally(self):
        start = self.js.index('$("uploadSecrets").onclick')
        end = self.js.index('$("testSsh").onclick', start)
        handler = self.js[start:end]
        self.assertRegex(handler, r"finally\s*\{[^}]*\$\(\"ghStorePassword\"\)\.value=\"\";[^}]*\$\(\"ghKeyPassword\"\)\.value=\"\";")
        self.assertIn('catch(e){notify(e.message);}', handler)

    def test_glass_layers_have_depth_and_fallback(self):
        self.assertIn("--dc-glass-bg", self.css)
        self.assertIn("backdrop-filter:blur(22px)", self.css)
        self.assertIn("inset 0 1px 0", self.css)
        self.assertIn("@supports not ((backdrop-filter:blur(1px))", self.css)
        self.assertIn(':root[data-theme="dark"] .panel', self.css)

    def test_compact_controls_keep_touch_target(self):
        self.assertRegex(self.css, r"\.btn\.small[^{}]*\{[^}]*min-height:44px")
        self.assertIn(".update-actions .btn{min-height:44px}", self.css)

    def test_server_adds_resource_policy(self):
        self.assertIn('self.send_header("Cross-Origin-Resource-Policy", "same-origin")', self.server)

    def test_server_rejects_cross_site_fetch_metadata(self):
        self.assertIn('fetch_site = self.headers.get("Sec-Fetch-Site", "")', self.server)
        self.assertIn('if fetch_site and fetch_site != "same-origin": return False', self.server)
        self.assertIn("secrets.compare_digest", self.server)

    def test_design_system_documents_glass_and_trust_boundary(self):
        self.assertIn("### Glass surfaces", self.design)
        self.assertIn("not an isolation boundary", self.design)
        self.assertIn("44 CSS pixel", self.design)


if __name__ == "__main__":
    unittest.main(verbosity=2)
