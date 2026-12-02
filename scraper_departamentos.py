#!/usr/bin/env python3
"""Extrae departamentos en venta a partir de listados de Plusvalía.

Conserva la ubicación publicada y los datos comerciales de las fichas
para el análisis de departamentos en Cumbayá, Tumbaco y Puembo.
"""

import argparse
import base64
import binascii
import csv
import json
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
ZONAS = {"cumbaya": "Cumbayá", "tumbaco": "Tumbaco", "puembo": "Puembo"}
LISTING = re.compile(r"^/propiedades/[^?#]+-(\d{5,})\.html$")
CARD_SELECTORS = (
    '[data-qa="posting PROPERTY"]',
    '[data-qa="posting DEVELOPMENT"]',
    '[data-to-posting]',
    '[data-qa^="posting"]',
)
PRICE_SELECTORS = ('[data-qa="POSTING_CARD_PRICE"]', '[class*="price" i]:not([class*="expense" i])')
CARD_ADDRESS = ('[data-qa="POSTING_CARD_ADDRESS"]', '[class*="postingAddress" i]')
DETAIL_ADDRESS = ('[itemprop="streetAddress"]', '#section-location-property h4',
                  '[data-qa="POSTING_ADDRESS"]', '#map-address', '[class*="postingAddress" i]')
EXPENSE_SELECTORS = ('[data-qa="expensas"]', '[data-qa="POSTING_CARD_EXPENSES"]',
                     '[data-qa="POSTING_EXPENSES"]', '[class*="price-expenses" i]')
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
    direccion: str = ""
    titulo: str = ""
    precio_texto: str = ""
    alicuota_usd: float | None = None
    precio_m2_usd: float | None = None
    caracteristicas: str = ""
    descripcion: str = ""
    anunciante: str = ""
    imagen: str = ""
    latitud: float | None = None
    longitud: float | None = None
    medios_banos: int | None = None
    piso: int | None = None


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


def expenses(node):
    amount = first_text(node, EXPENSE_SELECTORS)
    if not amount:
        return None
    matches = re.findall(r"(?:USD|US\$|\$)\s*(" + NUM + r")", amount, re.I)
    if len(matches) == 1:
        return number(matches[0])
    match = re.fullmatch(r"(?:" + NUM + r")", amount)
    return number(match[0]) if match else None


def coordinate(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        if isinstance(value, str):
            try:
                return float(base64.b64decode(value, validate=True))
            except (ValueError, binascii.Error):
                pass
    return None


def listing_metadata(item):
    if not isinstance(item, dict):
        return
    kinds = item.get("@type", [])
    if isinstance(kinds, str):
        kinds = [kinds]
    if isinstance(kinds, list) and any(kind in kinds for kind in
            ("Apartment", "Residence", "SingleFamilyResidence", "Place", "RealEstateListing", "Product", "Offer")):
        yield item
    for key in ("@graph", "mainEntity", "itemOffered", "about"):
        children = item.get(key, [])
        for child in children if isinstance(children, list) else [children]:
            yield from listing_metadata(child)


def set_price_per_area(item):
    area = item.area_cubierta_m2 or item.area_construida_m2 or item.area_total_m2
    if area and area > 0:
        item.precio_m2_usd = round(item.precio_usd / area, 2)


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
    labels = {"habitaciones": r"hab|dorm|cuartos?", "banos": r"bañ", "parqueaderos": r"estac|parq|garaj|cochera",
              "medios_banos": r"medios?\s+baños?|baños?\s+social(?:es)?"}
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
        price_text = first_text(card, PRICE_SELECTORS)
        try:
            price = price_usd(price_text)
        except ValueError:
            continue
        if price is None or price <= 0:
            continue
        description = first_text(card, ('[data-qa="POSTING_CARD_DESCRIPTION"]', '[class*="description" i]'))
        characteristic = first_text(card, ('[data-qa="POSTING_CARD_FEATURES"]', '[class*="feature" i]'))
        timestamp = now_ec()
        item = Departamento(listing_id, url, zone, location, price, timestamp.isoformat(timespec="seconds"),
                            direccion=first_text(card, CARD_ADDRESS), titulo=label,
                            precio_texto=price_text, alicuota_usd=expenses(card),
                            caracteristicas=characteristic, descripcion=description)
        publisher = card.select_one('[data-qa="POSTING_CARD_PUBLISHER"] img, [class*="publisher" i] img')
        photo = card.select_one("img[src^='https:'][src*='naventcdn'], img[data-src*='naventcdn']")
        if publisher:
            item.anunciante = publisher.get("alt", "")
        if photo:
            item.imagen = photo.get("data-src") or photo.get("src", "")
        for field, value in (areas(description, include_total=False) | features(characteristic)).items():
            setattr(item, field, value)
        age_parts = [characteristic, first_text(card, ('[data-qa*="age" i]', '[data-qa*="antiguedad" i]'))]
        item.antiguedad_anios, item.antiguedad_fuente = age(age_parts, description, timestamp.year)
        set_price_per_area(item)
        listings.setdefault(listing_id, item)
    return len(cards), list(listings.values()), ",".join(sorted(page_ids))


def enrich(item, html):
    soup = BeautifulSoup(html, "html.parser")
    parts = [text(v.get_text(" ")) for v in soup.select('#section-icon-features-property li, [data-qa="POSTING_FEATURES"] li')]
    description = first_text(soup, ('#longDescription', '[data-qa="POSTING_DESCRIPTION"]', '#reactDescription'))
    address = first_text(soup, DETAIL_ADDRESS)
    lat = re.search(r"""\bmapLatOf\s*=\s*["']([^"']+)""", html)
    lon = re.search(r"""\bmapLngOf\s*=\s*["']([^"']+)""", html)
    latitude = coordinate(lat[1]) if lat else None
    longitude = coordinate(lon[1]) if lon else None
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or "")
        except ValueError:
            continue
        for root in data if isinstance(data, list) else [data]:
            for entry in listing_metadata(root):
                location = entry.get("address")
                if isinstance(location, dict) and isinstance(location.get("streetAddress"), str):
                    address = address or text(location["streetAddress"])
                if isinstance(entry.get("description"), str):
                    description = description or text(entry["description"])
                geo = entry.get("geo")
                if (latitude is None or longitude is None) and isinstance(geo, dict):
                    latitude = coordinate(geo.get("latitude"))
                    longitude = coordinate(geo.get("longitude"))
    if (latitude is not None and longitude is not None and
            -90 <= latitude <= 90 and -180 <= longitude <= 180 and (latitude, longitude) != (0, 0)):
        item.latitud, item.longitud = latitude, longitude
    item.direccion = address or item.direccion
    item.descripcion = description or item.descripcion
    item.titulo = first_text(soup, ('#section-description-property h1', '[data-qa="POSTING_TITLE"]', 'h1')) or item.titulo
    item.precio_texto = item.precio_texto or first_text(soup, ('[data-qa="POSTING_PRICE"]', '#price-value', '[class*="price-value" i]'))
    fee = expenses(soup)
    if fee is not None:
        item.alicuota_usd = fee
    publisher = soup.select_one('[data-qa="POSTING_PUBLISHER"] img[alt], [class*="publisher" i] img[alt]')
    if publisher and publisher.get("alt"):
        item.anunciante = publisher["alt"]
    photo = soup.select_one('meta[property="og:image"][content]')
    if photo:
        item.imagen = photo["content"] or item.imagen
    characteristic = " | ".join(filter(None, parts))
    item.caracteristicas = characteristic or item.caracteristicas
    for field, value in (areas(description, include_total=False) | features(characteristic)).items():
        setattr(item, field, value)
    floor = re.search(r"\b(?:piso|nivel)\s*[:#]?\s*(\d{1,2})\b", normal(characteristic))
    if floor is None:
        floor = re.search(r"\b(?:ubicad[oa]|departamento)\s+en\s+(?:el\s+)?piso\s*(\d{1,2})\b",
                          normal(description))
    if floor:
        item.piso = int(floor[1])
    elif any(normal(part) == "planta baja" for part in parts):
        item.piso = 0
    years, source = age(parts, description, now_ec().year)
    if years is not None:
        item.antiguedad_anios, item.antiguedad_fuente = years, source
    set_price_per_area(item)


class StopRun(Exception):
    pass


class PageNotFound(StopRun):
    pass


class PageGone(PageNotFound):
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
            failure = {404: PageNotFound, 410: PageGone}.get(status, StopRun)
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
        for row in rows:
            writer.writerow([
                "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value
                for value in row
            ])
    csv_temp.replace(csv_path)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Departamentos"
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    excel_temp = excel_path.with_suffix(".xlsx.tmp")
    workbook.save(excel_temp)
    excel_temp.replace(excel_path)
    with_age = sum(item.antiguedad_anios is not None for item in items)
    with_address = sum(bool(item.direccion) for item in items)
    print(f"{len(items)} departamentos, {with_age} con antigüedad y {with_address} con dirección: {csv_path} y {excel_path}")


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


def online(args, state_path, state):
    from playwright.sync_api import Error, sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=False)
        try:
            nav = Browser(browser.new_context(locale="es-EC"), args.pausa, pausa_cada=args.pausa_cada,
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
                done = set(state["detalles"])
                expanded_ids = state.setdefault("detalles_ampliados", [])
                expanded = set(expanded_ids)
                removed_ids = state.setdefault("detalles_retirados", [])
                removed = set(removed_ids)
                selected = {ZONAS[slug] for slug in args.zonas}
                pending = [Departamento(**data) for key, data in state["datos"].items()
                           if key not in expanded and key not in removed and data["zona_busqueda"] in selected]
                pending = pending[:args.max_detalles]
                print(f"Fichas de detalle pendientes en esta ejecución: {len(pending)}.")
                for index, item in enumerate(pending, start=1):
                    try:
                        html = nav.get(item.url)
                    except RobotsDisallowed as error:
                        print(error)
                        continue
                    except PageGone:
                        removed_ids.append(item.id)
                        write_json(state_path, state)
                        print(f"Ficha {index}/{len(pending)} ({item.id}): retirada del portal (HTTP 410).")
                        continue
                    except PageNotFound:
                        print(f"Ficha {item.id}: el portal indica que ya no está disponible.")
                        continue
                    enrich(item, html)
                    state["datos"][item.id] = asdict(item)
                    if item.id not in done:
                        state["detalles"].append(item.id)
                        done.add(item.id)
                    expanded_ids.append(item.id)
                    write_json(state_path, state)
                    years = item.antiguedad_anios
                    age_message = "sin antigüedad detectada" if years is None else f"{years} años"
                    print(f"Ficha {index}/{len(pending)} ({item.id}): {age_message}.")
        except Error as error:
            raise StopRun(str(error).splitlines()[0]) from error
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description="Departamentos en venta de Cumbayá, Tumbaco y Puembo")
    parser.add_argument("--zonas", nargs="+", choices=ZONAS, default=list(ZONAS))
    parser.add_argument("--max-paginas", type=int, help="Limitar páginas por zona en una prueba")
    parser.add_argument("--detalles", action="store_true", help="Consultar fichas para completar ubicación, características y antigüedad")
    parser.add_argument("--solo-detalles", action="store_true", help="Consultar únicamente las fichas pendientes del progreso guardado")
    parser.add_argument("--max-detalles", type=int, help="Limitar fichas pendientes en una ejecución")
    parser.add_argument("--pausa", type=float, default=5.0, help="Segundos mínimos entre páginas")
    parser.add_argument("--pausa-cada", type=int, default=25, help="Consultas entre pausas de al menos 60 segundos")
    parser.add_argument("--salida", type=Path, default=Path("departamentos_plusvalia"))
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
        state_path = Path(str(args.salida) + "_progreso.json")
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
