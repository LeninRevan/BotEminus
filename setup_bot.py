#!/usr/bin/env python3
"""
Asistente multiplataforma para gestionar perfiles de BotEminus (Linux / Windows / macOS).
Usa únicamente la biblioteca estándar de Python (no requiere instalar dependencias previas).
"""

from __future__ import annotations

import getpass
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
BOTS_DIR = ROOT_DIR / "bots"


def _supports_color() -> bool:
    if os.getenv("NO_COLOR"):
        return False
    if platform.system() == "Windows":
        return bool(os.getenv("WT_SESSION") or os.getenv("TERM"))
    return sys.stdout.isatty()


USE_COLOR = _supports_color()


def c(text: str, code: str) -> str:
    if not USE_COLOR:
        return text
    return f"\033[{code}m{text}\033[0m"


def banner() -> None:
    print()
    print(c("=" * 60, "36;1"))
    print(c("   🎓 GESTOR MULTIPLATAFORMA DE BOTS DE EMINUS UV 🤖", "36;1"))
    print(c("      (Nativo en Python • Telegram / WhatsApp WAHA)", "36"))
    print(c("=" * 60, "36;1"))
    print()


def ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    val = input(f"{prompt}{suffix}: ").strip()
    return val if val else default


def ask_yes_no(prompt: str, default: bool = True) -> bool:
    hint = "S/n" if default else "s/N"
    val = input(f"{prompt} ({hint}): ").strip().lower()
    if not val:
        return default
    return val in ("s", "si", "sí", "y", "yes")


def sanitize_name(raw: str) -> str:
    cleaned = re.sub(r"\s+", "_", raw.strip())
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "", cleaned)
    return cleaned


def read_env_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.exists():
        return data
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip().strip('"').strip("'")
    return data


def write_env_file(path: Path, data: dict[str, str]) -> None:
    lines = [
        "# Configuración generada por setup_bot.py",
        f"EMINUS_USER={data.get('EMINUS_USER', '')}",
        f"EMINUS_PASS={data.get('EMINUS_PASS', '')}",
        f"ENABLED={data.get('ENABLED', 'true')}",
        "",
        f"NOTIF_CHANNEL={data.get('NOTIF_CHANNEL', 'telegram')}",
        f"TG_TOKEN={data.get('TG_TOKEN', '')}",
        f"TG_CHAT_ID={data.get('TG_CHAT_ID', '')}",
        "",
        f"WAHA_URL={data.get('WAHA_URL', 'http://127.0.0.1:3333')}",
        f"WAHA_API_KEY={data.get('WAHA_API_KEY', '')}",
        f"WAHA_SESSION={data.get('WAHA_SESSION', 'default')}",
        f"WA_CHAT_ID={data.get('WA_CHAT_ID', '')}",
        "",
        f"FIRST_RUN_MODE={data.get('FIRST_RUN_MODE', 'pending')}",
        f"HEADLESS={data.get('HEADLESS', 'true')}",
        f"DEBUG={data.get('DEBUG', 'false')}",
        f"TZ={data.get('TZ', 'America/Mexico_City')}",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
    if platform.system() != "Windows":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def format_wa_chat_id(raw: str, is_group: bool) -> str:
    raw = raw.strip()
    if is_group:
        return raw if raw.endswith("@g.us") else f"{raw}@g.us"
    if raw.endswith("@c.us"):
        return raw
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10:
        # Formato móvil México (10 dígitos -> 521 + número)
        digits = f"521{digits}"
    return f"{digits}@c.us"


def send_test_notification(env: dict[str, str], bot_name: str) -> None:
    channel = env.get("NOTIF_CHANNEL", "telegram").lower()

    if channel in ("telegram", "ambos", "both"):
        token = env.get("TG_TOKEN", "")
        chat_id = env.get("TG_CHAT_ID", "")
        if not token or not chat_id:
            print(c("⚠️  Telegram: faltan TG_TOKEN o TG_CHAT_ID.", "33"))
        else:
            print("Enviando prueba a Telegram...")
            url = f"https://api.telegram.org/bot{token}/sendMessage"
            payload = urllib.parse.urlencode(
                {
                    "chat_id": chat_id,
                    "text": (
                        f"🤖 <b>Prueba de conexión:</b> El bot de Eminus "
                        f"<b>{bot_name}</b> se configuró correctamente."
                    ),
                    "parse_mode": "HTML",
                }
            ).encode("utf-8")
            try:
                req = urllib.request.Request(url, data=payload, method="POST")
                with urllib.request.urlopen(req, timeout=15) as resp:
                    if resp.status == 200:
                        print(c("✅ Telegram: mensaje enviado con éxito.", "32"))
                    else:
                        print(c(f"❌ Telegram respondió HTTP {resp.status}", "31"))
            except urllib.error.HTTPError as err:
                body = err.read().decode("utf-8", errors="ignore")
                print(c(f"❌ Telegram falló ({err.code}): {body}", "31"))
            except Exception as exc:
                print(c(f"❌ Error conectando con Telegram: {exc}", "31"))

    if channel in ("whatsapp", "waha", "ambos", "both"):
        waha_url = env.get("WAHA_URL", "http://127.0.0.1:3333").rstrip("/")
        api_key = env.get("WAHA_API_KEY", "")
        session = env.get("WAHA_SESSION", "default")
        wa_chat = env.get("WA_CHAT_ID", "")
        if not wa_chat:
            print(c("⚠️  WhatsApp: falta WA_CHAT_ID.", "33"))
        else:
            print(f"Enviando prueba a WhatsApp ({wa_chat})...")
            url = f"{waha_url}/api/sendText"
            headers = {"Content-Type": "application/json"}
            if api_key:
                headers["X-Api-Key"] = api_key
            body = json.dumps(
                {
                    "session": session,
                    "chatId": wa_chat,
                    "text": (
                        f"🤖 *Prueba de conexión:* El bot de Eminus "
                        f"*{bot_name}* se configuró correctamente."
                    ),
                }
            ).encode("utf-8")
            try:
                req = urllib.request.Request(url, data=body, headers=headers, method="POST")
                with urllib.request.urlopen(req, timeout=15) as resp:
                    if resp.status in (200, 201):
                        print(c("✅ WhatsApp (WAHA): mensaje enviado con éxito.", "32"))
                    else:
                        print(c(f"❌ WAHA respondió HTTP {resp.status}", "31"))
            except urllib.error.HTTPError as err:
                err_body = err.read().decode("utf-8", errors="ignore")
                print(c(f"❌ WAHA falló ({err.code}): {err_body}", "31"))
            except Exception as exc:
                print(c(f"❌ Error conectando con WAHA ({waha_url}): {exc}", "31"))


def get_python_executable() -> Path:
    """Devuelve el Python del entorno virtual local si existe, o el Python actual."""
    candidates = [
        ROOT_DIR / ".venv" / "bin" / "python",
        ROOT_DIR / "venv" / "bin" / "python",
        ROOT_DIR / ".venv" / "Scripts" / "python.exe",
        ROOT_DIR / "venv" / "Scripts" / "python.exe",
    ]
    for cand in candidates:
        if cand.exists():
            return cand
    return Path(sys.executable).resolve()


def list_bot_dirs() -> list[Path]:
    if not BOTS_DIR.exists():
        return []
    return sorted(p for p in BOTS_DIR.iterdir() if p.is_dir() and (p / ".env").exists())


def create_bot() -> None:
    print(c("\n--- 1. Crear nuevo perfil de bot ---", "33;1"))
    raw_name = ask("👉 Nombre del perfil (ej: lenin, carlos, arqui)")
    bot_name = sanitize_name(raw_name)
    if not bot_name:
        print(c("❌ Nombre inválido.", "31"))
        return

    bot_dir = BOTS_DIR / bot_name
    if bot_dir.exists() and (bot_dir / ".env").exists():
        if not ask_yes_no(f"⚠️  El perfil '{bot_name}' ya existe. ¿Sobreescribir su .env?", default=False):
            return

    print(c("\n--- 2. Credenciales de Eminus UV ---", "33;1"))
    eminus_user = ask("👉 Usuario de Eminus (ej: zS21012345)")
    eminus_pass = getpass.getpass("👉 Contraseña de Eminus (oculta): ").strip()
    if not eminus_user or not eminus_pass:
        print(c("❌ El usuario y la contraseña no pueden estar vacíos.", "31"))
        return

    print(c("\n--- 3. Canal de notificación ---", "33;1"))
    print("   [1] Telegram (Recomendado)")
    print("   [2] WhatsApp (mediante WAHA)")
    print("   [3] Ambos (Telegram + WhatsApp)")
    ch_opt = ask("Selecciona una opción [1-3]", "1")
    channel = {"1": "telegram", "2": "whatsapp", "3": "ambos"}.get(ch_opt, "telegram")

    tg_token = ""
    tg_chat_id = ""
    waha_url = "http://127.0.0.1:3333"
    waha_api_key = ""
    waha_session = "default"
    wa_chat_id = ""

    if channel in ("telegram", "ambos"):
        print(c("\n   [Configuración de Telegram]", "36"))
        tg_token = ask("   👉 Token del bot (@BotFather)")
        tg_chat_id = ask("   👉 Chat ID de Telegram")

    if channel in ("whatsapp", "ambos"):
        print(c("\n   [Configuración de WhatsApp / WAHA]", "32"))
        waha_url = ask("   👉 URL de tu instancia WAHA", "http://127.0.0.1:3333")
        waha_api_key = ask("   👉 API Key de WAHA (deja vacío si no usa)", "")
        waha_session = ask("   👉 Nombre de sesión en WAHA", "default")
        print("      [1] Número personal / privado")
        print("      [2] Grupo de WhatsApp")
        wa_kind = ask("   Tipo de destino [1-2]", "1")
        if wa_kind == "2":
            raw_dest = ask("   👉 ID del grupo (ej: 120363024838294828@g.us)")
            wa_chat_id = format_wa_chat_id(raw_dest, is_group=True)
        else:
            raw_dest = ask("   👉 Número WhatsApp (10 dígitos MX o con código de país)")
            wa_chat_id = format_wa_chat_id(raw_dest, is_group=False)
        print(c(f"   ✅ Destino formateado: {wa_chat_id}", "32"))

    print(c("\n--- 4. Primera ejecución ---", "33;1"))
    print("   [1] Avisar solo tareas PENDIENTES sin entregar (Recomendado)")
    print("   [2] Silenciosa (solo guardar historial base sin enviar alertas)")
    print("   [3] Avisar TODAS las tareas del semestre")
    fr_opt = ask("Opción [1-3]", "1")
    first_run_mode = {"1": "pending", "2": "silent", "3": "all"}.get(fr_opt, "pending")

    env_data = {
        "EMINUS_USER": eminus_user,
        "EMINUS_PASS": eminus_pass,
        "ENABLED": "true",
        "NOTIF_CHANNEL": channel,
        "TG_TOKEN": tg_token,
        "TG_CHAT_ID": tg_chat_id,
        "WAHA_URL": waha_url,
        "WAHA_API_KEY": waha_api_key,
        "WAHA_SESSION": waha_session,
        "WA_CHAT_ID": wa_chat_id,
        "FIRST_RUN_MODE": first_run_mode,
        "HEADLESS": "true",
        "DEBUG": "false",
        "TZ": "America/Mexico_City",
    }

    print(c("\n--- Resumen ---", "33;1"))
    print(f"📁 Carpeta:         {bot_dir}")
    print(f"🎓 Usuario Eminus:  {eminus_user}")
    print(f"📢 Canal:           {channel}")
    print(f"🚀 Primera corrida: {first_run_mode}")
    if not ask_yes_no("\n¿Guardar este perfil?", default=True):
        print(c("Operación cancelada.", "31"))
        return

    bot_dir.mkdir(parents=True, exist_ok=True)
    write_env_file(bot_dir / ".env", env_data)
    tareas_file = bot_dir / "tareas.json"
    if not tareas_file.exists():
        tareas_file.write_text("{}\n", encoding="utf-8")

    print(c(f"\n🎉 Perfil '{bot_name}' creado en {bot_dir}", "32;1"))

    if ask_yes_no("¿Enviar un mensaje de prueba ahora?", default=True):
        send_test_notification(env_data, bot_name)

    py = get_python_executable()
    print(c("\n💡 Para probar este bot manualmente ahora:", "36"))
    print(f'   "{py}" "{ROOT_DIR / "eminus_bot.py"}" --bot {bot_name}')


def show_bots() -> None:
    bots = list_bot_dirs()
    if not bots:
        print(c("\n⚠️  No hay perfiles creados en bots/ todavía.", "33"))
        return

    print(c("\n📋 Perfiles configurados:", "36;1"))
    for idx, bot_dir in enumerate(bots, 1):
        env = read_env_file(bot_dir / ".env")
        enabled = env.get("ENABLED", "true").lower() in ("1", "true", "yes", "si")
        status = c("ACTIVO", "32") if enabled else c("PAUSADO", "33")
        user = env.get("EMINUS_USER", "?")
        channel = env.get("NOTIF_CHANNEL", "telegram")
        tareas_path = bot_dir / "tareas.json"
        courses_count = 0
        if tareas_path.exists():
            try:
                raw = json.loads(tareas_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    if raw.get("_schema_version") == 2 and isinstance(raw.get("courses"), dict):
                        courses_count = len(raw["courses"])
                    else:
                        courses_count = len(raw)
            except Exception:
                pass
        print(
            f"  [{idx}] {c(bot_dir.name, '1')} | {status} | Usuario: {user} | "
            f"Canal: {channel} | Materias guardadas: {courses_count}"
        )


def pick_bot(action_label: str) -> Path | None:
    bots = list_bot_dirs()
    if not bots:
        print(c("\n⚠️  No hay perfiles en bots/.", "33"))
        return None
    show_bots()
    sel = ask(f"\nElige el número de perfil para {action_label}")
    if not sel.isdigit() or not (1 <= int(sel) <= len(bots)):
        print(c("❌ Selección inválida.", "31"))
        return None
    return bots[int(sel) - 1]


def toggle_bot() -> None:
    bot_dir = pick_bot("pausar/reactivar")
    if not bot_dir:
        return
    env_path = bot_dir / ".env"
    env = read_env_file(env_path)
    currently_on = env.get("ENABLED", "true").lower() in ("1", "true", "yes", "si")
    env["ENABLED"] = "false" if currently_on else "true"
    write_env_file(env_path, env)
    state = "PAUSADO" if currently_on else "ACTIVO"
    print(c(f"✅ Perfil '{bot_dir.name}' ahora está {state}.", "32"))


def test_bot_menu() -> None:
    bot_dir = pick_bot("probar notificación")
    if not bot_dir:
        return
    env = read_env_file(bot_dir / ".env")
    send_test_notification(env, bot_dir.name)


def delete_bot() -> None:
    bot_dir = pick_bot("eliminar")
    if not bot_dir:
        return
    if ask_yes_no(f"⚠️  ¿Seguro que deseas eliminar '{bot_dir.name}' y su historial?", default=False):
        shutil.rmtree(bot_dir)
        print(c(f"🗑️  Perfil '{bot_dir.name}' eliminado.", "32"))


def configure_automation() -> None:
    py = get_python_executable()
    script = ROOT_DIR / "eminus_bot.py"
    sys_name = platform.system()
    interval = ask("⏱️  ¿Cada cuántos minutos revisar todos los bots?", "30")
    if not interval.isdigit() or int(interval) < 1:
        interval = "30"

    print(c(f"\n⚙️  Automatización para {sys_name} (un solo job para TODOS tus bots):", "36;1"))

    if sys_name == "Windows":
        task_cmd = f'"{py}" "{script}" --all'
        schtasks = (
            f'schtasks /Create /SC MINUTE /MO {interval} /TN "BotEminus" '
            f'/TR "{task_cmd}" /F'
        )
        print("\nOpción A — Programador de Tareas de Windows (ejecuta en CMD/PowerShell):")
        print(c(f"  {schtasks}", "33;1"))
        print("\nOpción B — Modo continuo en segundo plano (sin Programador de Tareas):")
        print(c(f'  "{py}" "{script}" --all --loop {interval}', "33"))
        return

    # Linux / macOS
    log_file = ROOT_DIR / "runner.log"
    cron_line = f'*/{interval} * * * * "{py}" "{script}" --all >> "{log_file}" 2>&1'
    print("\nOpción A — Crontab de tu usuario (recomendado, NO necesita root ni Docker):")
    print(c(f"  {cron_line}", "33;1"))

    if shutil.which("crontab") and ask_yes_no("\n¿Agregar esta línea a tu crontab de usuario automáticamente?", default=False):
        existing = subprocess.run(
            ["crontab", "-l"], capture_output=True, text=True, check=False
        )
        current_cron = existing.stdout if existing.returncode == 0 else ""
        if str(script) in current_cron:
            print(c("⚠️  Ya existe una entrada para eminus_bot.py en tu crontab.", "33"))
        else:
            new_cron = current_cron.rstrip("\n") + ("\n" if current_cron.strip() else "") + cron_line + "\n"
            proc = subprocess.run(["crontab", "-"], input=new_cron, text=True, check=False)
            if proc.returncode == 0:
                print(c("✅ ¡Línea agregada al crontab de tu usuario!", "32"))
            else:
                print(c("❌ No se pudo actualizar el crontab automáticamente.", "31"))

    print("\nOpción B — Modo bucle continuo (sin cron, ideal para tmux / systemd):")
    print(c(f'  "{py}" "{script}" --all --loop {interval}', "33"))


def main() -> int:
    banner()
    while True:
        print(c("\nMenú principal:", "1"))
        print("  [1] Crear nuevo bot (perfil en bots/)")
        print("  [2] Listar bots configurados")
        print("  [3] Probar notificación de un bot")
        print("  [4] Pausar / Reactivar un bot")
        print("  [5] Eliminar un bot")
        print("  [6] Configurar automatización (Cron / Windows Task Scheduler)")
        print("  [0] Salir")

        choice = input("\nElige una opción: ").strip()
        if choice == "1":
            create_bot()
        elif choice == "2":
            show_bots()
        elif choice == "3":
            test_bot_menu()
        elif choice == "4":
            toggle_bot()
        elif choice == "5":
            delete_bot()
        elif choice == "6":
            configure_automation()
        elif choice in ("0", "q", "salir", "exit"):
            print("👋 ¡Hasta luego!")
            return 0
        else:
            print(c("Opción no válida.", "31"))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n👋 Cancelado.")
        sys.exit(0)
