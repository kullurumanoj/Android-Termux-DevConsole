#!/usr/bin/env python3
"""Offline unit tests for project-aware JDK discovery and compatibility."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "web"))
import jdk_manager as manager  # noqa: E402
import server as dashboard_server  # noqa: E402


def fake_jdk(parent: Path, major: int, broken_compile: bool = False) -> Path:
    home = parent / ("jdk-" + str(major))
    bindir = home / "bin"
    bindir.mkdir(parents=True)
    (bindir / "java").write_text(
        "#!/usr/bin/env sh\n"
        'if [ "$1" = "-version" ]; then echo \'openjdk version "' + str(major) + '.0.2"\' >&2; exit 0; fi\n'
        'if [ "$1" = "-cp" ]; then printf jdk-ok; exit 0; fi\nexit 0\n',
        encoding="utf-8",
    )
    (bindir / "javac").write_text(
        "#!/usr/bin/env sh\n"
        'if [ "$1" = "-version" ]; then echo "javac ' + str(major) + '.0.2"; exit 0; fi\n'
        + ('echo "simulated javac failure" >&2; exit 1\n' if broken_compile else "exit 0\n"),
        encoding="utf-8",
    )
    (bindir / "jlink").write_text("#!/usr/bin/env sh\necho " + str(major) + ".0.2\n", encoding="utf-8")
    for name in ("java", "javac", "jlink"):
        (bindir / name).chmod(0o755)
    return home


def project_fixture(parent: Path, gradle: str, agp: str | None = None) -> Path:
    project = parent / "app"
    wrapper = project / "gradle" / "wrapper"
    wrapper.mkdir(parents=True)
    (wrapper / "gradle-wrapper.properties").write_text(
        "distributionUrl=https\\://services.gradle.org/distributions/gradle-" + gradle + "-bin.zip\n",
        encoding="utf-8",
    )
    if agp:
        (project / "build.gradle.kts").write_text(
            'plugins { id("com.android.application") version "' + agp + '" }\n',
            encoding="utf-8",
        )
    return project


class ProjectJdkTests(unittest.TestCase):
    def test_version_parser_supports_modern_and_legacy_output(self):
        self.assertEqual(manager._parse_java_major('openjdk version "26.0.2"'), 26)
        self.assertEqual(manager._parse_java_major("javac 21.0.11"), 21)
        self.assertEqual(manager._parse_java_major('java version "1.8.0_402"'), 8)

    def test_gradle_runtime_support_bounds(self):
        self.assertEqual(manager._max_java_for_gradle((8, 5, 0)), 21)
        self.assertEqual(manager._max_java_for_gradle((9, 4, 1)), 26)
        self.assertEqual(manager._max_java_for_gradle((9, 8, 0)), 27)
        with tempfile.TemporaryDirectory() as temporary:
            project = project_fixture(Path(temporary), "9.4.1")
            self.assertEqual(manager.inspect_project(str(project))["minimum_java"], 17)

    def test_agp_95_uses_gradle_96_and_jdk_17(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = project_fixture(root / "compatible", "9.6.0", "9.5.2")
            info = manager.inspect_project(str(project))
            self.assertEqual(info["agp_version"], "9.5.2")
            self.assertEqual(info["agp_minimum_gradle"], "9.6.0")
            self.assertEqual(info["minimum_java"], 17)
            self.assertFalse(info["agp_compatibility_unknown"])
            self.assertFalse(info["gradle_agp_conflict"])
            self.assertEqual(info["compatibility_table_max_agp"], "9.5")

            java17 = fake_jdk(root / "jdk", 17)
            with mock.patch.object(manager, "_candidate_roots", return_value=[java17]):
                automatic = manager.resolve(str(project), "auto", "")
            self.assertTrue(automatic["ok"], automatic["error"])
            self.assertEqual(automatic["selected"]["major"], 17)

            old_wrapper = project_fixture(root / "incompatible", "9.5.0", "9.5.2")
            with mock.patch.object(manager, "_candidate_roots", return_value=[java17]):
                rejected = manager.resolve(str(old_wrapper), "auto", "")
            self.assertFalse(rejected["ok"])
            self.assertTrue(rejected["project"]["gradle_agp_conflict"])
            self.assertIn("requires Gradle 9.6.0", " ".join(rejected["project"]["requirements"]))

    def test_termux_lib_jvm_layout_is_discovered_and_health_probed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prefix = root / "usr"
            jvm_root = prefix / "lib" / "jvm"
            jvm_root.mkdir(parents=True)
            generated = fake_jdk(jvm_root, 17)
            termux_jdk = jvm_root / "java-17-openjdk"
            generated.rename(termux_jdk)
            home = root / "home"
            home.mkdir()

            with mock.patch.dict(
                manager.os.environ,
                {"PREFIX": str(prefix), "JAVA_HOME": "", "HOME": str(home)},
                clear=False,
            ):
                with mock.patch.object(manager.Path, "home", return_value=home):
                    with mock.patch.object(manager.shutil, "which", return_value=None):
                        candidates = manager.discover_jdks()

            match = next((item for item in candidates if item["home"] == str(termux_jdk.resolve())), None)
            self.assertIsNotNone(match, candidates)
            self.assertTrue(match["healthy"], match["reason"])
            self.assertEqual(match["major"], 17)

    def test_unknown_newer_agp_does_not_inherit_stale_jdk_requirements(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = project_fixture(Path(temporary), "8.8.0", "10.0.0")
            info = manager.inspect_project(str(project))
            self.assertEqual(info["agp_version"], "10.0.0")
            self.assertEqual(info["agp_version_confidence"], "unknown")
            self.assertEqual(info["minimum_java"], 8)
            self.assertIsNone(info["agp_minimum_gradle"])
            self.assertTrue(any("minimum JDK is unknown" in reason for reason in info["requirements"]))
            self.assertTrue(info["agp_compatibility_unknown"])
            java21 = fake_jdk(Path(temporary), 21)
            with mock.patch.object(manager, "_candidate_roots", return_value=[java21]):
                automatic = manager.resolve(str(project), "auto", "")
                manual = manager.resolve(str(project), "custom", str(java21))
            self.assertFalse(automatic["ok"])
            self.assertIsNone(automatic["selected"])
            self.assertTrue(manual["ok"], manual["error"])
            self.assertIn("AGP compatibility remains unverified", manual["selected"]["reason"])

    def test_conflicting_agp_static_declarations_are_not_resolved_by_highest_version(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = project_fixture(Path(temporary), "8.8.0", "9.2.1")
            module = project / "feature"
            module.mkdir()
            (module / "build.gradle.kts").write_text(
                'plugins { id("com.android.application") version "9.3.0" }\n',
                encoding="utf-8",
            )
            info = manager.inspect_project(str(project))
            self.assertIsNone(info["agp_version"])
            self.assertEqual(info["agp_version_confidence"], "unknown")
            self.assertTrue(info["agp_version_ambiguous"])
            self.assertTrue(info["agp_compatibility_unknown"])

    def test_agp_gradle_and_toolchain_detection(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = project_fixture(Path(temporary), "9.4.1", "9.2.1")
            module = project / "app"
            module.mkdir()
            (module / "build.gradle.kts").write_text(
                "java { toolchain { languageVersion = JavaLanguageVersion.of(17) } }\n"
                'kotlin { compilerOptions { jvmTarget = "17" } }\n',
                encoding="utf-8",
            )
            info = manager.inspect_project(str(project))
            self.assertEqual(info["gradle_version"], "9.4.1")
            self.assertEqual(info["agp_version"], "9.2.1")
            self.assertEqual(info["minimum_java"], 17)
            self.assertEqual(info["java_toolchains"], [17])
            self.assertEqual(info["kotlin_bytecode_targets"], [17])
            self.assertFalse(info["gradle_agp_conflict"])
            self.assertIn("bytecode target", info["toolchain_note"])

    def test_auto_uses_highest_jdk_supported_by_wrapper(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = project_fixture(root, "9.4.1", "9.2.1")
            java21, java26 = fake_jdk(root, 21), fake_jdk(root, 26)
            with mock.patch.object(manager, "_candidate_roots", return_value=[java21, java26]):
                result = manager.resolve(str(project))
            self.assertTrue(result["ok"], result["error"])
            self.assertEqual(result["selected"]["major"], 26)

    def test_older_gradle_wrapper_rejects_newer_jdk(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = project_fixture(root, "8.5.0")
            java21, java26 = fake_jdk(root, 21), fake_jdk(root, 26)
            with mock.patch.object(manager, "_candidate_roots", return_value=[java21, java26]):
                result = manager.resolve(str(project))
            self.assertTrue(result["ok"], result["error"])
            self.assertEqual(result["selected"]["major"], 21)
            rejected = next(item for item in result["candidates"] if item["major"] == 26)
            self.assertFalse(rejected["compatible"])
            self.assertIn("supports up to JDK 21", rejected["compatibility_reason"])

    def test_agp_wrapper_mismatch_stops_resolution(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = project_fixture(root, "9.3.1", "9.2.1")
            java26 = fake_jdk(root, 26)
            with mock.patch.object(manager, "_candidate_roots", return_value=[java26]):
                result = manager.resolve(str(project))
            self.assertFalse(result["ok"])
            self.assertTrue(result["project"]["gradle_agp_conflict"])
            self.assertIsNone(result["selected"])
            self.assertIn("wrapper requests Gradle 9.3.1", " ".join(result["project"]["requirements"]))

    def test_manual_override_is_checked_against_project_requirements(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = project_fixture(root, "9.4.1", "9.2.1")
            java21, java26 = fake_jdk(root, 21), fake_jdk(root, 26)
            with mock.patch.object(manager, "_candidate_roots", return_value=[java21, java26]):
                result = manager.resolve(str(project), "custom", str(java21))
            self.assertTrue(result["ok"], result["error"])
            self.assertEqual(result["selected"]["major"], 21)

    def test_failed_jdk_keeps_major_inferred_from_home_name(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary) / "java-21-openjdk"
            (home / "bin").mkdir(parents=True)
            record = manager._probe_jdk(home)
            self.assertFalse(record["healthy"])
            self.assertEqual(record["major"], 21)
            self.assertEqual(record["version"], "21")
            self.assertIn("bin/java and bin/javac", record["reason"])

    def test_javac_compile_failure_rejects_partial_jdk(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = project_fixture(root, "9.4.1", "9.2.1")
            broken = fake_jdk(root, 26, broken_compile=True)
            with mock.patch.object(manager, "_candidate_roots", return_value=[broken]):
                result = manager.resolve(str(project))
            self.assertFalse(result["ok"])
            self.assertIn("javac compile probe failed", result["candidates"][0]["reason"])
            self.assertIn("simulated javac failure", result["candidates"][0]["reason"])
            self.assertIn("simulated javac failure", result["error"])



    def test_dashboard_jdk_resolution_reports_stale_saved_project_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / "Android Projects" / "android-devconsole-devconsole"
            with self.assertRaisesRegex(ValueError, "saved source/build path no longer exists"):
                dashboard_server._jdk_project_directory(
                    {"GRADLE_PROJECT_DIR": ""},
                    {"build_dir": "", "project_dir": str(missing)},
                )

    def test_server_restores_missing_jdk_manager_from_recorded_source_checkout(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_root = root / "source"
            source_tools = source_root / "tools"
            source_tools.mkdir(parents=True)
            source_file = source_tools / "jdk_manager.py"
            source_file.write_text(
                '"""Test JDK helper."""\n'
                "JDK_MANAGER_API_VERSION = 4\n",
                encoding="utf-8",
            )
            config_root = root / "config"
            config_root.mkdir()
            (config_root / "install-state").write_text(
                "UPDATE_BRANCH=feat/automatic-jdk-repair\n"
                "SOURCE_ROOT=" + str(source_root) + "\n",
                encoding="utf-8",
            )
            installed_root = root / "installed" / "web"
            installed_root.mkdir(parents=True)
            repaired = dashboard_server._jdk_manager_path(
                config_root, install_root=installed_root
            )
            self.assertEqual(repaired, installed_root / "tools" / "jdk_manager.py")
            self.assertEqual(
                repaired.read_text(encoding="utf-8"),
                '"""Test JDK helper."""\nJDK_MANAGER_API_VERSION = 4\n',
            )
            self.assertEqual(repaired.stat().st_mode & 0o777, 0o644)

    def test_server_replaces_stale_jdk_manager_from_recorded_source_checkout(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_root = root / "source"
            source_tools = source_root / "tools"
            source_tools.mkdir(parents=True)
            source_file = source_tools / "jdk_manager.py"
            source_file.write_text(
                '"""Current helper."""\nJDK_MANAGER_API_VERSION = 4\n',
                encoding="utf-8",
            )
            config_root = root / "config"
            config_root.mkdir()
            (config_root / "install-state").write_text(
                "SOURCE_ROOT=" + str(source_root) + "\n",
                encoding="utf-8",
            )
            installed_root = root / "installed" / "web"
            destination = installed_root / "tools" / "jdk_manager.py"
            destination.parent.mkdir(parents=True)
            destination.write_text(
                '"""Old helper."""\nJDK_MANAGER_API_VERSION = 3\n',
                encoding="utf-8",
            )

            repaired = dashboard_server._jdk_manager_path(
                config_root, install_root=installed_root
            )
            self.assertEqual(repaired, destination)
            self.assertIn("JDK_MANAGER_API_VERSION = 4", destination.read_text(encoding="utf-8"))
            self.assertNotIn("Old helper", destination.read_text(encoding="utf-8"))
            self.assertTrue(dashboard_server._jdk_manager_is_current(destination))

    def test_backup_folder_browser_stays_inside_shared_storage(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            home = root / "termux-home"
            shared = home / "storage" / "shared"
            (shared / "Documents").mkdir(parents=True)
            (shared / "Documents" / "Backups").mkdir()
            outside = root / "outside"
            outside.mkdir()
            (shared / "outside-link").symlink_to(outside, target_is_directory=True)

            with mock.patch.object(dashboard_server.Path, "home", return_value=home):
                listing = dashboard_server._backup_shared_directory("")
                nested = dashboard_server._backup_shared_directory("Documents")
                self.assertEqual(listing["path"], str(shared.resolve()))
                self.assertTrue(listing["is_root"])
                self.assertEqual(
                    [item["name"] for item in listing["folders"]],
                    ["Documents"],
                )
                self.assertEqual(nested["relative_path"], "Documents")
                self.assertEqual(nested["parent"], "")
                self.assertEqual(
                    [item["name"] for item in nested["folders"]],
                    ["Backups"],
                )
                with self.assertRaisesRegex(ValueError, "invalid"):
                    dashboard_server._backup_shared_directory("../outside")
                with self.assertRaisesRegex(ValueError, "symbolic links"):
                    dashboard_server._backup_shared_directory("outside-link")

    def test_termux_openjdk_package_discovery_and_project_selection(self):
        packages = manager._termux_openjdk_packages(
            "openjdk-17/stable 17.0.15 aarch64\n"
            "openjdk-21/stable 21.0.7 aarch64\n"
            "openjdk-25/stable 25.0.1 aarch64\n"
        )
        self.assertEqual(packages, {
            17: "openjdk-17", 21: "openjdk-21", 25: "openjdk-25",
        })
        project = {
            "minimum_java": 17, "gradle_version": "8.5.0",
            "gradle_agp_conflict": False, "daemon_java": None,
            "java_toolchains": [],
        }
        self.assertEqual(
            manager._select_termux_openjdk_packages(project, packages),
            ["openjdk-21"],
        )

    def test_tur_component_detection_rejects_on_device_flat_suite_without_main_component(self):
        with tempfile.TemporaryDirectory() as temporary:
            prefix = Path(temporary)
            sources = prefix / "etc" / "apt" / "sources.list.d"
            sources.mkdir(parents=True)
            tur_list = sources / "tur.list"
            tur_list.write_text(
                "deb https://tur.kcubeterm.com tur-packages tur-on-device\n",
                encoding="utf-8",
            )
            self.assertNotIn("tur", manager._termux_tur_components(prefix))
            tur_list.write_text(
                "deb https://tur.kcubeterm.com tur-packages tur tur-on-device tur-continuous\n",
                encoding="utf-8",
            )
            self.assertIn("tur", manager._termux_tur_components(prefix))
            self.assertIn("tur-on-device", manager._termux_tur_components(prefix))

    def test_package_selection_skips_an_installed_jdk_that_failed_health_checks(self):
        project = {
            "minimum_java": 17, "gradle_version": "9.5.0",
            "gradle_agp_conflict": False, "daemon_java": None,
            "java_toolchains": [],
        }
        packages = {21: "openjdk-21", 26: "openjdk-26"}
        self.assertEqual(
            manager._select_termux_openjdk_packages(
                project, packages, unusable_runtime_majors={21}
            ),
            ["openjdk-26"],
        )

    def test_package_selection_does_not_reinstall_only_available_broken_jdk(self):
        project = {
            "minimum_java": 17, "gradle_version": "9.5.0",
            "gradle_agp_conflict": False, "daemon_java": None,
            "java_toolchains": [],
        }
        with self.assertRaisesRegex(ValueError, "failed the JDK health check"):
            manager._select_termux_openjdk_packages(
                project, {21: "openjdk-21"}, unusable_runtime_majors={21}
            )

    def test_tur_component_url_matcher_accepts_standard_http_and_https_source_urls(self):
        with tempfile.TemporaryDirectory() as temporary:
            prefix = Path(temporary)
            sources = prefix / "etc" / "apt" / "sources.list.d"
            sources.mkdir(parents=True)
            source_file = sources / "tur.list"
            for scheme in ("https", "http"):
                source_file.write_text(
                    f"deb {scheme}://tur.kcubeterm.com tur-packages tur tur-on-device\n",
                    encoding="utf-8",
                )
                self.assertIn("tur", manager._termux_tur_components(prefix))

    def test_package_selection_rejects_a_pinned_broken_runtime_jdk(self):
        project = {
            "minimum_java": 17, "gradle_version": "9.5.0",
            "gradle_agp_conflict": False, "daemon_java": 21,
            "java_toolchains": [],
        }
        with self.assertRaisesRegex(ValueError, "failed the JDK health check"):
            manager._select_termux_openjdk_packages(
                project, {21: "openjdk-21"}, unusable_runtime_majors={21}
            )

    def test_termux_installer_includes_explicit_java_toolchains(self):
        project = {
            "minimum_java": 17, "gradle_version": "9.3.1",
            "gradle_agp_conflict": False, "daemon_java": None,
            "java_toolchains": [17],
        }
        packages = {17: "openjdk-17", 21: "openjdk-21", 25: "openjdk-25"}
        self.assertEqual(
            manager._select_termux_openjdk_packages(project, packages),
            ["openjdk-17", "openjdk-25"],
        )


    def test_termux_installer_keeps_a_healthy_manual_runtime_jdk(self):
        project = {
            "minimum_java": 17, "gradle_version": "9.3.1",
            "gradle_agp_conflict": False, "daemon_java": None,
            "java_toolchains": [21], "runtime_jdk_already_healthy": True,
        }
        packages = {17: "openjdk-17", 21: "openjdk-21", 25: "openjdk-25"}
        self.assertEqual(
            manager._select_termux_openjdk_packages(project, packages, {17}),
            ["openjdk-21"],
        )

    def test_termux_installer_respects_pinned_gradle_daemon_jdk(self):
        project = {
            "minimum_java": 17, "gradle_version": "9.3.1",
            "gradle_agp_conflict": False, "daemon_java": 17,
            "java_toolchains": [],
        }
        packages = {17: "openjdk-17", 21: "openjdk-21", 25: "openjdk-25"}
        self.assertEqual(
            manager._select_termux_openjdk_packages(project, packages),
            ["openjdk-17"],
        )

    def test_termux_installer_refuses_agp_wrapper_conflict_and_unavailable_versions(self):
        project = {
            "minimum_java": 17, "gradle_version": "9.3.1",
            "gradle_agp_conflict": False, "daemon_java": None,
            "java_toolchains": [],
        }
        with self.assertRaisesRegex(ValueError, "No usable Termux OpenJDK package"):
            manager._select_termux_openjdk_packages(project, {8: "openjdk-8", 11: "openjdk-11"})
        project["gradle_agp_conflict"] = True
        with self.assertRaisesRegex(ValueError, "mismatch"):
            manager._select_termux_openjdk_packages(project, {17: "openjdk-17"})

    def test_gradle_java_arguments_reach_distribution_helper(self):
        command = [
            "python3", "/tmp/gradle_distribution.py", "run", "--gradle-dir", "/tmp/app",
            "--", ":app:assembleDebug",
        ]
        result = manager._inject_gradle_java_args(command, "/tmp/jdk", [
            {"home": "/tmp/jdk", "healthy": True},
        ])
        separator = result.index("--")
        self.assertEqual(result[separator + 1], "-Dorg.gradle.java.home=/tmp/jdk")
        self.assertIn("-Dorg.gradle.java.installations.paths=/tmp/jdk", result)
        self.assertEqual(result[-1], ":app:assembleDebug")
        direct = manager._inject_gradle_java_args(
            ["bash", "./gradlew", ":app:assembleDebug", "--no-daemon"], "/tmp/jdk", []
        )
        self.assertEqual(direct[2], "-Dorg.gradle.java.home=/tmp/jdk")
        self.assertEqual(direct[4], ":app:assembleDebug")


if __name__ == "__main__":
    unittest.main(verbosity=2)
