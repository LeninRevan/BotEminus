"""Pruebas unitarias para almacenamiento, migración v1->v2, diffs y notificaciones."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from bot.notifier import chunk_message, format_notifications, html_to_whatsapp
from bot.storage import (
    Activity,
    diff_course,
    load_history,
    parse_eminus_date,
    save_history,
)


class TestBotEminusLogic(unittest.TestCase):
    def test_parse_eminus_date(self) -> None:
        dt = parse_eminus_date("27/nov/2026 - 23:45 hrs")
        self.assertEqual(dt, datetime(2026, 11, 27, 23, 45))
        self.assertIsNone(parse_eminus_date("Sin fecha fin"))

    def test_first_run_pending_only_alerts_undelivered_active(self) -> None:
        now = datetime(2026, 11, 27, 20, 0)
        activities = [
            # Entregada -> NO debe avisar
            Activity(
                title="Act 1 Entregada",
                start="01/nov/2026 - 00:00 hrs",
                end="30/nov/2026 - 23:45 hrs",
                delivered_at="20/nov/2026 - 10:00 hrs",
                active=True,
            ),
            # Vencida sin entregar -> NO debe avisar como pendiente
            Activity(
                title="Act 2 Vencida",
                start="01/ago/2026 - 00:00 hrs",
                end="10/ago/2026 - 23:45 hrs",
                active=False,
            ),
            # Vigente sin entregar -> SÍ debe avisar
            Activity(
                title="Act 3 Pendiente",
                start="20/nov/2026 - 00:00 hrs",
                end="05/dic/2026 - 23:45 hrs",
                value="10",
                active=True,
            ),
        ]

        diff, _ = diff_course(
            previous=None,
            current_list=activities,
            is_first_run=True,
            first_run_mode="pending",
            now=now,
        )
        self.assertEqual([a.title for a in diff.pending_first_run], ["Act 3 Pendiente"])
        self.assertEqual(diff.new_activities, [])
        msg = format_notifications({"IA (17806)": diff}, is_first_run=True)
        self.assertIsNotNone(msg)
        self.assertIn("Act 3 Pendiente", msg)
        self.assertNotIn("Act 1 Entregada", msg)
        self.assertNotIn("Act 2 Vencida", msg)

    def test_detects_new_task_date_change_and_review(self) -> None:
        now = datetime(2026, 11, 27, 20, 0)
        prev = {
            "Tarea A": Activity(
                title="Tarea A",
                start="01/nov/2026 - 00:00 hrs",
                end="10/nov/2026 - 23:45 hrs",
                delivered_at="09/nov/2026 - 18:00 hrs",
                value="5",
            ),
            "Tarea B": Activity(
                title="Tarea B",
                start="20/nov/2026 - 00:00 hrs",
                end="28/nov/2026 - 23:45 hrs",
                value="10",
            ),
        }
        current = [
            # Tarea A ahora fue revisada con calificación 5
            Activity(
                title="Tarea A",
                start="01/nov/2026 - 00:00 hrs",
                end="10/nov/2026 - 23:45 hrs",
                delivered_at="09/nov/2026 - 18:00 hrs",
                reviewed_at="27/nov/2026 - 19:00 hrs",
                grade="5",
                value="5",
            ),
            # Tarea B cambió fecha de entrega
            Activity(
                title="Tarea B",
                start="20/nov/2026 - 00:00 hrs",
                end="02/dic/2026 - 23:45 hrs",
                value="10",
            ),
            # Tarea C es nueva
            Activity(
                title="Tarea C",
                start="27/nov/2026 - 00:00 hrs",
                end="05/dic/2026 - 23:45 hrs",
                value="15",
            ),
        ]

        diff, _ = diff_course(
            previous=prev,
            current_list=current,
            is_first_run=False,
            first_run_mode="pending",
            now=now,
        )
        self.assertEqual([a.title for a in diff.new_activities], ["Tarea C"])
        self.assertEqual([d.activity.title for d in diff.date_changes], ["Tarea B"])
        self.assertEqual([r.activity.title for r in diff.reviews], ["Tarea A"])

        msg = format_notifications({"PRUEBAS (17909)": diff}, is_first_run=False)
        self.assertIn("NUEVAS TAREAS", msg)
        self.assertIn("CAMBIOS DE FECHA", msg)
        self.assertIn("TAREAS REVISADAS", msg)
        self.assertIn("5 / 5", msg)

    def test_v1_migration_does_not_spam_old_tasks_or_old_reviews(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "tareas.json"
            v1_data = {
                "SEGURIDAD (17872)": [
                    "Act 1 (Inicia: 01/sep/2026 - 00:00 hrs | Termina: 02/sep/2026 - 23:45 hrs)"
                ]
            }
            p.write_text(json.dumps(v1_data), encoding="utf-8")

            history, is_first = load_history(p)
            self.assertFalse(is_first)
            self.assertIn("SEGURIDAD (17872)", history)

            # Al correr con el nuevo scraper, Act 1 ya tiene calificación vieja:
            # NO debe disparar spam de revisión en la migración inicial.
            current = [
                Activity(
                    title="Act 1",
                    start="01/sep/2026 - 00:00 hrs",
                    end="02/sep/2026 - 23:45 hrs",
                    reviewed_at="05/sep/2026 - 12:00 hrs",
                    grade="10",
                )
            ]
            diff, new_map = diff_course(
                previous=history["SEGURIDAD (17872)"],
                current_list=current,
                is_first_run=False,
                first_run_mode="pending",
                now=datetime(2026, 11, 27, 20, 0),
            )
            self.assertFalse(diff.has_changes)

            # Guardar en v2 y recargar
            save_history(p, {"SEGURIDAD (17872)": new_map})
            reloaded, is_first2 = load_history(p)
            self.assertFalse(is_first2)
            self.assertEqual(reloaded["SEGURIDAD (17872)"]["Act 1"].grade, "10")

    def test_chunk_message_and_whatsapp_conversion(self) -> None:
        big = "\n".join(f"Línea de prueba número {i}" for i in range(400))
        chunks = chunk_message(big, max_len=1000)
        self.assertGreater(len(chunks), 3)
        for ch in chunks:
            self.assertLessEqual(len(ch), 1000)

        wa = html_to_whatsapp("<b>Hola</b> <i>mundo</i> &amp; amigos")
        self.assertEqual(wa, "*Hola* _mundo_ & amigos")


if __name__ == "__main__":
    unittest.main()
