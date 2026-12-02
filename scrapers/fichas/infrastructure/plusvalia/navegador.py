"""Navegador real + ritmo anti-bloqueo (portado de scraper_casas.py v1).

Plusvalía está detrás de Cloudflare, que bloquea `requests` simples, por eso se
usa un navegador real con perfil persistente: la cookie de Cloudflare se reutiliza
entre ejecuciones y solo se pide verificación una vez.
"""
from __future__ import annotations

import os
import random
import sys
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

from scrapers.fichas.domain.ports import PaginaObtenida

# Títulos de las páginas de bloqueo / desafío de Cloudflare o del WAF
TITULOS_DESAFIO = (
    "just a moment", "un momento", "attention required", "verify you are human",
    "verifica que eres", "access denied", "acceso denegado", "too many requests",
)

# Los navegadores frenan ventanas sin foco u ocultas (timers, render), y la página de
# Plusvalía espera esos timers antes de mostrar datos. Esto la deja correr en segundo plano.
FIREFOX_SIN_THROTTLING = {
    "dom.min_background_timeout_value": 4,
    "dom.min_background_timeout_value_without_budget_throttling": 4,
    "dom.timeout.enable_budget_timer_throttling": False,
    "dom.suspend_inactive.enabled": False,
    "layout.throttled_frame_rate": 60,
    "widget.wayland.vsync.enabled": False,
}
# La página siempre se ve a sí misma visible y con foco.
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
    """El sitio respondió con bloqueo, límite de tasa o un desafío sin resolver."""


class LimiteAlcanzado(Exception):
    """Se agotó el presupuesto de solicitudes de esta ejecución."""


def proxy_config(proxy: str | None) -> dict | None:
    """'http://user:pass@host:port' -> dict de proxy de Playwright."""
    if not proxy:
        return None
    u = urlparse(proxy if "://" in proxy else f"http://{proxy}")
    server = f"{u.scheme}://{u.hostname}" + (f":{u.port}" if u.port else "")
    cfg = {"server": server}
    if u.username:
        cfg["username"] = unquote(u.username)
    if u.password:
        cfg["password"] = unquote(u.password)
    return cfg


class Ritmo:
    """Pausas aleatorias, pausas largas periódicas y desaceleración tras bloqueos.

    Un ritmo fijo y rápido es lo que dispara los bloqueos; uno irregular parece una persona.
    """

    def __init__(self, delay: tuple[float, float] = (3.0, 7.0), pausa_cada: int = 25,
                 pausa_larga: tuple[float, float] = (60.0, 150.0), max_solicitudes: int = 500) -> None:
        self.delay, self.pausa_cada, self.pausa_larga = delay, pausa_cada, pausa_larga
        self.max_solicitudes = max_solicitudes
        self.factor = 1.0  # crece tras bloqueos, baja lento con éxitos
        self.solicitudes = 0

    def antes_de_solicitud(self) -> None:
        if self.max_solicitudes and self.solicitudes >= self.max_solicitudes:
            raise LimiteAlcanzado(f"Límite de {self.max_solicitudes} solicitudes por ejecución alcanzado.")
        if self.solicitudes:
            if self.pausa_cada and self.solicitudes % self.pausa_cada == 0:
                t = random.uniform(*self.pausa_larga)
                print(f"  … pausa larga de {t:.0f} s para no saturar el sitio")
            else:
                t = random.uniform(*self.delay) * self.factor
            time.sleep(t)
        self.solicitudes += 1

    def exito(self) -> None:
        self.factor = max(1.0, self.factor * 0.85)

    def bloqueo(self, intento: int) -> float:
        """Desacelera las siguientes solicitudes y devuelve cuánto enfriar ahora."""
        self.factor = min(self.factor * 2, 8.0)
        return 60 * (2 ** intento) * random.uniform(0.8, 1.2)


class Navegador:
    """Navegador de Playwright con perfil persistente (las cookies sobreviven entre ejecuciones)."""

    def __init__(self, perfil: Path, headless: bool = False, proxy: str | None = None,
                 ligero: bool = False, navegador: str = "chrome", humano: bool = True) -> None:
        from playwright.sync_api import sync_playwright  # import diferido: --reparsear no lo necesita

        self.headless = headless
        self.humano = humano  # False = sin scroll ni movimiento de mouse (modo --rapido)
        # En ventana visible, dar tiempo a resolver un captcha a mano
        self.espera_desafio = 20 if headless else 120
        perfil.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        opts = dict(
            headless=headless,
            locale="es-EC",
            timezone_id="America/Guayaquil",
            viewport={"width": random.choice((1280, 1366, 1440, 1536)),
                      "height": random.choice((768, 800, 864, 900))},
        )
        if proxy:
            opts["proxy"] = proxy_config(proxy)
        if navegador == "firefox":
            if os.environ.get("WAYLAND_DISPLAY") and os.environ.get("DISPLAY"):
                opts["env"] = {**os.environ, "MOZ_ENABLE_WAYLAND": "0", "GDK_BACKEND": "x11"}
            try:
                self.ctx = self._pw.firefox.launch_persistent_context(
                    str(perfil),
                    firefox_user_prefs={"dom.webdriver.enabled": False, "useAutomationExtension": False,
                                        **FIREFOX_SIN_THROTTLING},
                    **opts,
                )
            except Exception as e:  # Playwright lanza Error genérico si falta el binario
                self._pw.stop()
                if "Executable doesn't exist" in str(e):
                    sys.exit("Falta Firefox de Playwright. Instálalo con:  python -m playwright install firefox")
                raise
        else:
            opts["args"] = ["--disable-blink-features=AutomationControlled",
                            "--disable-background-timer-throttling",
                            "--disable-backgrounding-occluded-windows",
                            "--disable-renderer-backgrounding"]
            try:  # el Chrome instalado tiene la huella más "normal"
                self.ctx = self._pw.chromium.launch_persistent_context(str(perfil), channel="chrome", **opts)
            except Exception:  # sin Chrome instalado: Chromium de Playwright
                self.ctx = self._pw.chromium.launch_persistent_context(str(perfil), **opts)
        self.ctx.add_init_script(
            "try { Object.defineProperty(navigator, 'webdriver', {get: () => undefined}) } catch (e) {}"
        )
        self.ctx.add_init_script(PAGINA_SIEMPRE_VISIBLE)
        if ligero:  # menos tráfico por página
            self.ctx.route("**/*", lambda r: r.abort()
                           if r.request.resource_type in ("image", "media", "font") else r.continue_())
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()

    def _en_desafio(self) -> bool:
        try:
            titulo = (self.page.title() or "").lower()
        except Exception:  # la página está navegando
            return True
        return any(m in titulo for m in TITULOS_DESAFIO)

    def _comportamiento_humano(self) -> None:
        try:
            for _ in range(random.randint(2, 5)):
                self.page.mouse.wheel(0, random.randint(300, 900))
                time.sleep(random.uniform(0.3, 1.2))
            self.page.mouse.move(random.randint(100, 1000), random.randint(100, 700), steps=random.randint(5, 15))
        except Exception:  # scroll/mouse son cosméticos; un fallo no debe cortar la visita
            pass

    def get(self, url: str, wait_selector: str | None = None) -> PaginaObtenida:
        resp = self.page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        status = resp.status if resp else None
        if self._en_desafio():
            if not self.headless:
                print("  ⚠ Verificación anti-bots. Si ves un captcha en la ventana, resuélvelo…")
            limite = time.time() + self.espera_desafio
            while self._en_desafio() and time.time() < limite:
                time.sleep(2)
            if self._en_desafio():
                raise Bloqueado("verificación de Cloudflare sin resolver")
            self.page.wait_for_load_state("domcontentloaded")
            status = 200  # el desafío pasó; cargó la página de atrás
        if status == 429:
            raise Bloqueado("HTTP 429 (demasiadas solicitudes)")
        if status in (403, 503):
            raise Bloqueado(f"HTTP {status}")
        if wait_selector:
            try:
                self.page.wait_for_selector(wait_selector, timeout=15_000)
            except Exception:  # timeout: igual se guarda lo que haya cargado
                pass
        if self.humano:
            self._comportamiento_humano()
        return PaginaObtenida(status=status, html=self.page.content(), url_final=self.page.url)

    def close(self) -> None:
        try:
            self.ctx.close()
        finally:
            self._pw.stop()


class FuentePlusvalia:
    """Adaptador de `FuentePaginas`: navegador + ritmo + reintentos con backoff."""

    def __init__(self, navegador: Navegador, ritmo: Ritmo, reintentos: int = 3,
                 wait_selector: str | None = "h1") -> None:
        self.nav, self.ritmo, self.reintentos = navegador, ritmo, reintentos
        self.wait_selector = wait_selector

    def obtener(self, url: str) -> PaginaObtenida:
        """Descarga con ritmo y backoff.

        Raises:
            Bloqueado: si el sitio sigue rechazando tras los reintentos.
            LimiteAlcanzado: si se agotó el presupuesto de la ejecución.
            KeyboardInterrupt: si el usuario cerró la ventana del navegador.
        """
        from playwright.sync_api import Error as PlaywrightError

        for intento in range(self.reintentos + 1):
            self.ritmo.antes_de_solicitud()
            try:
                pagina = self.nav.get(url, self.wait_selector)
                self.ritmo.exito()
                return pagina
            except Bloqueado as e:
                if intento == self.reintentos:
                    raise
                espera = self.ritmo.bloqueo(intento)
                print(f"  ⚠ Bloqueo detectado ({e}). Enfriando {espera / 60:.1f} min "
                      f"(intento {intento + 1}/{self.reintentos})…")
                time.sleep(espera)
            except PlaywrightError as e:  # timeouts, conexiones cortadas
                if "has been closed" in str(e):
                    raise KeyboardInterrupt from e
                if intento == self.reintentos:
                    raise Bloqueado(f"errores de red repetidos: {str(e)[:100]}") from e
                print(f"  ! Error de red ({str(e)[:80]}). Reintento en 30 s…")
                time.sleep(30)
        raise Bloqueado("sin respuesta")  # inalcanzable; deja contento al type checker
