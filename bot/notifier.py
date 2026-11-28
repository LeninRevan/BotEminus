"""Notificaciones formateadas para Telegram (con auto-división) y WhatsApp (WAHA)."""

from __future__ import annotations

import html
import logging
import requests

from bot.config import BotConfig
from bot.storage import CourseDiff

TELEGRAM_MAX_LEN = 4000


def clean_course_name(raw_name: str) -> str:
    """Limpia el nombre de la materia quitando NRC entre paréntesis para lectura cómoda."""
    base = raw_name.split("(")[0].strip()
    return base.title() if base.isupper() else base


def html_to_whatsapp(texto_html: str) -> str:
    """Convierte etiquetas HTML básicas a formato Markdown de WhatsApp."""
    t = texto_html.replace("<b>", "*").replace("</b>", "*")
    t = t.replace("<i>", "_").replace("</i>", "_")
    t = t.replace("<code>", "`").replace("</code>", "`")
    return html.unescape(t)


def chunk_message(text: str, max_len: int = TELEGRAM_MAX_LEN) -> list[str]:
    """Divide un mensaje largo respetando saltos de línea para no rebasar límites de API."""
    if len(text) <= max_len:
        return [text]

    chunks: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        if len(current) + len(line) > max_len:
            if current:
                chunks.append(current.rstrip())
                current = ""
            # Si una sola línea supera max_len, se corta de forma segura
            while len(line) > max_len:
                chunks.append(line[:max_len])
                line = line[max_len:]
        current += line

    if current.strip():
        chunks.append(current.rstrip())
    return chunks


def format_notifications(
    diffs: dict[str, CourseDiff],
    *,
    is_first_run: bool,
) -> str | None:
    """Construye el mensaje HTML consolidado con pendientes, nuevas tareas, cambios y revisiones."""
    sections: list[str] = []

    # 1. Pendientes en primera ejecución
    if is_first_run:
        pending_lines: list[str] = []
        for course, diff in diffs.items():
            if not diff.pending_first_run:
                continue
            cname = html.escape(clean_course_name(course))
            pending_lines.append(f"📘 <b>{cname}</b>")
            for act in diff.pending_first_run:
                title = html.escape(act.title)
                val_txt = f" ({html.escape(act.value)} pts)" if act.value else ""
                pending_lines.append(
                    f"   📌 <i>{title}</i>{val_txt}\n"
                    f"   🕒 Termina: {html.escape(act.end)}"
                )
            pending_lines.append("")
        if pending_lines:
            sections.append(
                "<b>⏳ TAREAS PENDIENTES SIN ENTREGAR (Inicio)</b>\n\n"
                + "\n".join(pending_lines).strip()
            )

    # 2. Nuevas tareas
    new_lines: list[str] = []
    for course, diff in diffs.items():
        if not diff.new_activities:
            continue
        cname = html.escape(clean_course_name(course))
        new_lines.append(f"📘 <b>{cname}</b>")
        for act in diff.new_activities:
            title = html.escape(act.title)
            meta_parts = []
            if act.activity_type:
                meta_parts.append(html.escape(act.activity_type))
            if act.value:
                meta_parts.append(f"Valor: {html.escape(act.value)}")
            meta = f" ({' | '.join(meta_parts)})" if meta_parts else ""
            new_lines.append(
                f"   📌 <i>{title}</i>{meta}\n"
                f"   🕒 Inicia: {html.escape(act.start)} | Termina: {html.escape(act.end)}"
            )
        new_lines.append("")
    if new_lines:
        sections.append(
            "<b>📚 NUEVAS TAREAS DETECTADAS</b>\n\n" + "\n".join(new_lines).strip()
        )

    # 3. Cambios de fecha
    date_lines: list[str] = []
    for course, diff in diffs.items():
        if not diff.date_changes:
            continue
        cname = html.escape(clean_course_name(course))
        date_lines.append(f"📘 <b>{cname}</b>")
        for change in diff.date_changes:
            act = change.activity
            title = html.escape(act.title)
            details = []
            if change.old_start != act.start:
                details.append(
                    f"   🕒 Inicia: {html.escape(change.old_start)} ➡️ <b>{html.escape(act.start)}</b>"
                )
            if change.old_end != act.end:
                details.append(
                    f"   ⏰ Termina: {html.escape(change.old_end)} ➡️ <b>{html.escape(act.end)}</b>"
                )
            date_lines.append(f"   📌 <i>{title}</i>\n" + "\n".join(details))
        date_lines.append("")
    if date_lines:
        sections.append(
            "<b>📅 CAMBIOS DE FECHA DETECTADOS</b>\n\n" + "\n".join(date_lines).strip()
        )

    # 4. Revisiones / Calificaciones
    review_lines: list[str] = []
    for course, diff in diffs.items():
        if not diff.reviews:
            continue
        cname = html.escape(clean_course_name(course))
        review_lines.append(f"📘 <b>{cname}</b>")
        for rev in diff.reviews:
            act = rev.activity
            title = html.escape(act.title)
            if act.grade is not None and act.value:
                grade_str = f"Calificación: <b>{html.escape(act.grade)} / {html.escape(act.value)}</b>"
            elif act.grade is not None:
                grade_str = f"Calificación: <b>{html.escape(act.grade)}</b>"
            else:
                grade_str = "Estado: <b>Revisada</b>"

            if rev.old_grade is not None and act.grade is not None and rev.old_grade != act.grade:
                grade_str += f" (antes: {html.escape(rev.old_grade)})"

            rev_date = (
                f"\n   🗓️ Revisada: {html.escape(act.reviewed_at)}"
                if act.reviewed_at
                else ""
            )
            review_lines.append(f"   📌 <i>{title}</i>\n   🎯 {grade_str}{rev_date}")
        review_lines.append("")
    if review_lines:
        sections.append(
            "<b>✅ TAREAS REVISADAS / CALIFICADAS</b>\n\n"
            + "\n".join(review_lines).strip()
        )

    if not sections:
        return None

    return "\n\n━━━━━━━━━━━━━━━\n\n".join(sections)


def send_telegram(cfg: BotConfig, html_message: str, logger: logging.Logger) -> bool:
    if not cfg.tg_token or not cfg.tg_chat_id:
        logger.warning("Telegram habilitado pero faltan TG_TOKEN o TG_CHAT_ID.")
        return False

    url = f"https://api.telegram.org/bot{cfg.tg_token}/sendMessage"
    all_ok = True
    for part in chunk_message(html_message, TELEGRAM_MAX_LEN):
        try:
            res = requests.post(
                url,
                data={
                    "chat_id": cfg.tg_chat_id,
                    "text": part,
                    "parse_mode": "HTML",
                },
                timeout=15,
            )
            if res.status_code == 200:
                logger.info("Notificación enviada a Telegram.")
            else:
                logger.error("Error enviando a Telegram (%s): %s", res.status_code, res.text)
                all_ok = False
        except Exception as exc:
            logger.error("Error de red conectando con Telegram: %s", exc)
            all_ok = False
    return all_ok


def send_whatsapp(cfg: BotConfig, html_message: str, logger: logging.Logger) -> bool:
    if not cfg.wa_chat_id:
        logger.warning("WhatsApp habilitado pero falta WA_CHAT_ID.")
        return False

    url = f"{cfg.waha_url}/api/sendText"
    headers = {"Content-Type": "application/json"}
    if cfg.waha_api_key:
        headers["X-Api-Key"] = cfg.waha_api_key

    texto_wa = html_to_whatsapp(html_message)
    all_ok = True
    for part in chunk_message(texto_wa, 3800):
        payload = {
            "session": cfg.waha_session,
            "chatId": cfg.wa_chat_id,
            "text": part,
        }
        try:
            res = requests.post(url, json=payload, headers=headers, timeout=15)
            if res.status_code in (200, 201):
                logger.info("Notificación enviada a WhatsApp (%s).", cfg.wa_chat_id)
            else:
                logger.error("Error enviando a WhatsApp/WAHA (%s): %s", res.status_code, res.text)
                all_ok = False
        except Exception as exc:
            logger.error("Error de red conectando con WAHA (%s): %s", cfg.waha_url, exc)
            all_ok = False
    return all_ok


def send_notification(cfg: BotConfig, html_message: str, logger: logging.Logger) -> bool:
    ok = True
    if cfg.uses_telegram:
        ok = send_telegram(cfg, html_message, logger) and ok
    if cfg.uses_whatsapp:
        ok = send_whatsapp(cfg, html_message, logger) and ok
    return ok
