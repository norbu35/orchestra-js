from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


def resolve_tests_manifest_path(plan_path: Path, default_path: Path) -> Path:
    design_path = plan_path.parent / "DESIGN_ARCHITECT.yaml"
    if design_path.exists():
        try:
            data = yaml.safe_load(design_path.read_text(encoding="utf-8"))
        except Exception:
            data = None
        if isinstance(data, dict):
            manifest = data.get("testing_manifest")
            if isinstance(manifest, dict):
                path_value = manifest.get("path")
                if isinstance(path_value, str) and path_value.strip():
                    candidate = Path(path_value).expanduser()
                    if not candidate.is_absolute():
                        if ".orchestra" in str(default_path):
                            default_str = str(default_path)
                            default_orchestra_idx = default_str.find(".orchestra")
                            if default_orchestra_idx != -1:
                                default_orchestra_prefix = default_str[:default_orchestra_idx]
                                candidate_str = str(candidate)
                                if candidate_str.startswith(".orchestra/"):
                                    candidate = Path(candidate_str.replace(".orchestra/", default_orchestra_prefix + ".orchestra/", 1))
                                else:
                                    candidate = design_path.parent / candidate
                        else:
                            candidate = design_path.parent / candidate
                    return candidate
    return default_path


def load_tests_manifest(path: Path) -> dict[str, Any] | None:
    try:
        if not path.exists():
            return None
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def manifest_section(manifest: dict[str, Any], test_type: str) -> dict[str, Any] | None:
    tests = manifest.get("tests")
    if isinstance(tests, dict) and isinstance(tests.get(test_type), dict):
        return tests.get(test_type)
    section = manifest.get(test_type)
    return section if isinstance(section, dict) else None


def manifest_commands(section: dict[str, Any]) -> list[str]:
    commands = section.get("commands") or section.get("command")
    if isinstance(commands, str):
        return [commands]
    if isinstance(commands, list):
        return [str(item) for item in commands if item]
    return []


def manifest_locations(section: dict[str, Any]) -> list[str]:
    locations = section.get("locations") or section.get("location") or section.get("paths") or section.get("path")
    if isinstance(locations, str):
        return [locations]
    if isinstance(locations, list):
        return [str(item) for item in locations if item]
    return []


def manifest_naming(section: dict[str, Any]) -> list[str]:
    naming = section.get("naming") or section.get("patterns") or section.get("pattern")
    if isinstance(naming, str):
        return [naming]
    if isinstance(naming, list):
        return [str(item) for item in naming if item]
    return []


def manifest_commands_by_type(manifest: dict[str, Any] | None) -> dict[str, list[str]]:
    if not isinstance(manifest, dict):
        return {}
    tests = manifest.get("tests")
    result: dict[str, list[str]] = {}
    for test_type in ("unit", "integration", "e2e"):
        section = None
        if isinstance(tests, dict):
            section = tests.get(test_type)
        if section is None:
            section = manifest.get(test_type)
        result[test_type] = manifest_commands(section) if isinstance(section, dict) else []
    return result


def manifest_naming_by_type(manifest: dict[str, Any] | None) -> dict[str, list[str]]:
    if not isinstance(manifest, dict):
        return {}
    tests = manifest.get("tests")
    result: dict[str, list[str]] = {}
    for test_type in ("unit", "integration", "e2e"):
        section = None
        if isinstance(tests, dict):
            section = tests.get(test_type)
        if section is None:
            section = manifest.get(test_type)
        result[test_type] = manifest_naming(section) if isinstance(section, dict) else []
    return result


def command_in_manifest(value: str, commands: list[str]) -> bool:
    check = strip_command_prefixes(value)
    return any(check.startswith(cmd) for cmd in commands)


def strip_command_prefixes(command: str) -> str:
    segment = command.strip()
    for sep in ("&&", ";"):
        if sep in segment:
            segment = segment.split(sep)[-1].strip()
    tokens = segment.split()
    if tokens and tokens[0] == "env":
        tokens = tokens[1:]
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if "=" in token:
            name, _value = token.split("=", 1)
            if name.isidentifier():
                i += 1
                continue
        break
    return " ".join(tokens[i:])
