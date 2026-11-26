#!/usr/bin/env python3
"""Project-aware JDK discovery, compatibility analysis and Gradle process launcher."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


# Bump whenever the installed helper's CLI/API contract changes.
JDK_MANAGER_API_VERSION = 4


MIN_GRADLE_FOR_JAVA = {
    8: (2, 0), 9: (4, 3), 10: (4, 7), 11: (5, 0), 12: (5, 4),
    13: (6, 0), 14: (6, 3), 15: (6, 7), 16: (7, 0), 17: (7, 3),
    18: (7, 5), 19: (7, 6), 20: (8, 3), 21: (8, 5), 22: (8, 8),
    23: (8, 10), 24: (8, 14), 25: (9, 1), 26: (9, 4), 27: (9, 8),
}
MAX_JAVA_FOR_GRADLE = [
    ((9, 8), 27), ((9, 4), 26), ((9, 1), 25), ((8, 14), 24),
    ((8, 10), 23), ((8, 8), 22), ((8, 5), 21), ((8, 3), 20),
    ((7, 6), 19), ((7, 5), 18), ((7, 3), 17), ((7, 0), 16),
    ((6, 7), 15), ((6, 3), 14), ((6, 0), 13), ((5, 4), 12),
    ((5, 0), 11), ((4, 7), 10), ((4, 3), 9),
]
AGP_MIN_JAVA = [
    ((9, 5), 17), ((8, 0), 17), ((7, 0), 11), ((4, 2), 11), ((0, 0), 8),
]
AGP_MIN_GRADLE = {
    (9, 5): (9, 6, 0), (9, 4): (9, 6, 0), (9, 3): (9, 5, 0),
    (9, 2): (9, 4, 1), (9, 1): (9, 3, 1), (9, 0): (9, 1, 0),
    (8, 13): (8, 13), (8, 12): (8, 13), (8, 11): (8, 13),
    (8, 10): (8, 11, 1), (8, 9): (8, 11, 1), (8, 8): (8, 10, 2),
    (8, 7): (8, 9), (8, 6): (8, 7), (8, 5): (8, 7),
    (8, 4): (8, 6), (8, 3): (8, 4), (8, 2): (8, 2, 1),
    (8, 1): (8, 0, 2), (8, 0): (8, 0),
    (7, 4): (7, 5), (7, 3): (7, 4), (7, 2): (7, 3, 3),
    (7, 1): (7, 2), (7, 0): (7, 0, 2),
    (4, 2): (6, 7, 1),
}
JAVA_VERSION_RE = re.compile(r"(?:java|javac|openjdk|version)?[^0-9]*(\d+)(?:\.(\d+))?", re.I)
GRADLE_VERSION_RE = re.compile(r"gradle-([0-9]+(?:\.[0-9]+){1,2})(?:-[A-Za-z0-9]+)?\.zip$", re.I)
AGP_PLUGIN_RE = re.compile(
    r"""id\s*\(?\s*["']com\.android\.(?:application|library|test|dynamic-feature)["']\s*\)?"""
    r"""[^\n]{0,180}?version\s*=?\s*["']([0-9]+(?:\.[0-9]+){1,2})["']""",
    re.I,
)
AGP_CLASSPATH_RE = re.compile(
    r"""com\.android\.tools\.build:gradle:([0-9]+(?:\.[0-9]+){1,2})""", re.I
)
JAVA_TOOLCHAIN_RE = re.compile(
    r"""(?:JavaLanguageVersion\.of\s*\(\s*|languageVersion\s*=\s*JavaLanguageVersion\.of\s*\(\s*|jvmToolchain\s*\(\s*)(\d{1,2})""",
    re.I,
)
KOTLIN_TARGET_RE = re.compile(
    r"""(?:jvmTarget\s*=\s*["']|JvmTarget\.JVM_)(1?\d{1,2})""", re.I
)


def _version_tuple(value: str | None) -> tuple[int, ...] | None:
    if not value:
        return None
    match = re.match(r"\s*(\d+(?:\.\d+){0,3})", value)
    if not match:
        return None
    try:
        return tuple(int(part) for part in match.group(1).split("."))
    except ValueError:
        return None


def _version_text(value: tuple[int, ...] | None) -> str:
    return ".".join(str(part) for part in value) if value else "unknown"


def _version_at_least(actual: tuple[int, ...] | None, required: tuple[int, ...]) -> bool:
    if actual is None:
        return False
    width = max(len(actual), len(required))
    return actual + (0,) * (width - len(actual)) >= required + (0,) * (width - len(required))


def _parse_java_major(output: str) -> int | None:
    # java -version prints to stderr and can say either "26.0.2" or "1.8.0".
    match = JAVA_VERSION_RE.search(output)
    if not match:
        return None
    major = int(match.group(1))
    minor = int(match.group(2) or 0)
    return minor if major == 1 and minor else major


def _capture(command: list[str], timeout: int = 12) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, check=False,
    )


def _java_executable(home: Path, name: str) -> Path | None:
    candidate = home / "bin" / name
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return candidate
    # Termux packages can expose a command through libexec while retaining
    # the standard JAVA_HOME/bin layout. Do not invent a home from java alone.
    return None


def _candidate_roots(extra_home: str = "") -> list[Path]:
    roots: list[Path] = []

    def add(path: str | Path | None) -> None:
        if not path:
            return
        try:
            candidate = Path(path).expanduser()
            if candidate.is_file():
                candidate = candidate.parent.parent
            if candidate.exists() and candidate.is_dir():
                resolved = candidate.resolve()
                if resolved not in roots:
                    roots.append(resolved)
        except (OSError, RuntimeError):
            return

    add(extra_home)
    add(os.environ.get("JAVA_HOME", ""))
    for executable in (shutil.which("javac"), shutil.which("java")):
        if executable:
            add(Path(executable).resolve().parent.parent)

    prefix = Path(os.environ.get("PREFIX", "/data/data/com.termux/files/usr"))
    home = Path.home()
    for base in (
        prefix / "lib" / "jvm",
        prefix / "opt",
        home / ".jdks",
        home / ".local" / "share" / "jdks",
        home / ".sdkman" / "candidates" / "java",
    ):
        if not base.is_dir() or base.is_symlink():
            continue
        try:
            for entry in sorted(base.iterdir(), key=lambda item: item.name):
                if entry.is_dir():
                    add(entry)
                    # Support versioned layouts such as ~/.jdks/vendor/jdk-26.
                    if entry.name.lower() in ("current", "java", "jdk", "openjdk"):
                        try:
                            for nested in sorted(entry.iterdir(), key=lambda item: item.name):
                                if nested.is_dir():
                                    add(nested)
                        except OSError:
                            pass
        except OSError:
            continue
    return roots


def _brief_process_failure(result: subprocess.CompletedProcess[str], limit: int = 420) -> str:
    """Keep actionable stderr/stdout when a native JDK executable aborts."""
    output = "\n".join(
        part.strip() for part in (result.stderr or "", result.stdout or "") if part and part.strip()
    )
    output = " | ".join(line.strip() for line in output.splitlines() if line.strip())
    detail = output[:limit]
    suffix = "…" if len(output) > limit else ""
    return f"exit code {result.returncode}" + (f": {detail}{suffix}" if detail else "")


def _major_from_jdk_home(home: Path) -> int | None:
    """Infer a JDK major from conventional installation-directory names."""
    match = re.search(r"(?:openjdk|jdk|java)[-_]?(\d+)", home.name, re.I)
    return int(match.group(1)) if match else None


def _probe_jdk(home: Path) -> dict[str, Any]:
    path_major = _major_from_jdk_home(home)
    result: dict[str, Any] = {
        "home": str(home), "healthy": False,
        "version": str(path_major) if path_major else None, "major": path_major,
        "java": "", "javac": "", "jlink": "", "keytool": "", "reason": "",
    }
    java = _java_executable(home, "java")
    javac = _java_executable(home, "javac")
    jlink = _java_executable(home, "jlink")
    keytool = _java_executable(home, "keytool")
    if not java or not javac:
        result["reason"] = "Requires executable bin/java and bin/javac."
        return result
    result.update(java=str(java), javac=str(javac), jlink=str(jlink or ""), keytool=str(keytool or ""))
    try:
        java_result = _capture([str(java), "-version"])
        javac_result = _capture([str(javac), "-version"])
        if java_result.returncode or javac_result.returncode:
            failures = []
            if java_result.returncode:
                failures.append("java -version " + _brief_process_failure(java_result))
            if javac_result.returncode:
                failures.append("javac -version " + _brief_process_failure(javac_result))
            result["reason"] = "; ".join(failures)
            return result
        java_text = java_result.stdout + java_result.stderr
        javac_text = javac_result.stdout + javac_result.stderr
        java_major = _parse_java_major(java_text)
        javac_major = _parse_java_major(javac_text)
        if not java_major or not javac_major or java_major != javac_major:
            result["reason"] = (
                "java and javac versions are missing or do not match "
                f"(java output: {(java_text or 'empty')[:180]!r}; "
                f"javac output: {(javac_text or 'empty')[:180]!r})."
            )
            return result
        result["major"] = java_major
        result["version"] = _version_text(_version_tuple(str(java_major)))
        if jlink:
            jlink_result = _capture([str(jlink), "--version"])
            if jlink_result.returncode:
                result["reason"] = "jlink execution probe failed: " + _brief_process_failure(jlink_result)
                return result
        # A real compile-and-run probe catches half-working JDK packages where
        # java starts but javac fails during native registration or compilation.
        with tempfile.TemporaryDirectory(prefix="devconsole-jdk-probe-") as directory:
            root = Path(directory)
            source = root / "DevConsoleJdkProbe.java"
            source.write_text(
                "public final class DevConsoleJdkProbe { "
                "public static void main(String[] args) { System.out.print(\"jdk-ok\"); } }\n",
                encoding="utf-8",
            )
            compiled = _capture([str(javac), "-d", str(root), str(source)], timeout=25)
            if compiled.returncode:
                result["reason"] = "javac compile probe failed: " + _brief_process_failure(compiled)
                return result
            executed = _capture([str(java), "-cp", str(root), "DevConsoleJdkProbe"], timeout=15)
            if executed.returncode or executed.stdout.strip() != "jdk-ok":
                result["reason"] = (
                    "java could not run the compiled probe class: "
                    + _brief_process_failure(executed)
                )
                return result
        result["healthy"] = True
        result["reason"] = "java, javac and compile/run probe passed" + ("; jlink passed" if jlink else "")
        return result
    except (OSError, subprocess.TimeoutExpired) as exc:
        result["reason"] = f"JDK execution probe failed: {exc}"
        return result


def discover_jdks(extra_home: str = "") -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for root in _candidate_roots(extra_home):
        record = _probe_jdk(root)
        if not any(item["home"] == record["home"] for item in records):
            records.append(record)
    return sorted(records, key=lambda item: (item.get("major") or 0, item["home"]), reverse=True)


def _read_properties(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="iso-8859-1").splitlines()
    except OSError:
        return values
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "!")):
            continue
        match = re.match(r"([^:=\s]+)\s*[:=]\s*(.*)$", stripped)
        if match:
            values[match.group(1)] = match.group(2).strip()
    return values


def _project_gradle_version(project: Path) -> tuple[int, ...] | None:
    props = project / "gradle" / "wrapper" / "gradle-wrapper.properties"
    values = _read_properties(props)
    url = values.get("distributionUrl", "")
    match = GRADLE_VERSION_RE.search(url.replace("\\:", ":"))
    if match:
        return _version_tuple(match.group(1))
    # Support an explicit Gradle daemon JVM criteria file without wrapper URL.
    return None


def _project_files(project: Path) -> list[Path]:
    files: list[Path] = []
    skip = {".git", ".gradle", "build", ".idea", "node_modules", ".kotlin"}
    candidates = [
        project / "build.gradle", project / "build.gradle.kts",
        project / "settings.gradle", project / "settings.gradle.kts",
        project / "gradle" / "libs.versions.toml",
    ]
    files.extend(path for path in candidates if path.is_file() and not path.is_symlink())
    # Include module build files because legacy Android projects often declare
    # AGP in the root buildscript and Kotlin/Java toolchains in subprojects.
    try:
        for path in project.rglob("*.gradle*"):
            if any(part in skip for part in path.parts) or path.is_symlink():
                continue
            if path.is_file() and path not in files:
                files.append(path)
            if len(files) >= 120:
                break
    except OSError:
        pass
    return files


def _detect_agp(project: Path, files: list[Path]) -> str | None:
    versions: list[str] = []
    for path in files:
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        versions.extend(AGP_PLUGIN_RE.findall(content))
        versions.extend(AGP_CLASSPATH_RE.findall(content))
        if path.name == "libs.versions.toml":
            agp_version = re.search(r"""(?im)^\s*agp\s*=\s*["']([0-9]+(?:\.[0-9]+){1,2})["']""", content)
            if agp_version:
                # Only use the catalog alias when an Android plugin in the
                # same catalog references version.ref = "agp".
                if re.search(r"""(?is)id\s*=\s*["']com\.android\.(?:application|library)["'][^}]*version\.ref\s*=\s*["']agp["']""", content):
                    versions.append(agp_version.group(1))
    parsed = [version for version in versions if _version_tuple(version)]
    unique_versions = {_version_tuple(version) for version in parsed}
    if len(unique_versions) != 1:
        # Conflicting static declarations are ambiguous. Never choose the largest
        # version and silently infer compatibility from that guess.
        return None
    return parsed[0] if parsed else None


def _has_conflicting_agp_declarations(files: list[Path]) -> bool:
    """Detect multiple different literal AGP versions without executing Gradle."""
    versions: set[tuple[int, ...]] = set()
    for path in files:
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        declared = AGP_PLUGIN_RE.findall(content) + AGP_CLASSPATH_RE.findall(content)
        if path.name == "libs.versions.toml":
            agp_version = re.search(
                r"""(?im)^\s*agp\s*=\s*["']([0-9]+(?:\.[0-9]+){1,2})["']""",
                content,
            )
            if agp_version and re.search(
                r"""(?is)id\s*=\s*["']com\.android\.(?:application|library)["'][^}]*version\.ref\s*=\s*["']agp["']""",
                content,
            ):
                declared.append(agp_version.group(1))
        versions.update(
            parsed for value in declared
            if (parsed := _version_tuple(value)) is not None
        )
        if len(versions) > 1:
            return True
    return False


def _detect_toolchains(files: list[Path]) -> tuple[list[int], list[int]]:
    java_versions: set[int] = set()
    kotlin_targets: set[int] = set()
    for path in files:
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        java_versions.update(int(value) for value in JAVA_TOOLCHAIN_RE.findall(content))
        kotlin_targets.update(int(value) for value in KOTLIN_TARGET_RE.findall(content))
    return sorted(java_versions), sorted(kotlin_targets)


def inspect_project(project_dir: str) -> dict[str, Any]:
    project = Path(project_dir).expanduser().resolve()
    if not project.is_dir():
        raise ValueError(f"Gradle project directory does not exist: {project}")
    wrapper = project / "gradlew"
    properties_path = project / "gradle" / "wrapper" / "gradle-wrapper.properties"
    gradle_version = _project_gradle_version(project)
    agp_files = _project_files(project)
    agp_version = _detect_agp(project, agp_files)
    agp_version_ambiguous = _has_conflicting_agp_declarations(agp_files)
    toolchains, kotlin_targets = _detect_toolchains(agp_files)
    daemon_props = _read_properties(project / "gradle" / "gradle-daemon-jvm.properties")
    daemon_version_raw = daemon_props.get("toolchainVersion", "")
    daemon_major = int(daemon_version_raw) if daemon_version_raw.isdigit() else None

    min_java = 8
    reasons: list[str] = []
    agp_tuple = _version_tuple(agp_version)
    agp_key = tuple(agp_tuple[:2]) if agp_tuple else None
    agp_compatibility_known = bool(agp_key and agp_key in AGP_MIN_GRADLE)
    agp_compatibility_unknown = bool(
        agp_version_ambiguous or (agp_tuple and not agp_compatibility_known)
    )
    if agp_tuple and agp_compatibility_known:
        for minimum, java_major in AGP_MIN_JAVA:
            if _version_at_least(agp_tuple, minimum):
                min_java = max(min_java, java_major)
                break
        reasons.append(f"AGP {agp_version} requires JDK {min_java}+ for the Gradle runtime.")
    elif agp_tuple:
        reasons.append(
            f"AGP {agp_version} is not covered by the compatibility table "
            f"(through {_version_text(max(AGP_MIN_GRADLE))}); its minimum JDK is unknown."
        )
    if gradle_version and _version_at_least(gradle_version, (9, 0)):
        min_java = max(min_java, 17)
        reasons.append("Gradle 9+ requires JDK 17 or newer to run Gradle.")
    if daemon_major:
        min_java = max(min_java, daemon_major)
        reasons.append(f"Gradle daemon JVM criteria pin Java {daemon_major}.")

    agp_min_gradle = AGP_MIN_GRADLE.get(agp_key) if agp_compatibility_known else None
    gradle_conflict = bool(
        gradle_version and agp_min_gradle and not _version_at_least(gradle_version, agp_min_gradle)
    )
    if gradle_conflict:
        reasons.append(
            f"AGP {agp_version} requires Gradle {_version_text(agp_min_gradle)} or newer; "
            f"the project wrapper requests Gradle {_version_text(gradle_version)}."
        )
    if not gradle_version:
        reasons.append("Gradle wrapper version could not be detected; runtime compatibility is best-effort.")
    if not agp_version:
        reasons.append("Android Gradle Plugin version could not be detected; its minimum JDK is not enforced.")
    toolchain_note = ""
    if toolchains:
        toolchain_note = "Java toolchains requested: " + ", ".join(str(v) for v in toolchains) + "."
    if kotlin_targets:
        toolchain_note += (" " if toolchain_note else "") + (
            "Kotlin bytecode target(s): " + ", ".join(str(v) for v in kotlin_targets) +
            " (bytecode target, not the Gradle runtime JDK)."
        )
    return {
        "project": str(project),
        "wrapper_present": wrapper.is_file() and not wrapper.is_symlink(),
        "wrapper_properties_present": properties_path.is_file() and not properties_path.is_symlink(),
        "gradle_version": _version_text(gradle_version) if gradle_version else None,
        "gradle_version_source": "gradle-wrapper.properties distributionUrl" if gradle_version else "not detected",
        "gradle_version_confidence": "high" if gradle_version else "unknown",
        "agp_version": agp_version,
        "agp_version_source": "static plugin/buildscript/version-catalog declaration" if agp_version else "not detected or conflicting static declarations",
        "agp_version_confidence": "medium" if agp_compatibility_known else "unknown",
        "agp_version_ambiguous": agp_version_ambiguous,
        "agp_compatibility_unknown": agp_compatibility_unknown,
        "compatibility_table_max_agp": _version_text(max(AGP_MIN_GRADLE)),
        "minimum_java": min_java,
        "daemon_java": daemon_major,
        "agp_minimum_gradle": _version_text(agp_min_gradle) if agp_min_gradle else None,
        "gradle_agp_conflict": gradle_conflict,
        "java_toolchains": toolchains,
        "kotlin_bytecode_targets": kotlin_targets,
        "requirements": reasons,
        "toolchain_note": toolchain_note,
    }


def _max_java_for_gradle(gradle_version: tuple[int, ...] | None) -> int | None:
    if gradle_version is None:
        return None
    for threshold, java_major in MAX_JAVA_FOR_GRADLE:
        if _version_at_least(gradle_version, threshold):
            return java_major
    return 8


def _candidate_compatible(candidate: dict[str, Any], project: dict[str, Any]) -> tuple[bool, str]:
    if not candidate.get("healthy"):
        return False, candidate.get("reason") or "JDK health check failed."
    major = int(candidate["major"])
    minimum = int(project["minimum_java"])
    if major < minimum:
        return False, f"JDK {major} is below the project's minimum JDK {minimum}."
    gradle = _version_tuple(project.get("gradle_version"))
    maximum = _max_java_for_gradle(gradle)
    if gradle and maximum is not None and major > maximum:
        return False, f"Gradle {project['gradle_version']} supports up to JDK {maximum}; JDK {major} is too new."
    daemon_major = project.get("daemon_java")
    if daemon_major and major != daemon_major:
        return False, f"Gradle daemon JVM criteria require exactly JDK {daemon_major}."
    return True, "Compatible and healthy."



def _termux_openjdk_packages(search_output: str) -> dict[int, str]:
    """Return package names actually published by the configured Termux repositories."""
    packages: dict[int, str] = {}
    for line in search_output.splitlines():
        match = re.search(r"\b(openjdk-(\d+))(?=[/\s]|$)", line, re.I)
        if match:
            packages[int(match.group(2))] = match.group(1)
    return packages


def _termux_tur_components(prefix: Path | None = None) -> set[str]:
    """Read enabled TUR components from legacy .list and Deb822 .sources files."""
    termux_prefix = prefix or Path(os.environ.get("PREFIX", "/data/data/com.termux/files/usr"))
    apt_root = termux_prefix / "etc" / "apt"
    source_files: list[Path] = []
    legacy_sources = apt_root / "sources.list"
    if legacy_sources.is_file():
        source_files.append(legacy_sources)
    source_dir = apt_root / "sources.list.d"
    if source_dir.is_dir():
        try:
            source_files.extend(
                path for path in sorted(source_dir.iterdir())
                if path.is_file() and path.suffix.lower() in (".list", ".sources")
            )
        except OSError:
            pass
    components: set[str] = set()

    def is_tur_uri(value: str) -> bool:
        return value.strip().lower().rstrip("/") in ("https://tur.kcubeterm.com", "http://tur.kcubeterm.com")

    for source_file in source_files:
        try:
            content = source_file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if source_file.suffix.lower() == ".sources":
            for stanza in re.split(r"\n\s*\n", content):
                fields: dict[str, str] = {}
                for line in stanza.splitlines():
                    match = re.match(r"^\s*([A-Za-z][A-Za-z-]*)\s*:\s*(.*?)\s*$", line)
                    if match:
                        key = match.group(1).lower()
                        fields[key] = (fields.get(key, "") + " " + match.group(2)).strip()
                if fields.get("enabled", "yes").lower() == "no":
                    continue
                uris = fields.get("uris", "").split()
                suites = fields.get("suites", "").split()
                if any(is_tur_uri(uri) for uri in uris) and "tur-packages" in suites:
                    components.update(fields.get("components", "").split())
            continue
        for raw_line in content.splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if not line:
                continue
            tokens = line.split()
            if not tokens or tokens[0].lower() not in ("deb", "deb-src"):
                continue
            index = 1
            if index < len(tokens) and tokens[index].startswith("["):
                while index < len(tokens) and not tokens[index].endswith("]"):
                    index += 1
                index += 1
            if index + 1 >= len(tokens):
                continue
            uri, suite = tokens[index], tokens[index + 1]
            if is_tur_uri(uri) and suite == "tur-packages":
                components.update(tokens[index + 2:])
    return components


def _select_termux_openjdk_packages(
    project: dict[str, Any],
    packages: dict[int, str],
    installed_majors: set[int] | None = None,
    unusable_runtime_majors: set[int] | None = None,
) -> list[str]:
    """Choose only packages still needed after accounting for healthy installed JDKs."""
    if project.get("gradle_agp_conflict"):
        raise ValueError("Fix the project's Android Gradle Plugin and Gradle wrapper mismatch before installing a JDK.")
    if project.get("agp_compatibility_unknown"):
        raise ValueError("Automatic JDK package selection is disabled because the AGP version is unknown or outside the compatibility table. Verify the official AGP/Gradle/JDK requirements first.")

    installed = set(installed_majors or ())
    unusable_runtime = set(unusable_runtime_majors or ())
    toolchains = {int(value) for value in project.get("java_toolchains", []) if int(value) > 0}
    required = toolchains.difference(installed)

    # The current healthy resolver selection already satisfies the runtime.
    # Do not require a repository package for a runtime JDK that is installed
    # manually or came from a different Termux repository.
    if not project.get("runtime_jdk_already_healthy"):
        minimum = int(project.get("minimum_java") or 8)
        maximum = _max_java_for_gradle(_version_tuple(project.get("gradle_version")))
        daemon_java = project.get("daemon_java")
        if daemon_java:
            if int(daemon_java) < minimum or (maximum is not None and int(daemon_java) > maximum):
                raise ValueError("The project's pinned Gradle daemon JDK is outside its supported Java range.")
            runtime_options = [int(daemon_java)] if int(daemon_java) in packages and int(daemon_java) not in unusable_runtime else []
        else:
            runtime_options = [
                major for major in packages
                if major >= minimum
                and (maximum is None or major <= maximum)
                and major not in unusable_runtime
            ]
        if not runtime_options:
            upper = f" through Java {maximum}" if maximum is not None else " or newer"
            published_options = [
                major for major in packages
                if major >= minimum and (maximum is None or major <= maximum)
            ]
            previously_failed = sorted(set(published_options).intersection(unusable_runtime))
            failed_note = (
                " The only published compatible package version(s) are already installed but failed "
                "the JDK health check: Java " + ", ".join(map(str, previously_failed)) +
                ". Refusing to repeat a no-op install."
            ) if previously_failed else ""
            raise ValueError(
                f"No usable Termux OpenJDK package satisfies this project's Java {minimum}+ requirement{upper}."
                + failed_note
                + " Check the configured repositories or use a different healthy JDK."
            )
        required.add(max(runtime_options))

    missing = sorted(required.difference(packages))
    if missing:
        raise ValueError(
            "Termux does not currently publish OpenJDK package(s) for required Java version(s): "
            + ", ".join(map(str, missing))
            + ". Install those toolchains manually or update the project requirements."
        )
    return [packages[major] for major in sorted(required)]


def install_compatible_jdks(project_dir: str) -> int:
    """Install only the Termux OpenJDK package versions required by this project."""
    prefix = Path(os.environ.get("PREFIX", "/data/data/com.termux/files/usr"))
    if "com.termux" not in str(prefix).lower() and not os.environ.get("TERMUX_VERSION"):
        raise ValueError("Automatic JDK installation is supported only inside the Termux app.")
    pkg = shutil.which("pkg")
    if not pkg:
        raise ValueError("Termux package manager 'pkg' is unavailable. Open the Termux app and retry.")

    project = inspect_project(project_dir)
    if not project.get("wrapper_present") or not project.get("gradle_version"):
        raise ValueError("Sync this project and make sure its Gradle wrapper is present before installing a JDK.")
    if project.get("gradle_agp_conflict"):
        raise ValueError("The project's Gradle wrapper and Android Gradle Plugin versions conflict. Fix that mismatch first.")
    if project.get("agp_compatibility_unknown"):
        raise ValueError("Automatic JDK installation is disabled because the AGP version is unknown or outside the compatibility table. Verify the official AGP/Gradle/JDK requirements first.")

    current = resolve(project_dir, "auto", "")
    missing_toolchains = [
        warning for warning in current.get("warnings", [])
        if warning.startswith("Project toolchain JDK(s) not currently installed:")
    ]
    if current.get("ok") and not missing_toolchains:
        print("A compatible, healthy JDK and all requested Java toolchains are already installed. No package changes are needed.", flush=True)
        return 0

    print("Refreshing Termux package indexes…", flush=True)
    updated = subprocess.run([pkg, "update", "-y"], check=False, timeout=600)
    if updated.returncode:
        raise RuntimeError("Termux package index refresh failed. Check the network and Termux repository configuration.")

    print("Finding OpenJDK versions available for this project…", flush=True)
    searched = subprocess.run(
        [pkg, "search", "openjdk"], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120, check=False,
    )
    package_map = _termux_openjdk_packages((searched.stdout or "") + "\n" + (searched.stderr or ""))
    if searched.returncode and not package_map:
        detail = ((searched.stderr or searched.stdout or "").strip().splitlines() or [""])[-1][:300]
        raise RuntimeError("Could not query Termux OpenJDK packages. " + detail)
    installed_majors = {
        int(item["major"]) for item in current.get("candidates", [])
        if item.get("healthy") and item.get("major")
    }
    selection_project = dict(project)
    selection_project["runtime_jdk_already_healthy"] = bool(current.get("ok"))
    unusable_runtime_majors = {
        int(item["major"]) for item in current.get("candidates", [])
        if item.get("major") and not item.get("healthy")
    }
    try:
        selected_packages = _select_termux_openjdk_packages(
            selection_project, package_map, installed_majors, unusable_runtime_majors
        )
    except ValueError as exc:
        detail = str(exc)
        failed_candidates = [
            item for item in current.get("candidates", [])
            if not item.get("healthy") and item.get("reason")
        ]
        if failed_candidates:
            detail += "\nInstalled JDK health failures: " + " | ".join(
                f"Java {item.get('major') or 'unknown'} at {item['home']}: {item['reason']}"
                for item in failed_candidates[:3]
            )
        if "tur" not in _termux_tur_components(prefix):
            detail += (
                "\n\nOpenJDK 26 is published in TUR's main 'tur' component, but that component "
                "is not enabled in this Termux APT configuration. The standard TUR source includes "
                "'tur', 'tur-on-device' and 'tur-continuous'. Restore it with:"
                "\n  pkg install tur-repo"
                "\n  pkg reinstall tur-repo"
                "\n  pkg update"
                "\n  pkg search openjdk"
                "\nThen retry Install compatible JDK. If you customised tur.list, back it up first; "
                "reinstalling tur-repo restores its standard source configuration."
            )
        raise ValueError(detail) from exc
    if not selected_packages:
        print("All required JDKs are already installed. No package changes are needed.", flush=True)
        return 0
    print("Installing only the project-compatible JDK package(s): " + ", ".join(selected_packages), flush=True)
    installed = subprocess.run(
        [pkg, "install", "-y", *selected_packages], check=False, timeout=1800,
    )
    if installed.returncode:
        raise RuntimeError("Termux could not install the selected OpenJDK package(s). Review the package-manager output above.")

    print("Verifying the installed JDK(s) with a compile-and-run health check…", flush=True)
    result = resolve(project_dir, "auto", "")
    if not result.get("ok"):
        raise RuntimeError(result.get("error") or "The installed JDK did not pass compatibility checks.")
    missing_toolchains = [
        warning for warning in result.get("warnings", [])
        if warning.startswith("Project toolchain JDK(s) not currently installed:")
    ]
    if missing_toolchains:
        raise RuntimeError("The runtime JDK is ready, but a requested Java toolchain is still missing: " + " ".join(missing_toolchains))
    selected = result["selected"]
    print(f"Verified compatible JDK {selected['version']} at {selected['home']}.", flush=True)
    return 0


def resolve(project_dir: str, selection: str = "auto", jdk_home: str = "") -> dict[str, Any]:
    if selection not in ("auto", "custom"):
        raise ValueError("JDK selection must be 'auto' or 'custom'.")
    project = inspect_project(project_dir)
    candidates = discover_jdks(jdk_home)
    for candidate in candidates:
        compatible, reason = _candidate_compatible(candidate, project)
        candidate["compatible"] = compatible
        candidate["compatibility_reason"] = reason
    if project["gradle_agp_conflict"]:
        selected = None
        error = "The project's Android Gradle Plugin and Gradle wrapper versions are incompatible."
    elif project.get("agp_compatibility_unknown") and selection == "auto":
        selected = None
        error = (
            "Automatic JDK selection is paused because the AGP version is ambiguous or outside the compatibility table. "
            "Verify official AGP/Gradle/JDK requirements, then choose a JDK manually."
        )
    elif selection == "custom":
        custom = next((item for item in candidates if item["home"] == str(Path(jdk_home).expanduser().resolve())), None) if jdk_home else None
        if not custom:
            selected = None
            error = "The manually selected JDK was not found or is not a complete JDK. Select a JDK with working java and javac."
        elif not custom["compatible"]:
            selected = None
            error = custom["compatibility_reason"]
        else:
            selected = custom
            error = ""
    else:
        compatible = [item for item in candidates if item["compatible"]]
        selected = compatible[0] if compatible else None
        error = "" if selected else (
            "No installed JDK passed the health and compatibility checks. Install a compatible Termux OpenJDK package, "
            "or choose a healthy JDK directory containing bin/java and bin/javac."
        )
        if not selected:
            candidate_diagnostics = []
            for item in candidates:
                reason = item.get("reason") if not item.get("healthy") else item.get("compatibility_reason")
                if reason:
                    version = item.get("version") or item.get("major") or "unknown"
                    candidate_diagnostics.append(
                        f"Java {version} at {item['home']}: {reason}"
                    )
            if candidate_diagnostics:
                error += " JDK candidate diagnostics: " + " | ".join(candidate_diagnostics[:4])
    # Report toolchains separately. They select compilers for individual tasks,
    # not the JVM that starts Gradle. Never silently treat Kotlin target as runtime.
    available = {item.get("major") for item in candidates if item.get("healthy")}
    missing_toolchains = [version for version in project["java_toolchains"] if version not in available]
    warnings: list[str] = []
    if missing_toolchains:
        warnings.append(
            "Project toolchain JDK(s) not currently installed: " + ", ".join(map(str, missing_toolchains)) +
            ". Gradle may fail when a task requests one."
        )
    if project["kotlin_bytecode_targets"]:
        warnings.append(project["toolchain_note"])
    if not project["agp_version"] and not project.get("agp_version_ambiguous"):
        warnings.append("AGP was not detected. The resolver used the Gradle wrapper's Java compatibility range only.")
    if project.get("agp_compatibility_unknown"):
        warnings.append(
            "AGP compatibility is unknown (ambiguous or outside the compatibility table through "
            + str(project["compatibility_table_max_agp"])
            + "). Automatic JDK selection/install is disabled; verify official requirements before a manual choice."
        )
    if not project["gradle_version"]:
        warnings.append("Gradle version was not detected. The highest healthy JDK is selected as a best-effort choice.")
    return {
        "ok": bool(selected) and not project["gradle_agp_conflict"]
              and not (project.get("agp_compatibility_unknown") and selection == "auto"),
        "selection": selection,
        "project": project,
        "selected": {
            "home": selected["home"], "version": selected["version"], "major": selected["major"],
            "reason": "Highest healthy JDK compatible with this project's Gradle and AGP requirements."
                      if selection == "auto" else
                      "Manual override; passed known Gradle/daemon checks, but AGP compatibility remains unverified."
                      if project.get("agp_compatibility_unknown") else
                      "Manual project override; passed all known compatibility checks.",
        } if selected else None,
        "candidates": candidates,
        "missing_toolchains": missing_toolchains,
        "warnings": warnings,
        "error": error,
    }


def _inject_gradle_java_args(command: list[str], java_home: str, candidates: list[dict[str, Any]]) -> list[str]:
    args = list(command)
    daemon_property = "-Dorg.gradle.java.home=" + java_home
    toolchain_homes = sorted({item["home"] for item in candidates if item.get("healthy")})
    toolchain_property = "-Dorg.gradle.java.installations.paths=" + ",".join(toolchain_homes)
    properties = (daemon_property, toolchain_property)
    # The Gradle distribution helper accepts Gradle arguments after --. Insert
    # system properties there so they reach the Gradle process, not argparse.
    helper_index = next((i for i, value in enumerate(args) if Path(value).name == "gradle_distribution.py"), -1)
    if helper_index >= 0:
        separator = args.index("--", helper_index + 1) if "--" in args[helper_index + 1:] else len(args)
        existing = args[separator + 1:]
        args = args[:separator + 1] + [prop for prop in properties if not any(v.startswith(prop.split("=")[0] + "=") for v in existing)] + existing
        return args
    # Direct wrapper invocation (Release) and other supported Gradle commands.
    # Put JVM options before requested tasks so task-specific argument parsing
    # cannot consume them as task parameters.
    wrapper_index = next((i for i, value in enumerate(args) if Path(value).name == "gradlew"), -1)
    insertion = wrapper_index + 1 if wrapper_index >= 0 else min(1, len(args))
    additions = [prop for prop in properties if not any(value.startswith(prop.split("=", 1)[0] + "=") for value in args)]
    args[insertion:insertion] = additions
    return args


def _emit_summary(result: dict[str, Any]) -> None:
    project = result["project"]
    print("Project JDK resolution", flush=True)
    print("  Gradle wrapper: " + str(project.get("gradle_version") or "not detected"), flush=True)
    print("  Android Gradle Plugin: " + str(project.get("agp_version") or "not detected"), flush=True)
    print("  Required JDK: " + str(project.get("minimum_java")) + "+", flush=True)
    if result.get("selected"):
        selected = result["selected"]
        print(f"  Selected JDK: {selected['version']} · {selected['home']}", flush=True)
        print("  Selection: " + selected["reason"], flush=True)
    for warning in result.get("warnings", []):
        print("  Warning: " + warning, flush=True)
    if not result.get("ok"):
        print("  ERROR: " + str(result.get("error") or "No compatible JDK could be selected."), file=sys.stderr, flush=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("inspect", "exec", "install"):
        item = subparsers.add_parser(name)
        item.add_argument("--project", required=True)
        if name != "install":
            item.add_argument("--selection", choices=("auto", "custom"), default="auto")
            item.add_argument("--jdk-home", default="")
            item.add_argument("--json", action="store_true")
        if name == "exec":
            item.add_argument("gradle_command", nargs=argparse.REMAINDER)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "install":
        try:
            return install_compatible_jdks(args.project)
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            print("JDK installation failed: " + str(exc), file=sys.stderr, flush=True)
            return 1
    try:
        result = resolve(args.project, args.selection, args.jdk_home)
    except (OSError, ValueError) as exc:
        print("JDK manager error: " + str(exc), file=sys.stderr)
        return 2
    if args.command == "inspect":
        if args.json:
            print(json.dumps(result, sort_keys=True))
        else:
            _emit_summary(result)
        return 0 if result["ok"] else 2

    command = list(args.gradle_command)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        parser.error("exec requires a command after --")
    _emit_summary(result)
    if not result["ok"]:
        return 2
    selected = result["selected"]
    env = os.environ.copy()
    env["JAVA_HOME"] = selected["home"]
    env["PATH"] = str(Path(selected["home"]) / "bin") + os.pathsep + env.get("PATH", "")
    command = _inject_gradle_java_args(command, selected["home"], result["candidates"])
    try:
        return subprocess.run(command, env=env, check=False).returncode
    except OSError as exc:
        print("JDK manager could not start Gradle: " + str(exc), file=sys.stderr)
        return 127


if __name__ == "__main__":
    raise SystemExit(main())
