# 📚 BotEminus

Monitor automático en Python para **Eminus 4 (UV)** que revisa tus materias en segundo plano y te notifica por **Telegram** y/o **WhatsApp (WAHA)** cuando ocurre cualquiera de estos eventos:

* ⏳ **Primera ejecución inteligente:** al iniciar un bot nuevo, te muestra únicamente tus **tareas pendientes sin entregar** para que sepas qué debes al momento (sin spamearte actividades viejas del semestre).
* 🆕 **Nuevas actividades** publicadas (con fecha de inicio, entrega, tipo y valor).
* 📅 **Cambios de fecha** (si un docente recorre o adelanta el inicio o el cierre de una tarea).
* ✅ **Revisiones y calificaciones** (cuando una actividad pasa a revisada o cambia su calificación).

> Fork mejorado y multiplataforma de [gaels-dev/BotEminus-demo](https://github.com/gaels-dev/BotEminus-demo).

---

## ✨ Por qué esta arquitectura (Nativa y ligera)

* **Sin Docker:** corre nativamente en **Linux, Windows y macOS** con un solo entorno virtual de Python (`venv`).
* **Multi-usuario secuencial (`--all`):** puedes manejar varios perfiles (tuyos o de tus compañeros) dentro de `bots/` y revisarlos uno por uno con **un solo navegador ligero a la vez** (sin imágenes cargadas ni GPU).
* **Una sola automatización para todos:** agregas un perfil nuevo con `python setup_bot.py` y entra automáticamente en la siguiente revisión sin tocar `crontab` ni el Programador de Tareas.
* **Resistente a fallos de Eminus:** si una materia falla por timeout, **preserva su historial** en lugar de sobrescribirlo y causar spam.
* **Logs rotados:** máximo 1 MB por archivo (2 respaldos) para no llenar tu disco.

---

## 🚀 Instalación rápida

### 1. Clona el repositorio y crea el entorno virtual

**Linux / macOS:**
```bash
git clone https://github.com/LeninRevan/BotEminus.git
cd BotEminus
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```
*(En servidores Debian/Ubuntu sin entorno gráfico, instala Chromium nativo una sola vez: `sudo apt install -y chromium chromium-driver`)*

**Windows (PowerShell):**
```powershell
git clone https://github.com/LeninRevan/BotEminus.git
cd BotEminus
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
*(En Windows/macOS con Chrome instalado, Selenium 4 gestiona el driver automáticamente).*

---

## ⚙️ Configuración (Asistente multiplataforma)

Ejecuta el asistente interactivo (funciona igual en Windows, macOS y Linux):

```bash
python setup_bot.py
```

Desde el menú podrás:
1. Crear uno o varios perfiles en `bots/<nombre>/` (Telegram, WhatsApp vía WAHA o Ambos).
2. Enviar un mensaje de prueba al instante.
3. Pausar, reactivar o eliminar perfiles.
4. Generar (o instalar) la automatización exacta para tu sistema operativo (`crontab` en Linux/macOS o `schtasks` en Windows).

### Modo clásico (1 sola cuenta en la raíz)
También sigue siendo 100% compatible con el flujo original:
```bash
cp .env.example .env
# Edita .env con tus datos
python eminus_bot.py
```

---

## ▶️ Modos de ejecución

```bash
# Ejecutar todos los perfiles activos en bots/ (uno tras otro)
python eminus_bot.py --all

# Ejecutar solo un perfil específico
python eminus_bot.py --bot lenin

# Modo continuo cada 30 minutos (ideal para Windows, tmux o systemd)
python eminus_bot.py --all --loop 30

# Probar sin mandar notificaciones ni modificar tareas.json
python eminus_bot.py --bot lenin --dry-run
```

---

## 🛠️ Variables de entorno clave (`.env`)

| Variable | Descripción | Default |
| :--- | :--- | :--- |
| `EMINUS_USER` / `EMINUS_PASS` | Credenciales de Eminus UV | *(requeridas)* |
| `NOTIF_CHANNEL` | `telegram`, `whatsapp` o `ambos` | `telegram` |
| `TG_TOKEN` / `TG_CHAT_ID` | Token de `@BotFather` y tu Chat ID | — |
| `WAHA_URL` / `WAHA_API_KEY` / `WAHA_SESSION` / `WA_CHAT_ID` | Configuración de WhatsApp con WAHA | — |
| `FIRST_RUN_MODE` | `pending` (solo pendientes sin entregar), `silent` o `all` | `pending` |
| `ENABLED` | `true` o `false` para pausar temporalmente un perfil | `true` |
| `HEADLESS` | `true` para correr sin ventana visible | `true` |
| `DEBUG` | `true` para guardar `debug.html` | `false` |
| `TZ` | Zona horaria | `America/Mexico_City` |

---

## 🛡️ Seguridad y créditos

* `.env`, `bots/`, `tareas.json` y `*.log` están excluidos en `.gitignore` para no exponer tus credenciales.
* Proyecto base original creado por **[gaels-dev](https://github.com/gaels-dev/BotEminus-demo)**.
