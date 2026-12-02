"""robots.txt de plusvalia.com: lo leen los tres scrapers antes de pedir cualquier página.

Si no se puede leer o confirmar, la corrida no empieza; una URL que robots.txt no permite
no se pide (extracción responsable, requisito del curso).
"""

# Prompt IA (Claude Code), modificaciones de este archivo:
#   "Respeten términos de uso y robots.txt" (lectura compartida por los tres scrapers)
from __future__ import annotations

import re
from urllib.parse import urlsplit

BASE = "https://www.plusvalia.com"
HOST = "www.plusvalia.com"


class RobotsNoDisponible(Exception):
    """No se pudo leer o confirmar el robots.txt del portal."""


def robots_allows(robots: str, path_query: str) -> bool:
    """¿Permite `robots` (texto de robots.txt) la ruta para el agente `*`?

    Aplica la regla más específica (la de patrón más largo), como Google y la RFC 9309.
    """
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


def permitted(url: str, robots: str | None) -> bool:
    """La URL es del portal (HTTPS) y robots.txt la permite (`robots=None`: solo el dominio)."""
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and parsed.netloc == HOST
            and (robots is None or robots_allows(robots, parsed.path + ("?" + parsed.query if parsed.query else ""))))


def leer_robots(context) -> str:
    """Descarga robots.txt con el contexto de Playwright (mismas cookies que el navegador).

    Raises:
        RobotsNoDisponible: si no responde 200 o el contenido no parece un robots.txt.
    """
    response = context.request.get(BASE + "/robots.txt", timeout=25000, max_redirects=0)
    if response.status != 200 or "user-agent:" not in response.text().lower():
        raise RobotsNoDisponible(f"No se pudo confirmar robots.txt (HTTP {response.status}).")
    return response.text()
