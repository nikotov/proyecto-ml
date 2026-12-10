"""
Convierte la descripción de cada aviso en un embedding (1 024 números que resumen su significado).

Entrada:  CSV(s) con las columnas `id` y `descripcion` (no están en el repo) + data/dataset_modelado.csv
Salida:   data/embeddings_descripciones.npz, con `id` (entero) y `X` (float16, una fila por aviso)

El notebook usa los embeddings para corregir las predicciones. Solo se guardan los números: el texto no se sube
al repo, porque suele traer nombres y teléfonos.

El precio se oculta antes de calcular el embedding: un tercio de las descripciones lo trae escrito y, sin taparlo,
el modelo copiaría la respuesta.

Requisitos: Ollama (https://ollama.com) corriendo, con el modelo descargado: `ollama pull bge-m3`. Todo es local.

Uso (desde la raíz del proyecto; si un id se repite, gana el primer archivo):
    python -m procesamiento.embeddings_descripciones --descripciones RUTA1.csv RUTA2.csv

# Prompt IA (Claude Code): "Calcula con Ollama (bge-m3) un embedding por descripción, ocultando antes los precios
# y teléfonos, y guarda solo los vectores en un .npz alineado por id."
"""
from __future__ import annotations

import argparse
import json
import re
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

PROYECTO = Path(__file__).resolve().parents[1]
DATOS = PROYECTO / "data" / "dataset_modelado.csv"
SALIDA = PROYECTO / "data" / "embeddings_descripciones.npz"

OLLAMA_URL = "http://localhost:11434/api/embed"
MODELO = "bge-m3"
MAX_PALABRAS = 450  # el ~98 % de las descripciones es más corto
LOTE = 16


def ocultar_numeros(texto: str) -> str:
    """Reemplaza precios, montos y teléfonos por `[N]`, para no filtrar el objetivo.

    Args:
        texto: descripción original del aviso.

    Returns:
        El texto sin montos ni números largos.
    """
    texto = re.sub(r"\$\s*\d[\d.,]*", "[N]", texto)
    texto = re.sub(r"\d[\d.,]*\s*(?:usd|d[oó]lares|mil\b|k\b)", "[N]", texto, flags=re.IGNORECASE)
    return re.sub(r"\d[\d.,\s-]{4,}\d", "[N]", texto)  # 350.000, 0991234567, 099-123-4567


def preparar_texto(descripcion: str) -> str:
    """Oculta los números y limita el largo del texto."""
    return " ".join(ocultar_numeros(descripcion).split()[:MAX_PALABRAS])


def leer_descripciones(rutas: list[Path]) -> pd.Series:
    """Une las descripciones de varios CSV.

    Args:
        rutas: archivos con las columnas `id` y `descripcion`.

    Returns:
        Descripciones indexadas por `id`, sin repetidos.
    """
    tablas = [pd.read_csv(r, usecols=["id", "descripcion"], low_memory=False) for r in rutas]
    return pd.concat(tablas).dropna().drop_duplicates("id").set_index("id")["descripcion"]


def calcular_embeddings(textos: list[str]) -> np.ndarray:
    """Pide a Ollama el embedding de cada texto.

    Args:
        textos: textos ya preparados.

    Returns:
        Matriz (textos × 1 024) con filas de norma 1.

    Raises:
        urllib.error.URLError: si Ollama no está corriendo.
    """
    filas: list[list[float]] = []
    for i in range(0, len(textos), LOTE):
        cuerpo = {"model": MODELO, "input": textos[i:i + LOTE], "options": {"num_ctx": 2048}, "keep_alive": "10m"}
        peticion = urllib.request.Request(OLLAMA_URL, data=json.dumps(cuerpo).encode("utf-8"),
                                          headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(peticion, timeout=600) as respuesta:
            filas += json.loads(respuesta.read())["embeddings"]
        if (i // LOTE) % 20 == 0:
            print(f"{i}/{len(textos)}", flush=True)
    matriz = np.array(filas, dtype=np.float32)
    return matriz / np.linalg.norm(matriz, axis=1, keepdims=True)


def main() -> None:
    """Lee las descripciones, calcula sus embeddings y los guarda."""
    parser = argparse.ArgumentParser(description="Embeddings de las descripciones, con Ollama local.")
    parser.add_argument("--descripciones", type=Path, nargs="+", required=True, help="CSV(s) con id y descripcion")
    args = parser.parse_args()

    descripciones = leer_descripciones(args.descripciones)
    ids_modelo = pd.read_csv(DATOS, usecols=["id"])["id"]
    ids = [i for i in ids_modelo if i in descripciones.index]
    matriz = calcular_embeddings([preparar_texto(descripciones[i]) for i in ids])
    np.savez_compressed(SALIDA, id=np.array(ids, dtype=np.int64), X=matriz.astype(np.float16))
    print(f"{len(ids)} de {len(ids_modelo)} avisos con descripción -> {SALIDA.name}")


if __name__ == "__main__":
    main()
