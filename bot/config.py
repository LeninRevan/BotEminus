"""Carga y validación de configuración por bot desde archivos .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import dotenv_values


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "si", "sí", "on")


@dataclass
class BotConfig:
    name: str
    base_dir: Path
    env_path: Path
    storage_path: Path
    log_path: Path

    eminus_user: str
    eminus_pass: str
    enabled: bool

    notif_channel: str  # telegram | whatsapp | ambos
    tg_token: str
    tg_chat_id: str

    waha_url: str
    waha_api_key: str
    waha_session: str
    wa_chat_id: str

    first_run_mode: str  # pending | silent | all
    headless: bool
    debug: bool
    timezone: str
    chrome_binary: str
    chromedriver_path: str

    @property
    def uses_telegram(self) -> bool:
        return self.notif_channel in ("telegram", "ambos", "both")

    @property
    def uses_whatsapp(self) -> bool:
        return self.notif_channel in ("whatsapp", "waha", "ambos", "both")


def load_bot_config(base_dir: Path, name: str | None = None) -> BotConfig:
    """Carga un perfil de bot desde base_dir/.env (con fallback a variables de entorno)."""
    base_dir = base_dir.resolve()
    env_path = base_dir / ".env"

    values: dict[str, str | None] = {}
    if env_path.exists():
        values.update(dotenv_values(env_path))

    def get(key: str, default: str = "") -> str:
        val = values.get(key)
        if val is None or val == "":
            val = os.getenv(key, default)
        return (val or default).strip()

    bot_name = name or base_dir.name
    eminus_user = get("EMINUS_USER")
    eminus_pass = get("EMINUS_PASS")

    if not eminus_user or not eminus_pass:
        raise ValueError(
            f"Faltan EMINUS_USER o EMINUS_PASS en {env_path}"
        )

    channel = get("NOTIF_CHANNEL", "telegram").lower()
    if channel not in ("telegram", "whatsapp", "waha", "ambos", "both"):
        channel = "telegram"

    first_run_mode = get("FIRST_RUN_MODE", "pending").lower()
    if first_run_mode not in ("pending", "silent", "all"):
        first_run_mode = "pending"

    storage_file = get("STORAGE_FILE", "tareas.json")
    storage_path = Path(storage_file)
    if not storage_path.is_absolute():
        storage_path = base_dir / storage_path

    log_file = get("LOG_FILE", "bot.log")
    log_path = Path(log_file)
    if not log_path.is_absolute():
        log_path = base_dir / log_path

    return BotConfig(
        name=bot_name,
        base_dir=base_dir,
        env_path=env_path,
        storage_path=storage_path,
        log_path=log_path,
        eminus_user=eminus_user,
        eminus_pass=eminus_pass,
        enabled=_parse_bool(get("ENABLED", "true"), default=True),
        notif_channel=channel,
        tg_token=get("TG_TOKEN"),
        tg_chat_id=get("TG_CHAT_ID"),
        waha_url=get("WAHA_URL", "http://127.0.0.1:3333").rstrip("/"),
        waha_api_key=get("WAHA_API_KEY"),
        waha_session=get("WAHA_SESSION", "default"),
        wa_chat_id=get("WA_CHAT_ID"),
        first_run_mode=first_run_mode,
        headless=_parse_bool(get("HEADLESS", "true"), default=True),
        debug=_parse_bool(get("DEBUG", "false"), default=False),
        timezone=get("TZ", "America/Mexico_City"),
        chrome_binary=get("CHROME_BINARY"),
        chromedriver_path=get("CHROMEDRIVER_PATH"),
    )
