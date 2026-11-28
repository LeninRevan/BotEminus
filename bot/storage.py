"""Persistencia atómica, migración v1->v2 y detección de cambios en actividades."""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2

SPANISH_MONTHS = {
    "ene": 1,
    "feb": 2,
    "mar": 3,
    "abr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "ago": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dic": 12,
}

# Ejemplo: "27/nov/2026 - 23:45 hrs"
_DATE_RE = re.compile(
    r"(\d{1,2})/([a-zA-Z]{3})/(\d{4})\s*-\s*(\d{1,2}):(\d{2})"
)

# Formato legado v1: "Titulo (Inicia: ... | Termina: ...)"
_LEGACY_RE = re.compile(
    r"^(.*?)\s*\(Inicia:\s*(.*?)\s*\|\s*Termina:\s*(.*?)\)\s*$"
)


def parse_eminus_date(date_str: str | None) -> datetime | None:
    """Convierte una fecha de Eminus ('27/nov/2026 - 23:45 hrs') a datetime naive."""
    if not date_str:
        return None
    m = _DATE_RE.search(date_str)
    if not m:
        return None
    day, mon_str, year, hour, minute = m.groups()
    month = SPANISH_MONTHS.get(mon_str.lower())
    if not month:
        return None
    try:
        return datetime(int(year), month, int(day), int(hour), int(minute))
    except ValueError:
        return None


@dataclass
class Activity:
    title: str
    start: str = "Sin fecha inicio"
    end: str = "Sin fecha fin"
    activity_type: str = ""
    value: str = ""
    delivered_at: str | None = None
    reviewed_at: str | None = None
    grade: str | None = None
    active: bool = True
    migrated_v1: bool = False

    @property
    def is_delivered(self) -> bool:
        return bool(self.delivered_at or self.reviewed_at)

    @property
    def is_reviewed(self) -> bool:
        return bool(self.reviewed_at or (self.grade is not None and self.grade != ""))

    def is_pending_undelivered(self, now: datetime) -> bool:
        """True si la tarea NO está entregada/revisada y sigue vigente."""
        if self.is_delivered:
            return False
        end_dt = parse_eminus_date(self.end)
        if end_dt is not None:
            return end_dt >= now
        return self.active

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if not data.get("migrated_v1"):
            data.pop("migrated_v1", None)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Activity:
        return cls(
            title=data.get("title", ""),
            start=data.get("start", "Sin fecha inicio"),
            end=data.get("end", "Sin fecha fin"),
            activity_type=data.get("activity_type", ""),
            value=data.get("value", ""),
            delivered_at=data.get("delivered_at"),
            reviewed_at=data.get("reviewed_at"),
            grade=data.get("grade"),
            active=bool(data.get("active", True)),
            migrated_v1=bool(data.get("migrated_v1", False)),
        )


@dataclass
class DateChange:
    activity: Activity
    old_start: str
    old_end: str


@dataclass
class ReviewUpdate:
    activity: Activity
    old_grade: str | None
    old_reviewed_at: str | None


@dataclass
class CourseDiff:
    new_activities: list[Activity] = field(default_factory=list)
    date_changes: list[DateChange] = field(default_factory=list)
    reviews: list[ReviewUpdate] = field(default_factory=list)
    pending_first_run: list[Activity] = field(default_factory=list)

    @property
    def has_changes(self) -> bool:
        return bool(
            self.new_activities
            or self.date_changes
            or self.reviews
            or self.pending_first_run
        )


def _normalize_key(title: str) -> str:
    return re.sub(r"\s+", " ", title).strip()


def build_course_map(activities: list[Activity]) -> dict[str, Activity]:
    """Construye un diccionario estable clave -> Activity manejando títulos duplicados."""
    result: dict[str, Activity] = {}
    counts: dict[str, int] = {}
    for act in activities:
        base = _normalize_key(act.title)
        counts[base] = counts.get(base, 0) + 1
        key = base if counts[base] == 1 else f"{base} #{counts[base]}"
        result[key] = act
    return result


def load_history(path: Path) -> tuple[dict[str, dict[str, Activity]], bool]:
    """
    Carga el historial de actividades.
    Retorna (courses_dict, is_first_run).
    Soporta migración automática desde formato v1 (listas de strings).
    """
    if not path.exists():
        return {}, True

    try:
        raw_text = path.read_text(encoding="utf-8").strip()
        if not raw_text:
            return {}, True
        raw = json.loads(raw_text)
    except (OSError, json.JSONDecodeError):
        return {}, True

    if not isinstance(raw, dict) or len(raw) == 0:
        return {}, True

    # Formato v2
    if raw.get("_schema_version") == SCHEMA_VERSION and isinstance(raw.get("courses"), dict):
        courses: dict[str, dict[str, Activity]] = {}
        for course_name, acts in raw["courses"].items():
            if not isinstance(acts, dict):
                continue
            courses[course_name] = {
                k: Activity.from_dict(v)
                for k, v in acts.items()
                if isinstance(v, dict)
            }
        return courses, len(courses) == 0

    # Formato legado v1: { "Curso": ["Titulo (Inicia: ... | Termina: ...)", ...] }
    migrated: dict[str, dict[str, Activity]] = {}
    for course_name, items in raw.items():
        if not isinstance(items, list):
            continue
        parsed_list: list[Activity] = []
        for entry in items:
            if not isinstance(entry, str):
                continue
            m = _LEGACY_RE.match(entry.strip())
            if m:
                title, start, end = m.groups()
                parsed_list.append(
                    Activity(
                        title=title.strip(),
                        start=start.strip(),
                        end=end.strip(),
                        migrated_v1=True,
                    )
                )
            else:
                parsed_list.append(Activity(title=entry.strip(), migrated_v1=True))
        migrated[course_name] = build_course_map(parsed_list)

    return migrated, len(migrated) == 0


def save_history(path: Path, courses: dict[str, dict[str, Activity]]) -> None:
    """Guarda tareas.json de forma atómica para evitar corrupción si el proceso se interrumpe."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "_schema_version": SCHEMA_VERSION,
        "courses": {
            course_name: {k: act.to_dict() for k, act in acts.items()}
            for course_name, acts in courses.items()
        },
    }
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".tareas_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
            json.dump(payload, tmp_file, indent=2, ensure_ascii=False)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def diff_course(
    previous: dict[str, Activity] | None,
    current_list: list[Activity],
    *,
    is_first_run: bool,
    first_run_mode: str,
    now: datetime,
) -> tuple[CourseDiff, dict[str, Activity]]:
    """
    Compara el estado previo de un curso contra las actividades recién scrapeadas.
    Retorna (CourseDiff, nuevo_mapa_del_curso).
    """
    current_map = build_course_map(current_list)
    diff = CourseDiff()

    if is_first_run:
        if first_run_mode == "pending":
            pending = [
                act for act in current_map.values() if act.is_pending_undelivered(now)
            ]
            pending.sort(
                key=lambda a: parse_eminus_date(a.end) or datetime.max
            )
            diff.pending_first_run = pending
        elif first_run_mode == "all":
            diff.new_activities = list(current_map.values())
        # En 'silent' no se agrega nada al diff
        return diff, current_map

    prev_map = previous or {}

    for key, cur in current_map.items():
        old = prev_map.get(key)
        if old is None:
            diff.new_activities.append(cur)
            continue

        # 1. Cambio de fecha (Inicia o Termina)
        if cur.start != old.start or cur.end != old.end:
            diff.date_changes.append(
                DateChange(activity=cur, old_start=old.start, old_end=old.end)
            )

        # 2. Revisión / Calificación (se omite en la primera lectura tras migrar de v1
        #    para no spamear decenas de calificaciones pasadas del semestre)
        if not old.migrated_v1:
            newly_reviewed = cur.is_reviewed and not old.is_reviewed
            grade_changed = (
                cur.grade is not None
                and old.grade is not None
                and cur.grade != old.grade
            )
            review_date_changed = (
                cur.reviewed_at is not None
                and old.reviewed_at is not None
                and cur.reviewed_at != old.reviewed_at
            )
            if newly_reviewed or grade_changed or review_date_changed:
                diff.reviews.append(
                    ReviewUpdate(
                        activity=cur,
                        old_grade=old.grade,
                        old_reviewed_at=old.reviewed_at,
                    )
                )

    return diff, current_map
