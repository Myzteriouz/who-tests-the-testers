"""Optional config file: wttt.toml or .wttt.json.

Put it in the folder you scan (or point --config at it) to set ignore
patterns, a default CI gate, risk-area keywords and score bands once,
instead of typing flags every run. Command-line flags win over config.
"""
from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_RISK_KEYWORDS = ["payment", "checkout", "auth", "login",
                         "password", "billing", "invoice", "data"]
_KNOWN_KEYS = {"ignore", "fail_under", "fail-under", "risk_keywords",
               "risk-keywords", "risky_min", "trustworthy_min", "bands"}


class ConfigError(Exception):
    """Config file exists but cannot be used. Message is user-facing."""


@dataclass
class Config:
    ignore: list[str] = field(default_factory=list)
    fail_under: float | None = None
    risk_keywords: list[str] = field(
        default_factory=lambda: list(DEFAULT_RISK_KEYWORDS))
    risky_min: float = 40.0
    trustworthy_min: float = 75.0
    source: str | None = None

    def ignored(self, rel_posix: str) -> bool:
        """True if a path (relative, posix style) matches an ignore glob."""
        name = rel_posix.rsplit("/", 1)[-1]
        for pattern in self.ignore:
            pat = pattern.strip().strip("/")
            if not pat:
                continue
            if fnmatch.fnmatch(rel_posix, pat) \
                    or fnmatch.fnmatch(name, pat) \
                    or fnmatch.fnmatch(rel_posix, pat + "/*") \
                    or any(fnmatch.fnmatch(part, pat)
                           for part in rel_posix.split("/")):
                return True
        return False


def _as_str_list(value, key: str, source: str) -> list[str]:
    if not isinstance(value, list) or not all(
            isinstance(v, str) for v in value):
        raise ConfigError(
            f"{source}: '{key}' must be a list of text values, "
            f"e.g. {key} = [\"legacy/**\"]")
    return list(value)


def _as_number(value, key: str, source: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{source}: '{key}' must be a number, got {value!r}")
    return float(value)


def _build(data: dict, source: str) -> Config:
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: config must be a table/object of settings")
    if isinstance(data.get("wttt"), dict):  # allow a [wttt] table
        data = {**{k: v for k, v in data.items() if k != "wttt"},
                **data["wttt"]}
    unknown = sorted(set(data) - _KNOWN_KEYS)
    if unknown:
        raise ConfigError(
            f"{source}: unknown setting(s) {', '.join(unknown)}. "
            f"I understand: {', '.join(sorted(_KNOWN_KEYS))}")
    cfg = Config(source=source)
    if "ignore" in data:
        cfg.ignore = _as_str_list(data["ignore"], "ignore", source)
    fail = data.get("fail_under", data.get("fail-under"))
    if fail is not None:
        cfg.fail_under = _as_number(fail, "fail_under", source)
        if not 0 <= cfg.fail_under <= 100:
            raise ConfigError(
                f"{source}: 'fail_under' must be between 0 and 100")
    risk = data.get("risk_keywords", data.get("risk-keywords"))
    if risk is not None:
        cfg.risk_keywords = [k.lower() for k in
                             _as_str_list(risk, "risk_keywords", source)]
    bands = data.get("bands") or {}
    if not isinstance(bands, dict):
        raise ConfigError(f"{source}: 'bands' must be a table, "
                          "e.g. bands = { risky = 40, trustworthy = 75 }")
    risky = data.get("risky_min", bands.get("risky"))
    trustworthy = data.get("trustworthy_min", bands.get("trustworthy"))
    if risky is not None:
        cfg.risky_min = _as_number(risky, "risky_min", source)
    if trustworthy is not None:
        cfg.trustworthy_min = _as_number(
            trustworthy, "trustworthy_min", source)
    if not 0 < cfg.risky_min < cfg.trustworthy_min <= 100:
        raise ConfigError(
            f"{source}: bands must satisfy 0 < risky ({cfg.risky_min:g}) "
            f"< trustworthy ({cfg.trustworthy_min:g}) <= 100")
    return cfg


def load_config(root: str | Path, explicit: str | None = None) -> Config:
    """Load config for a scan root. No file -> sensible defaults."""
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise ConfigError(f"config file not found: {explicit}")
    else:
        root_path = Path(root)
        base = root_path if root_path.is_dir() else root_path.parent
        path = next((base / name for name in ("wttt.toml", ".wttt.json")
                     if (base / name).is_file()), None)
        if path is None:
            return Config()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"could not read config {path}: {exc}") from exc
    if path.suffix == ".toml":
        try:
            import tomllib
        except ModuleNotFoundError as exc:  # Python < 3.11
            raise ConfigError(
                f"{path}: TOML config needs Python 3.11+. "
                "Use .wttt.json instead on older Python.") from exc
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"{path}: invalid TOML — {exc}") from exc
    else:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ConfigError(f"{path}: invalid JSON — {exc}") from exc
    return _build(data, str(path))
