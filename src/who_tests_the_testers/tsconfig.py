"""Read tsconfig.json / jsconfig.json path aliases.

Playwright and Cypress suites often import helpers through aliases
like ``@/helpers/assertions`` instead of relative paths. Those aliases
live in ``compilerOptions.paths`` (with ``baseUrl``). This module reads
them leniently — real tsconfig files contain comments and trailing
commas, which strict JSON rejects — so helper credit can follow the
import to the real file. Standard library only, no network.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_NAMES = ("tsconfig.json", "jsconfig.json")


def _strip_jsonc(text: str) -> str:
    """Remove // and /* */ comments and trailing commas, respecting
    string literals (a URL in a string must survive)."""
    out: list[str] = []
    i, n = 0, len(text)
    quote: str | None = None
    while i < n:
        ch = text[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
        elif ch == '"':
            quote = ch
            out.append(ch)
            i += 1
        elif text.startswith("//", i):
            end = text.find("\n", i)
            i = n if end == -1 else end
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
        else:
            out.append(ch)
            i += 1
    cleaned = "".join(out)
    # Trailing commas before } or ] (outside strings — good enough for
    # config files, and we already removed comments string-safely).
    result: list[str] = []
    i, n = 0, len(cleaned)
    quote = None
    while i < n:
        ch = cleaned[i]
        if quote:
            result.append(ch)
            if ch == "\\" and i + 1 < n:
                result.append(cleaned[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
        elif ch == '"':
            quote = ch
            result.append(ch)
            i += 1
        elif ch == ",":
            j = i + 1
            while j < n and cleaned[j] in " \t\r\n":
                j += 1
            if j < n and cleaned[j] in "}]":
                i += 1  # drop the trailing comma
            else:
                result.append(ch)
                i += 1
        else:
            result.append(ch)
            i += 1
    return "".join(result)


def parse_jsonc(text: str) -> dict:
    """Parse JSON-with-comments (tsconfig style). Raises ValueError."""
    data = json.loads(_strip_jsonc(text))
    if not isinstance(data, dict):
        raise ValueError("config root is not an object")
    return data


@dataclass
class TsConfig:
    """Path-alias settings from one tsconfig/jsconfig file."""

    path: Path                       # the config file itself
    base_url: Path                   # absolute dir aliases resolve from
    paths: dict[str, list[str]] = field(default_factory=dict)

    def candidates(self, spec: str) -> list[Path]:
        """Possible files (without extension guessing) for an import
        specifier, best match first. Empty if no alias matches."""
        matches: list[tuple[int, list[Path]]] = []
        for pattern, targets in self.paths.items():
            if "*" in pattern:
                prefix, _, suffix = pattern.partition("*")
                if spec.startswith(prefix) and spec.endswith(suffix) \
                        and len(spec) >= len(prefix) + len(suffix):
                    middle = spec[len(prefix):len(spec) - len(suffix)
                                  if suffix else len(spec)]
                    found = [self.base_url / t.replace("*", middle)
                             for t in targets]
                    matches.append((len(prefix), found))
            elif spec == pattern:
                matches.append((len(pattern) + 1000,
                                [self.base_url / t for t in targets]))
        if matches:
            # Longest matching prefix wins, as in TypeScript.
            matches.sort(key=lambda m: -m[0])
            out: list[Path] = []
            for _, group in matches:
                out.extend(group)
            return out
        # No alias matched: a bare specifier may still resolve through
        # baseUrl (e.g. "helpers/assertions" with baseUrl ".").
        if not spec.startswith(("./", "../", "/")):
            return [self.base_url / spec]
        return []


def _load_one(path: Path, depth: int = 0) -> TsConfig | None:
    try:
        data = parse_jsonc(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    options = data.get("compilerOptions")
    if not isinstance(options, dict):
        options = {}
    base_url: Path | None = None
    paths: dict[str, list[str]] = {}
    # `extends` a relative config: inherit its paths/baseUrl, then let
    # this file override. Package extends ("@tsconfig/node20") cannot
    # be resolved locally and are ignored.
    extends = data.get("extends")
    if isinstance(extends, str) and extends.startswith(("./", "../")) \
            and depth < 4:
        parent_path = (path.parent / extends)
        if parent_path.suffix != ".json":
            parent_path = Path(str(parent_path) + ".json")
        if parent_path.is_file():
            parent = _load_one(parent_path, depth + 1)
            if parent is not None:
                base_url = parent.base_url
                paths = dict(parent.paths)
    raw_base = options.get("baseUrl")
    if isinstance(raw_base, str) and raw_base:
        base_url = (path.parent / raw_base)
    raw_paths = options.get("paths")
    if isinstance(raw_paths, dict):
        for pattern, targets in raw_paths.items():
            if isinstance(pattern, str) and isinstance(targets, list):
                clean = [t for t in targets if isinstance(t, str)]
                if clean:
                    paths[pattern] = clean
    if base_url is None:
        # No baseUrl: paths resolve relative to the config file
        # (TypeScript >= 4.1 behaviour).
        base_url = path.parent
    try:
        base_url = base_url.resolve()
    except OSError:
        pass
    return TsConfig(path=path, base_url=base_url, paths=paths)


def find_tsconfig(from_dir: Path) -> TsConfig | None:
    """Nearest tsconfig.json/jsconfig.json at or above ``from_dir``."""
    current = from_dir
    while True:
        for name in CONFIG_NAMES:
            candidate = current / name
            if candidate.is_file():
                loaded = _load_one(candidate)
                if loaded is not None:
                    return loaded
        if current.parent == current:
            return None
        current = current.parent
