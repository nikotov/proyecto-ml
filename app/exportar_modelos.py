"""Ejecuta el notebook hasta la sección 10 y guarda los 8 modelos ya ajustados.

El notebook no se modifica ni se copia su código: se le agrega **en memoria** una celda que guarda
`ajustados` (los 8 modelos), sus métricas y las predicciones sobre el conjunto de prueba.

Uso (desde la raíz del proyecto; tarda varios minutos por la validación cruzada 10×10):
    python -m app.exportar_modelos

Salida: app/artefactos/modelos.pkl.gz (no se sube al repo). Hay que repetirlo si cambia el notebook o los datos.

# Prompt IA (Claude Code): "Los modelos se entrenan una vez ejecutando el notebook con nbclient, se guardan con
# cloudpickle y el servidor solo los carga; sin editar el .ipynb ni copiar su código."
"""
from __future__ import annotations

import gzip
import pickle
import sys
import time
from pathlib import Path

import cloudpickle
import nbformat
from nbclient import NotebookClient

from app.modelo import ARTEFACTO, limpiar_texto

NOTEBOOK = Path(__file__).resolve().parents[1] / "notebooks" / "proyecto_ml_grupo8.ipynb"
MARCA = "ajustados[nombre] = est.fit("  # identifica la celda que crea `ajustados`

# cloudpickle y no joblib: MezclaConTextos y AmenidadesFrecuentes se definen en el notebook, y joblib no guarda su código
CELDA_GUARDAR = """
import gzip, os
import cloudpickle
_prueba = test.assign(**{{n: m.predict(X_te_txt) for n, m in ajustados.items()}})
_tmp = {ruta!r} + ".tmp"
with gzip.open(_tmp, "wb", compresslevel=3) as _f:
    cloudpickle.dump({{
        "modelos": ajustados, "elegido": elegido, "metricas_cv": tabla_cv, "metricas_prueba": tabla_test,
        "prueba": _prueba, "sklearn": sklearn.__version__,
        # solo para comprobar que la app limpia el título igual que el notebook; se descarta al terminar
        "_texto_prueba": X_te_txt["texto"].tolist(),
        "_texto_crudo": avisos.reindex(test["id"]).fillna("").agg(" . ".join, axis=1).tolist(),
    }}, _f)
"""


def preparar_notebook(ruta_salida: Path) -> nbformat.NotebookNode:
    """Corta el notebook después de la celda que ajusta los modelos y le agrega la que los guarda.

    Args:
        ruta_salida: archivo donde se guardarán los modelos.

    Returns:
        El notebook listo para ejecutar (solo en memoria).

    Raises:
        RuntimeError: si la celda que crea `ajustados` no aparece exactamente una vez.
    """
    nb = nbformat.read(NOTEBOOK, as_version=4)
    indices = [i for i, c in enumerate(nb.cells) if c.cell_type == "code" and MARCA in c.source]
    if len(indices) != 1:
        raise RuntimeError(f"Se esperaba una celda con «{MARCA}» en {NOTEBOOK.name} y hay {len(indices)}.")
    nb.cells = nb.cells[: indices[0] + 1]
    nb.cells.append(nbformat.v4.new_code_cell(CELDA_GUARDAR.format(ruta=str(ruta_salida))))
    return nb


def verificar_y_publicar(temporal: Path, destino: Path) -> None:
    """Carga los modelos en este proceso (sin el notebook), los comprueba y los deja en su lugar.

    Args:
        temporal: archivo recién guardado por el notebook.
        destino: ruta definitiva.

    Raises:
        RuntimeError: si la app limpia los textos distinto que el notebook.
    """
    with gzip.open(temporal, "rb") as f:
        datos = pickle.load(f)
    crudos, esperados = datos.pop("_texto_crudo"), datos.pop("_texto_prueba")
    if [limpiar_texto(t) for t in crudos] != esperados:
        raise RuntimeError("app.modelo.limpiar_texto ya no coincide con `con_textos` del notebook (sección 7).")

    with gzip.open(temporal, "wb", compresslevel=3) as f:
        cloudpickle.dump(datos, f)
    temporal.replace(destino)

    print(f"\n{'Modelo':24s} MAPE prueba")
    for nombre, mape in datos["metricas_prueba"]["MAPE %"].sort_values().items():
        print(f"{nombre:24s} {mape:5.1f} %{'  ← elegido' if nombre == datos['elegido'] else ''}")
    print(f"\n{len(datos['modelos'])} modelos en {destino} ({destino.stat().st_size / 1e6:.0f} MB)")


def main() -> None:
    """Ejecuta el notebook, guarda los modelos y los verifica."""
    sys.stdout.reconfigure(encoding="utf-8")
    ARTEFACTO.parent.mkdir(exist_ok=True)
    nb = preparar_notebook(ARTEFACTO)
    total, inicio = len(nb.cells), time.perf_counter()

    def avance(cell, cell_index, execute_reply) -> None:
        print(f"[{time.perf_counter() - inicio:5.0f} s] celda {cell_index + 1} de {total}", flush=True)

    print("Ejecutando el notebook (la búsqueda de hiperparámetros y la validación 10×10 tardan varios minutos)…",
          flush=True)
    NotebookClient(nb, timeout=None, kernel_name="python3", resources={"metadata": {"path": str(NOTEBOOK.parent)}},
                   on_cell_executed=avance).execute()
    verificar_y_publicar(Path(f"{ARTEFACTO}.tmp"), ARTEFACTO)


if __name__ == "__main__":
    main()
