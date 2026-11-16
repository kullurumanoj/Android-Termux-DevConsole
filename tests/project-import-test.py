#!/usr/bin/env python3
"""Offline tests for GitHub discovery and Android project profile import."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import project_import as importer  # noqa: E402


class ProjectImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.bin_dir = self.home / "bin"
        self.bin_dir.mkdir()
        self.gh = self.bin_dir / "gh"
        self.gh.write_text("\n".join(
            line[12:] if line.startswith("            ") else line
            for line in ('''\
            #!/usr/bin/env python3
            import json
            import pathlib
            import subprocess
            import sys

            args = sys.argv[1:]
            repos = {
                "kullurumanoj/BetaWatch": {
                    "name": "BetaWatch",
                    "nameWithOwner": "kullurumanoj/BetaWatch",
                    "isPrivate": True,
                    "defaultBranchRef": {"name": "main"},
                },
                "kullurumanoj/PodLink": {
                    "name": "PodLink",
                    "nameWithOwner": "kullurumanoj/PodLink",
                    "isPrivate": True,
                    "defaultBranchRef": {"name": "main"},
                },
            }
            if args[:2] == ["auth", "status"]:
                raise SystemExit(0)
            if args[:2] == ["repo", "list"]:
                print(json.dumps([
                    dict(repos["kullurumanoj/BetaWatch"], description="Beta app", updatedAt="2026-11-08T00:00:00Z"),
                    dict(repos["kullurumanoj/PodLink"], description="AirPods companion", updatedAt="2026-11-07T00:00:00Z"),
                ]))
                raise SystemExit(0)
            if args[:2] == ["repo", "view"]:
                print(json.dumps(repos[args[2]]))
                raise SystemExit(0)
            if args[:2] == ["repo", "clone"]:
                repo, dest = args[2], pathlib.Path(args[3])
                dest.mkdir(parents=True)
                if repo.endswith("/BetaWatch"):
                    (dest / "settings.gradle.kts").write_text('rootProject.name = "BetaWatch"\\ninclude(":app")\\n')
                    (dest / "gradlew").write_text("#!/usr/bin/env sh\\n")
                    app = dest / "app"
                    app.mkdir()
                    (app / "build.gradle.kts").write_text(
                        'plugins { id("com.android.application") }\\n'
                        'android { namespace = "com.betawatch.app"\\n'
                        'defaultConfig { applicationId = "com.betawatch.app"\\n'
                        'versionName = "1.4.2"\\n'
                        'versionCode = 10402 }\\n'
                        'productFlavors {\\n'
                        ' free { dimension = "tier" }\\n'
                        ' paid { dimension = "tier" }\\n'
                        '}\\n'
                        'buildTypes {\\n'
                        ' debug {}\\n'
                        ' release {}\\n'
                        '} }\\n'
                    )
                elif repo.endswith("/PodLink"):
                    (dest / "build.sh").write_text(
                        'ROOT="$PWD"\\nSOURCE_HOME="$ROOT/.build-source"\\n'
                        'SOURCE_DIR="$SOURCE_HOME/PodLink"\\n'
                    )
                    (dest / "PodLink-Android-Source.tar.xz").write_bytes(b"fixture archive")
                    (dest / "README.md").write_text(
                        "Android application ID: \x60io.auralink.podlink\x60\\n"
                    )
                print("Receiving objects: 100% (1/1), done.")
                print("Resolving deltas: 100% (1/1), done.")
                subprocess.run(["git", "init", "--quiet", str(dest)], check=True)
                subprocess.run([
                    "git", "-C", str(dest), "remote", "add", "origin",
                    "https://github.com/" + repo + ".git",
                ], check=True)
                raise SystemExit(0)
            print("unexpected fake gh arguments: " + repr(args), file=sys.stderr)
            raise SystemExit(2)
        ''').splitlines()
        ) + "\n", encoding="utf-8")
        self.gh.chmod(0o755)
        self.old_home = os.environ.get("HOME")
        self.old_path = os.environ.get("PATH", "")
        os.environ["HOME"] = str(self.home)
        os.environ["PATH"] = str(self.bin_dir) + os.pathsep + self.old_path
        self.addCleanup(self.restore_environment)
        self.config = self.home / ".config" / "android-devconsole"

    def restore_environment(self):
        if self.old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self.old_home
        os.environ["PATH"] = self.old_path

    def test_repository_discovery_includes_private_repositories(self):
        repositories = importer.list_repositories()
        self.assertEqual(
            [item["name_with_owner"] for item in repositories],
            ["kullurumanoj/BetaWatch", "kullurumanoj/PodLink"],
        )
        self.assertTrue(repositories[0]["is_private"])
        self.assertEqual(repositories[0]["default_branch"], "main")

    def test_static_metadata_does_not_evaluate_dynamic_gradle_expressions(self):
        with tempfile.TemporaryDirectory() as temp:
            module = Path(temp)
            source = "\n".join((
                'defaultConfig {',
                ' versionName = libs.versions.app.get()',
                ' versionCode = computedVersion',
                '}',
                'productFlavors {',
                ' demo {}',
                ' production {}',
                '}',
                'buildTypes {',
                ' debug {}',
                ' release {}',
                '}',
            ))
            (module / "build.gradle.kts").write_text(source, encoding="utf-8")
            metadata = importer._static_android_metadata(module)
        self.assertEqual(metadata["version_name"], "")
        self.assertEqual(metadata["version_code"], "")
        self.assertEqual(metadata["version_name_confidence"], "unknown")
        self.assertEqual(metadata["version_code_confidence"], "unknown")
        self.assertEqual(metadata["flavor_candidates"], ["demo", "production"])
        self.assertEqual(metadata["build_type_candidates"], ["debug", "release"])

    def test_beta_watch_import_creates_profile_with_detected_android_settings(self):
        progress = []
        result = importer.import_repository(self.config, "kullurumanoj/BetaWatch", emit=progress.append)
        self.assertTrue(any("Receiving objects:" in line for line in progress), progress)
        self.assertTrue(any("Static project estimate: module app " in line for line in progress), progress)
        profile = self.config / "profiles" / "betawatch.conf"
        content = profile.read_text(encoding="utf-8")
        self.assertEqual(result["name"], "Beta Watch")
        self.assertIn("GRADLE_RELEASE_TASKS=:app:assembleRelease", content)
        self.assertIn("GRADLE_VALIDATE_TASKS=':app:testDebugUnitTest :app:assembleDebug'", content)
        self.assertIn("APK_RELATIVE_PATH=app/build/outputs/apk/debug/app-debug.apk", content)
        self.assertIn("RELEASE_APK_RELATIVE_PATH=app/build/outputs/apk/release/app-release.apk", content)
        self.assertIn("ANDROID_PACKAGE=com.betawatch.app", content)
        self.assertIn("ANDROID_VERSION_NAME=1.4.2", content)
        self.assertIn("ANDROID_VERSION_CODE=10402", content)
        self.assertEqual(importer._profile_assignment(profile, "ANDROID_VERSION_NAME_SOURCE"), "build.gradle.kts literal defaultConfig.versionName")
        self.assertEqual(importer._profile_assignment(profile, "ANDROID_VERSION_CODE_SOURCE"), "build.gradle.kts literal defaultConfig.versionCode")
        self.assertEqual(importer._profile_assignment(profile, "ANDROID_FLAVOR_CANDIDATES"), "free,paid")
        self.assertEqual(importer._profile_assignment(profile, "ANDROID_BUILD_TYPE_CANDIDATES"), "debug,release")
        self.assertEqual(result["version_name_confidence"], "high")
        self.assertEqual(result["version_code_confidence"], "high")
        self.assertEqual(result["flavor_candidates"], ["free", "paid"])
        self.assertEqual(result["build_type_candidates"], ["debug", "release"])
        self.assertIn("GITHUB_REPO=kullurumanoj/BetaWatch", content)
        self.assertIn("GITHUB_SIGNING_ENVIRONMENT=production-release", content)
        self.assertEqual((self.config / "active-profile").read_text().strip(), str(profile))
        self.assertEqual(profile.stat().st_mode & 0o777, 0o600)
        self.assertTrue((self.home / "AndroidProjects" / "BetaWatch" / "gradlew").is_file())

    def test_podlink_archive_project_is_imported_with_isolated_prepare_step(self):
        result = importer.import_repository(self.config, "kullurumanoj/PodLink")
        profile = self.config / "profiles" / "podlink.conf"
        content = profile.read_text(encoding="utf-8")
        self.assertEqual(result["application_id"], "io.auralink.podlink")
        self.assertEqual(result["application_id_source"], "README.md declaration")
        self.assertEqual(result["application_id_confidence"], "low")
        self.assertEqual(result["module_detection_confidence"], "low")
        self.assertIn("literal defaultConfig version values", result["prebuild_metadata_note"])
        self.assertIn("GRADLE_PROJECT_DIR=.build-source/PodLink", content)
        self.assertIn("GRADLE_PREPARE_SCRIPT=build.sh", content)
        self.assertIn("GRADLE_PREPARE_ARGS=--extract-only", content)
        self.assertIn("APK_RELATIVE_PATH=.build-source/PodLink/app/build/outputs/apk/debug/app-debug.apk", content)
        self.assertIn("GRADLE_RELEASE_TASKS=:app:assembleRelease", content)

    def test_reimport_reuses_matching_checkout_and_existing_profile(self):
        first = importer.import_repository(self.config, "kullurumanoj/BetaWatch")
        destination = Path(first["project_dir"])
        profile = self.config / "profiles" / "betawatch.conf"
        marker = destination / "local-work.txt"
        marker.write_text("keep local work")
        custom_worktree = self.home / "custom-worktree"
        with profile.open("a", encoding="utf-8") as stream:
            stream.write("CUSTOM_SETTING='keep this value'\n")
            stream.write("BUILD_WORKTREE_DIR=" + str(custom_worktree) + "\n")

        second = importer.import_repository(self.config, "kullurumanoj/BetaWatch")

        self.assertEqual(second["project_dir"], str(destination))
        self.assertTrue(second["reused_checkout"])
        self.assertTrue(second["reused_profile"])
        self.assertEqual(second["build_worktree_dir"], str(custom_worktree))
        self.assertEqual(marker.read_text(), "keep local work")
        self.assertIn("CUSTOM_SETTING='keep this value'", profile.read_text(encoding="utf-8"))
        self.assertEqual(
            sorted(path.name for path in (self.config / "profiles").glob("*.conf")),
            ["betawatch.conf"],
        )

    def test_reimport_migrates_stale_archive_profile_to_current_gradle_layout(self):
        first = importer.import_repository(self.config, "kullurumanoj/PodLink")
        destination = Path(first["project_dir"])
        profile = self.config / "profiles" / "podlink.conf"
        custom_worktree = self.home / "podlink-custom-worktree"
        with profile.open("a", encoding="utf-8") as stream:
            stream.write("CUSTOM_SETTING='keep this value'\n")
            stream.write("BUILD_WORKTREE_DIR=" + str(custom_worktree) + "\n")
        # Simulate the repository evolving from an archive into a nested Gradle project.
        (destination / "build.sh").unlink()
        (destination / "PodLink-Android-Source.tar.xz").unlink()
        gradle_root = destination / "PodLink"
        (gradle_root / "app").mkdir(parents=True)
        (gradle_root / "settings.gradle.kts").write_text('rootProject.name = "PodLink"\ninclude(":app")\n')
        (gradle_root / "gradlew").write_text("#!/usr/bin/env sh\n")
        (gradle_root / "app" / "build.gradle.kts").write_text(
            'plugins { id("com.android.application") }\n'
            'android { namespace = "io.auralink.podlink" }\n'
        )
        second = importer.import_repository(self.config, "kullurumanoj/PodLink")
        content = profile.read_text(encoding="utf-8")
        self.assertTrue(second["reused_profile"])
        self.assertTrue(second["profile_migrated"])
        self.assertEqual(second["gradle_project_dir"], "PodLink")
        self.assertEqual(importer._profile_assignment(profile, "GRADLE_PROJECT_DIR"), "PodLink")
        self.assertEqual(importer._profile_assignment(profile, "GRADLE_PREPARE_SCRIPT"), "")
        self.assertEqual(importer._profile_assignment(profile, "GRADLE_PREPARE_ARGS"), "")
        self.assertEqual(importer._profile_assignment(profile, "APK_RELATIVE_PATH"), "PodLink/app/build/outputs/apk/debug/app-debug.apk")
        self.assertEqual(importer._profile_assignment(profile, "BUILD_WORKTREE_DIR"), str(custom_worktree))
        self.assertIn("CUSTOM_SETTING='keep this value'", content)

    def test_unrelated_existing_destination_is_preserved_and_sibling_is_used(self):
        destination = self.home / "AndroidProjects" / "BetaWatch"
        destination.mkdir(parents=True)
        sentinel = destination / "keep.txt"
        sentinel.write_text("keep me")

        result = importer.import_repository(self.config, "kullurumanoj/BetaWatch")

        imported = self.home / "AndroidProjects" / "BetaWatch-2"
        self.assertEqual(result["project_dir"], str(imported))
        self.assertFalse(result["reused_checkout"])
        self.assertEqual(sentinel.read_text(), "keep me")
        self.assertTrue((imported / "gradlew").is_file())

    def test_matching_checkout_is_not_deleted_when_project_detection_fails(self):
        destination = self.home / "AndroidProjects" / "BetaWatch"
        destination.mkdir(parents=True)
        subprocess.run(["git", "init", "--quiet", str(destination)], check=True)
        subprocess.run([
            "git", "-C", str(destination), "remote", "add", "origin",
            "git@github.com:kullurumanoj/BetaWatch.git",
        ], check=True)
        sentinel = destination / "local-work.txt"
        sentinel.write_text("keep local checkout")

        with self.assertRaisesRegex(importer.GitHubImportError, "does not contain"):
            importer.import_repository(self.config, "kullurumanoj/BetaWatch")

        self.assertEqual(sentinel.read_text(), "keep local checkout")
        self.assertEqual(list((self.config / "profiles").glob("*.conf")), [])

    def test_github_remote_urls_are_normalised_and_restricted_to_github(self):
        valid = (
            "https://github.com/kullurumanoj/BetaWatch.git",
            "git@github.com:kullurumanoj/BetaWatch.git",
            "ssh://git@github.com/kullurumanoj/BetaWatch.git",
        )
        for remote in valid:
            with self.subTest(remote=remote):
                self.assertEqual(
                    importer._repository_from_remote(remote),
                    "kullurumanoj/BetaWatch",
                )
        for remote in (
            "https://github.com.attacker.invalid/kullurumanoj/BetaWatch.git",
            "https://gitlab.com/kullurumanoj/BetaWatch.git",
            "https://github.com/kullurumanoj/BetaWatch/tree/main",
        ):
            with self.subTest(remote=remote):
                self.assertEqual(importer._repository_from_remote(remote), "")

    def test_repository_identifier_is_strictly_validated(self):
        for value in ("../outside", "owner/name/extra", "-owner/repo", "owner/../repo", "owner;touch x/repo"):
            with self.subTest(value=value), self.assertRaises(importer.GitHubImportError):
                importer.validate_repository(value)


if __name__ == "__main__":
    unittest.main(verbosity=2)
