"""Dashboard local: mapa de las propiedades, predicción de los 8 modelos del notebook y su precisión.

Uso (desde la raíz del proyecto):
    python -m app.exportar_modelos    # una sola vez: ejecuta el notebook y guarda los modelos
    python -m app.servidor            # http://localhost:8000
    python -m app.servidor --puerto 8080

El servidor no entrena nada: solo carga los modelos guardados. Usa la biblioteca estándar (http.server) además de
lo que ya pide el notebook. Solo el mapa base (OpenStreetMap) necesita internet.

# Prompt IA (Claude Code): "Can we make a small frontend that consists of a map, shows the dataset
# as points based on their coordinates, and lets you add a pin to predict a new property value?"
# Prompt IA (Claude Code): "Conviértelo en un dashboard con los 8 modelos del notebook: los 8 precios de un pin nuevo,
# los 500 avisos de prueba con el precio real frente a cada predicción, y un ranking con el error de cada modelo."
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
import pandas as pd

from app.modelo import Artefacto, cargar_artefacto, cargar_datos, fila_desde_formulario, km_al_centro, zona_mas_cercana

ESTATICOS = Path(__file__).resolve().parent / "static"
VECINOS = 5
LINEA_BASE = "Mediana (base)"  # el modelo de referencia: predice siempre el mismo precio
# Fuera de estos límites los modelos extrapolan y hay que avisarlo
KM_AL_VECINO = 2
KM_AL_CENTRO = 5.5  # el 95 % de los avisos con pin exacto está más cerca del centro de su zona
COLS_RANGO = {"area_total_m2": "el área total o del terreno", "area_construida_m2": "el área construida",
              "habitaciones": "las habitaciones", "banos": "los baños", "parqueaderos": "los parqueaderos",
              "antiguedad_anios": "la antigüedad", "alicuota_usd": "la alícuota", "pisos": "los pisos"}
MAX_CUERPO = 100_000  # bytes; un formulario ocupa mucho menos

# Columnas que salen por la API. Nada de títulos, direcciones, ids ni embeddings.
COLS_PROPIEDAD = ["latitud", "longitud", "precio_usd", "tipo_inmueble", "zona", "area_total_m2",
                  "area_construida_m2", "habitaciones", "banos", "coordenadas_exactas"]
# nombre de cada métrica en el notebook -> en la API
METRICAS = {"MAE": "mae", "RMSE": "rmse", "R2": "r2", "MAPE %": "mape", "MdAPE %": "mdape",
            "±10 %": "dentro_10", "±20 %": "dentro_20"}


def _limpio(v):
    """NaN -> None (JSON válido) y numpy -> tipos de Python."""
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return v.item() if isinstance(v, np.generic) else v


def _registros(tabla: pd.DataFrame) -> list[dict]:
    return [{k: _limpio(v) for k, v in fila.items()} for fila in tabla.to_dict("records")]


class Dashboard:
    """Datos y modelos que muestra la app. No conoce HTTP."""

    def __init__(self, artefacto: Artefacto, df: pd.DataFrame) -> None:
        self.artefacto = artefacto
        # lo habitual por tipo: entre los percentiles 1 y 99
        self.habitual = df.groupby("tipo_inmueble")[list(COLS_RANGO)].quantile([0.01, 0.99])
        self.con_pin = df[df["latitud"].notna()].reset_index(drop=True)
        # el mismo orden en todas las vistas: de menor a mayor error en prueba
        self.nombres: list[str] = artefacto.metricas_prueba["MAPE %"].sort_values().index.tolist()

    def propiedades(self) -> list[dict]:
        """Todas las propiedades con ubicación, para el mapa."""
        return _registros(self.con_pin[COLS_PROPIEDAD])

    def modelos(self) -> dict:
        """Métricas de cada modelo, en prueba y en validación cruzada."""
        prueba, cv = self.artefacto.metricas_prueba, self.artefacto.metricas_cv
        return {
            "elegido": self.artefacto.elegido,
            "base": LINEA_BASE,
            "n_prueba": len(self.artefacto.prueba),
            "modelos": [{
                "nombre": n,
                "prueba": {api: _limpio(prueba.at[n, m]) for m, api in METRICAS.items()},
                "cv": {api: _limpio(cv.at[n, f"mean {m}"]) for m, api in METRICAS.items()},
            } for n in self.nombres],
        }

    def prueba(self) -> dict:
        """Los avisos de prueba con lo que predijo cada modelo.

        Solo estos: los modelos ya vieron los demás al entrenar y su precisión saldría inflada.
        """
        tabla = self.artefacto.prueba
        avisos = _registros(tabla[COLS_PROPIEDAD])
        for aviso, fila in zip(avisos, tabla[self.nombres].to_numpy()):
            aviso["predicciones"] = [round(float(v)) for v in fila]  # en el orden de "modelos"
        return {"modelos": self.nombres, "avisos": avisos}

    def predecir(self, datos: dict) -> dict:
        """Precio de una propiedad nueva según cada modelo.

        Args:
            datos: campos del formulario (ver `fila_desde_formulario`).

        Returns:
            Las 8 predicciones con su rango típico, los avisos más cercanos y las advertencias.
        """
        fila = fila_desde_formulario(datos)
        predicciones = []
        for n in self.nombres:
            precio = float(self.artefacto.modelos[n].predict(fila)[0])
            error = float(self.artefacto.metricas_prueba.at[n, "MdAPE %"]) / 100
            # El error se mide sobre el precio real: |pred - real| / real <= e  =>  real entre pred/(1+e) y pred/(1-e)
            predicciones.append({"modelo": n, "precio_usd": round(precio), "mdape": error * 100,
                                 "rango_tipico": [round(precio / (1 + error)), round(precio / (1 - error))]})
        vecinos = self._vecinos(fila)
        return {"zona": fila.at[0, "zona"], "elegido": self.artefacto.elegido,
                "con_titulo": bool(fila.at[0, "texto"].strip()), "predicciones": predicciones,
                "vecinos": vecinos, "advertencias": self._advertencias(fila, vecinos)}

    def _advertencias(self, fila: pd.DataFrame, vecinos: list[dict]) -> list[str]:
        """Razones por las que la predicción es menos confiable: los modelos no vieron propiedades así."""
        lat, lon, zona = fila.at[0, "latitud"], fila.at[0, "longitud"], fila.at[0, "zona"]
        tipo, cerca_de = fila.at[0, "tipo_inmueble"], zona_mas_cercana(lat, lon)
        avisos = []
        if zona != cerca_de:
            avisos.append(f"Elegiste {zona}, pero el pin está más cerca de {cerca_de}.")
        if km_al_centro(lat, lon, cerca_de) > KM_AL_CENTRO or (vecinos and vecinos[0]["km"] > KM_AL_VECINO):
            avisos.append("El pin está lejos de las zonas con avisos.")
        raros = [texto for col, texto in COLS_RANGO.items() if not np.isnan(fila.at[0, col]) and not
                 self.habitual.at[(tipo, 0.01), col] <= fila.at[0, col] <= self.habitual.at[(tipo, 0.99), col]]
        if raros:
            avisos.append(f"Casi ningún aviso de este tipo tiene un valor así en {', '.join(raros)}.")
        return avisos

    def _vecinos(self, fila: pd.DataFrame) -> list[dict]:
        lat, lon = fila.at[0, "latitud"], fila.at[0, "longitud"]
        # solo pines exactos: los aproximados están todos en el punto por defecto de la zona
        mismos = self.con_pin[self.con_pin["tipo_inmueble"].eq(fila.at[0, "tipo_inmueble"])
                              & self.con_pin["coordenadas_exactas"].eq(1)]
        km = np.hypot(mismos["latitud"] - lat, (mismos["longitud"] - lon) * math.cos(math.radians(lat))) * 111.32
        cerca = mismos.assign(km=km).nsmallest(VECINOS, "km")
        return _registros(cerca[["latitud", "longitud", "precio_usd", "area_total_m2", "area_construida_m2",
                                 "habitaciones", "km"]].round({"km": 2}))


class Manejador(SimpleHTTPRequestHandler):
    """Sirve los archivos de `static/` y la API."""

    # En Windows el registro a veces dice que .js es text/plain, y el navegador no carga así los módulos
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".css": "text/css"}

    def __init__(self, *args, rutas: dict[str, bytes], dashboard: Dashboard, **kwargs) -> None:
        self.rutas, self.dashboard = rutas, dashboard
        super().__init__(*args, directory=str(ESTATICOS), **kwargs)

    def _json(self, cuerpo: bytes, estado: int = 200) -> None:
        self.send_response(estado)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def _error(self, mensaje: str, estado: int) -> None:
        self._json(_a_json({"error": mensaje}), estado)

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache")  # al editar la página, que el navegador no muestre la anterior
        super().end_headers()

    def do_GET(self) -> None:
        ruta = urlsplit(self.path).path
        if ruta in self.rutas:
            return self._json(self.rutas[ruta])
        if ruta.startswith("/api/"):
            return self._error("no existe", 404)
        return super().do_GET()

    def do_POST(self) -> None:
        if urlsplit(self.path).path != "/api/predecir":
            return self._error("no existe", 404)
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 < n <= MAX_CUERPO:
                raise ValueError("tamaño de la solicitud no válido")
            datos = json.loads(self.rfile.read(n))
            if not isinstance(datos, dict):
                raise ValueError("se esperaba un objeto JSON")
            respuesta = _a_json(self.dashboard.predecir(datos))
        except KeyError as e:
            return self._error(f"falta el dato {e}", 400)
        except (ValueError, TypeError) as e:
            return self._error(f"datos no válidos: {e}", 400)
        return self._json(respuesta)

    def log_request(self, code="-", size="-") -> None:  # en la consola solo las solicitudes con error
        if str(int(code) if str(code).isdigit() or hasattr(code, "value") else code).startswith(("4", "5")):
            super().log_request(code, size)


def _a_json(cuerpo: object) -> bytes:
    return json.dumps(cuerpo, ensure_ascii=False).encode()


def main(argv: list[str] | None = None) -> int:
    """Carga los modelos y levanta el servidor."""
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Dashboard de precios: mapa, 8 modelos y su precisión")
    p.add_argument("--puerto", type=int, default=8000)
    args = p.parse_args(argv)

    print("Cargando los modelos…", flush=True)
    try:
        dashboard = Dashboard(cargar_artefacto(), cargar_datos())
    except FileNotFoundError as e:
        print(e)
        return 1
    # no cambian mientras el servidor corre: se preparan una vez
    rutas = {"/api/propiedades": _a_json(dashboard.propiedades()), "/api/modelos": _a_json(dashboard.modelos()),
             "/api/prueba": _a_json(dashboard.prueba())}

    servidor = ThreadingHTTPServer(("127.0.0.1", args.puerto), partial(Manejador, rutas=rutas, dashboard=dashboard))
    print(f"{len(dashboard.nombres)} modelos listos. Abrir http://localhost:{args.puerto}  (Ctrl+C para salir)",
          flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
