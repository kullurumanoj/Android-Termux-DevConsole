#!/usr/bin/env python3
"""Offline and mocked-network tests for the Gradle distribution manager."""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import gradle_distribution as manager  # noqa: E402

HELPER = ROOT / "tools" / "gradle_distribution.py"
DISTRIBUTION_URL = "https://services.gradle.org/distributions/gradle-9.5.0-bin.zip"
FILENAME = "gradle-9.5.0-bin.zip"
VERSION_DIR = "gradle-9.5.0"


def make_distribution_zip(payload_size: int = 0) -> bytes:
    output = io.BytesIO()
    launcher = (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "printf '%s\\n' \"$@\" > \"gradle-test-args.txt\"\n"
        "printf 'FAKE_GRADLE_EXECUTED\\n'\n"
    ).encode("utf-8")
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        info = zipfile.ZipInfo(VERSION_DIR + "/bin/gradle")
        info.external_attr = (stat.S_IFREG | 0o755) << 16
        bundle.writestr(info, launcher)
        if payload_size:
            filler = zipfile.ZipInfo(VERSION_DIR + "/lib/test-payload.bin")
            filler.external_attr = (stat.S_IFREG | 0o644) << 16
            bundle.writestr(filler, os.urandom(payload_size))
    return output.getvalue()


def create_project(root: Path, url: str = DISTRIBUTION_URL, checksum: str = "") -> tuple[Path, Path]:
    gradle_dir = root / "project"
    wrapper_dir = gradle_dir / "gradle" / "wrapper"
    wrapper_dir.mkdir(parents=True)
    props = f"distributionUrl=https\\://services.gradle.org/distributions/{FILENAME}\n"
    if checksum:
        props += f"distributionSha256Sum={checksum}\n"
    props_path = wrapper_dir / "gradle-wrapper.properties"
    props_path.write_text(props, encoding="iso-8859-1")
    wrapper = gradle_dir / "gradlew"
    wrapper.write_text("#!/usr/bin/env bash\nprintf 'ORIGINAL_WRAPPER_EXECUTED\\n'\n", encoding="utf-8")
    wrapper.chmod(0o755)
    return gradle_dir, wrapper


def run_helper(
    gradle_dir: Path,
    wrapper: Path,
    cache_root: Path,
    user_home: Path,
    *gradle_args: str,
    offline: bool = False,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    command = [
        sys.executable, str(HELPER), "run",
        "--gradle-dir", str(gradle_dir),
        "--wrapper", str(wrapper),
        "--cache-root", str(cache_root),
        "--gradle-user-home", str(user_home),
    ]
    if offline:
        command.append("--offline")
    command.extend(["--", *gradle_args])
    child_env = os.environ.copy()
    if env:
        child_env.update(env)
    return subprocess.run(command, cwd=gradle_dir, env=child_env, text=True, capture_output=True, check=False)


class FakeResponse:
    def __init__(self, payload: bytes, status: int = 200, headers: dict[str, str] | None = None,
                 fail_after: int | None = None):
        self.payload = payload
        self.status = status
        self.headers = headers or {}
        self.position = 0
        self.fail_after = fail_after
        self.failed = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def getcode(self):
        return self.status

    def read(self, size: int = -1) -> bytes:
        if self.fail_after is not None and not self.failed and self.position >= self.fail_after:
            self.failed = True
            raise urllib.error.URLError("injected connection interruption")
        if size < 0:
            size = len(self.payload) - self.position
        if self.fail_after is not None:
            size = min(size, max(0, self.fail_after - self.position))
        chunk = self.payload[self.position:self.position + size]
        self.position += len(chunk)
        return chunk


class GradleDistributionTests(unittest.TestCase):
    def test_java_properties_unescapes_official_wrapper_url_and_checksum(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "gradle-wrapper.properties"
            path.write_text(
                "distributionUrl=https\\://services.gradle.org/distributions/gradle-9.5.0-bin.zip\n"
                "distributionSha256Sum=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef\n",
                encoding="iso-8859-1",
            )
            properties, _ = manager.read_java_properties(path)
            self.assertEqual(properties["distributionUrl"], DISTRIBUTION_URL)
            self.assertEqual(len(properties["distributionSha256Sum"]), 64)

    def test_official_url_parser_keeps_exact_version_and_rejects_custom_hosts(self):
        self.assertEqual(
            manager.parse_distribution_url(DISTRIBUTION_URL),
            (FILENAME, VERSION_DIR, "bin"),
        )
        self.assertIsNone(manager.parse_distribution_url("http://services.gradle.org/distributions/" + FILENAME))
        self.assertIsNone(manager.parse_distribution_url("https://example.com/distributions/" + FILENAME))
        self.assertIsNone(manager.parse_distribution_url("https://downloads.gradle.org/distributions/latest-bin.zip"))

    def test_offline_uses_sha_verified_cache_and_does_not_change_project_wrapper(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gradle_dir, wrapper = create_project(root)
            properties_before = (gradle_dir / "gradle/wrapper/gradle-wrapper.properties").read_bytes()
            cache_root = root / "cache"
            archive_dir = cache_root / "distributions"
            archive_dir.mkdir(parents=True)
            archive_bytes = make_distribution_zip()
            archive = archive_dir / FILENAME
            archive.write_bytes(archive_bytes)
            checksum = hashlib.sha256(archive_bytes).hexdigest()
            (archive_dir / (FILENAME + ".sha256")).write_text(checksum + "\n", encoding="ascii")
            user_home = root / "gradle-user-home"
            capture = gradle_dir / "gradle-test-args.txt"

            result = run_helper(
                gradle_dir, wrapper, cache_root, user_home,
                ":app:assembleDebug", "--offline", offline=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Reusing SHA-256-verified persistent cache", result.stdout)
            self.assertIn("FAKE_GRADLE_EXECUTED", result.stdout)
            install_dir = cache_root / "installed" / f"{VERSION_DIR}-bin-{checksum[:16]}"
            self.assertEqual((install_dir / ".devconsole-sha256").read_text().strip(), checksum)
            self.assertTrue(os.access(install_dir / "bin" / "gradle", os.X_OK))
            self.assertEqual(
                capture.read_text(encoding="utf-8").splitlines(),
                [":app:assembleDebug", "--offline"],
            )
            self.assertEqual(
                (gradle_dir / "gradle/wrapper/gradle-wrapper.properties").read_bytes(),
                properties_before,
                "DevConsole must never rewrite the project's wrapper properties.",
            )
            self.assertFalse((gradle_dir / "ORIGINAL_WRAPPER_EXECUTED").exists())

            # A second project with the same distribution must reuse the same
            # verified ZIP and extraction, without requiring a native wrapper cache.
            second_gradle_dir, second_wrapper = create_project(root / "second-project")
            second_capture = second_gradle_dir / "gradle-test-args.txt"
            second = run_helper(
                second_gradle_dir, second_wrapper, cache_root, root / "second-gradle-user-home",
                ":app:tasks", offline=True,
            )
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            self.assertIn("Reusing SHA-256-verified persistent cache", second.stdout)
            self.assertIn(str(install_dir), second.stdout)
            self.assertEqual(second_capture.read_text(encoding="utf-8").splitlines(), [":app:tasks"])

    def test_online_fetches_official_checksum_when_no_profile_pin_or_cache_sidecar(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gradle_dir, wrapper = create_project(root)
            archive_bytes = make_distribution_zip()
            checksum = hashlib.sha256(archive_bytes).hexdigest()
            args = argparse.Namespace(
                gradle_dir=str(gradle_dir),
                wrapper=str(wrapper),
                cache_root=str(root / "cache"),
                gradle_user_home=str(root / "gradle-user-home"),
                offline=False,
                gradle_args=[":app:tasks"],
                require_official=False,
                signing_env_name=[],
            )

            def fake_download(original_url, filename, archive, checksum_file, expected):
                self.assertEqual(expected, checksum)
                partial = archive.with_name(archive.name + ".part")
                partial.write_bytes(archive_bytes)
                manager._promote_download(partial, archive, checksum_file, expected)

            with mock.patch.object(manager, "fetch_official_checksum", return_value=checksum) as fetch, \
                 mock.patch.object(manager, "download_distribution", side_effect=fake_download):
                result = manager.run(args)

            self.assertEqual(result, 0)
            fetch.assert_called_once_with(DISTRIBUTION_URL, FILENAME)
            self.assertEqual(
                (gradle_dir / "gradle-test-args.txt").read_text(encoding="utf-8").splitlines(),
                [":app:tasks"],
            )
            self.assertEqual(
                (root / "cache" / "distributions" / (FILENAME + ".sha256")).read_text(encoding="ascii").strip(),
                checksum,
            )

    def test_offline_without_any_cache_fails_before_starting_project_wrapper(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gradle_dir, wrapper = create_project(root)
            result = run_helper(
                gradle_dir, wrapper, root / "cache", root / "gradle-user-home",
                ":app:assembleDebug", offline=True,
            )
            self.assertEqual(result.returncode, 86)
            self.assertIn("DEVCONSOLE_DISTRIBUTION_ERROR:", result.stderr)
            self.assertIn("No network request was attempted", result.stderr)
            self.assertIn("Online mode", result.stderr)

    def test_symbolic_link_cache_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gradle_dir, wrapper = create_project(root)
            cache_target = root / "cache-target"
            cache_link = root / "cache-link"
            cache_link.symlink_to(cache_target, target_is_directory=True)
            result = run_helper(
                gradle_dir, wrapper, cache_link, root / "gradle-user-home",
                ":app:assembleDebug", offline=True,
            )
            self.assertEqual(result.returncode, 86)
            self.assertIn("symbolic-link Gradle distribution cache path", result.stderr)
            self.assertFalse(cache_target.exists())

    def test_corrupt_cached_archive_is_rejected_offline(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gradle_dir, wrapper = create_project(root)
            archive_dir = root / "cache" / "distributions"
            archive_dir.mkdir(parents=True)
            archive = archive_dir / FILENAME
            archive.write_bytes(b"not a real Gradle ZIP")
            (archive_dir / (FILENAME + ".sha256")).write_text("a" * 64 + "\n", encoding="ascii")
            result = run_helper(
                gradle_dir, wrapper, root / "cache", root / "gradle-user-home",
                ":app:assembleDebug", offline=True,
            )
            self.assertEqual(result.returncode, 86)
            self.assertIn("failed SHA-256 verification", result.stdout)
            self.assertIn("No network request was attempted", result.stderr)

    def test_pinned_checksum_overrides_cache_sidecar(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_bytes = make_distribution_zip()
            checksum = hashlib.sha256(archive_bytes).hexdigest()
            gradle_dir, wrapper = create_project(root, checksum=checksum)
            archive_dir = root / "cache" / "distributions"
            archive_dir.mkdir(parents=True)
            (archive_dir / FILENAME).write_bytes(archive_bytes)
            (archive_dir / (FILENAME + ".sha256")).write_text("0" * 64 + "\n", encoding="ascii")
            capture = gradle_dir / "gradle-test-args.txt"
            result = run_helper(
                gradle_dir, wrapper, root / "cache", root / "gradle-user-home",
                ":app:assembleDebug", offline=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("SHA-256-verified persistent cache", result.stdout)
            self.assertEqual(
                (archive_dir / (FILENAME + ".sha256")).read_text(encoding="ascii").strip(),
                checksum,
            )
            self.assertEqual(capture.read_text(encoding="utf-8").splitlines(), [":app:assembleDebug"])

    def test_unverified_native_gradle_wrapper_cache_is_rejected_offline(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gradle_dir, wrapper = create_project(root)
            props, _ = manager.read_java_properties(gradle_dir / "gradle/wrapper/gradle-wrapper.properties")
            user_home = root / "gradle-user-home"
            url_hash = manager._base36(
                int.from_bytes(hashlib.md5(DISTRIBUTION_URL.encode("utf-8")).digest(), "big")
            )
            wrapper_cache = user_home / "wrapper" / "dists" / FILENAME[:-4] / url_hash
            gradle_home = wrapper_cache / VERSION_DIR
            zip_file = wrapper_cache / FILENAME
            marker = zip_file.with_name(zip_file.name + ".ok")
            launcher = gradle_home / "bin" / "gradle"
            launcher.parent.mkdir(parents=True)
            launcher.write_text(
                "#!/usr/bin/env bash\nprintf 'SHOULD_NOT_RUN\n' > \"gradle-test-args.txt\"\n",
                encoding="utf-8",
            )
            launcher.chmod(0o755)
            marker.parent.mkdir(parents=True, exist_ok=True)
            zip_file.write_bytes(make_distribution_zip())
            marker.touch()
            native = manager.native_wrapper_distribution(props, DISTRIBUTION_URL, user_home, gradle_dir, FILENAME)
            self.assertEqual(native, (gradle_home, zip_file, marker))
            capture = gradle_dir / "gradle-test-args.txt"
            result = run_helper(
                gradle_dir, wrapper, root / "cache", user_home,
                ":app:tasks", offline=True,
            )
            self.assertEqual(result.returncode, 86, result.stdout + result.stderr)
            self.assertIn("Wrapper .ok marker or extracted directory is not proof", result.stderr)
            self.assertFalse(capture.exists())
            self.assertFalse((root / "cache").exists())

    def test_native_gradle_wrapper_zip_is_reused_only_after_checksum_verification(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_bytes = make_distribution_zip()
            checksum = hashlib.sha256(archive_bytes).hexdigest()
            gradle_dir, wrapper = create_project(root, checksum=checksum)
            props, _ = manager.read_java_properties(gradle_dir / "gradle/wrapper/gradle-wrapper.properties")
            user_home = root / "gradle-user-home"
            url_hash = manager._base36(
                int.from_bytes(hashlib.md5(DISTRIBUTION_URL.encode("utf-8")).digest(), "big")
            )
            wrapper_cache = user_home / "wrapper" / "dists" / FILENAME[:-4] / url_hash
            gradle_home = wrapper_cache / VERSION_DIR
            zip_file = wrapper_cache / FILENAME
            marker = zip_file.with_name(zip_file.name + ".ok")
            launcher = gradle_home / "bin" / "gradle"
            launcher.parent.mkdir(parents=True)
            launcher.write_text(
                "#!/usr/bin/env bash\nprintf '%s\\n' \"$@\" > \"gradle-test-args.txt\"\nprintf 'NATIVE_GRADLE_EXECUTED\\n'\n",
                encoding="utf-8",
            )
            launcher.chmod(0o755)
            marker.parent.mkdir(parents=True, exist_ok=True)
            zip_file.write_bytes(archive_bytes)
            marker.touch()
            capture = gradle_dir / "gradle-test-args.txt"
            result = run_helper(
                gradle_dir, wrapper, root / "cache", user_home,
                ":app:tasks", offline=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Reusing the native Wrapper ZIP only after SHA-256 verification", result.stdout)
            self.assertIn("SHA-256-verified persistent cache", result.stdout)
            self.assertIn("FAKE_GRADLE_EXECUTED", result.stdout)
            self.assertNotIn("NATIVE_GRADLE_EXECUTED", result.stdout)
            self.assertEqual(capture.read_text(encoding="utf-8").strip(), ":app:tasks")
            self.assertTrue((root / "cache" / "installed" / f"{VERSION_DIR}-bin-{checksum[:16]}" / ".devconsole-sha256").is_file())

    def test_download_resumes_partial_file_after_connection_drop(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_dir = root / "dist"
            archive_dir.mkdir()
            archive = archive_dir / FILENAME
            checksum_file = archive_dir / (FILENAME + ".sha256")
            payload = make_distribution_zip(payload_size=1_250_000)
            expected = hashlib.sha256(payload).hexdigest()
            requests = []

            def fake_urlopen(request, timeout=0):
                url = request.full_url
                headers = {key.lower(): value for key, value in request.header_items()}
                requests.append((url, headers.get("range")))
                offset = 0
                if headers.get("range"):
                    offset = int(headers["range"].split("=")[1].rstrip("-"))
                    return FakeResponse(
                        payload[offset:],
                        status=206,
                        headers={"Content-Range": f"bytes {offset}-{len(payload)-1}/{len(payload)}"},
                    )
                return FakeResponse(
                    payload,
                    status=200,
                    headers={"Content-Length": str(len(payload))},
                    fail_after=1_000_000,
                )

            with mock.patch.object(manager.urllib.request, "urlopen", side_effect=fake_urlopen), \
                 mock.patch.object(manager.time, "sleep", return_value=None):
                manager.download_distribution(DISTRIBUTION_URL, FILENAME, archive, checksum_file, expected)

            self.assertTrue(archive.is_file())
            self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), expected)
            self.assertGreaterEqual(len(requests), 2)
            self.assertEqual(requests[1][1], "bytes=1000000-")

    def test_checksum_lookup_fails_over_after_official_endpoint_504(self):
        checksum = "0123456789abcdef" * 4
        calls = []

        def fake_urlopen(request, timeout=0):
            calls.append(request.full_url)
            if "services.gradle.org" in request.full_url:
                raise urllib.error.HTTPError(request.full_url, 504, "Gateway Timeout", {}, None)
            return FakeResponse((checksum + "  " + FILENAME + "\n").encode("ascii"))

        with mock.patch.object(manager.urllib.request, "urlopen", side_effect=fake_urlopen), \
             mock.patch.object(manager.time, "sleep", return_value=None):
            result = manager.fetch_official_checksum(DISTRIBUTION_URL, FILENAME)

        self.assertEqual(result, checksum)
        self.assertTrue(any("services.gradle.org" in url for url in calls))
        self.assertTrue(any("downloads.gradle.org" in url for url in calls))

    def test_download_fails_over_after_official_endpoint_504(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_dir = root / "dist"
            archive_dir.mkdir()
            archive = archive_dir / FILENAME
            checksum_file = archive_dir / (FILENAME + ".sha256")
            payload = make_distribution_zip()
            expected = hashlib.sha256(payload).hexdigest()
            calls = []

            def fake_urlopen(request, timeout=0):
                calls.append(request.full_url)
                if "services.gradle.org" in request.full_url:
                    raise urllib.error.HTTPError(request.full_url, 504, "Gateway Timeout", {}, None)
                return FakeResponse(
                    payload,
                    status=200,
                    headers={"Content-Length": str(len(payload))},
                )

            with mock.patch.object(manager.urllib.request, "urlopen", side_effect=fake_urlopen), \
                 mock.patch.object(manager.time, "sleep", return_value=None):
                manager.download_distribution(DISTRIBUTION_URL, FILENAME, archive, checksum_file, expected)

            self.assertTrue(archive.is_file())
            self.assertTrue(any("services.gradle.org" in url for url in calls))
            self.assertTrue(any("downloads.gradle.org" in url for url in calls))

    def test_gradle_environment_filters_devconsole_and_cloud_credentials(self):
        with mock.patch.dict(os.environ, {
            "HOME": "/termux/home", "PATH": "/termux/bin", "PREFIX": "/termux/usr",
            "GH_TOKEN": "ghs-secret", "GITHUB_TOKEN": "github-secret",
            "AWS_SECRET_ACCESS_KEY": "cloud-secret", "SSH_AUTH_SOCK": "/tmp/ssh-agent",
            "NPM_TOKEN": "registry-secret", "LOCALVAULT_KEYSTORE_PASSWORD": "signing-secret",
            "LOCALVAULT_KEYSTORE_PATH": "/private/key.jks",
        }, clear=True):
            safe = manager.build_gradle_environment()
            self.assertEqual(safe["HOME"], "/termux/home")
            self.assertEqual(safe["PATH"], "/termux/bin")
            for name in ("GH_TOKEN", "GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY",
                         "SSH_AUTH_SOCK", "NPM_TOKEN", "LOCALVAULT_KEYSTORE_PASSWORD",
                         "LOCALVAULT_KEYSTORE_PATH"):
                self.assertNotIn(name, safe)
            approved = manager.build_gradle_environment([
                "LOCALVAULT_KEYSTORE_PASSWORD", "LOCALVAULT_KEYSTORE_PATH"
            ])
            self.assertEqual(approved["LOCALVAULT_KEYSTORE_PASSWORD"], "signing-secret")
            self.assertEqual(approved["LOCALVAULT_KEYSTORE_PATH"], "/private/key.jks")

    def test_gradle_environment_defaults_to_restored_termux_sdk_when_unset(self):
        with tempfile.TemporaryDirectory() as temporary:
            prefix = Path(temporary) / "prefix"
            sdk = prefix / "opt" / "android-sdk"
            (sdk / "platforms" / "android-36").mkdir(parents=True)
            with mock.patch.dict(os.environ, {
                "HOME": str(Path(temporary) / "home"),
                "PATH": "/termux/bin",
                "PREFIX": str(prefix),
            }, clear=True):
                environment = manager.build_gradle_environment()
            self.assertEqual(environment["ANDROID_HOME"], str(sdk))
            self.assertEqual(environment["ANDROID_SDK_ROOT"], str(sdk))

    def test_gradle_environment_preserves_explicit_sdk_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            prefix = Path(temporary) / "prefix"
            (prefix / "opt" / "android-sdk").mkdir(parents=True)
            custom_sdk = Path(temporary) / "custom-sdk"
            custom_sdk.mkdir()
            with mock.patch.dict(os.environ, {
                "HOME": str(Path(temporary) / "home"),
                "PATH": "/termux/bin",
                "PREFIX": str(prefix),
                "ANDROID_SDK_ROOT": str(custom_sdk),
            }, clear=True):
                environment = manager.build_gradle_environment()
            self.assertEqual(environment["ANDROID_SDK_ROOT"], str(custom_sdk))
            self.assertEqual(environment["ANDROID_HOME"], str(custom_sdk))

    def test_strict_release_rejects_custom_gradle_distribution(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gradle_dir, wrapper = create_project(root)
            properties = gradle_dir / "gradle/wrapper/gradle-wrapper.properties"
            properties.write_text("distributionUrl=https\\\\://downloads.example.invalid/gradle.zip\\n", encoding="ascii")
            command = [
                sys.executable, str(HELPER), "run", "--gradle-dir", str(gradle_dir),
                "--wrapper", str(wrapper), "--cache-root", str(root / "cache"),
                "--gradle-user-home", str(root / "gradle-user-home"),
                "--require-official", "--", ":app:assembleRelease",
            ]
            result = subprocess.run(command, cwd=gradle_dir, text=True, capture_output=True, check=False)
            self.assertEqual(result.returncode, 86)
            self.assertIn("not one of the supported official", result.stderr)
            self.assertNotIn("ORIGINAL_WRAPPER_EXECUTED", result.stdout)

    def test_non_official_distribution_continues_to_use_project_wrapper(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gradle_dir, wrapper = create_project(root)
            properties = gradle_dir / "gradle/wrapper/gradle-wrapper.properties"
            properties.write_text("distributionUrl=https\\://downloads.example.invalid/gradle.zip\n", encoding="ascii")
            result = run_helper(
                gradle_dir, wrapper, root / "cache", root / "gradle-user-home",
                ":app:assembleDebug",
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("non-standard Gradle distribution URL", result.stdout)
            self.assertIn("ORIGINAL_WRAPPER_EXECUTED", result.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
