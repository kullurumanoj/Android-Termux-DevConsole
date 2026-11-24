#!/usr/bin/env python3
import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import update_support as updater  # noqa: E402

SHA = "a" * 40
FILES = {
    "bin/android-devconsole": b"#!/usr/bin/env bash\nset -e\necho updated\n",
    "web/server.py": b"APP_VERSION = 'updated'\n",
    "web/dashboard_supervisor.py": b"SUPERVISOR_VALID = True\n",
    "web/project_import.py": b"PROJECT_IMPORT_VALID = True\n",
    "web/project_security.py": b"PROJECT_SECURITY_VALID = True\n",
    "web/signer_policy.py": b"SIGNER_POLICY_VALID = True\n",
    "web/diagnostics_export.py": b"DIAGNOSTICS_EXPORT_VALID = True\n",
    "web/workflow_runs.py": b"WORKFLOW_RUNS_VALID = True\n",
    "web/index.html": b'<!doctype html><html><head><link rel="stylesheet" href="/studio.css"></head><body><script src="/studio.js" defer></script>updated</body></html>',
    "web/studio.css": b"body{color:#000}\n",
    "web/studio.js": b"const updated = true;\n",
    "web/offline.html": b"<!doctype html><html><body>DevConsole is not running</body></html>",
    "web/sw.js": b"self.addEventListener('fetch', () => {}); // offline.html\n",
    "web/update_support.py": b"VALID = True\n",
    "web/manifest.webmanifest": b'{"name":"DevConsole Studio","start_url":"/","icons":[{"src":"/app-icon.svg"}]}\n',
    "web/app-icon.svg": b'<svg xmlns="http://www.w3.org/2000/svg"></svg>\n',
    "tools/gradle_distribution.py": b"GRADLE_DISTRIBUTION_VALID = True\n",
    "tools/job_runner.py": b"JOB_RUNNER_VALID = True\n",
    "tools/jdk_manager.py": b"#!/usr/bin/env python3\nJDK_MANAGER_VALID = True\n",
    "tools/termux_backup.py": b"#!/usr/bin/env python3\nBACKUP_TOOL_VALID = True\n",
    "tools/keystore-manager.sh": b"#!/usr/bin/env bash\nset -e\necho KEYSTORE_MANAGER_VALID\n",
}


def json_bytes(value):
    import json
    return json.dumps(value).encode("utf-8")


def make_archive(files=FILES):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for name, data in files.items():
            member = tarfile.TarInfo("source-root/" + name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return output.getvalue()


class UpdateSupportTests(unittest.TestCase):
    def test_private_updates_require_authenticated_github_cli(self):
        result = type('Result', (), {'stdout': 'ghp_test_token'})()
        with patch.object(updater.shutil, 'which', return_value='/usr/bin/gh'), patch.object(updater.subprocess, 'run', return_value=result) as run:
            self.assertEqual(updater._github_token(), 'ghp_test_token')
        run.assert_called_once_with(
            ['/usr/bin/gh', 'auth', 'token', '--hostname', 'github.com'],
            check=True, capture_output=True, text=True, timeout=10,
        )

    def test_private_updates_explain_missing_github_cli(self):
        with patch.object(updater.shutil, 'which', return_value=None):
            with self.assertRaisesRegex(updater.UpdateError, 'gh auth login'):
                updater._github_token()

    def test_private_update_request_uses_token_and_strips_it_on_cross_host_redirect(self):
        with patch.object(updater, '_github_token', return_value='secret-test-token'), patch.object(updater.urllib.request, 'build_opener') as build_opener:
            opener = build_opener.return_value
            opener.open.return_value = io.BytesIO(b'ok')
            self.assertEqual(updater._request('https://api.github.com/repos/example/repo/commits/main', 100), b'ok')
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_header('Authorization'), 'Bearer secret-test-token')
        handler = build_opener.call_args.args[0]
        redirected = handler.redirect_request(request, None, 302, 'Found', {}, 'https://codeload.github.com/example/repo/tar.gz/main')
        self.assertIsNotNone(redirected)
        self.assertIsNone(redirected.get_header('Authorization'))
        same_host = handler.redirect_request(request, None, 302, 'Found', {}, 'https://api.github.com/repos/example/repo/next')
        self.assertEqual(same_host.get_header('Authorization'), 'Bearer secret-test-token')
    def test_install_state_defaults_and_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "install-state"
            self.assertEqual(
                updater.read_install_state(path),
                {"UPDATE_BRANCH": "main", "INSTALLED_SHA": "", "SOURCE_ROOT": ""},
            )
            path.write_text("UPDATE_BRANCH=feature/offline-online-workspace\nINSTALLED_SHA=" + SHA + "\n")
            self.assertEqual(updater.read_install_state(path)["UPDATE_BRANCH"], "feature/offline-online-workspace")
            source_root = Path(temp) / "source"
            source_root.mkdir()
            path.write_text(
                "UPDATE_BRANCH=main\nINSTALLED_SHA=" + SHA + "\nSOURCE_ROOT=" + str(source_root) + "\n"
            )
            self.assertEqual(updater.read_install_state(path)["SOURCE_ROOT"], str(source_root.resolve()))
            path.write_text("UPDATE_BRANCH=../../outside\nINSTALLED_SHA=not-a-sha\nSOURCE_ROOT=/missing/source\n")
            self.assertEqual(
                updater.read_install_state(path),
                {"UPDATE_BRANCH": "main", "INSTALLED_SHA": "", "SOURCE_ROOT": ""},
            )

    def test_latest_commit_uses_lightweight_branch_and_git_commit_endpoints(self):
        branch = "release/stable"
        branch_payload = {
            "name": branch,
            "commit": {
                "sha": SHA,
                "html_url": "https://github.com/example/repo/commit/" + SHA,
            },
        }
        git_commit_payload = {
            "sha": SHA,
            "committer": {"date": "2026-11-16T12:00:00Z"},
            "message": "Release candidate\nAdditional details",
            "html_url": "https://github.com/example/repo/commit/" + SHA,
        }
        with patch.object(
            updater,
            "_request",
            side_effect=[json_bytes(branch_payload), json_bytes(git_commit_payload)],
        ) as request:
            result = updater._latest_commit(branch)

        self.assertEqual(request.call_count, 2)
        self.assertEqual(
            request.call_args_list[0].args,
            (updater.API_ROOT + "/branches/release%2Fstable", 64 * 1024),
        )
        self.assertEqual(
            request.call_args_list[1].args,
            (updater.API_ROOT + "/git/commits/" + SHA, 256 * 1024),
        )
        self.assertEqual(
            result,
            {
                "sha": SHA,
                "date": "2026-11-16T12:00:00Z",
                "message": "Release candidate",
                "url": "https://github.com/example/repo/commit/" + SHA,
            },
        )

    def test_branch_commit_metadata_uses_lightweight_git_commit_endpoint(self):
        payload = {
            "sha": SHA,
            "committer": {"date": "2026-11-16T12:00:00Z"},
            "message": "Branch summary\nNot part of the short label",
            "html_url": "https://github.com/example/repo/commit/" + SHA,
        }
        with patch.object(updater, "_request", return_value=json_bytes(payload)) as request:
            result = updater._commit_metadata(SHA)

        request.assert_called_once_with(
            updater.API_ROOT + "/git/commits/" + SHA,
            256 * 1024,
        )
        self.assertEqual(result, ("2026-11-16T12:00:00Z", "Branch summary"))

    def test_check_for_updates_compares_source_commits(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "install-state"
            source_root = Path(temp) / "source-checkout"
            source_root.mkdir()
            state.write_text(
                "UPDATE_BRANCH=main\nINSTALLED_SHA=" + "b" * 40
                + "\nSOURCE_ROOT=" + str(source_root) + "\n"
            )
            with patch.object(updater, "_latest_commit", return_value={"sha": SHA, "date": "", "message": "Update", "url": ""}):
                result = updater.check_for_updates(state)
            self.assertTrue(result["update_available"])
            self.assertFalse(result["branch_switch"])
            self.assertEqual(result["installed_branch"], "main")
            self.assertEqual(result["installed_short"], "bbbbbbb")
            self.assertEqual(result["latest_short"], "aaaaaaa")

    def test_check_for_updates_can_preview_a_different_source_branch(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "install-state"
            state.write_text("UPDATE_BRANCH=main\nINSTALLED_SHA=" + SHA + "\n")
            latest = {"sha": "b" * 40, "date": "2026-11-04T00:00:00Z", "message": "Audit branch", "url": "https://github.com/example/repo/commit/" + "b" * 40}
            with patch.object(updater, "_latest_commit", return_value=latest) as lookup:
                result = updater.check_for_updates(state, "audit/studio-full-review-and-progressive-disclosure")
            lookup.assert_called_once_with("audit/studio-full-review-and-progressive-disclosure")
            self.assertEqual(result["installed_branch"], "main")
            self.assertEqual(result["branch"], "audit/studio-full-review-and-progressive-disclosure")
            self.assertTrue(result["branch_switch"])
            self.assertTrue(result["update_available"])

    def test_check_for_updates_rejects_invalid_branch_names_before_network_access(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "install-state"
            with patch.object(updater, "_latest_commit") as lookup:
                with self.assertRaisesRegex(updater.UpdateError, "valid DevConsole source branch"):
                    updater.check_for_updates(state, "../../outside")
                lookup.assert_not_called()

    def test_list_source_branches_uses_private_api_and_marks_installed_branch(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "install-state"
            state.write_text("UPDATE_BRANCH=main\nINSTALLED_SHA=" + SHA + "\n")
            payload = [
                {"name": "audit/studio-full-review-and-progressive-disclosure",
                 "commit": {"sha": "b" * 40, "commit": {"committer": {"date": "2026-11-04T00:00:00Z"}, "message": "Audit branch\nMore detail"}}},
                {"name": "main",
                 "commit": {"sha": SHA, "commit": {"committer": {"date": "2026-11-03T00:00:00Z"}, "message": "Main branch"}}},
                {"name": "../../outside", "commit": {"sha": "c" * 40, "commit": {}}},
                {"name": "broken", "commit": {"sha": "not-a-sha", "commit": {}}},
            ]
            with patch.object(updater, "_request", return_value=json_bytes(payload)) as request:
                result = updater.list_source_branches(state)
            request.assert_called_once_with(updater.API_ROOT + "/branches?per_page=100", 2 * 1024 * 1024)
            self.assertEqual(result["installed_branch"], "main")
            self.assertEqual([item["name"] for item in result["branches"]], ["main", "audit/studio-full-review-and-progressive-disclosure"])
            self.assertTrue(result["branches"][0]["installed"])
            self.assertFalse(result["branches"][1]["installed"])
            self.assertEqual(result["branches"][1]["message"], "Audit branch")

    def test_list_source_branches_handles_empty_commit_messages(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "install-state"
            payload = [
                {"name": "main", "commit": {"sha": SHA, "commit": {
                    "committer": {"date": "2026-11-04T00:00:00Z"}, "message": ""
                }}}
            ]
            with patch.object(updater, "_request", return_value=json_bytes(payload)):
                result = updater.list_source_branches(state)
            self.assertEqual(result["branches"][0]["message"], "")

    def test_list_source_branches_accepts_github_api_minimal_commit_payload(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "install-state"
            state.write_text("UPDATE_BRANCH=main\nINSTALLED_SHA=" + SHA + "\n")
            # The real GitHub /branches endpoint exposes the commit SHA and URLs,
            # but does not embed the nested commit message or committer metadata.
            payload = [
                {"name": "main", "commit": {
                    "sha": SHA,
                    "url": "https://api.github.com/repos/example/repo/commits/" + SHA,
                    "html_url": "https://github.com/example/repo/commit/" + SHA,
                }},
                {"name": "audit/source-review", "commit": {
                    "sha": "b" * 40,
                    "url": "https://api.github.com/repos/example/repo/commits/" + "b" * 40,
                    "html_url": "https://github.com/example/repo/commit/" + "b" * 40,
                }},
            ]
            with patch.object(updater, "_request", return_value=json_bytes(payload)):
                result = updater.list_source_branches(state)
            self.assertEqual(
                [item["name"] for item in result["branches"]],
                ["main", "audit/source-review"],
            )
            self.assertEqual(result["branches"][0]["message"], "")
            self.assertEqual(result["branches"][0]["last_commit_at"], "")
            self.assertTrue(result["branches"][0]["installed"])

    def test_unknown_installed_commit_offers_update(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / "install-state"
            with patch.object(updater, "_latest_commit", return_value={"sha": SHA, "date": "", "message": "Update", "url": ""}):
                result = updater.check_for_updates(state)
            self.assertTrue(result["update_available"])
            self.assertEqual(result["installed_short"], "unknown")

    def test_archive_extraction_only_accepts_expected_regular_files(self):
        extracted = updater._read_archive_files(make_archive())
        self.assertEqual(set(extracted), set(updater.REQUIRED_FILES))
        self.assertEqual(extracted["web/index.html"], FILES["web/index.html"])
        self.assertEqual(extracted["web/offline.html"], FILES["web/offline.html"])
        self.assertEqual(extracted["web/sw.js"], FILES["web/sw.js"])

    def test_archive_missing_required_file_is_rejected(self):
        with self.assertRaises(updater.UpdateError):
            updater._read_archive_files(make_archive({"web/index.html": FILES["web/index.html"]}))

    @unittest.skipUnless(__import__("shutil").which("node"), "Node.js is unavailable")
    def test_javascript_validation_rejects_malformed_dashboard(self):
        with self.assertRaisesRegex(updater.UpdateError, "JavaScript failed syntax validation"):
            updater._validate_javascript_sources(
                "function ( {",
                "self.addEventListener('fetch', () => {}); // offline.html",
                lambda _line: None,
            )

    @unittest.skipUnless(__import__("shutil").which("node"), "Node.js is unavailable")
    def test_javascript_validation_rejects_escaped_empty_string_corruption(self):
        malformed = r'async function check(){const message=await response.text().catch(()=>""));}'
        with self.assertRaisesRegex(updater.UpdateError, "JavaScript failed syntax validation"):
            updater._validate_javascript_sources(
                malformed,
                "self.addEventListener('fetch', () => {}); // offline.html",
                lambda _line: None,
            )

    def test_apply_update_rejects_invalid_backup_python_before_replacing_installed_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cli = root / "bin" / "android-devconsole"
            web = root / "share" / "web"
            server = web / "server.py"
            dashboard_supervisor = web / "dashboard_supervisor.py"
            html = web / "index.html"
            update = web / "update_support.py"
            state = root / "config" / "install-state"
            cli.parent.mkdir(parents=True)
            web.mkdir(parents=True)
            state.parent.mkdir(parents=True)
            cli.write_text("OLD_CLI")
            server.write_text("OLD_SERVER")
            html.write_text("<!doctype html><title>Old dashboard</title>")
            update.write_text("OLD_UPDATER")
            state.write_text(
                "UPDATE_BRANCH=main" + chr(10) + "INSTALLED_SHA=" + "b" * 40 + chr(10)
            )

            invalid_files = dict(FILES)
            invalid_files["tools/termux_backup.py"] = b"def broken(:" + bytes([10])
            latest = {"sha": SHA, "date": "", "message": "Update", "url": ""}
            with patch.object(updater, "_latest_commit", return_value=latest):
                with patch.object(updater, "_request", return_value=make_archive(invalid_files)):
                    with self.assertRaisesRegex(updater.UpdateError, "downloaded update failed validation"):
                        updater.apply_update(
                            cli, server, html, update, state, "main", SHA, lambda _line: None
                        )

            self.assertEqual(cli.read_text(), "OLD_CLI")
            self.assertEqual(server.read_text(), "OLD_SERVER")
            self.assertEqual(html.read_text(), "<!doctype html><title>Old dashboard</title>")
            self.assertEqual(update.read_text(), "OLD_UPDATER")
            self.assertIn("INSTALLED_SHA=" + "b" * 40, state.read_text())
            self.assertFalse((web / "tools").exists())

    def test_apply_update_rolls_back_new_files_after_state_write_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cli = root / "bin" / "android-devconsole"
            web = root / "share" / "web"
            server = web / "server.py"
            html = web / "index.html"
            update = web / "update_support.py"
            state = root / "config" / "install-state"
            cli.parent.mkdir(parents=True)
            web.mkdir(parents=True)
            state.parent.mkdir(parents=True)
            cli.write_text("OLD_CLI")
            server.write_text("OLD_SERVER")
            update.write_text("OLD_UPDATER")
            (web / "project_import.py").write_text("OLD_PROJECT_IMPORT")
            (web / "project_security.py").write_text("OLD_PROJECT_SECURITY")
            (web / "signer_policy.py").write_text("OLD_SIGNER_POLICY")
            (web / "diagnostics_export.py").write_text("OLD_DIAGNOSTICS_EXPORT")
            (web / "workflow_runs.py").write_text("OLD_WORKFLOW_RUNS")
            old_html = "<!doctype html><title>Old dashboard</title>"
            html.write_text(old_html)
            state.write_text("UPDATE_BRANCH=main\nINSTALLED_SHA=" + "b" * 40 + "\n")
            latest = {"sha": SHA, "date": "", "message": "Update", "url": ""}
            real_replace = updater.os.replace
            failures = {"count": 0}

            def fail_state_once(source, destination):
                if Path(destination) == state and failures["count"] == 0:
                    failures["count"] += 1
                    raise OSError("simulated install-state write failure")
                return real_replace(source, destination)

            with patch.object(updater, "_latest_commit", return_value=latest), \
                 patch.object(updater, "_request", return_value=make_archive()), \
                 patch.object(updater.os, "replace", side_effect=fail_state_once):
                with self.assertRaisesRegex(OSError, "simulated install-state"):
                    updater.apply_update(cli, server, html, update, state, "main", SHA, lambda _line: None)

            self.assertEqual(cli.read_text(), "OLD_CLI")
            self.assertEqual(server.read_text(), "OLD_SERVER")
            self.assertEqual(update.read_text(), "OLD_UPDATER")
            self.assertEqual(html.read_text(), old_html)
            self.assertEqual((web / "project_import.py").read_text(), "OLD_PROJECT_IMPORT")
            self.assertEqual((web / "project_security.py").read_text(), "OLD_PROJECT_SECURITY")
            self.assertEqual((web / "signer_policy.py").read_text(), "OLD_SIGNER_POLICY")
            self.assertEqual((web / "diagnostics_export.py").read_text(), "OLD_DIAGNOSTICS_EXPORT")
            self.assertEqual((web / "workflow_runs.py").read_text(), "OLD_WORKFLOW_RUNS")
            for name in ("studio.css", "studio.js", "offline.html", "sw.js", "manifest.webmanifest", "app-icon.svg"):
                self.assertFalse((web / name).exists(), name)
            self.assertFalse((web / "tools" / "gradle_distribution.py").exists())
            self.assertFalse((web / "tools" / "job_runner.py").exists())
            self.assertFalse((web / "tools" / "jdk_manager.py").exists())
            self.assertFalse((web / "tools" / "termux_backup.py").exists())
            self.assertFalse((web / "tools" / "keystore-manager.sh").exists())
            self.assertFalse((web / "dashboard_supervisor.py").exists())
            self.assertIn("INSTALLED_SHA=" + "b" * 40, state.read_text())

    def test_apply_update_validates_and_installs_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cli = root / "bin" / "android-devconsole"
            web = root / "share" / "web"
            server = web / "server.py"
            dashboard_supervisor = web / "dashboard_supervisor.py"
            html = web / "index.html"
            studio_css = web / "studio.css"
            studio_js = web / "studio.js"
            offline = web / "offline.html"
            service_worker = web / "sw.js"
            update_support = web / "update_support.py"
            project_import = web / "project_import.py"
            project_security = web / "project_security.py"
            signer_policy = web / "signer_policy.py"
            manifest = web / "manifest.webmanifest"
            app_icon = web / "app-icon.svg"
            gradle_distribution = web / "tools" / "gradle_distribution.py"
            job_runner = web / "tools" / "job_runner.py"
            jdk_manager = web / "tools" / "jdk_manager.py"
            termux_backup = web / "tools" / "termux_backup.py"
            keystore_manager = web / "tools" / "keystore-manager.sh"
            state = root / "config" / "install-state"
            cli.parent.mkdir(parents=True)
            web.mkdir(parents=True)
            cli.write_text("old cli")
            server.write_text("OLD = True\n")
            html.write_text("<!doctype html><p>old</p>")
            offline.write_text("<!doctype html><p>old offline</p>")
            service_worker.write_text("OLD_SW = True\n")
            update_support.write_text("OLD_UPDATER = True\n")
            project_import.write_text("OLD_PROJECT_IMPORT = True\n")
            manifest.write_text("OLD_MANIFEST = True\n")
            app_icon.write_text("OLD_ICON = True\n")
            state.parent.mkdir(parents=True)
            source_root = root / "source-checkout"
            source_root.mkdir()
            state.write_text(
                "UPDATE_BRANCH=main\nINSTALLED_SHA=" + "b" * 40
                + "\nSOURCE_ROOT=" + str(source_root) + "\n"
            )
            log_lines = []
            latest = {"sha": SHA, "date": "", "message": "Update", "url": ""}
            with patch.object(updater, "_latest_commit", return_value=latest), patch.object(updater, "_request", return_value=make_archive()):
                result = updater.apply_update(cli, server, html, update_support, state, "audit/studio-full-review-and-progressive-disclosure", SHA, log_lines.append)
            self.assertEqual(result["commit_sha"], SHA)
            self.assertEqual(cli.read_bytes(), FILES["bin/android-devconsole"])
            self.assertEqual(server.read_bytes(), FILES["web/server.py"])
            self.assertEqual(dashboard_supervisor.read_bytes(), FILES["web/dashboard_supervisor.py"])
            self.assertEqual(dashboard_supervisor.stat().st_mode & 0o777, 0o644)
            self.assertEqual(html.read_bytes(), FILES["web/index.html"])
            self.assertEqual(studio_css.read_bytes(), FILES["web/studio.css"])
            self.assertEqual(studio_js.read_bytes(), FILES["web/studio.js"])
            self.assertEqual(offline.read_bytes(), FILES["web/offline.html"])
            self.assertEqual(service_worker.read_bytes(), FILES["web/sw.js"])
            self.assertEqual(update_support.read_bytes(), FILES["web/update_support.py"])
            self.assertEqual(project_import.read_bytes(), FILES["web/project_import.py"])
            self.assertEqual(project_security.read_bytes(), FILES["web/project_security.py"])
            self.assertEqual(signer_policy.read_bytes(), FILES["web/signer_policy.py"])
            self.assertEqual((web / "diagnostics_export.py").read_bytes(), FILES["web/diagnostics_export.py"])
            self.assertEqual((web / "workflow_runs.py").read_bytes(), FILES["web/workflow_runs.py"])
            self.assertEqual(manifest.read_bytes(), FILES["web/manifest.webmanifest"])
            self.assertEqual(app_icon.read_bytes(), FILES["web/app-icon.svg"])
            self.assertEqual(gradle_distribution.read_bytes(), FILES["tools/gradle_distribution.py"])
            self.assertEqual(gradle_distribution.stat().st_mode & 0o777, 0o644)
            self.assertEqual(job_runner.read_bytes(), FILES["tools/job_runner.py"])
            self.assertEqual(job_runner.stat().st_mode & 0o777, 0o644)
            self.assertEqual(jdk_manager.read_bytes(), FILES["tools/jdk_manager.py"])
            self.assertEqual(jdk_manager.stat().st_mode & 0o777, 0o644)
            self.assertEqual(termux_backup.read_bytes(), FILES["tools/termux_backup.py"])
            self.assertEqual(termux_backup.stat().st_mode & 0o777, 0o644)
            self.assertEqual(keystore_manager.read_bytes(), FILES["tools/keystore-manager.sh"])
            self.assertEqual(keystore_manager.stat().st_mode & 0o777, 0o700)
            installed_state = state.read_text()
            self.assertIn("INSTALLED_SHA=" + SHA, installed_state)
            self.assertIn("SOURCE_ROOT=" + str(source_root), installed_state)
            self.assertIn("UPDATE_BRANCH=audit/studio-full-review-and-progressive-disclosure", installed_state)
            self.assertEqual(cli.stat().st_mode & 0o777, 0o755)
            self.assertEqual(server.stat().st_mode & 0o777, 0o644)
            self.assertGreaterEqual(len(log_lines), 3)

    def test_apply_update_refuses_to_downgrade_devconsole_studio(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cli = root / "bin" / "android-devconsole"
            web = root / "share" / "web"
            server = web / "server.py"
            html = web / "index.html"
            offline = web / "offline.html"
            service_worker = web / "sw.js"
            update_support = web / "update_support.py"
            manifest = web / "manifest.webmanifest"
            app_icon = web / "app-icon.svg"
            state = root / "config" / "install-state"
            web.mkdir(parents=True)
            cli.parent.mkdir(parents=True)
            studio_html = (
                "<!doctype html><html><head><title>DevConsole Studio</title></head>"
                "<body><select id=\"branchSelect\"></select></body></html>"
            )
            cli.write_text("KEEP_STUDIO_CLI", encoding="utf-8")
            server.write_text("KEEP_STUDIO_SERVER", encoding="utf-8")
            html.write_text(studio_html, encoding="utf-8")
            offline.write_text("KEEP_OFFLINE_PAGE", encoding="utf-8")
            service_worker.write_text("KEEP_SERVICE_WORKER", encoding="utf-8")
            update_support.write_text("KEEP_STUDIO_UPDATER", encoding="utf-8")
            manifest.write_text("KEEP_STUDIO_MANIFEST", encoding="utf-8")
            app_icon.write_text("KEEP_STUDIO_ICON", encoding="utf-8")
            state.parent.mkdir(parents=True)
            state.write_text("UPDATE_BRANCH=feature/offline-online-workspace\nINSTALLED_SHA=" + "b" * 40 + "\n", encoding="utf-8")
            latest = {"sha": SHA, "date": "", "message": "Older dashboard", "url": ""}
            with patch.object(updater, "_latest_commit", return_value=latest), patch.object(updater, "_request", return_value=make_archive()):
                with self.assertRaisesRegex(updater.UpdateError, "newer than this source commit"):
                    updater.apply_update(cli, server, html, update_support, state, "feature/offline-online-workspace", SHA, lambda _line: None)
            self.assertEqual(cli.read_text(encoding="utf-8"), "KEEP_STUDIO_CLI")
            self.assertEqual(server.read_text(encoding="utf-8"), "KEEP_STUDIO_SERVER")
            self.assertEqual(html.read_text(encoding="utf-8"), studio_html)
            self.assertEqual(offline.read_text(encoding="utf-8"), "KEEP_OFFLINE_PAGE")
            self.assertEqual(service_worker.read_text(encoding="utf-8"), "KEEP_SERVICE_WORKER")
            self.assertEqual(update_support.read_text(encoding="utf-8"), "KEEP_STUDIO_UPDATER")
            self.assertEqual(manifest.read_text(encoding="utf-8"), "KEEP_STUDIO_MANIFEST")
            self.assertEqual(app_icon.read_text(encoding="utf-8"), "KEEP_STUDIO_ICON")
            self.assertIn("INSTALLED_SHA=" + "b" * 40, state.read_text(encoding="utf-8"))

    def test_apply_update_refuses_stale_commit_before_download(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cli = root / "android-devconsole"
            server = root / "server.py"
            html = root / "index.html"
            state = root / "install-state"
            update_support = root / "update_support.py"
            for path in (cli, server, html, update_support):
                path.write_text("unchanged")
            stale_sha = "c" * 40
            with patch.object(updater, "_latest_commit", return_value={"sha": SHA, "date": "", "message": "", "url": ""}), patch.object(updater, "_request") as download:
                with self.assertRaises(updater.UpdateError):
                    updater.apply_update(cli, server, html, update_support, state, "main", stale_sha, lambda _line: None)
                download.assert_not_called()
            self.assertEqual(cli.read_text(), "unchanged")

if __name__ == "__main__":
    unittest.main(verbosity=2)
