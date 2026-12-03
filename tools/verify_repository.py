#!/usr/bin/env python3
"""Static repository checks that do not require Blender."""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDON = ROOT / "frame_by_plane"
MANIFEST = ADDON / "blender_manifest.toml"
CONSTANTS = ADDON / "constants.py"
SUPPORT_POLICY = ADDON / "support_policy.py"
PACKAGE_TOOL = ROOT / "tools" / "package_release.py"
PUBLISHER = ROOT / "tools" / "publish_blender_extensions.ps1"
RELEASE_GATE = ROOT / ".github" / "workflows" / "blender-5-2-release-gate.yml"
EXPECTED_PLATFORMS = {
    "windows-x64",
    "windows-arm64",
    "macos-x64",
    "macos-arm64",
    "linux-x64",
}


def fail(message: str) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def read_constant_version() -> tuple[int, int, int]:
    module = ast.parse(CONSTANTS.read_text(encoding="utf-8"))
    for node in module.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(target, ast.Name) and target.id == "FBP_VERSION" for target in node.targets):
            continue
        value = ast.literal_eval(node.value)
        if isinstance(value, tuple) and len(value) == 3 and all(isinstance(part, int) for part in value):
            return value
    fail("FBP_VERSION was not found in constants.py")


def read_string_assignment(path: Path, name: str) -> str:
    module = ast.parse(path.read_text(encoding="utf-8"))
    for node in module.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(target, ast.Name) and target.id == name for target in node.targets):
            continue
        value = ast.literal_eval(node.value)
        if isinstance(value, str) and value:
            return value
    fail(f"{name} was not found in {path.name}")


def main() -> None:
    required = [
        ROOT / "README.md",
        ROOT / "CHANGELOG.md",
        ROOT / "LICENSE",
        ROOT / "THIRD_PARTY_NOTICES.md",
        ADDON / "__init__.py",
        MANIFEST,
        CONSTANTS,
        SUPPORT_POLICY,
    ]
    missing = [str(path.relative_to(ROOT)) for path in required if not path.is_file()]
    if missing:
        fail("Missing required files: " + ", ".join(missing))

    data = tomllib.loads(MANIFEST.read_text(encoding="utf-8"))
    manifest_version = data.get("version")
    source_version = ".".join(str(part) for part in read_constant_version())
    if manifest_version != source_version:
        fail(f"Version mismatch: manifest={manifest_version!r}, constants={source_version!r}")
    policy_version = read_string_assignment(SUPPORT_POLICY, "FBP_LTS_TARGET_VERSION")
    if manifest_version != policy_version:
        fail(f"Version mismatch: manifest={manifest_version!r}, support_policy={policy_version!r}")
    package_version = read_string_assignment(PACKAGE_TOOL, "VERSION")
    if manifest_version != package_version:
        fail(f"Version mismatch: manifest={manifest_version!r}, package_release={package_version!r}")

    publisher_text = PUBLISHER.read_text(encoding="utf-8")
    publisher_match = re.search(
        r'\[string\]\$Version\s*=\s*"(?P<version>\d+\.\d+\.\d+)"',
        publisher_text,
    )
    if not publisher_match or publisher_match.group("version") != manifest_version:
        fail("Blender Extensions publisher default version does not match the manifest")

    expected_release_files = [
        ADDON / f"RELEASE_NOTES_{manifest_version}.md",
        ROOT / "release-notes" / f"{manifest_version}.md",
        ROOT / "release-notes" / f"{manifest_version}-blender-extensions.md",
    ]
    missing_release_files = [
        str(path.relative_to(ROOT)) for path in expected_release_files if not path.is_file()
    ]
    if missing_release_files:
        fail("Missing current release notes: " + ", ".join(missing_release_files))
    extension_notes = expected_release_files[-1].read_bytes().decode("utf-8-sig").strip()
    # Match PowerShell/.NET String.Length, including supplementary characters.
    notes_length = len(extension_notes.encode("utf-16-le")) // 2
    if not 0 < notes_length <= 1024:
        fail(f"Blender Extensions release notes must fit the publisher's 1024-character limit; found {notes_length}")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    if manifest_version not in readme or "Blender 5.2" not in readme or "Blender 5.3" not in readme:
        fail("README does not advertise the current release and Blender 5.2 / 5.3 support")

    platforms = set(data.get("platforms", []))
    if platforms != EXPECTED_PLATFORMS:
        fail(f"Unexpected platform set: {sorted(platforms)}")

    release_gate = RELEASE_GATE.read_text(encoding="utf-8")
    missing_gate_packages = [
        f"frame_by_plane-{manifest_version}-{platform.replace('-', '_')}.zip"
        for platform in sorted(platforms)
        if f"frame_by_plane-{manifest_version}-{platform.replace('-', '_')}.zip" not in release_gate
    ]
    if missing_gate_packages:
        fail("Release gate is missing current packages: " + ", ".join(missing_gate_packages))

    wheels = data.get("wheels", [])
    if not wheels:
        fail("Manifest does not declare bundled wheels")
    missing_wheels = []
    for wheel in wheels:
        wheel_path = ADDON / str(wheel).removeprefix("./")
        if not wheel_path.is_file():
            missing_wheels.append(str(wheel_path.relative_to(ROOT)))
    if missing_wheels:
        fail("Missing declared wheels: " + ", ".join(missing_wheels))

    forbidden = []
    for path in ADDON.rglob("*"):
        if (
            "__pycache__" in path.parts
            or path.suffix in {".pyc", ".zip", ".bak", ".log"}
            or "lts_test_report" in path.name
            or any("_artifacts_" in part for part in path.parts)
        ):
            forbidden.append(str(path.relative_to(ROOT)))
    if forbidden:
        fail("Generated or forbidden files found: " + ", ".join(forbidden[:20]))

    base_exception_catches = []
    for path in ADDON.rglob("*.py"):
        if "except BaseException" in path.read_text(encoding="utf-8"):
            base_exception_catches.append(str(path.relative_to(ROOT)))
    if base_exception_catches:
        fail(
            "BaseException catches hide process-control exceptions: "
            + ", ".join(base_exception_catches)
        )

    # Deleting an Image ID that a cached Eevee GPU material still lists
    # crashes Blender 5.2 in image_acquire_ibuf. Runtime code must release
    # generated buffers with fbp_release_orphan_image() instead.
    image_remove_allowed = {
        # A just-loaded atlas rejected before any material could use it.
        "builtin_effects.py",
        # Transaction rollback of IDs created inside the same operator.
        "generation_transaction.py",
        # Temporary images that carry pixels to and from the system
        # clipboard inside one operator; no material ever uses them.
        "image_selection.py",
    }
    image_removals = [
        str(path.relative_to(ROOT))
        for path in ADDON.rglob("*.py")
        if "tests" not in path.relative_to(ADDON).parts
        and path.name not in image_remove_allowed
        and "bpy.data.images.remove(" in path.read_text(encoding="utf-8")
    ]
    if image_removals:
        fail(
            "Runtime code deletes Image IDs (use fbp_release_orphan_image): "
            + ", ".join(image_removals)
        )

    print(f"Frame By Plane {manifest_version}: repository checks passed")
    print(f"Declared platforms: {', '.join(sorted(platforms))}")
    print(f"Bundled wheels: {len(wheels)}")


if __name__ == "__main__":
    main()
