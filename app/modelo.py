"""Modelos de la app: carga los que exportó el notebook y arma la fila de una propiedad nueva.

Aquí no se define ni se entrena ningún modelo. Todos salen de notebooks/proyecto_ml_grupo8.ipynb por medio de
`python -m app.exportar_modelos`.

# Prompt IA (Claude Code): "Can we make a small frontend that consists of a map, shows the dataset
# as points based on their coordinates, and lets you add a pin to predict a new property value?"
# Prompt IA (Claude Code): "Borra de app/modelo.py el modelo copiado; que cargue los 8 modelos exportados y deje solo
# la construcción de la fila desde el formulario."
"""
from __future__ import annotations

import gzip
import math
import pickle
import re
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn

from procesamiento.consolidar_datos import CENTROS

ARTEFACTO = Path(__file__).resolve().parent / "artefactos" / "modelos.pkl.gz"
DATASET = Path(__file__).resolve().parents[1] / "data" / "dataset_modelado.csv"
TIPOS = ("Casa", "Departamento")
DIM_EMBEDDING = 1024  # largo de los embeddings de bge-m3 (data/embeddings_descripciones.npz)


@dataclass(frozen=True)
class Artefacto:
    """Lo que exporta el notebook.

    Attributes:
        modelos: los 8 modelos ya ajustados con el entrenamiento, por nombre.
        elegido: nombre del modelo elegido en el notebook.
        metricas_cv: validación cruzada 10×10 (columnas "mean MAE", "std MAE", …).
        metricas_prueba: métricas en el conjunto de prueba (columnas "MAE", "MAPE %", "MdAPE %", …).
        prueba: las propiedades de prueba, con una columna de predicciones por modelo.
    """

    modelos: dict[str, object]
    elegido: str
    metricas_cv: pd.DataFrame
    metricas_prueba: pd.DataFrame
    prueba: pd.DataFrame


def cargar_artefacto(ruta: Path = ARTEFACTO) -> Artefacto:
    """Carga los modelos exportados.

    Args:
        ruta: archivo creado por `python -m app.exportar_modelos`.

    Returns:
        Los modelos con sus métricas.

    Raises:
        FileNotFoundError: si todavía no se exportaron.
    """
    if not ruta.exists():
        raise FileNotFoundError(f"No existe {ruta}. Primero hay que crearlo: python -m app.exportar_modelos")
    with gzip.open(ruta, "rb") as f:  # pickle ejecuta código al cargar: solo abrir el archivo creado en esta PC
        datos = pickle.load(f)
    version = datos.pop("sklearn")
    if version != sklearn.__version__:
        warnings.warn(f"Los modelos se exportaron con scikit-learn {version} y aquí hay {sklearn.__version__}. "
                      "Conviene repetir: python -m app.exportar_modelos", stacklevel=2)
    return Artefacto(**datos)


def cargar_datos() -> pd.DataFrame:
    """Lee el dataset con el que se entrenaron los modelos."""
    return pd.read_csv(DATASET)


def limpiar_texto(texto: str) -> str:
    """Limpia un título igual que `con_textos` en el notebook (lo comprueba `exportar_modelos`).

    Args:
        texto: título del aviso tal como se escribió.

    Returns:
        El título en minúsculas, sin números largos ni montos (a veces trae el precio).
    """
    return re.sub(r"\d{2,}[\d.,]*|usd|\$", " ", texto.lower())


def km_al_centro(lat: float, lon: float, zona: str) -> float:
    """Distancia del punto al centro de una zona."""
    c_lat, c_lon = CENTROS[zona]
    return math.hypot(lat - c_lat, (lon - c_lon) * math.cos(math.radians(c_lat))) * 111.32


def zona_mas_cercana(lat: float, lon: float) -> str:
    """Zona cuyo centro está más cerca del punto (como en procesamiento/consolidar_datos.py)."""
    return min(CENTROS, key=lambda z: km_al_centro(lat, lon, z))


def fila_desde_formulario(datos: dict) -> pd.DataFrame:
    """Una fila con las columnas de los modelos; lo que no se indica queda vacío y lo imputa el pipeline.

    Args:
        datos: campos del formulario. Solo `latitud` y `longitud` son obligatorios.

    Returns:
        Tabla de una fila.

    Raises:
        KeyError: si faltan las coordenadas.
        ValueError: si un dato no es válido: números negativos o no finitos, o un tipo o zona desconocidos.
    """
    def num(clave: str) -> float:
        v = datos.get(clave)
        if v in (None, ""):
            return np.nan
        v = float(v)
        if not math.isfinite(v) or v < 0:
            raise ValueError(f"{clave} no es un número válido")
        return v

    lat, lon = float(datos["latitud"]), float(datos["longitud"])
    if not (math.isfinite(lat) and math.isfinite(lon)):
        raise ValueError("coordenadas no válidas")
    tipo = datos.get("tipo_inmueble") or "Casa"
    zona = datos.get("zona") or zona_mas_cercana(lat, lon)
    if tipo not in TIPOS or zona not in CENTROS:
        raise ValueError("tipo o zona desconocidos")
    antiguedad = num("antiguedad_anios")
    amenidades = datos.get("amenidades")
    return pd.DataFrame([{
        "area_total_m2": num("area_total_m2"),
        "area_construida_m2": num("area_construida_m2"),
        "alicuota_usd": num("alicuota_usd"),
        "habitaciones": num("habitaciones"),
        "banos": num("banos"),
        "medios_banos": num("medios_banos"),
        "parqueaderos": num("parqueaderos"),
        "pisos": num("pisos"),
        "antiguedad_anios": antiguedad,
        "latitud": lat,
        "longitud": lon,
        "a_estrenar": float(antiguedad == 0) if not np.isnan(antiguedad) else np.nan,
        "coordenadas_exactas": 1.0,  # el pin lo pone el usuario en el punto exacto
        "tipo_inmueble": tipo,
        "zona": zona,
        # lista vacía o ausente = no se sabe (igual que un aviso sin lista)
        "amenidades": "|".join(sorted(amenidades)) if amenidades else None,
        # solo los usa «Mezcla + textos»; los demás modelos ignoran las columnas que no conocen
        "texto": limpiar_texto(str(datos.get("titulo") or "")),
        "embedding": np.zeros(DIM_EMBEDDING, dtype=np.float32),  # sin descripción, como los avisos que no la tienen
        "grupo": "nuevo",
    }])
