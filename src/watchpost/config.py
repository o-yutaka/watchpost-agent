"""Watchpost — unattended web-change sentinel (Agentware hackathon, T4).

Config: a TOML watchlist. Standard library only (tomllib) so a judge can
run the agent with no dependency install.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field


@dataclass
class FieldSpec:
    name: str
    kind: str  # "title" | "text" | "regex"
    pattern: str = ""


@dataclass
class Target:
    id: str
    name: str
    url: str
    fields: list[FieldSpec] = field(default_factory=list)
    mock_file: str = ""  # fixture used instead of the network in mock mode
    verify: bool = True


@dataclass
class Limits:
    max_pages: int = 20
    max_bytes_per_page: int = 1_048_576
    max_bytes_total: int = 8_388_608
    max_seconds: int = 300
    max_actions_per_run: int = 50
    verify_attempts: int = 2


@dataclass
class Config:
    targets: list[Target] = field(default_factory=list)
    limits: Limits = field(default_factory=Limits)
    mock_mode: bool = True

    @property
    def allowlist_hosts(self) -> set[str]:
        """Egress allowlist: exactly the hosts in the watchlist, nothing else."""
        from urllib.parse import urlparse

        hosts = set()
        for t in self.targets:
            host = urlparse(t.url).hostname
            if host:
                hosts.add(host.lower())
        return hosts


def load_config(path: str, mock_mode: bool | None = None) -> Config:
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    limits = Limits(**raw.get("limits", {}))
    if mock_mode is None:
        mock_mode = os.environ.get("MOCK_MODE", "1") == "1"
    if "MAX_ACTIONS_PER_RUN" in os.environ:
        try:
            limits.max_actions_per_run = int(os.environ["MAX_ACTIONS_PER_RUN"])
        except ValueError:
            pass
    targets = []
    for t in raw.get("targets", []):
        fields = [FieldSpec(**f) for f in t.get("fields", [])]
        targets.append(
            Target(
                id=t["id"],
                name=t.get("name", t["id"]),
                url=t["url"],
                fields=fields,
                mock_file=t.get("mock_file", ""),
                verify=t.get("verify", True),
            )
        )
    return Config(targets=targets, limits=limits, mock_mode=mock_mode)
