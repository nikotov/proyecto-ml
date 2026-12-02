"""
Quita los datos personales de los archivos crudos e intermedios versionados en git.

El proyecto no recolecta ni difunde datos personales. Los scrapers actuales ya no guardan
el nombre del anunciante ni la descripción libre (que suele traer nombres y teléfonos de
agentes), pero los archivos de corridas anteriores sí los tenían. Este script los limpia
en el lugar, y se puede correr varias veces sin efecto adicional:

    data/raw/*.json            progreso de los scrapers (listados y fichas)
    data/interim/*.csv|.xlsx   exportaciones de los scrapers

Qué hace:
    - borra `anunciante`, `descripcion` e `imagen` (URL de foto)
    - reemplaza correos, teléfonos, enlaces de WhatsApp y @usuarios en `titulo` y
      `direccion` por marcadores ("[teléfono]", ...)

Uso (desde la raíz del proyecto):
    python -m procesamiento.anonimizar_crudos
    python -m scrapers.fichas --solo-exportar     # regenera data/interim/fichas.csv
    python -m procesamiento.consolidar_datos

# Prompt IA (Claude Code): "Los requisitos del curso dicen: no recolecten ni difundan
# nombres, teléfonos, correos u otros datos personales. Quita el anunciante y los datos
# de contacto de todos los archivos versionados." Revisado y ajustado por el equipo.
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from scrapers.fichas.domain.texto import quitar_contactos

PROYECTO = Path(__file__).resolve().parents[1]
RAW = PROYECTO / "data" / "raw"
INTERIM = PROYECTO / "data" / "interim"

BORRAR = ("anunciante", "descripcion", "imagen")
ENMASCARAR = ("titulo", "direccion", "direccion_ficha")


def limpiar_registro(r: dict) -> int:
    """Limpia un aviso (dict) en el lugar. Devuelve cuántos campos cambió."""
    cambios = 0
    for k in BORRAR:
        if r.get(k):
            r[k] = ""
            cambios += 1
    for k in ENMASCARAR:
        if isinstance(r.get(k), str) and (nuevo := quitar_contactos(r[k])) != r[k]:
            r[k] = nuevo
            cambios += 1
    return cambios


def limpiar_json(ruta: Path) -> int:
    data = json.loads(ruta.read_text(encoding="utf-8"))
    cambios = 0
    for seccion in ("casas", "datos", "detalles"):
        registros = data.get(seccion)
        if not isinstance(registros, dict):  # p. ej. "detalles" de departamentos es una lista de ids
            continue
        for r in registros.values():
            # fichas: {"detalle": {...}, "fecha": ...}; listados: el aviso directo
            cambios += limpiar_registro(r["detalle"] if "detalle" in r else r)
    if cambios:
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(ruta)
    return cambios


def limpiar_tabla(ruta: Path) -> int:
    df = pd.read_csv(ruta, dtype=str) if ruta.suffix == ".csv" else pd.read_excel(ruta, dtype=str)
    antes = df.copy()
    for k in BORRAR:
        if k in df:
            df[k] = None
    for k in ENMASCARAR:
        if k in df:
            df[k] = df[k].map(lambda s: quitar_contactos(s) if isinstance(s, str) else s)
    cambios = int((antes.fillna("") != df.fillna("")).sum().sum())
    if cambios:
        if ruta.suffix == ".csv":
            df.to_csv(ruta, index=False, encoding="utf-8-sig")
        else:
            df.to_excel(ruta, index=False)
    return cambios


def main() -> None:
    for ruta in sorted(RAW.glob("*.json")):
        print(f"{ruta.relative_to(PROYECTO)}: {limpiar_json(ruta)} campos limpiados")
    for ruta in sorted([*INTERIM.glob("*.csv"), *INTERIM.glob("*.xlsx")]):
        print(f"{ruta.relative_to(PROYECTO)}: {limpiar_tabla(ruta)} celdas limpiadas")


if __name__ == "__main__":
    main()
