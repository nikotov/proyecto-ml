"""Mapa de las propiedades del dataset y predicción del precio de un punto nuevo.

Uso (desde la raíz del proyecto):
    python -m app.servidor            # http://localhost:8000
    python -m app.servidor --puerto 8080

Solo usa la biblioteca estándar (http.server) además de lo que ya pide el notebook.
El mapa base (OpenStreetMap) y Leaflet se cargan desde internet en el navegador.

# Prompt IA (Claude Code): "Can we make a small frontend that consists of a map, shows the dataset
# as points based on their coordinates, and lets you add a pin to predict a new property value?"
"""
from __future__ import annotations

import argparse
import json
import math
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from app.modelo import cargar_datos, entrenar, fila_desde_formulario

ESTATICOS = Path(__file__).resolve().parent / "static"
# Error relativo mediano del modelo elegido en la prueba del notebook (sección 10)
MDAPE_PRUEBA = 0.136
VECINOS = 5

print("Entrenando el modelo con todo el dataset…")
DF = cargar_datos()
MODELO = entrenar(DF)
CON_PIN = DF[DF["latitud"].notna()].reset_index(drop=True)
print(f"Listo: {len(DF)} propiedades ({len(CON_PIN)} con coordenadas).")


def _limpio(v):
    """NaN -> None (JSON válido) y numpy -> tipos de Python."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return v.item() if isinstance(v, np.generic) else v


def propiedades() -> list[dict]:
    cols = ["latitud", "longitud", "precio_usd", "tipo_inmueble", "zona", "area_total_m2",
            "area_construida_m2", "habitaciones", "banos", "coordenadas_exactas"]
    return [{k: _limpio(v) for k, v in fila.items()} for fila in CON_PIN[cols].to_dict("records")]


def predecir(datos: dict) -> dict:
    fila = fila_desde_formulario(datos)
    precio = float(MODELO.predict(fila)[0])
    lat, lon = fila.at[0, "latitud"], fila.at[0, "longitud"]
    # solo pines exactos: los aproximados están todos en el punto por defecto de la zona
    mismos = CON_PIN[CON_PIN["tipo_inmueble"].eq(fila.at[0, "tipo_inmueble"]) & CON_PIN["coordenadas_exactas"].eq(1)]
    km = np.hypot(mismos["latitud"] - lat, (mismos["longitud"] - lon) * math.cos(math.radians(lat))) * 111.32
    cerca = mismos.assign(km=km).nsmallest(VECINOS, "km")
    return {
        "precio_usd": round(precio),
        "rango_tipico": [round(precio * (1 - MDAPE_PRUEBA)), round(precio * (1 + MDAPE_PRUEBA))],
        "mdape": MDAPE_PRUEBA,
        "zona": fila.at[0, "zona"],
        "vecinos": [{k: _limpio(v) for k, v in r.items()} for r in
                    cerca[["latitud", "longitud", "precio_usd", "area_total_m2", "area_construida_m2",
                           "habitaciones", "km"]].round({"km": 2}).to_dict("records")],
    }


class Manejador(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ESTATICOS), **kwargs)

    def _json(self, cuerpo, estado=200):
        datos = json.dumps(cuerpo, ensure_ascii=False).encode()
        self.send_response(estado)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):
        if self.path == "/api/propiedades":
            return self._json(propiedades())
        return super().do_GET()

    def do_POST(self):
        if self.path != "/api/predecir":
            return self._json({"error": "no existe"}, 404)
        try:
            n = int(self.headers.get("Content-Length", 0))
            return self._json(predecir(json.loads(self.rfile.read(n))))
        except (KeyError, ValueError, TypeError) as e:
            return self._json({"error": f"datos inválidos: {e}"}, 400)

    def log_request(self, code="-", size="-"):  # en la consola solo las solicitudes con error
        if str(int(code) if str(code).isdigit() or hasattr(code, "value") else code).startswith(("4", "5")):
            super().log_request(code, size)


def main(argv=None):
    p = argparse.ArgumentParser(description="Mapa del dataset y predicción de precios")
    p.add_argument("--puerto", type=int, default=8000)
    args = p.parse_args(argv)
    servidor = ThreadingHTTPServer(("127.0.0.1", args.puerto), Manejador)
    print(f"Abrir http://localhost:{args.puerto}  (Ctrl+C para salir)")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
