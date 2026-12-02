"""Funciones puras para convertir texto de avisos en números (sin I/O, sin HTML)."""

# Prompt IA (Claude Code), modificaciones de este archivo:
#   "No recolecten ni difundan nombres, teléfonos, correos" (quitar_contactos)
from __future__ import annotations

import re

# Límites del valle (Cumbayá–Tumbaco–Puembo con margen). Sirven para descartar
# coordenadas basura (0,0, otra ciudad, lat/lon invertidas) sin depender del sitio.
LAT_MIN, LAT_MAX = -0.45, 0.05
LON_MIN, LON_MAX = -78.60, -78.20


def limpiar(texto: str | None) -> str:
    """Colapsa espacios y saltos de línea.

    Args:
        texto: Texto crudo o None.

    Returns:
        Texto en una sola línea, sin espacios al inicio ni al final.
    """
    return re.sub(r"\s+", " ", texto or "").strip()


# Datos de contacto que algunos anunciantes escriben en títulos y descripciones. No se
# guardan: el proyecto no recolecta datos personales (correos, teléfonos, WhatsApp, @usuarios).
_CORREO = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_WHATSAPP = re.compile(r"(?:https?://)?(?:wa\.me|api\.whatsapp\.com)/\S*", re.I)
_USUARIO = re.compile(r"(?<![\w@])@[A-Za-z_][\w.]{2,}")
# Ecuador: celular 09XXXXXXXX, fijo 0XXXXXXXX, o con prefijo +593; admite espacios, puntos y
# guiones entre dígitos ("0 9 9 8 1 2 3 4 5 6" aparece en avisos reales).
_TELEFONO = re.compile(r"(?<![\d.,])(?:\+?593|0)(?:[\s.-]?\d){8,9}(?![\d.,]*\d)")


def quitar_contactos(texto: str | None) -> str:
    """Reemplaza correos, teléfonos y enlaces de WhatsApp por marcadores.

    Args:
        texto: Texto libre del aviso (descripción, título).

    Returns:
        El texto con "[correo]", "[teléfono]", "[enlace]" o "[usuario]" en lugar del dato.
    """
    texto = _CORREO.sub("[correo]", texto or "")
    texto = _WHATSAPP.sub("[enlace]", texto)
    texto = _USUARIO.sub("[usuario]", texto)
    return _TELEFONO.sub("[teléfono]", texto)


def parse_numero(texto: str | None) -> float | None:
    """Convierte números con separadores latinos o anglosajones.

    Ejemplos: 'USD 350.000' -> 350000 ; '1.250,5 m²' -> 1250.5 ; '120,5' -> 120.5

    Args:
        texto: Texto que contiene un número.

    Returns:
        El primer número encontrado, o None.
    """
    if not texto:
        return None
    m = re.search(r"\d[\d.,]*", texto)
    if not m:
        return None
    s = m.group(0).rstrip(".,")
    if "." in s and "," in s:
        dec = "." if s.rfind(".") > s.rfind(",") else ","
        miles = "," if dec == "." else "."
        s = s.replace(miles, "").replace(dec, ".")
    elif "." in s or "," in s:
        sep = "." if "." in s else ","
        partes = s.split(sep)
        # todos los grupos después del primero tienen 3 dígitos -> separador de miles
        if len(partes) > 1 and all(len(p) == 3 for p in partes[1:]):
            s = "".join(partes)
        else:
            s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def parse_dinero(texto: str | None) -> float | None:
    """Extrae un monto en USD ('USD 1.200', '$ 150').

    Args:
        texto: Texto con un monto.

    Returns:
        El monto como float, o None.
    """
    if not texto:
        return None
    m = re.search(r"(?:USD|US\$|U\$S|\$)\s*([\d.,]+)", texto, re.I)
    return parse_numero(m.group(1)) if m else parse_numero(texto)


def parse_antiguedad(texto: str | None) -> tuple[int | None, bool | None]:
    """Interpreta la antigüedad de una ficha.

    Args:
        texto: Texto del ítem de antigüedad ('10 años', 'A estrenar', 'En construcción').

    Returns:
        (años, a_estrenar). 'A estrenar' y obra nueva cuentan como 0 años.
    """
    t = limpiar(texto).lower()
    if not t:
        return None, None
    if re.search(r"estrenar|en construcci|en planos|preventa|nuev[oa]", t):
        return 0, True
    # 'avisoInfo' lo trae como "20 antigüedad"; la ficha visible como "20 años"
    m = re.search(r"(\d{1,3})\s*(?:a[ñn]o|antig)", t)
    if m:
        anios = int(m.group(1))
        return anios, anios == 0
    return None, None


def parse_dias_publicado(texto: str | None) -> int | None:
    """Convierte 'Publicado hace 3 meses' en días aproximados.

    Args:
        texto: Texto con la antigüedad de la publicación.

    Returns:
        Días desde la publicación, o None si no se reconoce.
    """
    t = limpiar(texto).lower()
    if "hoy" in t:
        return 0
    if "ayer" in t:
        return 1
    # "más de 1 año" se toma como el mínimo (365): es una cota inferior, no el valor real
    m = re.search(r"hace\s+(?:m[aá]s de\s+)?(\d+|un|una)\s*(d[ií]a|semana|mes|a[ñn]o)", t)
    if not m:
        return None
    n = 1 if not m.group(1).isdigit() else int(m.group(1))
    unidad = m.group(2)
    factor = 1 if unidad.startswith("d") else 7 if unidad.startswith("s") else 30 if unidad.startswith("m") else 365
    return n * factor


def coordenadas_validas(lat: float | None, lon: float | None) -> bool:
    """Indica si un par lat/lon cae dentro del valle.

    Args:
        lat: Latitud.
        lon: Longitud.

    Returns:
        True si ambas existen y están dentro de los límites del valle.
    """
    if lat is None or lon is None:
        return False
    return LAT_MIN <= lat <= LAT_MAX and LON_MIN <= lon <= LON_MAX
