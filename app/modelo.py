"""Modelo para la app: el mismo pipeline y los hiperparámetros elegidos en el notebook.

Copia de la sección 5 de notebooks/proyecto_ml_grupo8.ipynb (preprocesador + SelectKBest +
Random Forest con el objetivo en log). Si el notebook cambia de modelo o de hiperparámetros,
actualizar también este archivo.

Aquí el modelo se entrena con TODAS las filas (entrenamiento + prueba): la evaluación ya se
hizo en el notebook y, una vez elegido el modelo, se reentrena con todos los datos disponibles.

# Prompt IA (Claude Code): "Can we make a small frontend that consists of a map, shows the dataset
# as points based on their coordinates, and lets you add a pin to predict a new property value?"
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin
from sklearn.compose import ColumnTransformer, TransformedTargetRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.feature_selection import SelectKBest, f_regression
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

from procesamiento.consolidar_datos import CENTROS

DATASET = Path(__file__).resolve().parents[1] / "data" / "dataset_modelado.csv"
SEED = 42

ASIMETRICAS = ["area_total_m2", "area_construida_m2", "alicuota_usd"]
OTRAS_NUM = ["habitaciones", "banos", "medios_banos", "parqueaderos", "pisos", "antiguedad_anios", "latitud", "longitud"]
BINARIAS = ["a_estrenar", "coordenadas_exactas"]
CATEGORICAS = ["tipo_inmueble", "zona"]
AMENIDADES = ["amenidades"]
PREDICTORES = ASIMETRICAS + OTRAS_NUM + BINARIAS + CATEGORICAS + AMENIDADES
OBJETIVO = "precio_usd"


class AmenidadesFrecuentes(BaseEstimator, TransformerMixin):
    """Lista "a|b|c" -> columnas 0/1 para las `n` amenidades más frecuentes en el fit (sin lista = NaN)."""

    def __init__(self, n=30):
        self.n = n

    @staticmethod
    def _listas(X):
        return [set(v.split("|")) if isinstance(v, str) else None for v in np.asarray(X, dtype=object).ravel()]

    def fit(self, X, y=None):
        conteo = pd.Series([a for l in self._listas(X) if l for a in l]).value_counts()
        orden = sorted(conteo.items(), key=lambda par: (-par[1], par[0]))
        self.items_ = [a for a, _ in orden[: self.n]]
        return self

    def transform(self, X):
        filas = [[np.nan] * len(self.items_) if l is None else [float(a in l) for a in self.items_]
                 for l in self._listas(X)]
        return np.array(filas, dtype=float).reshape(-1, len(self.items_))

    def get_feature_names_out(self, input_features=None):
        return np.array([f"am_{a}" for a in self.items_], dtype=object)


def preprocesador(n_amenidades=30):
    return ColumnTransformer([
        ("asim", Pipeline([("log", FunctionTransformer(np.log1p, feature_names_out="one-to-one")),
                           ("imp", SimpleImputer(strategy="median", add_indicator=True)),
                           ("esc", StandardScaler())]), ASIMETRICAS),
        ("num", Pipeline([("imp", SimpleImputer(strategy="median", add_indicator=True)),
                          ("esc", StandardScaler())]), OTRAS_NUM),
        ("bin", SimpleImputer(strategy="most_frequent"), BINARIAS),
        ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAS),
        ("amen", Pipeline([("top", AmenidadesFrecuentes(n_amenidades)),
                           ("imp", SimpleImputer(strategy="most_frequent"))]), AMENIDADES),
    ], verbose_feature_names_out=False)


def modelo_elegido():
    """Random Forest con los hiperparámetros que eligió la validación cruzada del notebook."""
    rf = RandomForestRegressor(n_estimators=300, max_features=0.66, min_samples_leaf=1, random_state=SEED, n_jobs=-1)
    pipe = Pipeline([("pre", preprocesador()), ("sel", SelectKBest(f_regression, k="all")), ("modelo", rf)])
    return TransformedTargetRegressor(regressor=pipe, func=np.log, inverse_func=np.exp)


def cargar_datos() -> pd.DataFrame:
    return pd.read_csv(DATASET)


def entrenar(df: pd.DataFrame):
    return modelo_elegido().fit(df[PREDICTORES], df[OBJETIVO])


def zona_mas_cercana(lat: float, lon: float) -> str:
    """Zona cuyo centro está más cerca del punto (como en procesamiento/consolidar_datos.py)."""
    return min(CENTROS, key=lambda z: math.hypot(lat - CENTROS[z][0],
                                                 (lon - CENTROS[z][1]) * math.cos(math.radians(CENTROS[z][0]))))


def fila_desde_formulario(datos: dict) -> pd.DataFrame:
    """Una fila con las columnas del modelo; lo que no se indica queda vacío y lo imputa el pipeline."""
    def num(clave):
        v = datos.get(clave)
        return float(v) if v not in (None, "") else np.nan

    lat, lon = float(datos["latitud"]), float(datos["longitud"])
    antiguedad = num("antiguedad_anios")
    amenidades = datos.get("amenidades")
    fila = {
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
        "tipo_inmueble": datos.get("tipo_inmueble") or "Casa",
        "zona": datos.get("zona") or zona_mas_cercana(lat, lon),
        # lista vacía o ausente = no se sabe (igual que un aviso sin lista)
        "amenidades": "|".join(sorted(amenidades)) if amenidades else None,
    }
    return pd.DataFrame([fila], columns=PREDICTORES)
