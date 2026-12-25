"""Human-readable CLI syntax for the Mlogly Agent API."""
from __future__ import annotations

import json
import re
import shlex
from typing import Any

SINGULAR_FLAGS = {
    "plan": "plans",
    "block": "blocks",
    "unit": "ids",
    "player": "players",
    "tag": "tags",
    "event": "events",
    "link": "links",
    "item": "items",
    "liquid": "liquids",
    "point": "points",
    "coordinate": "coordinates",
}

def scalar(value: str) -> Any:
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return value

def _path_set(target: dict, path: str, value: Any) -> None:
    parts = [part for part in path.split(".") if part]
    if not parts:
        raise ValueError("empty argument name")
    cursor = target
    for part in parts[:-1]:
        child = cursor.get(part)
        if not isinstance(child, dict):
            child = {}
            cursor[part] = child
        cursor = child
    key = parts[-1]
    if key not in cursor:
        cursor[key] = value
    elif isinstance(cursor[key], list):
        cursor[key].append(value)
    else:
        cursor[key] = [cursor[key], value]

def _parse_record(value: str) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for pair in value.split(","):
        if "=" not in pair:
            raise ValueError("repeated object flags use key=value pairs")
        key, raw = pair.split("=", 1)
        if not key:
            raise ValueError("empty object field")
        _path_set(result, key, scalar(raw))
    return result

def parse_cli_arguments(tokens: list[str]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if not token.startswith("--"):
            raise ValueError(f"unexpected positional argument: {token}")
        flag = token[2:]
        if not flag:
            raise ValueError("empty flag")
        if "=" in flag:
            key, raw = flag.split("=", 1)
            value = scalar(raw)
        else:
            key = flag
            if key.startswith("no-"):
                key = key[3:]
                value = False
            elif i + 1 < len(tokens) and not tokens[i + 1].startswith("--"):
                i += 1
                value = scalar(tokens[i])
            else:
                value = True
        explicit_array = key.endswith("[]")
        if explicit_array:
            key = key[:-2]
            if not key:
                raise ValueError("empty array field name")
        singular_flag = key in SINGULAR_FLAGS
        key = SINGULAR_FLAGS.get(key, key)
        if key in ("plans", "blocks", "ids", "players", "events", "tags", "links", "items", "liquids", "points", "coordinates") and isinstance(value, str) and "=" in value:
            value = _parse_record(value)
        if explicit_array or (singular_flag and key in ("plans", "blocks", "ids", "players", "events", "links", "items", "liquids", "points", "coordinates")):
            cursor=payload
            path_parts=key.split(".")
            for part in path_parts[:-1]:
                child=cursor.get(part)
                if not isinstance(child,dict): child={}; cursor[part]=child
                cursor=child
            cursor.setdefault(path_parts[-1],[]).append(value)
        else:
            _path_set(payload, key, value)
        i += 1
    return payload

def _quote(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (dict, list)):
        return shlex.quote(json.dumps(value, ensure_ascii=False, separators=(",", ":")))
    text = str(value)
    # Batch files are line-oriented: keep embedded control characters escaped
    # inside a JSON string token so one API call remains exactly one physical line.
    if any(char in text for char in ("\n", "\r", "\t")):
        return shlex.quote(json.dumps(text, ensure_ascii=False))
    return shlex.quote(text)

def _flatten_value(key: str, value: Any, parts: list[str]) -> None:
    if isinstance(value, dict):
        if not value:
            parts.extend((f"--{key}", "{}"))
            return
        for child_key, child_value in value.items():
            _flatten_value(f"{key}.{child_key}", child_value, parts)
        return
    if isinstance(value, list):
        singular = next((name for name, plural in SINGULAR_FLAGS.items() if plural == key), None)
        for item in value:
            if singular is not None:
                if isinstance(item, dict):
                    record = ",".join(f"{name}={json.dumps(v,ensure_ascii=False,separators=(',',':')) if isinstance(v,(dict,list)) else str(v)}" for name, v in item.items())
                    parts.extend((f"--{singular}", shlex.quote(record)))
                else:
                    parts.extend((f"--{singular}", _quote(item)))
            else:
                # Preserve arbitrary schema-defined arrays such as build.patchProgram.edits.
                parts.extend((f"--{key}[]", _quote(item)))
        return
    parts.extend((f"--{key}", _quote(value)))

def format_cli_command(operation: str, payload: dict[str, Any] | None = None) -> str:
    if not isinstance(operation, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", operation):
        raise ValueError("invalid operation name")
    parts = [operation]
    for key, value in (payload or {}).items():
        flag_key = "meta" if key == "_agentMeta" else str(key)
        _flatten_value(flag_key, value, parts)
    return " ".join(parts)

def parse_cli_command(line: str) -> tuple[str, dict[str, Any]]:
    tokens = shlex.split(line.strip())
    if not tokens:
        raise ValueError("empty API command")
    operation, args = tokens[0], tokens[1:]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", operation):
        raise ValueError("invalid operation name")
    return operation, parse_cli_arguments(args)
