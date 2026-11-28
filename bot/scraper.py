"""Scraper de Eminus 4 basado en Selenium ligero y multiplataforma."""

from __future__ import annotations

import logging
import re
import shutil
import time
from contextlib import contextmanager
from typing import Iterator

from selenium import webdriver
from selenium.common.exceptions import NoSuchElementException, TimeoutException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from bot.config import BotConfig
from bot.storage import Activity

EMINUS_URL = "https://eminus.uv.mx"
DASHBOARD_URL = "https://eminus.uv.mx/eminus4/page/course/list"

_ENTREGADA_RE = re.compile(r"Entregad[ao](?:\s+el)?:\s*(.+?)(?:\.|$)", re.IGNORECASE)
_ENTREGADO_EL_RE = re.compile(r"Entregado\s+el\s+([^\n.]+)", re.IGNORECASE)
_REVISADA_RE = re.compile(r"Revisad[ao](?:\s+el)?:\s*(.+?)(?:\.|$)", re.IGNORECASE)
_REVISADO_EL_RE = re.compile(r"Revisado\s+el\s+([^\n.]+)", re.IGNORECASE)
_CALIF_RE = re.compile(r"Calificaci[oó]n:\s*([^\n.]+)", re.IGNORECASE)


def _detect_chrome_and_driver(cfg: BotConfig) -> tuple[str | None, str | None]:
    """Detecta binarios nativos de Chromium/ChromeDriver en Linux u usa los de .env."""
    binary = cfg.chrome_binary or None
    driver = cfg.chromedriver_path or None

    if not binary:
        for candidate in ("chromium", "chromium-browser", "google-chrome"):
            found = shutil.which(candidate)
            if found:
                binary = found
                break

    if not driver:
        found_driver = shutil.which("chromedriver")
        if found_driver:
            driver = found_driver

    return binary, driver


@contextmanager
def create_browser(cfg: BotConfig) -> Iterator[webdriver.Chrome]:
    """Crea una instancia optimizada de Chromium/Chrome y garantiza su cierre limpio."""
    options = Options()
    if cfg.headless:
        options.add_argument("--headless=new")

    # Flags de bajo consumo y estabilidad en servidores Linux / Windows / macOS
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--disable-extensions")
    options.add_argument("--disable-background-networking")
    options.add_argument("--blink-settings=imagesEnabled=false")
    options.add_argument("--window-size=1280,800")
    options.add_argument("--log-level=3")

    binary, driver_path = _detect_chrome_and_driver(cfg)
    if binary:
        options.binary_location = binary

    service = Service(executable_path=driver_path) if driver_path else Service()
    driver = webdriver.Chrome(service=service, options=options)
    try:
        yield driver
    finally:
        try:
            driver.quit()
        except Exception:
            pass


def _extract_activity_from_card(card_el) -> Activity | None:
    """Extrae título, fechas, tipo, valor, estado de entrega y calificación de <app-activity-card>."""
    try:
        title = card_el.find_element(By.CSS_SELECTOR, "h5.card-title").text.strip()
    except NoSuchElementException:
        return None
    if not title:
        return None

    # Extraer detail-row (Inicia, Termina, Tipo, Valor) por etiqueta
    start = "Sin fecha inicio"
    end = "Sin fecha fin"
    activity_type = ""
    value = ""

    rows = card_el.find_elements(By.CSS_SELECTOR, "div.detail-row")
    for row in rows:
        try:
            label = row.find_element(By.CSS_SELECTOR, ".detail-label").text.strip().lower()
            val = row.find_element(By.CSS_SELECTOR, ".detail-value").text.strip()
        except NoSuchElementException:
            continue
        if "inicia" in label:
            start = val
        elif "termina" in label:
            end = val
        elif "tipo" in label:
            activity_type = val
        elif "valor" in label:
            value = val

    # Determinar si la tarjeta está vigente (bandera/borde distinto al gris vencido)
    active = True
    try:
        flag_style = card_el.find_element(By.CSS_SELECTOR, "i.flag-icon").get_attribute("style") or ""
        if "117, 117, 117" in flag_style:
            active = False
    except NoSuchElementException:
        pass

    # Extraer estado de entrega, revisión y calificación desde aria-label y actions-container
    aria_label = ""
    try:
        mat_card = card_el.find_element(By.CSS_SELECTOR, "mat-card.activity-card")
        aria_label = mat_card.get_attribute("aria-label") or ""
    except NoSuchElementException:
        pass

    actions_text = ""
    try:
        actions_text = card_el.find_element(By.CSS_SELECTOR, ".actions-container").text.strip()
    except NoSuchElementException:
        pass

    delivered_at: str | None = None
    reviewed_at: str | None = None
    grade: str | None = None

    # 1) Entrega
    m_del = _ENTREGADO_EL_RE.search(aria_label) or _ENTREGADA_RE.search(actions_text)
    if m_del:
        delivered_at = m_del.group(1).strip()

    # 2) Revisión
    m_rev = _REVISADO_EL_RE.search(aria_label) or _REVISADA_RE.search(actions_text)
    if m_rev:
        reviewed_at = m_rev.group(1).strip()

    # 3) Calificación (desde aria-label o bloque de calificación en la tarjeta)
    m_grade = _CALIF_RE.search(aria_label)
    if m_grade:
        grade = m_grade.group(1).strip()
    else:
        # Respaldo leyendo columnas extra dentro de mat-card-content > .row
        try:
            cols = card_el.find_elements(By.CSS_SELECTOR, "mat-card-content > .row > div")
            for col in cols[2:]:
                txt = col.text.strip()
                if "calificaci" in txt.lower():
                    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
                    if len(lines) >= 2:
                        grade = lines[-1]
                        break
        except Exception:
            pass

    return Activity(
        title=title,
        start=start,
        end=end,
        activity_type=activity_type,
        value=value,
        delivered_at=delivered_at,
        reviewed_at=reviewed_at,
        grade=grade,
        active=active,
    )


def scrape_courses(cfg: BotConfig, logger: logging.Logger) -> dict[str, list[Activity] | None]:
    """
    Inicia sesión en Eminus y recorre todos los cursos del usuario.
    Retorna un dict: { nombre_curso: list[Activity] | None }.
    Si un curso falla por timeout/error de red, su valor es None (para NO borrar su historial).
    """
    results: dict[str, list[Activity] | None] = {}

    with create_browser(cfg) as driver:
        wait = WebDriverWait(driver, 20)
        logger.info("[%s] Iniciando sesión en Eminus...", cfg.name)
        driver.get(EMINUS_URL)

        user_input = wait.until(EC.presence_of_element_located((By.NAME, "username")))
        user_input.clear()
        user_input.send_keys(cfg.eminus_user)
        pass_input = driver.find_element(By.NAME, "password")
        pass_input.clear()
        pass_input.send_keys(cfg.eminus_pass + Keys.ENTER)

        # Esperar lista de cursos
        titulos = wait.until(
            EC.presence_of_all_elements_located(
                (By.CSS_SELECTOR, "mat-card.CourseCard .CardHeaderContainer b")
            )
        )
        total = len(titulos)
        logger.info("[%s] Sesión iniciada. Cursos detectados: %d", cfg.name, total)

        for i in range(total):
            titulos = wait.until(
                EC.presence_of_all_elements_located(
                    (By.CSS_SELECTOR, "mat-card.CourseCard .CardHeaderContainer b")
                )
            )
            if i >= len(titulos):
                break

            titulo_el = titulos[i]
            course_name = titulo_el.text.strip()
            if not course_name:
                continue

            driver.execute_script("arguments[0].scrollIntoView();", titulo_el)
            try:
                driver.execute_script("arguments[0].click();", titulo_el)
            except Exception:
                titulo_el.click()

            try:
                WebDriverWait(driver, 20).until(
                    EC.presence_of_element_located(
                        (
                            By.XPATH,
                            "//span[contains(text(),'Actividades') or contains(text(),'Contenido')]",
                        )
                    )
                )
                time.sleep(1.5)

                actividades_btn = WebDriverWait(driver, 12).until(
                    EC.element_to_be_clickable(
                        (By.XPATH, "//a[.//span[contains(text(),'Actividades')]]")
                    )
                )
                driver.execute_script("arguments[0].click();", actividades_btn)

                iframe = WebDriverWait(driver, 15).until(
                    EC.presence_of_element_located((By.TAG_NAME, "iframe"))
                )
                driver.switch_to.frame(iframe)

                # Esperar a que carguen las tarjetas de actividades
                WebDriverWait(driver, 10).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, "app-activity-card"))
                )

                if cfg.debug:
                    debug_file = cfg.base_dir / "debug.html"
                    debug_file.write_text(driver.page_source, encoding="utf-8")

                cards = driver.find_elements(By.CSS_SELECTOR, "app-activity-card")
                activities: list[Activity] = []
                for card in cards:
                    act = _extract_activity_from_card(card)
                    if act is not None:
                        activities.append(act)

                results[course_name] = activities

            except TimeoutException:
                # Puede ser módulo de actividades vacío/desactivado o lentitud temporal.
                # Devolvemos None para proteger el historial previo si ya existían tareas.
                logger.warning(
                    "[%s] %s: sin actividades visibles o tiempo de espera agotado (historial preservado).",
                    cfg.name,
                    course_name,
                )
                results[course_name] = None
            except Exception as exc:
                logger.error("[%s] Error procesando %s: %s", cfg.name, course_name, exc)
                results[course_name] = None
            finally:
                driver.switch_to.default_content()

            driver.get(DASHBOARD_URL)
            wait.until(
                EC.presence_of_all_elements_located(
                    (By.CSS_SELECTOR, "mat-card.CourseCard .CardHeaderContainer b")
                )
            )

    return results
