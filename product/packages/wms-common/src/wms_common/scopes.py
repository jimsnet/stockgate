"""Facility scope matching.

Scopes come from the ``facility_scopes`` token claim:

* ``*``        every facility in the tenant
* ``WH-01``    exactly that facility
* ``WH-01.*``  that facility and all its descendants (facility codes are dotted paths)
"""

from __future__ import annotations

from collections.abc import Iterable


def scope_matches(pattern: str, facility_path: str) -> bool:
    if pattern == "*":
        return True
    if pattern.endswith(".*"):
        base = pattern[:-2]
        return facility_path == base or facility_path.startswith(base + ".")
    return pattern == facility_path


class FacilityScopes:
    def __init__(self, patterns: Iterable[str]) -> None:
        self.patterns: tuple[str, ...] = tuple(p for p in patterns if p)

    def allows(self, facility_path: str) -> bool:
        return any(scope_matches(p, facility_path) for p in self.patterns)

    @property
    def unrestricted(self) -> bool:
        return "*" in self.patterns

    def __bool__(self) -> bool:
        return bool(self.patterns)
