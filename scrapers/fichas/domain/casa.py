"""Aviso del listado (casa o departamento) y su fusión con la ficha."""

# Prompt IA (Claude Code), modificaciones de este archivo:
#   "Lets get apartments up to the rest of the db" (tipo_inmueble, antigüedad)
#   "No recolecten datos personales" (sin anunciante ni descripción en la salida)
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from datetime import datetime

from scrapers.fichas.domain.detalle_ficha import DetalleFicha


@dataclass
class CasaListado:
    """Aviso (casa o departamento) tal como lo guardó un scraper de listado.

    Se conservan los nombres de scrapers/listado_casas.py para leer su progreso sin conversión;
    los departamentos se adaptan en el repositorio.
    """

    id: str = ""
    url: str = ""
    tipo_inmueble: str = "Casa"
    zona_busqueda: str = ""
    operacion: str = ""
    titulo: str = ""  # en v1 contiene el precio (bug del selector); la ficha lo reemplaza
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
    antiguedad_anios: int | None = None  # solo lo trae el listado de departamentos
    fecha_scraping: str = ""

    @classmethod
    def desde_dict(cls, data: dict) -> "CasaListado":
        """Crea la casa ignorando claves que v1 pudiera agregar en el futuro.

        Args:
            data: Diccionario de una casa en `progreso_scraper.json`.

        Returns:
            La casa del listado.
        """
        nombres = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in nombres})


# Columnas del dataset final, en orden. `precio_m2_usd` se excluye a propósito:
# se calcula con el precio y filtraría la variable objetivo al modelo. Tampoco van el
# anunciante ni la descripción libre (datos personales).
#
# area_terreno_m2 es lo que Plusvalía llama "m² tot.": el terreno en casas y el área
# total del aviso (con terrazas) en departamentos.
COLUMNAS_SALIDA = [
    "id", "url", "tipo_inmueble", "zona_busqueda", "operacion", "estado_aviso",
    "titulo", "precio_usd", "alicuota_usd",
    "direccion", "direccion_ficha",
    "latitud", "longitud", "coordenadas_fuente", "ubicacion_visibilidad",
    "area_terreno_m2", "area_construida_m2",
    "habitaciones", "banos", "medios_banos", "parqueaderos", "pisos",
    "antiguedad_anios", "a_estrenar", "fecha_publicacion", "publicado_hace_dias",
    "caracteristicas_ficha", "amenidades",
    "fecha_scraping", "fecha_detalle",
]


def _dias_entre(desde_iso: str, hasta_iso: str) -> int | None:
    """Días entre dos fechas ISO (con o sin zona horaria); None si alguna falta o no se entiende."""
    try:
        desde = datetime.fromisoformat(desde_iso.replace("Z", "+00:00")).replace(tzinfo=None)
        hasta = datetime.fromisoformat(hasta_iso.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None
    return max((hasta - desde).days, 0)


def fusionar(casa: CasaListado, detalle: DetalleFicha | None, fecha_detalle: str = "") -> dict:
    """Combina listado y ficha. La ficha gana cuando trae el dato; si no, queda el del listado.

    Args:
        casa: Datos del listado (v1).
        detalle: Datos de la ficha, o None si aún no se visitó.
        fecha_detalle: Fecha ISO de la visita a la ficha.

    Returns:
        Fila con las columnas de `COLUMNAS_SALIDA`.
    """
    d = asdict(detalle) if detalle else {}

    def preferir(campo_ficha: str, valor_listado):
        valor = d.get(campo_ficha)
        return valor if valor not in (None, "") else valor_listado

    fila = {
        "id": casa.id,
        "url": casa.url,
        "tipo_inmueble": casa.tipo_inmueble,
        "zona_busqueda": casa.zona_busqueda,
        "operacion": casa.operacion,
        "estado_aviso": d.get("estado_aviso", ""),
        # el título de v1 es el precio, así que solo vale el de la ficha
        "titulo": d.get("titulo", ""),
        "precio_usd": preferir("precio_usd", casa.precio_usd),
        "alicuota_usd": preferir("alicuota_usd", casa.alicuota_usd),
        "direccion": casa.direccion,
        "direccion_ficha": d.get("direccion_ficha", ""),
        "latitud": d.get("latitud"),
        "longitud": d.get("longitud"),
        "coordenadas_fuente": d.get("coordenadas_fuente", ""),
        "ubicacion_visibilidad": d.get("ubicacion_visibilidad", ""),
        # en casas, el "m² tot." del listado es el terreno
        "area_terreno_m2": preferir("area_terreno_m2", casa.area_total_m2),
        "area_construida_m2": preferir("area_construida_m2", casa.area_construida_m2),
        "habitaciones": preferir("habitaciones", casa.habitaciones),
        "banos": preferir("banos", casa.banos),
        "medios_banos": d.get("medios_banos"),
        "parqueaderos": preferir("parqueaderos", casa.parqueaderos),
        "pisos": d.get("pisos"),
        "antiguedad_anios": preferir("antiguedad_anios", casa.antiguedad_anios),
        "a_estrenar": d.get("a_estrenar"),
        "fecha_publicacion": d.get("fecha_publicacion", ""),
        # la fecha exacta gana al texto "Publicado hace más de 1 año", que es solo una cota
        "publicado_hace_dias": (_dias_entre(d.get("fecha_publicacion", ""), fecha_detalle)
                                if d.get("fecha_publicacion") and fecha_detalle
                                else d.get("publicado_hace_dias")),
        "caracteristicas_ficha": d.get("caracteristicas_ficha", ""),
        "amenidades": d.get("amenidades", ""),
        "fecha_scraping": casa.fecha_scraping,
        "fecha_detalle": fecha_detalle,
    }
    return {c: fila[c] for c in COLUMNAS_SALIDA}
