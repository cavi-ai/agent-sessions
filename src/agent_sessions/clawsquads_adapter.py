"""Bidirectional adapter between pinned agent-sessions profiles and ClawSquads Canonical Profile v1."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import profiles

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


def _extract_mcp_servers(raw: Any, *, codex: bool = False) -> dict[str, list[str]]:
    servers: dict[str, list[str]] = {}
    if not isinstance(raw, dict):
        return servers
    for server, cfg in raw.items():
        if not isinstance(server, str) or not server:
            continue
        tools = cfg
        if isinstance(cfg, dict):
            tools = cfg.get("enabled_tools") if codex else cfg.get("enabledTools", cfg.get("tools"))
        if isinstance(tools, list) and all(isinstance(t, str) and t for t in tools):
            servers[server] = tools
    return servers


def _extract_from_files(profile: dict[str, Any]) -> dict[str, Any]:
    extracted: dict[str, Any] = {}
    servers: dict[str, list[str]] = {}
    for record in profile["files"]:
        rel = record["path"]
        if not rel.endswith((".toml", ".json")):
            continue
        # Validate the bytes we actually parse, even after the initial profile check.
        raw = profiles._read_pinned(profile, rel)
        is_toml = rel.endswith(".toml")
        try:
            text = raw.decode("utf-8")
            data = profiles.tomllib.loads(text) if is_toml else json.loads(text)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        if isinstance(data.get("model"), str) and data["model"].strip():
            extracted.setdefault("model", data["model"].strip())
        brief = (data.get("developer_instructions") if is_toml
                 else data.get("brief") or data.get("persona"))
        if isinstance(brief, str) and brief.strip():
            extracted.setdefault("brief", brief)
        if isinstance(data.get("skills"), list):
            skills = [s for s in data["skills"] if isinstance(s, str) and s]
            if skills:
                extracted.setdefault("skills", skills)
        if is_toml:
            servers.update(_extract_mcp_servers(data.get("mcp_servers"), codex=True))
            continue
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
    extracted = _extract_from_files(validated)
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
    servers = canonical.get("servers", {})
    if not isinstance(servers, dict) or any(
        not isinstance(server, str) or not server or not isinstance(tools, list)
        or any(not isinstance(tool, str) or not tool for tool in tools)
        for server, tools in servers.items()
    ):
        raise profiles.ProfileError("canonical MCP servers must map names to lists of tool names")
    return canonical


def _resolve_target_dir(directory: str | Path) -> Path:
    raw = str(directory)
    if ".." in Path(raw).parts:
        raise profiles.ProfileError("target directory must not contain '..' traversal")
    target = Path(raw).expanduser()
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise profiles.ProfileError("target must be a directory without symlinks")
    return target.resolve()


def _write_files(root: Path, files: dict[str, str]) -> None:
    """Check the whole plan before creating any file. Never replace an existing file."""
    pending = {}
    for rel, content in files.items():
        path = root / rel
        if path.is_symlink() or path.parent.is_symlink() or path.resolve() != path:
            raise profiles.ProfileError(f"refusing to follow a configuration symlink: {rel}")
        if path.parent.exists() and not path.parent.is_dir():
            raise profiles.ProfileError(f"invalid configuration directory for {rel}")
        raw = content.encode("utf-8")
        if len(raw) > profiles.LIMIT:
            raise profiles.ProfileError(f"profile configuration exceeds 2 MiB: {rel}")
        if path.exists():
            if profiles.read_config(root, rel) != raw:
                raise profiles.ProfileError(f"{rel} already exists with different content")
        else:
            pending[path] = raw
    for path, raw in pending.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(raw)


def _render_toml(settings: dict[str, Any], servers: dict[str, list[str]]) -> str:
    config = {k: settings[k] for k in ("model", "skills") if k in settings}
    if "brief" in settings:
        config["developer_instructions"] = settings["brief"]
    if servers:
        config["mcp_servers"] = {
            name: {"enabled_tools": tools} for name, tools in servers.items()
        }
    text = "".join(f"{key} = {profiles._toml(value)}\n" for key, value in config.items())
    try:
        parsed = profiles.tomllib.loads(text)
    except ValueError as exc:
        raise profiles.ProfileError("invalid Codex profile TOML") from exc
    if parsed != config:
        raise profiles.ProfileError("Codex configuration changed during serialization")
    return text


def _check_agy_servers(root: Path, relative: str, requested: dict[str, list[str]]) -> None:
    # Canonical tool lists do not supply a native command or URL.
    if not (root / relative).is_file():
        raise profiles.ProfileError(f"configure the requested MCP servers in {relative} first")
    try:
        native = json.loads(profiles.read_config(root, relative).decode("utf-8"))
    except ValueError as exc:
        raise profiles.ProfileError(f"cannot read native MCP configuration in {relative}") from exc
    servers = profiles.agy_mcp_servers(native)
    if servers.keys() != requested.keys() or _extract_mcp_servers(servers) != requested:
        raise profiles.ProfileError(f"MCP server names and tool lists must match {relative}")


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
    servers = dict(sorted(data.get("servers", {}).items()))
    mcp_allow = [
        f"mcp__{server}__{tool}"
        for server, tools in servers.items()
        for tool in tools
    ]
    base_settings: dict[str, Any] = {"name": resolved_name}
    if isinstance(data.get("model"), str) and data["model"].strip():
        base_settings["model"] = data["model"].strip()
    if isinstance(data.get("brief"), str) and data["brief"].strip():
        base_settings["brief"] = data["brief"]
    if skills:
        base_settings["skills"] = skills
    if host_tools or mcp_allow:
        base_settings["permissions"] = {"allow": list(dict.fromkeys([*host_tools, *mcp_allow]))}
    if host_tools:
        base_settings["hostTools"] = host_tools

    required = profiles.REQUIRED[normalized_host]
    if normalized_host == "codex":
        files = {required[0]: _render_toml(base_settings, servers)}
    else:
        mcp = {"mcpServers": {key: {"tools": tools} for key, tools in servers.items()}}
        if normalized_host in ("claude", "agy"):
            settings_path, mcp_path = required
            files = {settings_path: json.dumps(base_settings, indent=2) + "\n"}
            if normalized_host == "agy" and servers:
                _check_agy_servers(root, mcp_path, servers)
            else:
                files[mcp_path] = json.dumps(mcp, indent=2) + "\n"
        else:
            files = {required[0]: json.dumps({**base_settings, **mcp}, indent=2) + "\n"}

    _write_files(root, files)
    captured = profiles.capture(normalized_host, root, resolved_name)
    # Use the same pinned-file and host checks as a dry run before allowing --save.
    profiles.argv(captured)
    return captured
