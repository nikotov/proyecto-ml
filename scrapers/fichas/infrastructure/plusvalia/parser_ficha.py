"""Parser de la ficha de un aviso de Plusvalía (grupo Navent).

Fuente principal: el objeto JavaScript `avisoInfo` que la ficha trae embebido
(JSON estructurado con características, amenidades, alícuota, visibilidad del mapa).
Respaldo: el HTML visible y regex sobre el texto, porque Navent cambia el markup
seguido y es preferible un dato de una fuente secundaria a un hueco.
"""

# Prompt IA (Claude Code), modificaciones de este archivo:
#   "All data should have the location cords" (coordenadas de mapLatOf, visibilidad EXACT/ZONE)
#   "No recolecten datos personales" (no extraer anunciante; descripción solo en memoria)
from __future__ import annotations

import base64
import binascii
import html as html_lib
import json
import re

from bs4 import BeautifulSoup

from scrapers.fichas.domain.detalle_ficha import DetalleFicha, EstadoAviso
from scrapers.fichas.domain.texto import (
    coordenadas_validas, limpiar, parse_antiguedad, quitar_contactos, parse_dias_publicado, parse_dinero, parse_numero,
)

_AREA = r"([\d.,]+)\s*m(?:²|2|ts2?)"
# Ícono de Navent -> campo. Igual en `mainFeatures` (campo "icon") y en el HTML (clase "icon-…").
_ICONOS = {
    "stotal": "area_terreno_m2", "sterreno": "area_terreno_m2",
    "scubierta": "area_construida_m2", "sconstruida": "area_construida_m2",
    "dormitorio": "habitaciones",
    "bano": "banos", "toilete": "medios_banos", "toilette": "medios_banos",
    "cochera": "parqueaderos", "antiguedad": "antiguedad",
}
_TEXTO_NO_DISPONIBLE = re.compile(
    r"aviso (?:ya )?(?:no est[aá] disponible|finalizado|fue dado de baja)|"
    r"(?:esta|la) propiedad (?:ya )?no est[aá] disponible|publicaci[oó]n finalizada",
    re.I,
)
_DECODER = json.JSONDecoder()


def _b64_o_float(valor: str) -> float | None:
    """Plusvalía codifica lat/lon en base64 para esconderlas de scrapers simples."""
    try:
        return float(valor)
    except ValueError:
        pass
    try:
        return float(base64.b64decode(valor).decode())
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None


def _coord(valor: object) -> float | None:
    """Las coordenadas usan punto decimal siempre; `parse_numero` confundiría '-78.432' con miles."""
    m = re.search(r"-?\d+(?:\.\d+)?", str(valor))
    return float(m.group(0)) if m else None


def _primer_texto(soup: BeautifulSoup, selectores: list[str]) -> str:
    for sel in selectores:
        el = soup.select_one(sel)
        if el and limpiar(el.get_text(" ")):
            return limpiar(el.get_text(" "))
    return ""


def _bloque_aviso_info(html: str) -> str:
    """Texto del script que define `const avisoInfo = {...}` (vacío si no existe)."""
    i = html.find("const avisoInfo")
    if i < 0:
        return ""
    j = html.find("</script>", i)
    return html[i:j if j > 0 else None]


def _json_tras_clave(bloque: str, clave: str) -> object | None:
    """Decodifica el valor JSON que sigue a `'clave':` dentro del objeto JS.

    El objeto `avisoInfo` mezcla comillas simples (JS) con valores JSON válidos;
    `raw_decode` lee solo el valor y respeta llaves anidadas.
    """
    m = re.search(r"['\"]" + re.escape(clave) + r"['\"]\s*:\s*", bloque)
    if not m:
        return None
    try:
        valor, _ = _DECODER.raw_decode(bloque, m.end())
    except json.JSONDecodeError:
        return None
    return valor


def _texto_tras_clave(bloque: str, clave: str) -> str:
    """Valor string con comillas simples: `'clave': 'valor'`."""
    m = re.search(r"['\"]" + re.escape(clave) + r"['\"]\s*:\s*'([^']*)'", bloque)
    return m.group(1).strip() if m else ""


class ParserFichaPlusvalia:
    """Implementación de `ParserFicha` para fichas de plusvalia.com."""

    def parsear(self, html: str, id_aviso: str, url_final: str = "") -> DetalleFicha:
        """Extrae los campos de la ficha.

        Args:
            html: HTML completo de la ficha.
            id_aviso: Id del aviso, para detectar redirecciones a otro aviso o al listado.
            url_final: URL después de redirecciones.

        Returns:
            Detalle con los campos encontrados; `estado_aviso` indica si el aviso sigue activo.
        """
        soup = BeautifulSoup(html, "html.parser")
        texto = limpiar(soup.get_text(" "))
        det = DetalleFicha()
        bloque = _bloque_aviso_info(html)

        if self._no_disponible(soup, texto, bloque, id_aviso, url_final):
            det.estado_aviso = EstadoAviso.NO_DISPONIBLE
            return det

        det.titulo = _primer_texto(soup, ["h1"])
        det.direccion_ficha = _primer_texto(soup, [
            ".section-location-property h4", ".title-location", '[class*="location-address" i]', "h4",
        ])
        det.descripcion = quitar_contactos(_primer_texto(soup, [
            "#longDescription", '[data-qa="POSTING_DESCRIPTION"]', "#reactDescription",
        ]))
        # El nombre del anunciante no se extrae: suele ser el de una persona (dato personal).

        self._caracteristicas(soup, bloque, det)
        self._amenidades(soup, bloque, det)
        self._precio_y_alicuota(soup, texto, bloque, det)
        self._coordenadas(soup, html, det)
        det.ubicacion_visibilidad = self._visibilidad(bloque)
        det.fecha_publicacion = _texto_tras_clave(bloque, "publicationDateFormatted")
        antig = re.search(r"antiquity\s*=\s*'([^']*)'", html)
        det.publicado_hace_dias = parse_dias_publicado(antig.group(1)) if antig else None
        self._completar_desde_descripcion(det)
        # Minimización de datos: la descripción solo se usa aquí, en memoria. No se guarda
        # porque es texto libre del anunciante y a veces trae nombres y teléfonos.
        det.descripcion = ""
        return det

    # ------------------------------------------------------------------ estado

    @staticmethod
    def _no_disponible(soup: BeautifulSoup, texto: str, bloque: str, id_aviso: str, url_final: str) -> bool:
        if url_final and id_aviso and id_aviso not in url_final:
            return True  # redirigió al listado u otro aviso
        if _TEXTO_NO_DISPONIBLE.search(texto[:5000]):
            return True
        return not bloque and soup.select_one("h1") is None

    # --------------------------------------------------------- características

    def _caracteristicas(self, soup: BeautifulSoup, bloque: str, det: DetalleFicha) -> None:
        textos: list[str] = []
        principales = _json_tras_clave(bloque, "mainFeatures")
        if isinstance(principales, dict):
            for item in principales.values():
                if not isinstance(item, dict):
                    continue
                valor, etiqueta = str(item.get("value") or ""), html_lib.unescape(str(item.get("label") or ""))
                t = limpiar(f"{valor} {item.get('measure') or ''} {etiqueta}")
                textos.append(t)
                self._asignar(det, _ICONOS.get(str(item.get("icon", ""))), t)
        else:  # respaldo: la lista con íconos del HTML
            for li in soup.select("ul#section-icon-features-property > li, ul.section-icon-features-property > li"):
                t = limpiar(li.get_text(" "))
                if not t:
                    continue
                textos.append(t)
                icono = li.select_one("i[class*='icon-']")
                clases = " ".join(icono.get("class", [])) if icono else ""
                self._asignar(det, next((c for k, c in _ICONOS.items() if f"icon-{k}" in clases), None), t)
        det.caracteristicas_ficha = " | ".join(textos)
        self._por_texto(det, det.caracteristicas_ficha)  # lo que el ícono no resolvió

    @staticmethod
    def _asignar(det: DetalleFicha, campo: str | None, t: str) -> None:
        if campo is None:
            return
        if campo == "antiguedad":
            det.antiguedad_anios, det.a_estrenar = parse_antiguedad(t)
        elif campo in ("area_terreno_m2", "area_construida_m2"):
            setattr(det, campo, parse_numero(t))
        else:
            n = re.search(r"\d+", t)
            setattr(det, campo, int(n.group(0)) if n else None)

    @staticmethod
    def _por_texto(det: DetalleFicha, t: str) -> None:
        tl = t.lower()

        def si_falta(campo: str, patron: str, conv=parse_numero) -> None:
            if getattr(det, campo) is None:
                m = re.search(patron, tl)
                if m:
                    setattr(det, campo, conv(m.group(1)))

        a_int = lambda s: int(float(s))  # noqa: E731 - conversión corta y local
        si_falta("area_terreno_m2", _AREA + r"\s*(?:tot|terr|lote)")
        si_falta("area_construida_m2", _AREA + r"\s*(?:cub|const|útil|util)")
        si_falta("habitaciones", r"(\d+)\s*(?:dorm|hab|recámara|cuarto)", a_int)
        si_falta("banos", r"(\d+)\s*baño", a_int)
        si_falta("medios_banos", r"(\d+)\s*(?:toilette|medio)", a_int)
        si_falta("parqueaderos", r"(\d+)\s*(?:estac|parq|garaj|cochera)", a_int)
        if det.antiguedad_anios is None:
            m = re.search(r"(a estrenar|\d{1,3}\s*años?)", tl)
            if m:
                det.antiguedad_anios, det.a_estrenar = parse_antiguedad(m.group(1))

    @staticmethod
    def _amenidades(soup: BeautifulSoup, bloque: str, det: DetalleFicha) -> None:
        items: list[str] = []
        generales = _json_tras_clave(bloque, "generalFeatures")
        if isinstance(generales, dict):
            for grupo, feats in generales.items():
                if not isinstance(feats, dict):
                    continue
                for f in feats.values():
                    if not isinstance(f, dict):
                        continue
                    etiqueta = html_lib.unescape(str(f.get("label") or "")).strip()
                    valor = str(f.get("value") or "").strip()
                    # los anunciantes usan uno u otro campo para lo mismo
                    if re.match(r"(número de pisos|niveles construidos)", etiqueta.lower()) and valor.isdigit():
                        det.pisos = det.pisos or int(valor)
                    # "M² de frente = 0" y similares son campos vacíos del formulario del anunciante
                    if valor in ("", "0"):
                        items.append(f"{grupo}: {etiqueta}")
                    else:
                        items.append(f"{grupo}: {etiqueta}={valor}")
        else:  # respaldo: acordeones del HTML (solo muestra los grupos desplegados)
            for blk in soup.select("[class*='generalFeaturesProperty-module__container-general']"):
                titulo = blk.select_one("[class*='text-title']")
                grupo = limpiar(titulo.get_text(" ")) if titulo else ""
                for x in blk.select("[class*='description-text']"):
                    items.append(f"{grupo}: {limpiar(x.get_text(' '))}")
        det.amenidades = " | ".join(dict.fromkeys(items))  # sin duplicados, en orden

    # ----------------------------------------------------------------- precio

    @staticmethod
    def _precio_y_alicuota(soup: BeautifulSoup, texto: str, bloque: str, det: DetalleFicha) -> None:
        precio = _texto_tras_clave(bloque, "sellPrice") or _primer_texto(soup, [
            ".price-value", '[class*="price-value" i]', ".price-items",
        ])
        det.precio_usd = parse_dinero(precio) if precio else None
        expensas = parse_numero(_texto_tras_clave(bloque, "expenses"))
        if expensas:  # '0' = el anunciante no la llenó, no que sea gratis
            det.alicuota_usd = expensas
            return
        m = re.search(r"(?:al[ií]cuota|expensas|mantenimiento)\s*:?\s*((?:USD|US\$|\$)\s*[\d.,]+)", texto, re.I)
        det.alicuota_usd = parse_dinero(m.group(1)) if m else None

    # ------------------------------------------------------------ coordenadas

    @staticmethod
    def _coordenadas(soup: BeautifulSoup, html: str, det: DetalleFicha) -> None:
        candidatos: list[tuple[str, float | None, float | None]] = []

        lat = re.search(r"mapLatOf\s*=\s*[\"']([^\"']+)", html)
        lon = re.search(r"mapLngOf\s*=\s*[\"']([^\"']+)", html)
        if lat and lon:
            candidatos.append(("mapLatOf", _b64_o_float(lat.group(1)), _b64_o_float(lon.group(1))))

        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "")
            except (json.JSONDecodeError, TypeError):
                continue
            for item in data if isinstance(data, list) else [data]:
                geo = item.get("geo") if isinstance(item, dict) else None
                if isinstance(geo, dict):
                    candidatos.append(("ld+json", _coord(geo.get("latitude")), _coord(geo.get("longitude"))))

        m = re.search(r"center=(-?\d+\.\d+)(?:%2C|,)(-?\d+\.\d+)", html)
        if m:
            candidatos.append(("mapa_estatico", float(m.group(1)), float(m.group(2))))

        for fuente, la, lo in candidatos:
            if coordenadas_validas(la, lo):
                det.latitud, det.longitud, det.coordenadas_fuente = la, lo, fuente
                return
            if coordenadas_validas(lo, la):  # vinieron invertidas
                det.latitud, det.longitud, det.coordenadas_fuente = lo, la, f"{fuente}_invertida"
                return
        if candidatos:
            det.coordenadas_fuente = "fuera_del_valle"

    @staticmethod
    def _visibilidad(bloque: str) -> str:
        # `'visibility' :'EXACT'` está a nivel del aviso, después de mapLat/mapLng
        m = re.search(r"mapLng['\"]?\s*:\s*mapLngOf\s*,\s*['\"]visibility['\"]\s*:\s*['\"](\w+)", bloque)
        if not m:
            m = re.search(r"\"address\"\s*:\s*\{[^}]*\"visibility\"\s*:\s*\"(\w+)\"", bloque)
        return m.group(1) if m else ""

    # --------------------------------------------------------- descripción

    @staticmethod
    def _completar_desde_descripcion(det: DetalleFicha) -> None:
        """Último recurso: algunas fichas solo dicen los m² construidos en el texto libre."""
        if det.area_construida_m2 is None and det.descripcion:
            m = re.search(_AREA + r"\s*(?:de\s+)?(?:superficie\s+|área\s+|area\s+)?(?:de\s+)?(?:construcci|construid|cubiert)",
                          det.descripcion.lower())
            if m:
                det.area_construida_m2 = parse_numero(m.group(1))
