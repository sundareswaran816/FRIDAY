"""Configuration loading and validation for F.R.I.D.A.Y.

The config lives in ``config/friday.toml`` (override with the ``FRIDAY_CONFIG``
environment variable or the ``--config`` CLI flag).  Everything here is local:
no API keys, no telemetry, no cloud endpoints.
"""

from __future__ import annotations

import ipaddress
import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "friday.toml"

VALID_TTS_ENGINES = ("auto", "piper", "xtts", "edge", "browser")


class ConfigError(ValueError):
    """Raised when the configuration file is missing or invalid."""


@dataclass(slots=True)
class ServerConfig:
    host: str = "127.0.0.1"
    port: int = 8765
    open_browser: bool = True


@dataclass(slots=True)
class IdentityConfig:
    name: str = "F.R.I.D.A.Y."
    wake_words: list[str] = field(default_factory=lambda: ["friday", "hey friday"])


@dataclass(slots=True)
class LLMConfig:
    base_url: str = "http://127.0.0.1:11434/v1"
    model: str = "qwen2.5:3b-instruct"
    fallbacks: list[str] = field(
        default_factory=lambda: [
            "qwen2.5:3b-instruct",
            "qwen2.5:1.5b-instruct",
            "llama3.2:3b",
            "qwen2.5:7b-instruct",
            "llama3.2:1b",
            "qwen2.5:0.5b-instruct",
            "phi3:mini",
            "mistral:7b-instruct",
        ]
    )
    api_key: str = "ollama"
    temperature: float = 0.6
    max_tokens: int = 400
    history_turns: int = 8
    timeout_seconds: float = 60.0
    allow_remote_llm: bool = False


@dataclass(slots=True)
class VoiceConfig:
    engine: str = "auto"
    speed: float = 1.0
    piper_voice: str = "en_GB-cori-high"
    xtts_reference: str = "models/voices/friday_irish_reference.wav"
    edge_voice: str = "en-IE-EmilyNeural"
    allow_online_fallback: bool = False


@dataclass(slots=True)
class STTConfig:
    model: str = "base.en"
    device: str = "cpu"
    compute_type: str = "int8"
    language: str = "en"


@dataclass(slots=True)
class WakeConfig:
    enabled_default: bool = False


@dataclass(slots=True)
class SkillsConfig:
    online: bool = False
    weather_city: str = "Dublin"
    weather_timeout_seconds: float = 6.0


@dataclass(slots=True)
class Config:
    root: Path = PROJECT_ROOT
    config_path: Path = DEFAULT_CONFIG_PATH
    server: ServerConfig = field(default_factory=ServerConfig)
    identity: IdentityConfig = field(default_factory=IdentityConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    stt: STTConfig = field(default_factory=STTConfig)
    wake: WakeConfig = field(default_factory=WakeConfig)
    skills: SkillsConfig = field(default_factory=SkillsConfig)

    # -- convenient paths -------------------------------------------------
    @property
    def data_dir(self) -> Path:
        return self.root / "data"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "friday.db"

    @property
    def piper_dir(self) -> Path:
        return self.root / "models" / "piper"

    @property
    def whisper_dir(self) -> Path:
        return self.root / "models" / "whisper"

    @property
    def voice_dir(self) -> Path:
        return self.root / "models" / "voices"

    @property
    def static_dir(self) -> Path:
        return self.root / "friday" / "static"

    def resolve_path(self, value: str | Path) -> Path:
        """Resolve a possibly-relative path against the project root."""
        p = Path(value).expanduser()
        if not p.is_absolute():
            p = self.root / p
        return p

    @property
    def xtts_reference_path(self) -> Path:
        return self.resolve_path(self.voice.xtts_reference)

    @property
    def piper_model_path(self) -> Path:
        return self.piper_dir / f"{self.voice.piper_voice}.onnx"

    @property
    def piper_config_path(self) -> Path:
        return self.piper_dir / f"{self.voice.piper_voice}.onnx.json"


def is_loopback_url(url: str) -> bool:
    """True when the URL points at this machine (localhost / loopback IP)."""
    try:
        host = urlparse(url).hostname
    except ValueError:
        return False
    if not host:
        return False
    if host.lower() in {"localhost", "localhost.localdomain"}:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _pick(cls: type, data: Any, section: str):
    """Build a dataclass from a TOML table, ignoring unknown keys."""
    if data is None:
        return cls()
    if not isinstance(data, dict):
        raise ConfigError(f"[{section}] must be a table")
    known = {f.name: f for f in fields(cls)}
    kwargs = {}
    for key, value in data.items():
        if key in known:
            kwargs[key] = value
    try:
        return cls(**kwargs)
    except TypeError as exc:  # pragma: no cover - defensive
        raise ConfigError(f"Invalid values in [{section}]: {exc}") from exc


def load_config(path: str | Path | None = None) -> Config:
    """Load and validate ``config/friday.toml``."""
    chosen = Path(path or os.environ.get("FRIDAY_CONFIG") or DEFAULT_CONFIG_PATH)
    if not chosen.is_absolute():
        chosen = (Path.cwd() / chosen).resolve()
    if not chosen.exists():
        raise ConfigError(f"Config file not found: {chosen}")

    with chosen.open("rb") as fh:
        raw = tomllib.load(fh)

    known_sections = {"project", "server", "identity", "llm", "voice", "stt", "wake", "skills"}
    unknown = set(raw) - known_sections
    if unknown:
        # Unknown sections are tolerated (forward compatibility) but don't crash.
        pass

    cfg = Config(
        root=PROJECT_ROOT,
        config_path=chosen,
        server=_pick(ServerConfig, raw.get("server"), "server"),
        identity=_pick(IdentityConfig, raw.get("identity"), "identity"),
        llm=_pick(LLMConfig, raw.get("llm"), "llm"),
        voice=_pick(VoiceConfig, raw.get("voice"), "voice"),
        stt=_pick(STTConfig, raw.get("stt"), "stt"),
        wake=_pick(WakeConfig, raw.get("wake"), "wake"),
        skills=_pick(SkillsConfig, raw.get("skills"), "skills"),
    )

    _validate(cfg)
    return cfg


def _validate(cfg: Config) -> None:
    # Bind to loopback only: the HUD/API is unauthenticated and can drive local actions.
    try:
        addr = ipaddress.ip_address(cfg.server.host)
        loopback = addr.is_loopback
    except ValueError:
        loopback = cfg.server.host.lower() == "localhost"
    if not loopback:
        raise ConfigError(
            f"[server].host is '{cfg.server.host}'. F.R.I.D.A.Y. only listens on loopback "
            "(127.0.0.1 / localhost) because the HUD is unauthenticated."
        )
    if not (1 <= int(cfg.server.port) <= 65535):
        raise ConfigError("[server].port must be between 1 and 65535")

    cfg.voice.engine = str(cfg.voice.engine).lower().strip()
    if cfg.voice.engine not in VALID_TTS_ENGINES:
        raise ConfigError(
            f"[voice].engine must be one of {', '.join(VALID_TTS_ENGINES)}"
        )
    if not (0.5 <= float(cfg.voice.speed) <= 2.0):
        raise ConfigError("[voice].speed must be between 0.5 and 2.0")

    cfg.llm.base_url = str(cfg.llm.base_url).rstrip("/")
    if not cfg.llm.base_url.startswith(("http://", "https://")):
        raise ConfigError("[llm].base_url must start with http:// or https://")
    if not cfg.llm.fallbacks:
        cfg.llm.fallbacks = [cfg.llm.model]
    cfg.llm.max_tokens = max(32, int(cfg.llm.max_tokens))
    cfg.llm.history_turns = max(0, int(cfg.llm.history_turns))

    cfg.stt.language = cfg.stt.language or "en"
    if not cfg.identity.wake_words:
        cfg.identity.wake_words = ["friday"]
