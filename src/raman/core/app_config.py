"""app_config.py — load + validate ``configs/config.yaml`` into a checked structure.

Track D1 (docs/planning/REVIEW_FINDINGS.md): the config used to be read with a bare ``yaml.safe_load`` in each entry
point and then reached into with raw ``cfg['paths'][...]`` subscripts, so a missing or mistyped key surfaced
as a cryptic ``KeyError`` deep in a stage (or, on Windows, a ``UnicodeDecodeError`` because the file — which
contains a µ — was opened in the default cp1252 encoding). ``load_config`` centralises both fixes: it reads
the file as UTF-8 and validates the sections the code actually depends on, raising a clear :class:`ConfigError`
that NAMES the offending key. It still returns the plain dict, so existing subscript call sites keep working —
the point is to fail fast with a readable message instead of a mystery KeyError three stages later.

Deliberately NARROW: it validates only the required ``paths`` keys (the heavily-subscripted ones) and the
``maps`` list (id + relpath). Other sections (project/ingest/figures/sanity_bands/targeting/registration) pass
through untouched — over-validating optional sections would falsely reject valid configs.
"""
from __future__ import annotations


class ConfigError(ValueError):
    """Raised when configs/config.yaml is missing a required section/key, has an unknown ``paths`` key, or a
    malformed ``maps`` list. The message names the offending key so the fix is obvious."""


# The path keys the code subscripts (cfg["paths"]["<k>"]); this is the COMPLETE known set — an unknown key
# here is a typo (e.g. "procesed_dir") and is rejected so it fails loudly at load, not silently later.
REQUIRED_PATH_KEYS = ("raw_dir", "interim_dir", "processed_dir", "reports_dir")


def validate_config(cfg) -> dict:
    """Validate an already-loaded config dict in place; raise :class:`ConfigError` (naming the key) on any
    problem. Returns ``cfg`` unchanged so it can wrap a ``yaml.safe_load`` result inline."""
    if not isinstance(cfg, dict):
        raise ConfigError(f"config root must be a mapping, got {type(cfg).__name__}")

    paths = cfg.get("paths")
    if not isinstance(paths, dict):
        raise ConfigError("config is missing the required 'paths' section (must be a mapping)")
    missing = [k for k in REQUIRED_PATH_KEYS if k not in paths]
    if missing:
        raise ConfigError(f"config 'paths' is missing required key(s): {', '.join(missing)}")
    unknown = [k for k in paths if k not in REQUIRED_PATH_KEYS]
    if unknown:
        raise ConfigError(
            f"config 'paths' has unknown key(s): {', '.join(sorted(unknown))} "
            f"(known: {', '.join(REQUIRED_PATH_KEYS)})")

    maps = cfg.get("maps")
    if not isinstance(maps, list) or not maps:
        raise ConfigError("config 'maps' must be a non-empty list of map entries")
    for i, m in enumerate(maps):
        if not isinstance(m, dict):
            raise ConfigError(f"config maps[{i}] must be a mapping, got {type(m).__name__}")
        for req in ("id", "relpath"):
            if req not in m:
                raise ConfigError(f"config maps[{i}] is missing required key '{req}'")
    return cfg


def load_config(path) -> dict:
    """Read + validate ``configs/config.yaml`` at ``path``. Reads UTF-8 (the file contains non-ASCII, e.g. µ,
    which a default-encoding open mis-decodes on Windows) and runs :func:`validate_config`. Returns the plain
    dict on success; raises :class:`ConfigError` with the offending key named on any validation failure."""
    import yaml
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    return validate_config(cfg)
