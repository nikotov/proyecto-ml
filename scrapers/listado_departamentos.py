#!/usr/bin/env python3
"""Extrae departamentos en venta a partir de listados de Plusvalía.

Basado en los selectores de scraper_casas.py. La descripción se procesa en
memoria para recuperar medidas y antigüedad. El CSV no guarda texto libre.
Las coordenadas (latitud/longitud) salen de la ficha de detalle y pueden ser
aproximadas si el anunciante ocultó la ubicación exacta.
Prompt de apoyo: adaptar el scraper de casas para departamentos en venta en
Cumbayá, Tumbaco y Puembo, añadir antigüedad y explicar cómo ejecutarlo.
"""

import argparse
import base64
import csv
import json
import os
import re
import sys
import time
import unicodedata
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from itertools import count
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

BASE = "https://www.plusvalia.com"
PROYECTO = Path(__file__).resolve().parents[1]
DATA = PROYECTO / "data"
ZONAS = {"cumbaya": "Cumbayá", "tumbaco": "Tumbaco", "puembo": "Puembo"}
LISTING = re.compile(r"^/propiedades/[^?#]+-(\d{5,})\.html$")
CARD_SELECTORS = (
    '[data-qa="posting PROPERTY"]',
    '[data-qa="posting DEVELOPMENT"]',
    '[data-to-posting]',
    '[data-qa^="posting"]',
)
PRICE_SELECTORS = ('[data-qa="POSTING_CARD_PRICE"]', '[class*="price" i]:not([class*="expense" i])')
NUM = r"\d+(?:[.,]\s*\d+)*"
M2 = r"\s*(?:m\s*[²2]|mts?\s*[²2]|metros cuadrados)(?![\w²])"
AREA_LABELS = {
    "area_total_m2": r"tot(?:al(?:es)?)?\.?(?!\w)",
    "area_construida_m2": r"(?:construcci[oó]n|construid[ao]s?|constr\.?)\b",
    "area_cubierta_m2": r"(?:cubiert[ao]s?|cub)(?!\w)",
    "area_terreno_m2": r"terreno\b",
}
CHALLENGE = re.compile(r"just a moment|un momento|access denied|acceso denegado|too many requests|verify you are human|verifica que eres|attention required", re.I)


@dataclass
class Departamento:
    id: str
    url: str
    zona_busqueda: str
    ubicacion: str
    precio_usd: float
    fecha_scraping: str
    tipo_inmueble: str = "Departamento"
    operacion: str = "venta"
    fuente: str = "Plusvalía"
    area_total_m2: float | None = None
    area_construida_m2: float | None = None
    area_cubierta_m2: float | None = None
    area_terreno_m2: float | None = None
    habitaciones: int | None = None
    banos: int | None = None
    parqueaderos: int | None = None
    antiguedad_anios: int | None = None
    antiguedad_fuente: str = ""
    latitud: float | None = None
    longitud: float | None = None


def text(value):
    return " ".join((value or "").split())


def normal(value):
    return "".join(c for c in unicodedata.normalize("NFD", text(value).lower())
                   if not unicodedata.combining(c))


def first_text(node, selectors):
    for selector in selectors:
        for element in node.select(selector):
            value = text(element.get_text(" "))
            if value:
                return value
    return ""


def number(value):
    value = re.sub(r"\s+", "", value)
    if "." in value and "," in value:
        decimal = "." if value.rfind(".") > value.rfind(",") else ","
        thousands = "," if decimal == "." else "."
        value = value.replace(thousands, "").replace(decimal, ".")
    elif "." in value or "," in value:
        separator = "." if "." in value else ","
        groups = value.split(separator)
        value = "".join(groups) if all(len(g) == 3 for g in groups[1:]) else value.replace(",", ".")
    try:
        return float(value)
    except ValueError:
        return None


def price_usd(value):
    if re.search(r"al[ií]cuota|expensas|arriendo|alquiler|cuota|entrada|reserva|mensual|desde|por m[²2]", value, re.I):
        return None
    matches = re.findall(r"(?:USD|US\$|\$)\s*(" + NUM + r")", value, re.I)
    if len(matches) != 1:
        return None
    return number(matches[0])


def areas(value, include_total=True):
    result = {}
    for field, label in AREA_LABELS.items():
        if field == "area_total_m2" and not include_total:
            continue
        # Evita leer el segundo número de rangos como una medida individual.
        prefix = r"(?<![\w.,])(" + NUM + r")" + M2 + r"\s*(?:de\s+)?" + label
        suffix = r"\b(?:[áa]rea|superficie)\s+(?:de\s+)?" + label + r"\s*[:=]?\s*(" + NUM + r")" + M2
        values = set()
        for pattern in (prefix, suffix):
            for match in re.finditer(pattern, value, re.I):
                before = value[max(0, match.start() - 32):match.start()]
                if re.search(r"\d\s*(?:[-–—]|a|y)\s*$", before, re.I):
                    continue
                area = number(match.group(1))
                if area is not None and area > 0:
                    values.add(area)
        if len(values) == 1:
            result[field] = values.pop()
    return result


def features(value):
    result = areas(value)
    labels = {"habitaciones": r"hab|dorm|cuartos?", "banos": r"bañ", "parqueaderos": r"estac|parq|garaj|cochera"}
    for field, label in labels.items():
        match = re.search(r"(?<![\d.,-])\b(\d+)\s*(?:" + label + r")", value, re.I)
        if match:
            result[field] = int(match.group(1))
    return result


def age(structured_parts, description, year):
    for part in structured_parts:
        label = normal(part).strip(" .:")
        match = re.fullmatch(r"(?:antiguedad\s*[: ]\s*)?(\d{1,3})\s+anos?(?: de antiguedad)?", label)
        if match and int(match[1]) <= 200:
            return int(match[1]), "ficha"
        if label in {"a estrenar", "estrenar", "por estrenar", "sin estrenar"}:
            return 0, "a_estrenar_ficha"
    description = normal(description)
    explicit = re.search(r"\bantiguedad\s*(?::|de)?\s*(\d{1,3})\s+anos?\b|\b(\d{1,3})\s+anos?\s+de\s+antiguedad\b", description)
    if explicit:
        years = int(explicit[1] or explicit[2])
        if years <= 200:
            return years, "descripcion_explicita"
    built = re.search(r"\b(?:ano de construccion\s*[:=]?|construid[oa]\s+en)\s*((?:18|19|20)\d{2})\b", description)
    if built and 0 <= year - int(built[1]) <= 200:
        return year - int(built[1]), "ano_construccion_aproximado"
    return None, ""


def now_ec():
    return datetime.now(ZoneInfo("America/Guayaquil"))


def property_url(href):
    parsed = urlsplit(urljoin(BASE, href or ""))
    if parsed.scheme != "https" or parsed.netloc != "www.plusvalia.com":
        return "", ""
    match = LISTING.fullmatch(parsed.path)
    return (BASE + parsed.path, match[1]) if match else ("", "")


def card_nodes(soup):
    for selector in CARD_SELECTORS:
        cards = soup.select(selector)
        if cards:
            return cards
    cards = []
    for link in soup.find_all("a", href=True):
        if property_url(link["href"])[1]:
            for parent in list(link.parents)[:6]:
                if parent.name in {"body", "html"} or not first_text(parent, PRICE_SELECTORS):
                    continue
                if first_text(parent, ('[data-qa="POSTING_CARD_FEATURES"]', '[class*="feature" i]')):
                    cards.append(parent)
                    break
    return cards


def parse_page(html, zone):
    soup = BeautifulSoup(html, "html.parser")
    cards = card_nodes(soup)
    listings = {}
    page_ids = set()
    for card in cards:
        url, listing_id = property_url(card.get("data-to-posting"))
        if not listing_id:
            for link in card.find_all("a", href=True):
                url, listing_id = property_url(link["href"])
                if listing_id:
                    break
        if listing_id:
            page_ids.add(listing_id)
        if ("DEVELOPMENT" in card.get("data-qa", "").upper()
                or card.select_one('[data-qa="posting DEVELOPMENT"]')):
            continue
        slug = urlsplit(url).path.split("/")[-1]
        label = first_text(card, ('[data-qa="POSTING_CARD_TITLE"]', '[class*="postingTitle" i]'))
        if not listing_id or slug.startswith("alcl") or not (re.match(r"veclap[a-z]*-", slug)
                                  or re.match(r"(?:venta\s+(?:de\s+)?)?(?:departamento|apartamento)\b", normal(label))):
            continue
        location = first_text(card, ('[data-qa="POSTING_CARD_LOCATION"]', '[class*="postingLocation" i]', '[class*="location" i]'))
        location_parts = {normal(part) for part in location.split(",")}
        if normal(zone) not in location_parts or any(normal(z) in location_parts for z in ZONAS.values() if z != zone):
            continue
        try:
            price = price_usd(first_text(card, PRICE_SELECTORS))
        except ValueError:
            continue
        if price is None or price <= 0:
            continue
        description = first_text(card, ('[data-qa="POSTING_CARD_DESCRIPTION"]', '[class*="description" i]'))
        characteristic = first_text(card, ('[data-qa="POSTING_CARD_FEATURES"]', '[class*="feature" i]'))
        # Guarda la parroquia reportada, evitando direcciones exactas y texto de contacto.
        timestamp = now_ec()
        item = Departamento(listing_id, url, zone, zone, price, timestamp.isoformat(timespec="seconds"))
        for field, value in (areas(description, include_total=False) | features(characteristic)).items():
            setattr(item, field, value)
        age_parts = [characteristic, first_text(card, ('[data-qa*="age" i]', '[data-qa*="antiguedad" i]'))]
        item.antiguedad_anios, item.antiguedad_fuente = age(age_parts, description, timestamp.year)
        listings.setdefault(listing_id, item)
    return len(cards), list(listings.values()), ",".join(sorted(page_ids))


def enrich(item, html):
    soup = BeautifulSoup(html, "html.parser")
    parts = [text(v.get_text(" ")) for v in soup.select('#section-icon-features-property li, [data-qa="POSTING_FEATURES"] li')]
    description = first_text(soup, ('#longDescription', '[data-qa="POSTING_DESCRIPTION"]', '#reactDescription'))
    for field, value in (areas(description, include_total=False) | features(" | ".join(parts))).items():
        setattr(item, field, value)
    years, source = age(parts, description, now_ec().year)
    if years is not None:
        item.antiguedad_anios, item.antiguedad_fuente = years, source
    lat, lon = coordinates(html, soup)
    if lat is not None:
        item.latitud, item.longitud = lat, lon


def coordinate(value):
    """Plusvalía publica algunas coordenadas en base64."""
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    try:
        return float(base64.b64decode(str(value), validate=True).decode())
    except (ValueError, UnicodeDecodeError):
        return None


def valid_coordinates(lat, lon):
    # Ecuador continental; descarta 0,0 y valores vacíos o corruptos.
    return (lat is not None and lon is not None
            and -5.1 <= lat <= 1.7 and -81.2 <= lon <= -75.1)


def coordinates(html, soup):
    lat = re.search(r"mapLatOf\s*=\s*[\"']([^\"']+)", html)
    lon = re.search(r"mapLngOf\s*=\s*[\"']([^\"']+)", html)
    if lat and lon:
        lat, lon = coordinate(lat[1]), coordinate(lon[1])
        if valid_coordinates(lat, lon):
            return round(lat, 6), round(lon, 6)
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        for item in data if isinstance(data, list) else [data]:
            geo = item.get("geo") if isinstance(item, dict) else None
            if isinstance(geo, dict):
                lat, lon = coordinate(geo.get("latitude")), coordinate(geo.get("longitude"))
                if valid_coordinates(lat, lon):
                    return round(lat, 6), round(lon, 6)
    return None, None


class StopRun(Exception):
    pass


class PageNotFound(StopRun):
    pass


class RobotsDisallowed(StopRun):
    pass


def robots_allows(robots, path_query):
    applies = False
    rules_opened = False
    matches = []
    for line in robots.splitlines():
        name, colon, value = line.split("#", 1)[0].partition(":")
        if not colon:
            continue
        name, value = name.strip().lower(), value.strip()
        if name == "user-agent":
            if rules_opened:
                applies = rules_opened = False
            applies = applies or value == "*"
        elif name in {"allow", "disallow"}:
            rules_opened = True
            if applies and value:
                body = value.removesuffix("$")
                pattern = re.escape(body).replace(r"\*", ".*")
                if re.match(pattern + ("$" if value.endswith("$") else ""), path_query):
                    matches.append((len(body.replace("*", "")), name == "allow"))
    return max(matches, default=(0, True))[1]


def permitted(url, robots):
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and parsed.netloc == "www.plusvalia.com"
            and (robots is None or robots_allows(robots, parsed.path + ("?" + parsed.query if parsed.query else ""))))


class Browser:
    def __init__(self, context, delay, *, pausa_cada=25, read_robots=True):
        self.page = context.new_page()
        self.delay = delay
        self.pausa_cada = pausa_cada
        self.solicitudes = 0
        self.last = None
        self.robots = None
        if read_robots:
            response = context.request.get(BASE + "/robots.txt", timeout=25000, max_redirects=0)
            if response.status != 200 or "user-agent:" not in response.text().lower():
                raise StopRun(f"No se pudo confirmar robots.txt (HTTP {response.status}).")
            self.robots = response.text()
        context.route("**/*", self.route)

    def route(self, route):
        request = route.request
        is_portal = urlsplit(request.url).netloc == "www.plusvalia.com"
        if (is_portal or request.resource_type == "document") and not permitted(request.url, self.robots):
            route.abort()
        else:
            route.continue_()

    def get(self, url):
        if not permitted(url, None):
            raise StopRun(f"URL fuera del dominio HTTPS del portal: {url}")
        if not permitted(url, self.robots):
            raise RobotsDisallowed(f"Ruta fuera del alcance permitido por robots.txt: {url}")
        if self.last is not None:
            delay = self.delay
            if self.solicitudes % self.pausa_cada == 0:
                delay = max(delay, 60)
                print("Pausa de al menos 60 segundos entre tandas de consultas.")
            time.sleep(max(0, delay - (time.monotonic() - self.last)))
        self.last = time.monotonic()
        self.solicitudes += 1
        response = self.page.goto(url, wait_until="domcontentloaded", timeout=25000)
        if response is None or response.status >= 400:
            status = response.status if response else "sin respuesta"
            failure = PageNotFound if status == 404 else StopRun
            raise failure(f"El portal devolvió {status} al abrir {url}. Se detuvo la ejecución.")
        if not permitted(self.page.url, self.robots):
            raise StopRun("El portal redirigió fuera de las rutas permitidas.")
        html = self.page.content()
        if (CHALLENGE.search(self.page.title()) or self.page.locator('#challenge-form, #px-captcha, iframe[src*="challenges.cloudflare.com"], iframe[src*="/recaptcha/"]').count()):
            raise StopRun("El portal solicitó una comprobación de acceso.")
        return html


def write_json(path, result):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def export(prefix, items):
    from openpyxl import Workbook

    headers = [field.name for field in fields(Departamento)]
    rows = [[getattr(item, name) for name in headers] for item in items]
    csv_path, excel_path = Path(str(prefix) + ".csv"), Path(str(prefix) + ".xlsx")
    csv_temp = csv_path.with_suffix(".csv.tmp")
    with csv_temp.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)
    csv_temp.replace(csv_path)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Departamentos"
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    excel_temp = excel_path.with_suffix(".xlsx.tmp")
    workbook.save(excel_temp)
    excel_temp.replace(excel_path)
    with_age = sum(item.antiguedad_anios is not None for item in items)
    with_coords = sum(item.latitud is not None for item in items)
    print(f"{len(items)} departamentos, {with_age} con antigüedad, {with_coords} con coordenadas: {csv_path} y {excel_path}")


def offline(folder, zones):
    if not folder.is_dir():
        raise StopRun(f"No existe la carpeta {folder}.")
    items = {}
    for slug in zones:
        files = sorted((folder / slug).glob("*.htm*"))
        for file in files:
            card_count, found, _ = parse_page(file.read_text(encoding="utf-8-sig"), ZONAS[slug])
            print(f"{file.name}: {card_count} fichas, {len(found)} aceptadas")
            for item in found:
                items.setdefault(item.id, item)
    if not items:
        raise StopRun("No se detectaron departamentos válidos en las subcarpetas por zona.")
    for listing_id, item in items.items():
        file = folder / "detalles" / f"{listing_id}.html"
        if file.is_file():
            enrich(item, file.read_text(encoding="utf-8-sig"))
    return list(items.values())


def launch(pw, navegador):
    """Opens the browser. Firefox runs at full speed with its window in the background
    (another workspace, covered or unfocused); see scrapers/listado_casas.py."""
    from scrapers.listado_casas import FIREFOX_SIN_THROTTLING, PAGINA_SIEMPRE_VISIBLE

    if navegador == "firefox":
        env = None
        if os.environ.get("WAYLAND_DISPLAY") and os.environ.get("DISPLAY"):
            env = {**os.environ, "MOZ_ENABLE_WAYLAND": "0", "GDK_BACKEND": "x11"}
        try:
            browser = pw.firefox.launch(headless=False, env=env, firefox_user_prefs=FIREFOX_SIN_THROTTLING)
        except Exception as error:
            if "Executable doesn't exist" in str(error):
                raise StopRun("Falta Firefox de Playwright. Instálalo con:  python -m playwright install firefox")
            raise
    else:
        browser = pw.chromium.launch(channel="chrome", headless=False, args=[
            "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding"])
    context = browser.new_context(locale="es-EC", timezone_id="America/Guayaquil")
    context.add_init_script(PAGINA_SIEMPRE_VISIBLE)
    return browser, context


def online(args, state_path, state):
    from playwright.sync_api import Error, sync_playwright

    with sync_playwright() as pw:
        browser, context = launch(pw, args.navegador)
        try:
            nav = Browser(context, args.pausa, pausa_cada=args.pausa_cada,
                          read_robots=not args.sin_robots)
            visited = set(state["paginas"])
            fingerprints = state.setdefault("huellas_paginas", {})
            for slug in (() if args.solo_detalles else args.zonas):
                zone = ZONAS[slug]
                zone_url = f"{BASE}/venta/departamentos/pichincha/quito/{slug}"
                seen = set(fingerprints.get(zone_url, []))
                pages = count(1) if args.max_paginas is None else range(1, args.max_paginas + 1)
                for page in pages:
                    url = zone_url if page == 1 else f"{zone_url}?page={page}"
                    if url in visited:
                        continue
                    try:
                        html = nav.get(url)
                    except RobotsDisallowed as error:
                        print(error)
                        break
                    except PageNotFound:
                        if page == 1:
                            raise
                        print(f"{zone} página {page}: el portal indica que esta página no existe.")
                        break
                    card_count, listings, fingerprint = parse_page(html, zone)
                    if card_count == 0 or not fingerprint:
                        print(f"{zone} página {page}: no se reconocieron fichas con identificador.")
                        break
                    if fingerprint in seen:
                        print(f"{zone} página {page}: el portal repitió un listado anterior.")
                        break
                    for item in listings:
                        state["datos"].setdefault(item.id, asdict(item))
                    seen.add(fingerprint)
                    fingerprints.setdefault(zone_url, []).append(fingerprint)
                    visited.add(url)
                    state["paginas"].append(url)
                    write_json(state_path, state)
                    print(f"{zone} página {page}: {card_count} fichas, {len(listings)} aceptadas.")
            if args.detalles or args.solo_detalles:
                # Fichas visitadas antes de existir latitud/longitud se revisan una vez más.
                checked = state.setdefault("coordenadas_revisadas", [])
                done = set(state["detalles"]) & set(checked)
                selected = {ZONAS[slug] for slug in args.zonas}
                pending = [Departamento(**data) for key, data in state["datos"].items()
                           if key not in done and data["zona_busqueda"] in selected]
                pending = pending[:args.max_detalles]
                print(f"Fichas de detalle pendientes en esta ejecución: {len(pending)}.")
                for index, item in enumerate(pending, start=1):
                    try:
                        html = nav.get(item.url)
                    except RobotsDisallowed as error:
                        print(error)
                        continue
                    except PageNotFound:
                        print(f"Ficha {item.id}: el portal indica que ya no está disponible.")
                        if item.id in state["detalles"] and item.id not in checked:
                            checked.append(item.id)
                            write_json(state_path, state)
                        continue
                    enrich(item, html)
                    state["datos"][item.id] = asdict(item)
                    if item.id not in state["detalles"]:
                        state["detalles"].append(item.id)
                    if item.id not in checked:
                        checked.append(item.id)
                    write_json(state_path, state)
                    years = item.antiguedad_anios
                    age_message = "sin antigüedad detectada" if years is None else f"{years} años"
                    coords_message = "sin coordenadas" if item.latitud is None else f"{item.latitud}, {item.longitud}"
                    print(f"Ficha {index}/{len(pending)} ({item.id}): {age_message}; {coords_message}.")
        except Error as error:
            raise StopRun(str(error).splitlines()[0]) from error
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description="Departamentos en venta de Cumbayá, Tumbaco y Puembo")
    parser.add_argument("--zonas", nargs="+", choices=ZONAS, default=list(ZONAS))
    parser.add_argument("--max-paginas", type=int, help="Limitar páginas por zona en una prueba")
    parser.add_argument("--detalles", action="store_true", help="Consultar fichas individuales para completar antigüedad y áreas")
    parser.add_argument("--solo-detalles", action="store_true", help="Consultar únicamente las fichas pendientes del progreso guardado")
    parser.add_argument("--max-detalles", type=int, help="Limitar fichas pendientes en una ejecución")
    parser.add_argument("--pausa", type=float, default=5.0, help="Segundos mínimos entre páginas")
    parser.add_argument("--pausa-cada", type=int, default=25, help="Consultas entre pausas de al menos 60 segundos")
    parser.add_argument("--salida", type=Path, default=DATA / "interim" / "departamentos_listado",
                        help="Prefijo de los archivos .csv y .xlsx de salida")
    parser.add_argument("--progreso", type=Path, default=DATA / "raw" / "departamentos_listado_progreso.json")
    parser.add_argument("--navegador", default="firefox", choices=["firefox", "chrome"],
                        help="Navegador (por defecto firefox; chrome usa el Google Chrome instalado)")
    parser.add_argument("--desde-html", type=Path, help="Carpeta de HTML autorizado con una subcarpeta por zona")
    parser.add_argument("--sin-robots", action="store_true", help="Omitir la lectura de robots.txt")
    args = parser.parse_args()
    if args.pausa < 5:
        parser.error("Usa --pausa de al menos 5 segundos.")
    if args.pausa_cada < 1:
        parser.error("Usa --pausa-cada de al menos 1.")
    if any(limit is not None and limit < 1 for limit in (args.max_paginas, args.max_detalles)):
        parser.error("Usa límites de al menos 1 para --max-paginas y --max-detalles.")
    args.salida.parent.mkdir(parents=True, exist_ok=True)
    try:
        if args.desde_html:
            export(args.salida, offline(args.desde_html, args.zonas))
            return 0
        state_path = args.progreso
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {"paginas": [], "detalles": [], "datos": {}}
        if args.solo_detalles and not state["datos"]:
            raise StopRun(f"No hay anuncios guardados en {state_path}.")
        try:
            online(args, state_path, state)
        finally:
            if state["datos"]:
                export(args.salida, [Departamento(**item) for item in state["datos"].values()])
            else:
                print("Sin departamentos aceptados. No se generaron archivos.")
    except (StopRun, KeyboardInterrupt) as error:
        print(f"Ejecución detenida: {error or 'interrumpida por el usuario'}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
