#!/usr/bin/env python3
"""
BotEminus — Monitor automático de tareas, fechas y revisiones en Eminus UV.

Modos de uso:
  python eminus_bot.py                   # Modo clásico (usa .env en la raíz del proyecto)
  python eminus_bot.py --bot lenin       # Ejecuta un perfil específico en bots/lenin
  python eminus_bot.py --all             # Ejecuta todos los perfiles activos en bots/ uno por uno
  python eminus_bot.py --all --loop 30   # Ejecuta todos los perfiles cada 30 minutos
"""

from __future__ import annotations

import argparse
import logging
from logging.handlers import RotatingFileHandler
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from bot.config import BotConfig, load_bot_config
from bot.notifier import format_notifications, send_notification
from bot.scraper import scrape_courses
from bot.storage import CourseDiff, diff_course, load_history, save_history

ROOT_DIR = Path(__file__).resolve().parent
BOTS_DIR = ROOT_DIR / "bots"


def setup_logger(cfg: BotConfig) -> logging.Logger:
    logger = logging.getLogger(f"eminus.{cfg.name}")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    logger.propagate = False

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formatter)
    logger.addHandler(console)

    cfg.log_path.parent.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        cfg.log_path,
        maxBytes=1_000_000,  # 1 MB máx. por archivo
        backupCount=2,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    return logger


def get_local_now(tz_name: str) -> datetime:
    try:
        return datetime.now(ZoneInfo(tz_name)).replace(tzinfo=None)
    except Exception:
        return datetime.now()


def run_single_bot(base_dir: Path, name: str | None = None, dry_run: bool = False) -> bool:
    try:
        cfg = load_bot_config(base_dir, name=name)
    except ValueError as exc:
        print(f"❌ Error de configuración ({base_dir}): {exc}")
        return False

    if not cfg.enabled:
        print(f"⏸️  [{cfg.name}] Perfil pausado (ENABLED=false), omitiendo...")
        return True

    logger = setup_logger(cfg)
    history, is_first_run = load_history(cfg.storage_path)
    now = get_local_now(cfg.timezone)

    try:
        scraped = scrape_courses(cfg, logger)
    except Exception as exc:
        logger.error("[%s] Fallo crítico durante la revisión: %s", cfg.name, exc)
        return False

    diffs: dict[str, CourseDiff] = {}
    updated_history = dict(history)

    for course_name, activities in scraped.items():
        if activities is None:
            # Preservar historial anterior si el curso no pudo cargarse
            if course_name not in updated_history:
                updated_history[course_name] = {}
            continue

        course_diff, new_course_map = diff_course(
            previous=history.get(course_name),
            current_list=activities,
            is_first_run=is_first_run,
            first_run_mode=cfg.first_run_mode,
            now=now,
        )
        updated_history[course_name] = new_course_map

        if course_diff.has_changes:
            diffs[course_name] = course_diff

        logger.info(
            "[%s] %s: %d actividades (%d nuevas, %d fechas, %d revisiones%s)",
            cfg.name,
            course_name,
            len(activities),
            len(course_diff.new_activities),
            len(course_diff.date_changes),
            len(course_diff.reviews),
            f", {len(course_diff.pending_first_run)} pendientes" if is_first_run else "",
        )

    message = format_notifications(diffs, is_first_run=is_first_run)

    if message:
        if dry_run:
            logger.info("[%s] Modo --dry-run activo. Mensaje generado:\n%s", cfg.name, message)
        else:
            send_notification(cfg, message, logger)
    else:
        if is_first_run and cfg.first_run_mode == "pending":
            logger.info("[%s] Primera revisión completada: ¡sin tareas pendientes sin entregar!", cfg.name)
        else:
            logger.info("[%s] Revisión completada. Sin novedades.", cfg.name)

    if not dry_run:
        save_history(cfg.storage_path, updated_history)
    return True


def discover_bots() -> list[Path]:
    if not BOTS_DIR.exists():
        return []
    return sorted(
        p for p in BOTS_DIR.iterdir()
        if p.is_dir() and (p / ".env").exists()
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="BotEminus — Monitor automático de actividades y revisiones en Eminus UV."
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--bot",
        type=str,
        help="Nombre del perfil dentro de bots/ (ej: --bot lenin) o ruta a una carpeta con .env",
    )
    group.add_argument(
        "--all",
        action="store_true",
        help="Ejecuta secuencialmente todos los perfiles configurados en bots/",
    )
    parser.add_argument(
        "--loop",
        type=int,
        default=0,
        metavar="MINUTOS",
        help="Mantiene el bot corriendo cada N minutos en bucle (ej: --loop 30)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Revisa Eminus y muestra las alertas en consola sin enviar notificaciones ni guardar historial",
    )
    return parser.parse_args()


def run_cycle(args: argparse.Namespace) -> int:
    if args.all:
        bots = discover_bots()
        if not bots:
            print("⚠️ No se encontraron perfiles en bots/. Ejecuta 'python setup_bot.py' para crear uno.")
            return 1
        all_ok = True
        for bot_dir in bots:
            ok = run_single_bot(bot_dir, name=bot_dir.name, dry_run=args.dry_run)
            all_ok = all_ok and ok
        return 0 if all_ok else 1

    if args.bot:
        candidate = Path(args.bot)
        if not candidate.is_dir():
            candidate = BOTS_DIR / args.bot
        if not (candidate / ".env").exists():
            print(f"❌ No se encontró archivo .env en: {candidate}")
            return 1
        return 0 if run_single_bot(candidate, name=candidate.name, dry_run=args.dry_run) else 1

    # Modo clásico compatible con BotEminus-demo (usa .env en la raíz del repo)
    if (ROOT_DIR / ".env").exists():
        return 0 if run_single_bot(ROOT_DIR, name="default", dry_run=args.dry_run) else 1

    # Si no hay .env en raíz pero sí hay perfiles en bots/, orientar al usuario
    if discover_bots():
        print("ℹ️ Detectados perfiles en bots/. Usa '--all' o '--bot <nombre>'.")
        return 1

    print("❌ No se encontró .env en la raíz ni perfiles en bots/. Ejecuta 'python setup_bot.py'.")
    return 1


def main() -> int:
    args = parse_args()
    if args.loop > 0:
        print(f"🔁 Modo continuo iniciado: revisando cada {args.loop} minutos. (Ctrl+C para salir)")
        try:
            while True:
                run_cycle(args)
                time.sleep(args.loop * 60)
        except KeyboardInterrupt:
            print("\n👋 Bot detenido por el usuario.")
            return 0
    return run_cycle(args)


if __name__ == "__main__":
    sys.exit(main())
