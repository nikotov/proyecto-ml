"""Escritura del dataset enriquecido."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from scrapers.fichas.domain.casa import COLUMNAS_SALIDA


def exportar_csv(filas: list[dict], ruta: Path) -> pd.DataFrame:
    """Escribe el CSV en utf-8-sig (para que Excel muestre las tildes).

    Args:
        filas: Filas ya fusionadas (listado + ficha).
        ruta: Archivo de salida.

    Returns:
        El DataFrame escrito.
    """
    ruta.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(filas, columns=COLUMNAS_SALIDA)
    df.to_csv(ruta, index=False, encoding="utf-8-sig")
    return df
