"""Datos que salen de la página individual (ficha) de un aviso."""
from __future__ import annotations

from dataclasses import dataclass


class EstadoAviso:
    """Estados posibles de una visita a la ficha (constantes de texto para que el CSV sea legible)."""

    ACTIVO = "activo"
    NO_DISPONIBLE = "no_disponible"  # el aviso se dio de baja o redirige a otra página
    ERROR = "error"


@dataclass
class DetalleFicha:
    """Campos extraídos de la ficha. None = la ficha no lo trae (no es lo mismo que 0).

    Plusvalía llama "total" al terreno y "cubierta" a la construcción en casas;
    se guardan con nombres explícitos para que no se confundan al modelar.
    """

    estado_aviso: str = EstadoAviso.ACTIVO
    titulo: str = ""
    direccion_ficha: str = ""
    descripcion: str = ""
    caracteristicas_ficha: str = ""  # ítems con ícono (m², dorm., baños…) separados por " | "
    amenidades: str = ""  # "Grupo: ítem" de Servicios / Ambientes / Exteriores / Características generales
    pisos: int | None = None  # número de plantas de la casa
    area_terreno_m2: float | None = None
    area_construida_m2: float | None = None
    habitaciones: int | None = None
    banos: int | None = None
    medios_banos: int | None = None
    parqueaderos: int | None = None
    antiguedad_anios: int | None = None
    a_estrenar: bool | None = None
    alicuota_usd: float | None = None
    precio_usd: float | None = None
    latitud: float | None = None
    longitud: float | None = None
    coordenadas_fuente: str = ""  # de qué parte del HTML salieron (para auditar)
    # Lo declara el anunciante: "EXACT" = pin real; otro valor = punto aproximado (no usar para sector fino)
    ubicacion_visibilidad: str = ""
    fecha_publicacion: str = ""  # ISO, del sitio
    publicado_hace_dias: int | None = None
    anunciante: str = ""
