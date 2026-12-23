"""Project configuration: ramseyer.toml plus secrets from .env (never committed)."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VAR = ROOT / "var"


def _load_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


@dataclass(frozen=True)
class Config:
    release_pin: str
    olrc_base: str
    govinfo_bulk: str
    govinfo_api: str
    congress_api: str
    min_interval: float
    timeout: float
    api_key: str | None
    contact: str | None
    var: Path
    index_path: Path
    keep_prior: int
    pin_source: str = "ramseyer.toml"     # or "var/local.toml" once the app or `sync --update-pin` moved it
    repo_pin: str = ""                     # ramseyer.toml's pin, whatever this process uses (never pruned)

    @property
    def user_agent(self) -> str:
        contact = f" (+{self.contact})" if self.contact else ""
        return f"ramseyer/0.0.1{contact}"


def local_path(root: Path = ROOT) -> Path:
    """This machine's own settings (M12): the release point the user updated to. Under var/, so never committed."""
    return root / "var" / "local.toml"


def set_local_pin(label: str, root: Path = ROOT) -> None:
    p = local_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f'# Written by ramseyer when the copy of the Code was updated. Delete it to go back to the pin in\n'
                 f'# ramseyer.toml.\n[release]\npin = "{label}"\n')


_USE_LOCAL = False


def use_local_pin(on: bool = True) -> None:
    """Let this process use the machine's own pin (var/local.toml). Only the `ramseyer` command and the MCP server
    turn this on, for the user's own analyses. Gate and builder scripts never do, so they always measure at
    ramseyer.toml's pin, the release point their baselines were measured at (review of #39)."""
    global _USE_LOCAL
    _USE_LOCAL = on


def local_pin(root: Path = ROOT) -> str | None:
    lp = local_path(root)
    if not lp.exists():
        return None
    return tomllib.loads(lp.read_text()).get("release", {}).get("pin") or None


def load(root: Path = ROOT, local: bool | None = None) -> Config:
    raw = tomllib.loads((root / "ramseyer.toml").read_text())
    env = {**_load_dotenv(root / ".env"), **os.environ}
    pin, source = raw["release"]["pin"], "ramseyer.toml"
    lp = local_path(root)
    if (_USE_LOCAL if local is None else local) and lp.exists():
        local = tomllib.loads(lp.read_text()).get("release", {}).get("pin")
        if local:
            pin, source = local, "var/local.toml"
    return Config(
        release_pin=pin,
        pin_source=source,
        repo_pin=raw["release"]["pin"],
        olrc_base=raw["sources"]["olrc_base"],
        govinfo_bulk=raw["sources"]["govinfo_bulk"],
        govinfo_api=raw["sources"].get("govinfo_api", "https://api.govinfo.gov/"),
        congress_api=raw["sources"]["congress_api"],
        min_interval=float(raw["net"]["min_interval_seconds"]),
        timeout=float(raw["net"]["timeout_seconds"]),
        api_key=env.get("API_DATA_GOV_KEY") or None,
        contact=env.get("RAMSEYER_CONTACT") or env.get("BILLMAP_CONTACT") or None,   # the old name still read
        var=root / "var",
        index_path=root / raw["index"]["path"],
        keep_prior=int(raw["index"]["keep_prior"]),
    )
