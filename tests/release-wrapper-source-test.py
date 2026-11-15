#!/usr/bin/env python3
"""Regression tests for Release Bash expansion and bounded-log helper installation."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SIGNING = ROOT / "bin/cli-src/20-signing-and-artifacts.sh"
BOOTSTRAP = ROOT / "bin/cli-src/00-bootstrap.sh"
INSTALL = ROOT / "install.sh"

class ReleaseWrapperSourceTests(unittest.TestCase):
    def test_release_function_uses_live_bash_expansions(self):
        source = SIGNING.read_text(encoding="utf-8")
        start = source.index("run_release_gradle() {")
        release = source[start:]
        self.assertNotIn("\\${", release)
        self.assertEqual(release.count("status=${PIPESTATUS[0]}"), 2)
        self.assertIn('run_gradle_with_project_jdk "$gradle_dir" "${distribution_command[@]}"', release)
        self.assertIn('distribution_command+=(-- "${tasks[@]}" "${args[@]}")', release)

    def test_bounded_logger_resolver_returns_clean_existing_path(self):
        source = BOOTSTRAP.read_text(encoding="utf-8")
        start = source.index("resolve_bounded_log_helper() {")
        end = source.index("\\nbounded_log_stream() {", start)
        resolver = source[start:end]
        self.assertIn('printf \'%s\\n\' "$candidate"', resolver)
        self.assertNotIn('printf \'%s\\\\n\' "$candidate"', resolver)
        self.assertIn('"$WEB_SHARE_DIR/tools/bounded_log.py"', resolver)
        self.assertIn('"$PREFIX/share/android-devconsole/web/tools/bounded_log.py"', resolver)
        self.assertIn('"$script_dir/../share/android-devconsole/web/tools/bounded_log.py"', resolver)

    def test_bounded_logger_resolver_uses_recorded_source_checkout_as_recovery(self):
        source = BOOTSTRAP.read_text(encoding="utf-8")
        start = source.index("resolve_bounded_log_helper() {")
        end = source.index("\\nbounded_log_stream() {", start)
        resolver = source[start:end]
        self.assertIn('install_state="$CONFIG_ROOT/install-state"', resolver)
        self.assertIn('source_root=""', resolver)
        self.assertIn('[[ -f "$install_state" && ! -L "$install_state" ]]', resolver)
        self.assertIn('while IFS= read -r line; do', resolver)
        self.assertIn('SOURCE_ROOT=*)', resolver)
        self.assertIn('candidates+=("$source_root/tools/bounded_log.py")', resolver)
        self.assertIn('[[ "$source_root" == /* && -d "$source_root" ]]', resolver)

    def test_installer_checks_helper_before_committing_transaction(self):
        source = INSTALL.read_text(encoding="utf-8")
        check = source.index('[[ ! -s "$SHARE_DIR/tools/bounded_log.py"')
        commit = source.index("INSTALL_TRANSACTION_ACTIVE=0")
        self.assertLess(check, commit)
        self.assertIn("|| -L \"$SHARE_DIR/tools/bounded_log.py\"", source)

if __name__ == "__main__":
    unittest.main(verbosity=2)
