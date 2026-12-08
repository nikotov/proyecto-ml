#!/usr/bin/env python3
"""
Scraper de casas en Cumbayá, Tumbaco y Puembo (Quito, Ecuador) — fuente: Plusvalia.com

Uses a real browser because Plusvalia sits behind Cloudflare, which blocks plain
`requests`. Default: your installed Google Chrome (or Playwright's Chromium).
With --navegador firefox: Playwright's Firefox build.
Results are written to CSV and Excel.

Responsible extraction
----------------------
* Low request rate: random 3-7 s between pages and a 1-2.5 min break every 25 pages.
* No evasion: the browser does not hide that it is automated, uses no proxies and
  never solves or bypasses a CAPTCHA. On HTTP 403/429/503 or a verification page
  the run stops at once and saves its progress.
* Request budget per run (--max-solicitudes) and automatic resume: progress is
  saved after every page, so re-running the same command continues where it stopped.
* Only public listing data is kept; the advertiser's name is not collected.
* --ligero skips images and fonts to cut traffic.

Examples
--------
    python -m scrapers.listado_casas                          # houses for sale, 3 zones
    python -m scrapers.listado_casas --operacion ambos        # sale + rent, visit each listing
    python -m scrapers.listado_casas --zonas cumbaya --max-paginas 3  # quick test
    python -m scrapers.listado_casas --urls "https://www.plusvalia.com/<your-filtered-search>"
    python -m scrapers.listado_casas --desde-html paginas_guardadas/  # parse pages saved by hand
    python -m scrapers.listado_casas --desde-cero             # ignore saved progress

Be polite: keep the delays, scrape only what the project needs, and check
plusvalia.com/robots.txt and the site's terms before running at scale.
"""

# Prompt IA (Claude Code), modificaciones de este archivo:
#   "The scrapper only got like 80 results" (corregir la paginación: ?page=N)
#   "It only works when I have the browser focused / in the same workspace" (Firefox en segundo plano)
#   "Fix the scrapers" y "No evadan bloqueos... no recolecten datos personales" (quitar código
#     anti-detección, detenerse ante bloqueos, robots.txt, no guardar anunciante ni descripción)
from __future__ import annotations

import argparse
import base64
import json
import os
import random
import re
import sys
import time
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from scrapers.fichas.domain.texto import quitar_contactos
from scrapers.robots import RobotsNoDisponible, leer_robots, permitted

BASE = "https://www.plusvalia.com"
# Project folders (this file lives in <project>/scrapers/)
PROYECTO = Path(__file__).resolve().parents[1]
DATA = PROYECTO / "data"

# Label -> URL slug used by Plusvalia ("casas-en-venta-en-<slug>.html")
ZONAS = {
    "cumbaya": "Cumbayá",
    "tumbaco": "Tumbaco",
    "puembo": "Puembo",
}
OPERACIONES = ("venta", "alquiler")
# No hard-coded User-Agent on purpose: a fake UA that doesn't match the real browser
# (version, OS, client hints) is one of the easiest bot signals to detect.

# Plusvalia belongs to the Navent group (Zonaprop, Adondevivir, Inmuebles24); their
# listing cards share these data-qa attributes. Several fallbacks are tried in order.
CARD_SELECTORS = [
    '[data-qa="posting PROPERTY"]',
    '[data-qa="posting DEVELOPMENT"]',
    "div[data-to-posting]",
    '[data-qa^="posting"]',
]
LISTING_LINK_RE = re.compile(r"/propiedades/[^\"'\s?#]+?-(\d{5,})\.html")


# --------------------------------------------------------------------------- data


@dataclass
class Casa:
    id: str = ""
    url: str = ""
    zona_busqueda: str = ""
    operacion: str = ""
    titulo: str = ""
    precio_texto: str = ""
    precio_usd: float | None = None
    alicuota_usd: float | None = None
    ubicacion: str = ""
    direccion: str = ""
    area_total_m2: float | None = None
    area_construida_m2: float | None = None
    habitaciones: int | None = None
    banos: int | None = None
    parqueaderos: int | None = None
    precio_m2_usd: float | None = None
    caracteristicas: str = ""
    descripcion: str = ""
    imagen: str = ""
    latitud: float | None = None
    longitud: float | None = None
    fecha_scraping: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M"))


# ------------------------------------------------------------------- text helpers


def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_number(text: str | None) -> float | None:
    """'USD 350.000' -> 350000 ; '1.250,5 m²' -> 1250.5 ; '120,5' -> 120.5"""
    if not text:
        return None
    m = re.search(r"\d[\d.,]*", text)
    if not m:
        return None
    s = m.group(0).rstrip(".,")
    if "." in s and "," in s:
        dec = "." if s.rfind(".") > s.rfind(",") else ","
        thou = "," if dec == "." else "."
        s = s.replace(thou, "").replace(dec, ".")
    elif "." in s or "," in s:
        sep = "." if "." in s else ","
        parts = s.split(sep)
        # every group after the first has 3 digits -> thousands separator
        if len(parts) > 1 and all(len(p) == 3 for p in parts[1:]):
            s = "".join(parts)
        else:
            s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def parse_money(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"(?:USD|US\$|U\$S|\$)\s*([\d.,]+)", text, re.I)
    return parse_number(m.group(1)) if m else parse_number(text)


def _int(m: re.Match | None) -> int | None:
    return int(m.group(1)) if m else None


def parse_features(text: str) -> dict:
    """Pull areas, bedrooms, bathrooms and parking out of free text."""
    t = text.lower()
    out: dict = {}
    area_rx = r"([\d.,]+)\s*m(?:²|2|ts2?|etros cuadrados)"
    tot = re.search(area_rx + r"\s*(?:tot|terreno|de terreno|lote)", t)
    cub = re.search(area_rx + r"\s*(?:cub|const|constr|útil|util|de construcción)", t)
    if tot:
        out["area_total_m2"] = parse_number(tot.group(1))
    if cub:
        out["area_construida_m2"] = parse_number(cub.group(1))
    if not tot and not cub:
        any_area = re.search(area_rx, t)
        if any_area:
            out["area_total_m2"] = parse_number(any_area.group(1))
    out["habitaciones"] = _int(re.search(r"(\d+)\s*(?:hab|dorm|recámara|recamara|cuarto)", t))
    out["banos"] = _int(re.search(r"(\d+)\s*bañ", t))
    out["parqueaderos"] = _int(re.search(r"(\d+)\s*(?:estac|parq|garaj|cochera)", t))
    return {k: v for k, v in out.items() if v is not None}


def listing_id_from_url(url: str) -> str:
    m = LISTING_LINK_RE.search(url or "")
    return m.group(1) if m else ""


# ---------------------------------------------------------------- page parsing


def _first_text(node, selectors: list[str]) -> str:
    for sel in selectors:
        el = node.select_one(sel)
        if el and clean(el.get_text(" ")):
            return clean(el.get_text(" "))
    return ""


def parse_card(card, zona: str, operacion: str) -> Casa | None:
    href = card.get("data-to-posting") or ""
    if not href:
        a = card.find("a", href=LISTING_LINK_RE)
        href = a["href"] if a else ""
    url = urljoin(BASE, href) if href else ""
    cid = card.get("data-id") or listing_id_from_url(url)
    if not url and not cid:
        return None

    full_text = clean(card.get_text(" "))
    precio_txt = _first_text(card, ['[data-qa="POSTING_CARD_PRICE"]', '[class*="price" i]'])
    if not precio_txt:
        m = re.search(r"(?:USD|US\$|\$)\s*[\d.,]+", full_text)
        precio_txt = m.group(0) if m else ""
    expensas_txt = _first_text(card, ['[data-qa="expensas"]', '[data-qa="POSTING_CARD_EXPENSES"]'])
    features_txt = _first_text(card, ['[data-qa="POSTING_CARD_FEATURES"]', '[class*="feature" i]'])
    ubicacion = _first_text(card, ['[data-qa="POSTING_CARD_LOCATION"]', '[class*="location" i]'])
    direccion = _first_text(card, ['[class*="postingAddress" i]', '[class*="address" i]'])
    descripcion = _first_text(card, ['[data-qa="POSTING_CARD_DESCRIPTION"]', '[class*="description" i]'])
    # The card's first heading is the price; take the first title-like text that isn't one.
    titulo = next((t for t in (clean(el.get_text(" ")) for el in card.select(
        '[data-qa="POSTING_CARD_TITLE"], [class*="postingTitle" i], h2, h3, [class*="title" i]'))
        if t and not re.match(r"(?:USD|US\$|\$)\s*[\d.,]", t)), "") or quitar_contactos(descripcion)[:120]

    # The advertiser's name is not collected: it is often a person's name (personal data).
    img = card.select_one("img[src*='http'], img[data-src]")

    casa = Casa(
        id=str(cid),
        url=url,
        zona_busqueda=zona,
        operacion=operacion,
        titulo=titulo,
        precio_texto=precio_txt,
        precio_usd=parse_money(precio_txt),
        alicuota_usd=parse_money(expensas_txt),
        ubicacion=ubicacion,
        direccion=direccion,
        caracteristicas=features_txt,
        # free text is not kept (it can hold names and phone numbers); its numbers are
        # read by parse_features below
        descripcion="",
        imagen=(img.get("src") or img.get("data-src") or "") if img else "",
    )
    for k, v in parse_features(features_txt or full_text).items():
        setattr(casa, k, v)
    return casa


def _fallback_cards(soup):
    """If the data-qa markup changed, find listing links and use their nearest
    ancestor that looks like a card (contains a price)."""
    seen, cards = set(), []
    for a in soup.find_all("a", href=LISTING_LINK_RE):
        lid = listing_id_from_url(a["href"])
        if lid in seen:
            continue
        node = a
        for _ in range(8):
            if node.parent is None:
                break
            node = node.parent
            txt = node.get_text(" ")
            if re.search(r"(?:USD|\$)\s*\d", txt) and len(txt) < 3000:
                break
        seen.add(lid)
        cards.append(node)
    return cards


def parse_listing_page(html: str, zona: str, operacion: str) -> list[Casa]:
    soup = BeautifulSoup(html, "html.parser")
    cards = []
    for sel in CARD_SELECTORS:
        cards = soup.select(sel)
        if cards:
            break
    if not cards:
        cards = _fallback_cards(soup)
    casas = [c for c in (parse_card(card, zona, operacion) for card in cards) if c]
    # drop duplicates within the page (nested matches)
    unique = {}
    for c in casas:
        unique.setdefault(c.id or c.url, c)
    return list(unique.values())


def _maybe_b64_float(value: str) -> float | None:
    try:
        return float(value)
    except ValueError:
        pass
    try:
        return float(base64.b64decode(value).decode())
    except Exception:
        return None


def parse_detail_page(html: str) -> dict:
    """Extra fields from a single listing page: coordinates, full description, features."""
    soup = BeautifulSoup(html, "html.parser")
    out: dict = {}

    lat = re.search(r"mapLatOf\s*=\s*[\"']([^\"']+)", html)
    lon = re.search(r"mapLngOf\s*=\s*[\"']([^\"']+)", html)
    if lat and lon:
        out["latitud"], out["longitud"] = _maybe_b64_float(lat.group(1)), _maybe_b64_float(lon.group(1))

    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        for item in data if isinstance(data, list) else [data]:
            if not isinstance(item, dict):
                continue
            geo = item.get("geo") or {}
            if geo and "latitud" not in out:
                out["latitud"] = parse_number(str(geo.get("latitude")))
                out["longitud"] = parse_number(str(geo.get("longitude")))
    # The free-text description is not kept: it can hold names and phone numbers.
    feats = soup.select("#section-icon-features-property li, [id*='features' i] li")
    if feats:
        feat_txt = " | ".join(clean(li.get_text(" ")) for li in feats)
        out["caracteristicas"] = feat_txt
        out.update(parse_features(feat_txt))
    return {k: v for k, v in out.items() if v not in (None, "")}


# ------------------------------------------------- blocks and request pacing

# Page titles shown by Cloudflare / WAF block and challenge pages
CHALLENGE_TITLES = (
    "just a moment", "un momento", "attention required", "verify you are human",
    "verifica que eres", "access denied", "acceso denegado", "too many requests",
)


# Browsers slow down windows that are unfocused, hidden or on another workspace
# (timers throttled, rendering paused), and Plusvalia's page waits on those before
# showing results. These let the scraper run at full speed in the background.
FIREFOX_SIN_THROTTLING = {
    "dom.min_background_timeout_value": 4,
    "dom.min_background_timeout_value_without_budget_throttling": 4,
    "dom.timeout.enable_budget_timer_throttling": False,
    "dom.suspend_inactive.enabled": False,
    "layout.throttled_frame_rate": 60,
    # On Wayland, a window on a hidden workspace gets no frame callbacks from the
    # compositor and Firefox stops rendering; use Firefox's own timer instead.
    "widget.wayland.vsync.enabled": False,
}
# Make the page always see itself as visible and focused.
PAGINA_SIEMPRE_VISIBLE = """
try {
  Object.defineProperty(Document.prototype, 'hidden', {get: () => false, configurable: true});
  Object.defineProperty(Document.prototype, 'visibilityState', {get: () => 'visible', configurable: true});
  Document.prototype.hasFocus = function () { return true; };
  for (const t of ['visibilitychange', 'blur']) {
    window.addEventListener(t, e => e.stopImmediatePropagation(), true);
    document.addEventListener(t, e => e.stopImmediatePropagation(), true);
  }
} catch (e) {}
"""


class Bloqueado(Exception):
    """The site answered with a block, a rate limit or an unsolved challenge."""


class LimiteAlcanzado(Exception):
    """The per-run request budget is used up."""


class Ritmo:
    """Request pacing: random delays and periodic long breaks."""

    def __init__(self, delay=(3.0, 7.0), pausa_cada=25, pausa_larga=(60.0, 150.0), max_solicitudes=500):
        self.delay, self.pausa_cada, self.pausa_larga = delay, pausa_cada, pausa_larga
        self.max_solicitudes = max_solicitudes
        self.solicitudes = 0

    def antes_de_solicitud(self):
        if self.max_solicitudes and self.solicitudes >= self.max_solicitudes:
            raise LimiteAlcanzado(f"Límite de {self.max_solicitudes} solicitudes por ejecución alcanzado.")
        if self.solicitudes:
            if self.pausa_cada and self.solicitudes % self.pausa_cada == 0:
                t = random.uniform(*self.pausa_larga)
                print(f"  … pausa larga de {t:.0f} s para no saturar el sitio")
            else:
                t = random.uniform(*self.delay)
            time.sleep(t)
        self.solicitudes += 1


class Navegador:
    """Playwright browser with a persistent profile (cookies survive between runs)."""

    def __init__(self, headless=False, perfil: Path | None = None,
                 ligero=False, navegador: str = "chrome"):
        from playwright.sync_api import sync_playwright  # imported lazily

        self.headless = headless
        self.navegador = navegador
        # Chrome and Firefox profiles are not compatible, so each gets its own folder
        perfil = perfil or PROYECTO / f".perfil_{navegador}"
        # Cloudflare's automatic "checking your browser" page clears by itself in a few
        # seconds; anything still there after this is a block and the run stops.
        self.espera_desafio = 20
        self._pw = sync_playwright().start()
        opts = dict(
            headless=headless,
            locale="es-EC",
            timezone_id="America/Guayaquil",
            viewport={"width": 1366, "height": 800},
        )
        if navegador == "firefox":
            # Playwright drives its own Firefox build (installed with
            # `python -m playwright install firefox`), not the Firefox on your PC.
            # On a Wayland desktop, run Firefox through XWayland (X11): it then keeps
            # rendering when its window is on another workspace or covered.
            if os.environ.get("WAYLAND_DISPLAY") and os.environ.get("DISPLAY"):
                opts["env"] = {**os.environ, "MOZ_ENABLE_WAYLAND": "0", "GDK_BACKEND": "x11"}
            try:
                self.ctx = self._pw.firefox.launch_persistent_context(
                    str(perfil),
                    firefox_user_prefs=FIREFOX_SIN_THROTTLING,
                    **opts,
                )
            except Exception as e:
                self._pw.stop()
                if "Executable doesn't exist" in str(e):
                    sys.exit("Falta Firefox de Playwright. Instálalo con:  python -m playwright install firefox")
                raise
        else:
            opts["args"] = [# keep working at full speed when the window is in the background
                            "--disable-background-timer-throttling",
                            "--disable-backgrounding-occluded-windows",
                            "--disable-renderer-backgrounding"]
            try:  # the installed Google Chrome, else Playwright's Chromium
                self.ctx = self._pw.chromium.launch_persistent_context(str(perfil), channel="chrome", **opts)
            except Exception:
                self.ctx = self._pw.chromium.launch_persistent_context(str(perfil), **opts)
        self.ctx.add_init_script(PAGINA_SIEMPRE_VISIBLE)
        if ligero:  # fewer requests and less bandwidth per page
            self.ctx.route("**/*", lambda r: r.abort()
                           if r.request.resource_type in ("image", "media", "font") else r.continue_())
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        # robots.txt is read once per run; without it the run does not start
        try:
            self.robots = leer_robots(self.ctx)
        except RobotsNoDisponible as e:
            self.close()
            sys.exit(f"⛔ {e} No se continúa sin poder respetar robots.txt.")

    def _en_desafio(self) -> bool:
        try:
            title = (self.page.title() or "").lower()
        except Exception:  # page is mid-navigation
            return True
        return any(m in title for m in CHALLENGE_TITLES)

    def get(self, url: str, wait_selector: str | None = None) -> tuple[int | None, str]:
        if not permitted(url, self.robots):
            raise Bloqueado(f"robots.txt no permite {url}")
        resp = self.page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        if not permitted(self.page.url, self.robots):
            raise Bloqueado(f"el portal redirigió a una ruta no permitida: {self.page.url}")
        status = resp.status if resp else None
        if self._en_desafio():
            limite = time.time() + self.espera_desafio
            while self._en_desafio() and time.time() < limite:
                time.sleep(2)
            if self._en_desafio():
                raise Bloqueado("el portal pidió una verificación de acceso")
            self.page.wait_for_load_state("domcontentloaded")
            status = 200  # the automatic check cleared; the page behind it loaded
        if status == 429:
            raise Bloqueado("HTTP 429 (demasiadas solicitudes)")
        if status in (403, 503):
            raise Bloqueado(f"HTTP {status}")
        if wait_selector:
            try:
                self.page.wait_for_selector(wait_selector, timeout=15_000)
            except Exception:
                pass
        return status, self.page.content()

    def close(self):
        try:
            self.ctx.close()
        finally:
            self._pw.stop()


def obtener(nav, ritmo: Ritmo, url: str, wait_selector: str | None = None, reintentos: int = 3):
    """Fetch with pacing. A block stops the run at once (Bloqueado); only network
    errors are retried."""
    from playwright.sync_api import Error as PlaywrightError

    for intento in range(reintentos + 1):
        ritmo.antes_de_solicitud()
        try:
            return nav.get(url, wait_selector)
        except PlaywrightError as e:  # timeouts, connection resets
            if "has been closed" in str(e):  # the user closed the browser window
                raise KeyboardInterrupt from e
            if intento == reintentos:
                raise Bloqueado(f"errores de red repetidos: {str(e)[:100]}")
            print(f"  ! Error de red ({str(e)[:80]}). Reintento en 30 s…")
            time.sleep(30)


# ------------------------------------------------------------- saved progress


def clave(c: Casa) -> str:
    return c.id or c.url


class Progreso:
    """JSON checkpoint so an interrupted or blocked run can resume without re-requesting pages."""

    def __init__(self, path: Path, reiniciar: bool = False):
        self.path = path
        self.casas: dict[str, Casa] = {}
        self.busquedas: dict[str, dict] = {}
        self.detalles: set[str] = set()
        if path.exists() and not reiniciar:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.casas = {k: Casa(**v) for k, v in data.get("casas", {}).items()}
            self.busquedas = data.get("busquedas", {})
            self.detalles = set(data.get("detalles", []))
            print(f"↻ Reanudando desde {path}: {len(self.casas)} casas ya obtenidas "
                  "(usa --desde-cero para empezar de nuevo)")

    def guardar(self):
        data = {
            "casas": {k: asdict(c) for k, c in self.casas.items()},
            "busquedas": self.busquedas,
            "detalles": sorted(self.detalles),
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)  # atomic: a crash never leaves a half-written file


# -------------------------------------------------------------------- scraping


def search_url(operacion: str, slug: str) -> str:
    # Old-style URL; Plusvalia redirects it to the current one
    # (e.g. /venta/casas/pichincha/quito/cumbaya), which scrape_search records.
    return f"{BASE}/casas-en-{operacion}-en-{slug}.html"


def page_url(url: str, page: int) -> str:
    """Plusvalia pages results with ?page=N. (The old "-pagina-N.html" URLs now
    redirect to page 1, so they must not be used.)"""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "page"]
    if page > 1:
        query.append(("page", str(page)))
    return urlunsplit(parts._replace(query=urlencode(query)))


def scrape_search(nav, ritmo: Ritmo, prog: Progreso, url: str, zona: str, operacion: str,
                  max_pages: int, debug_dir: Path = DATA / "debug"):
    estado = prog.busquedas.setdefault(url, {"ultima_pagina": 0, "terminada": False, "ids": []})
    if estado["terminada"]:
        print(f"  ✓ [{zona} · {operacion}] ya completada en una ejecución anterior")
        return
    vistos = set(estado["ids"])
    # Later pages are built from the URL that page 1 redirects to. If that isn't
    # known yet (fresh start or older progress file), begin again at page 1.
    base = estado.get("base")
    inicio = estado["ultima_pagina"] + 1 if base else 1
    for page in range(inicio, max_pages + 1):
        status, html = obtener(nav, ritmo, page_url(base or url, page),
                               wait_selector='[data-qa^="posting"], a[href*="/propiedades/"]')
        if page == 1 and "plusvalia.com" in nav.page.url:
            base = estado["base"] = page_url(nav.page.url, 1)
        casas = parse_listing_page(html, zona, operacion)
        nuevas = [c for c in casas if clave(c) not in vistos]
        print(f"  [{zona} · {operacion}] página {page}: HTTP {status}, {len(casas)} avisos, {len(nuevas)} nuevos")
        if page == 1 and not casas:
            debug_dir.mkdir(parents=True, exist_ok=True)
            dump = debug_dir / f"sin_resultados_{zona}_{operacion}.html"
            dump.write_text(html, encoding="utf-8")
            print(f"  ! No se encontraron avisos. HTML guardado en {dump} para revisar.\n"
                  "    Si la página dice 'no encontramos', abre Plusvalia en tu navegador, busca la zona\n"
                  "    y pasa la URL resultante con --urls.")
        for c in nuevas:
            k = clave(c)
            vistos.add(k)
            if k in prog.casas:  # same house listed under another zone
                if zona not in prog.casas[k].zona_busqueda:
                    prog.casas[k].zona_busqueda += f" / {zona}"
            else:
                prog.casas[k] = c
        # Past the last page Plusvalia repeats an earlier page or shows none. Page 1
        # with nothing new is expected when re-reading it on resume, so keep going.
        fin = not casas or (not nuevas and page > 1)
        estado.update(ultima_pagina=page, ids=sorted(vistos), terminada=fin)
        prog.guardar()
        if fin:
            return
    estado["terminada"] = True
    prog.guardar()


def scrape_detalles(nav, ritmo: Ritmo, prog: Progreso):
    pendientes = [c for k, c in prog.casas.items() if c.url and k not in prog.detalles]
    print(f"\nVisitando {len(pendientes)} avisos para detalles "
          f"({len(prog.detalles)} ya visitados antes)…")
    for i, c in enumerate(pendientes, 1):
        _, html = obtener(nav, ritmo, c.url, wait_selector="h1")
        for k, v in parse_detail_page(html).items():
            setattr(c, k, v)
        prog.detalles.add(clave(c))
        if i % 5 == 0 or i == len(pendientes):
            prog.guardar()
            print(f"  {i}/{len(pendientes)}")


# ---------------------------------------------------------------------- output


def save(casas: list[Casa], prefix: str):
    import pandas as pd

    for c in casas:
        area = c.area_construida_m2 or c.area_total_m2
        if c.precio_usd and area and c.operacion == "venta":
            c.precio_m2_usd = round(c.precio_usd / area, 2)
    df = pd.DataFrame([asdict(c) for c in casas], columns=[f.name for f in fields(Casa)])
    csv_path, xlsx_path = Path(f"{prefix}.csv"), Path(f"{prefix}.xlsx")
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")  # utf-8-sig so Excel shows tildes
    df.to_excel(xlsx_path, index=False)
    print(f"\n✔ {len(df)} casas guardadas en {csv_path} y {xlsx_path}")
    if len(df):
        print(df.groupby(["zona_busqueda", "operacion"])["precio_usd"]
                .agg(["count", "median"]).rename(columns={"count": "avisos", "median": "precio_mediano"}))


# ------------------------------------------------------------------------ main


def main(argv=None):
    p = argparse.ArgumentParser(description="Scraper de casas en Cumbayá, Tumbaco y Puembo (Plusvalia.com)")
    p.add_argument("--zonas", nargs="+", default=list(ZONAS), choices=list(ZONAS))
    p.add_argument("--operacion", default="venta", choices=["venta", "alquiler", "ambos"])
    p.add_argument("--urls", nargs="+", help="URLs de búsqueda de Plusvalia (reemplaza --zonas)")
    p.add_argument("--max-paginas", type=int, default=50)
    p.add_argument("--detalles", action="store_true", help="Visitar cada aviso (coordenadas, descripción completa)")
    p.add_argument("--salida", default=str(DATA / "interim" / "casas_listado"),
                   help="Prefijo de los archivos .csv y .xlsx de salida")
    p.add_argument("--desde-html", type=Path, help="Carpeta con páginas .html guardadas a mano (sin navegador)")
    g = p.add_argument_group("ritmo y navegador")
    g.add_argument("--delay", nargs=2, type=float, default=[3.0, 7.0], metavar=("MIN", "MAX"),
                   help="Segundos aleatorios entre páginas (por defecto 3 7)")
    g.add_argument("--pausa-cada", type=int, default=25, help="Pausa larga (1-2.5 min) cada N páginas; 0 = nunca")
    g.add_argument("--max-solicitudes", type=int, default=500,
                   help="Máximo de páginas por ejecución; vuelve a ejecutar para continuar. 0 = sin límite")
    g.add_argument("--headless", action="store_true", help="Ocultar la ventana")
    g.add_argument("--navegador", default="firefox", choices=["chrome", "firefox"],
                   help="Navegador a usar (por defecto firefox)")
    g.add_argument("--perfil", type=Path, default=None,
                   help="Carpeta del perfil del navegador (por defecto .perfil_chrome o .perfil_firefox)")
    g.add_argument("--ligero", action="store_true", help="No descargar imágenes ni fuentes")
    g.add_argument("--progreso", type=Path, default=DATA / "raw" / "casas_listado_progreso.json")
    g.add_argument("--desde-cero", action="store_true", help="Ignorar el progreso guardado")
    args = p.parse_args(argv)

    # Offline mode: parse pages the user saved with Ctrl+S
    if args.desde_html:
        casas = []
        for f in sorted(args.desde_html.glob("*.htm*")):
            found = parse_listing_page(f.read_text(encoding="utf-8", errors="ignore"), f.stem, "")
            print(f"  {f.name}: {len(found)} avisos")
            casas.extend(found)
        save(list({clave(c): c for c in casas}.values()), args.salida)
        return

    ops = OPERACIONES if args.operacion == "ambos" else (args.operacion,)
    if args.urls:
        busquedas = [(u, "personalizada", "venta" if "venta" in u else "alquiler" if "alquiler" in u else "")
                     for u in args.urls]
    else:
        busquedas = [(search_url(op, slug), ZONAS[slug], op) for slug in args.zonas for op in ops]

    prog = Progreso(args.progreso, reiniciar=args.desde_cero)
    ritmo = Ritmo(delay=tuple(args.delay), pausa_cada=args.pausa_cada, max_solicitudes=args.max_solicitudes)
    nav = Navegador(headless=args.headless, perfil=args.perfil, ligero=args.ligero,
                    navegador=args.navegador)
    try:
        for url, zona, op in busquedas:
            print(f"\n→ {url}")
            scrape_search(nav, ritmo, prog, url, zona, op, args.max_paginas)
        if args.detalles:
            scrape_detalles(nav, ritmo, prog)
        print("\n✓ Scraping completo.")
    except LimiteAlcanzado as e:
        print(f"\n⏸ {e} Progreso guardado. Ejecuta el mismo comando más tarde para continuar.")
    except Bloqueado as e:
        print(f"\n⛔ El sitio bloqueó o pidió verificación ({e}); se detuvo sin insistir.\n"
              f"   Progreso guardado en {args.progreso}. No se intenta evadir el bloqueo:\n"
              "   vuelve a ejecutar solo más tarde (horas), con el mismo comando.")
    except KeyboardInterrupt:
        print("\nInterrumpido — guardando lo obtenido hasta ahora…")
    finally:
        nav.close()
        prog.guardar()
        save(list(prog.casas.values()), args.salida)


if __name__ == "__main__":
    sys.exit(main())
