"""Bidirectional adapter between pinned agent-sessions profiles and ClawSquads Canonical Profile v1."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import profiles

try:
    import tomllib
except ImportError:  # Python 3.9 and 3.10
    import tomli as tomllib  # type: ignore[no-redef]

SLUG_RE = re.compile(r"[^a-z0-9-]+")
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")


def _slug_id(raw: str) -> str:
    cleaned = SLUG_RE.sub("-", raw.strip().lower()).strip("-")[:48]
    return cleaned or "imported-profile"


def _profile_name(raw_id: str, override: str | None = None) -> str:
    candidate = (override or raw_id).strip()
    if not candidate:
        raise profiles.ProfileError("canonical profile id must not be empty")
    if override is not None:
        if not NAME_RE.fullmatch(candidate):
            raise profiles.ProfileError("invalid profile name")
        return candidate
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", candidate).strip("-_")[:64]
    if not cleaned or not cleaned[0].isalpha():
        cleaned = f"p-{cleaned}"[:64]
    if not NAME_RE.fullmatch(cleaned):
        raise profiles.ProfileError("cannot derive a valid profile name from canonical id")
    return cleaned


def _toml_quote(value: str) -> str:
    return json.dumps(value)


def _read_json_file(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _read_toml_file(path: Path) -> dict[str, Any] | None:
    try:
        with path.open("rb") as stream:
            data = tomllib.load(stream)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _extract_mcp_servers(raw: Any) -> dict[str, list[str]]:
    servers: dict[str, list[str]] = {}
    if not isinstance(raw, dict):
        return servers
    for server, cfg in raw.items():
        if not isinstance(server, str) or not server:
            continue
        if isinstance(cfg, dict):
            tools = cfg.get("tools")
            if isinstance(tools, list):
                valid = [t for t in tools if isinstance(t, str) and t]
                if valid:
                    servers[server] = valid
            elif isinstance(cfg.get("enabledTools"), list):
                valid = [t for t in cfg["enabledTools"] if isinstance(t, str) and t]
                if valid:
                    servers[server] = valid
            else:
                servers.setdefault(server, [])
        elif isinstance(cfg, list):
            servers[server] = [t for t in cfg if isinstance(t, str) and t]
    return {k: v for k, v in servers.items() if v}


def _extract_from_files(root: Path, host: str, file_records: list[dict[str, Any]]) -> dict[str, Any]:
    extracted: dict[str, Any] = {}
    servers: dict[str, list[str]] = {}
    paths = [rec["path"] for rec in file_records]
    for rel in paths:
        target = root / rel
        if rel.endswith(".toml"):
            data = _read_toml_file(target)
            if not data:
                continue
            if isinstance(data.get("model"), str) and data["model"].strip():
                extracted.setdefault("model", data["model"].strip())
            if isinstance(data.get("brief"), str) and data["brief"].strip():
                extracted.setdefault("brief", data["brief"].strip()[:500])
            mcp = data.get("mcp_servers")
            if isinstance(mcp, dict):
                servers.update(_extract_mcp_servers(mcp))
            if isinstance(data.get("skills"), list):
                skills = [s for s in data["skills"] if isinstance(s, str) and s]
                if skills:
                    extracted.setdefault("skills", skills)
            continue
        if not rel.endswith(".json"):
            continue
        data = _read_json_file(target)
        if not data:
            continue
        if isinstance(data.get("model"), str) and data["model"].strip():
            extracted.setdefault("model", data["model"].strip())
        if isinstance(data.get("brief"), str) and data["brief"].strip():
            extracted.setdefault("brief", data["brief"].strip()[:500])
        elif isinstance(data.get("persona"), str) and data["persona"].strip():
            extracted.setdefault("brief", data["persona"].strip()[:500])
        if isinstance(data.get("skills"), list):
            skills = [s for s in data["skills"] if isinstance(s, str) and s]
            if skills:
                extracted.setdefault("skills", skills)
        if isinstance(data.get("hostTools"), list):
            host_tools = [t for t in data["hostTools"] if isinstance(t, str) and t]
            if host_tools:
                extracted.setdefault("hostTools", host_tools)
        elif isinstance(data.get("permissions"), dict) and isinstance(data["permissions"].get("allow"), list):
            raw_allow = [t for t in data["permissions"]["allow"] if isinstance(t, str) and t]
            host_tools = [t for t in raw_allow if not t.startswith("mcp__") and "__" not in t]
            if host_tools:
                extracted.setdefault("hostTools", host_tools)
        if isinstance(data.get("mcpServers"), dict):
            servers.update(_extract_mcp_servers(data["mcpServers"]))
    if servers:
        extracted["servers"] = servers
    return extracted


def export_canonical_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """Validate a pinned agent-sessions profile and export a ClawSquads Canonical Profile v1 dict."""
    validated = profiles.validate(profile)
    root = Path(validated["cwd"])
    extracted = _extract_from_files(root, validated["host"], validated["files"])
    canonical: dict[str, Any] = {
        "version": 1,
        "id": _slug_id(validated["name"]),
        "launchHost": validated["host"],
        "fingerprint": validated["id"],
        "files": [
            {"path": rec["path"], "bytes": rec["bytes"], "sha256": rec["sha256"]}
            for rec in validated["files"]
        ],
    }
    for key in ("brief", "model", "servers", "hostTools", "skills"):
        if key in extracted:
            canonical[key] = extracted[key]
    return canonical


def _validate_canonical(canonical: Any) -> dict[str, Any]:
    if not isinstance(canonical, dict):
        raise profiles.ProfileError("canonical profile must be a JSON object")
    if canonical.get("version") != 1 or type(canonical.get("version")) is not int:
        raise profiles.ProfileError("canonical profile requires version: 1")
    raw_id = canonical.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise profiles.ProfileError("canonical profile requires a non-empty string id")
    if ".." in raw_id or "/" in raw_id or "\\" in raw_id:
        raise profiles.ProfileError("canonical profile id must not contain path separators")
    return canonical


def _resolve_target_dir(directory: str | Path) -> Path:
    raw = str(directory)
    if ".." in Path(raw).parts:
        raise profiles.ProfileError("target directory must not contain '..' traversal")
    target = Path(raw).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    return target


def _write_file(root: Path, rel: str, content: str) -> None:
    target = (root / rel).resolve()
    if not target.is_relative_to(root):
        raise profiles.ProfileError(f"refusing to write outside target directory: {rel}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _render_toml(canonical: dict[str, Any]) -> str:
    lines: list[str] = []
    if isinstance(canonical.get("model"), str) and canonical["model"].strip():
        lines.append(f"model = {_toml_quote(canonical['model'].strip())}")
    if isinstance(canonical.get("brief"), str) and canonical["brief"].strip():
        lines.append(f"brief = {_toml_quote(canonical['brief'].strip())}")
    skills = canonical.get("skills")
    if isinstance(skills, list) and skills:
        rendered = ", ".join(_toml_quote(s) for s in skills if isinstance(s, str) and s)
        if rendered:
            lines.append(f"skills = [{rendered}]")
    servers = canonical.get("servers")
    if isinstance(servers, dict):
        for server, tools in sorted(servers.items()):
            if not isinstance(server, str) or not server or not isinstance(tools, list):
                continue
            rendered_tools = ", ".join(_toml_quote(t) for t in tools if isinstance(t, str) and t)
            lines.append("")
            lines.append(f"[mcp_servers.{server}]")
            lines.append(f"tools = [{rendered_tools}]")
    return ("\n".join(lines).lstrip() + "\n") if lines else "# Generated by clawsquads adapter\n"


def _normalize_servers(canonical: dict[str, Any]) -> dict[str, dict[str, list[str]]]:
    result: dict[str, dict[str, list[str]]] = {}
    servers = canonical.get("servers")
    if isinstance(servers, dict):
        for server, tools in sorted(servers.items()):
            if isinstance(server, str) and server and isinstance(tools, list):
                result[server] = {"tools": [t for t in tools if isinstance(t, str) and t]}
    return result


def import_canonical_profile(
    canonical: dict[str, Any],
    host: str,
    directory: str | Path,
    *,
    name: str | None = None,
) -> dict[str, Any]:
    """Materialize minimal native host configs from a Canonical Profile v1 dict and pin them."""
    data = _validate_canonical(canonical)
    normalized_host = profiles.normalize_host(host)
    if normalized_host not in profiles.REQUIRED:
        raise profiles.ProfileError(f"unsupported host: {host}")
    resolved_name = _profile_name(data["id"], name)
    root = _resolve_target_dir(directory)

    host_tools = (
        [t for t in data["hostTools"] if isinstance(t, str) and t]
        if isinstance(data.get("hostTools"), list)
        else []
    )
    skills = (
        [s for s in data["skills"] if isinstance(s, str) and s]
        if isinstance(data.get("skills"), list)
        else []
    )
    servers_obj = _normalize_servers(data)
    mcp_allow = [
        f"mcp__{server}__{tool}"
        for server, entry in servers_obj.items()
        for tool in entry["tools"]
    ]
    base_settings: dict[str, Any] = {"name": resolved_name}
    if isinstance(data.get("model"), str) and data["model"].strip():
        base_settings["model"] = data["model"].strip()
    if isinstance(data.get("brief"), str) and data["brief"].strip():
        base_settings["brief"] = data["brief"].strip()
    if skills:
        base_settings["skills"] = skills
    if host_tools or mcp_allow:
        base_settings["permissions"] = {"allow": list(dict.fromkeys([*host_tools, *mcp_allow]))}
    if host_tools:
        base_settings["hostTools"] = host_tools

    if normalized_host == "claude":
        _write_file(root, ".claude/settings.local.json", json.dumps(base_settings, indent=2) + "\n")
        _write_file(root, ".mcp.json", json.dumps({"mcpServers": servers_obj}, indent=2) + "\n")
    elif normalized_host == "agy":
        _write_file(root, ".agents/settings.json", json.dumps(base_settings, indent=2) + "\n")
        _write_file(root, ".agents/mcp_config.json", json.dumps({"mcpServers": servers_obj}, indent=2) + "\n")
    elif normalized_host == "codex":
        _write_file(root, ".codex/config.toml", _render_toml(data))
    elif normalized_host == "opencode":
        payload = {**base_settings, "mcpServers": servers_obj}
        _write_file(root, "opencode.json", json.dumps(payload, indent=2) + "\n")
    elif normalized_host == "pi":
        payload = {**base_settings, "mcpServers": servers_obj}
        _write_file(root, ".pi/settings.json", json.dumps(payload, indent=2) + "\n")

    captured = profiles.capture(normalized_host, root, resolved_name)
    return profiles.validate(captured)
