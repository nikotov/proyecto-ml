"""
Arma la tabla para el modelo a partir del dataset consolidado.

Entrada:  data/propiedades_plusvalia.csv   (procesamiento/consolidar_datos.py)
Salida:   data/dataset_modelado.csv        una fila por propiedad utilizable

Qué contiene
    id              solo para rastrear filas; NO es predictor
    grupo           para la partición train/test y los pliegues de CV (NO es predictor):
                    los avisos con el mismo pin exacto (mismo edificio o conjunto) quedan
                    del mismo lado, así el modelo no se evalúa con unidades "hermanas"
                    de las que vio al entrenar
    precio_usd      variable objetivo (precio de oferta, USD)
    predictores     tipo, zona, áreas, ambientes, antigüedad, alícuota, ubicación y
                    `amenidades`: lista normalizada "gimnasio|jardin|piscina" (vacío = el
                    aviso no trae lista). Cuáles amenidades se vuelven columnas 0/1 se
                    decide DENTRO del pipeline del notebook, solo con train, para no
                    filtrar información del conjunto de prueba.

Qué NO contiene, a propósito (fuga de información o datos irrelevantes)
    precio por m² (se calcula con el precio), url, título, dirección, fechas,
    días publicado (depende de cuánto tarda en venderse, no se conoce al tasar),
    `problemas`/`excluir` (notas de limpieza)

Uso (desde la raíz del proyecto):
    python -m procesamiento.preparar_modelado

# Prompt IA (Claude Code): "Prepara la tabla para el modelo: sin fuga del objetivo (nada de
# precio, precio por m², URLs ni IDs como predictores), amenidades listas para volverse
# variables binarias y un grupo para que unidades del mismo edificio no queden en train y test a la vez."
"""
from __future__ import annotations

import argparse
import re
import unicodedata
from pathlib import Path

import pandas as pd

PROYECTO = Path(__file__).resolve().parents[1]
ENTRADA = PROYECTO / "data" / "propiedades_plusvalia.csv"
SALIDA = PROYECTO / "data" / "dataset_modelado.csv"

# Decimales del pin para agrupar: 4 decimales ≈ 11 m, el tamaño de un edificio.
DECIMALES_GRUPO = 4

NUMERICAS = [
    "area_total_m2", "area_construida_m2", "habitaciones", "banos", "medios_banos",
    "parqueaderos", "pisos", "antiguedad_anios", "alicuota_usd", "latitud", "longitud",
]
CATEGORICAS = ["tipo_inmueble", "zona"]
BINARIAS = ["a_estrenar", "coordenadas_exactas"]
OBJETIVO = "precio_usd"


def _slug(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", texto.lower()).strip("_")


def items_amenidades(serie: pd.Series) -> pd.Series:
    """Cada aviso -> lista de amenidades ("Servicios: Gimnasio" -> "gimnasio").

    Se descartan los ítems con valor ("Número de pisos=2", "Bodega(s)=1"): son medidas,
    no presencia/ausencia, y las importantes ya son columnas propias.
    """
    def partir(s):
        if not isinstance(s, str):
            return []
        out = []
        for item in s.split("|"):
            item = item.strip()
            if not item or "=" in item or "M² de" in item:
                continue
            out.append(_slug(item.split(":", 1)[-1]))
        return sorted(set(out))
    return serie.map(partir)


def grupos(df: pd.DataFrame) -> pd.Series:
    """Pin exacto redondeado (mismo edificio/conjunto) o, si no hay pin exacto, el propio id."""
    exacta = df["coordenadas_exactas"].fillna(False).astype(bool) & df["latitud"].notna()
    pin = (df["tipo_inmueble"] + "|" + df["latitud"].round(DECIMALES_GRUPO).astype(str) + ","
           + df["longitud"].round(DECIMALES_GRUPO).astype(str))
    return pin.where(exacta, "id|" + df["id"].astype(str))


def preparar(df: pd.DataFrame) -> pd.DataFrame:
    u = df[~df["excluir"]].reset_index(drop=True)
    out = pd.concat([
        u[["id"]].assign(grupo=grupos(u)),
        u[CATEGORICAS],
        u[NUMERICAS],
        u[BINARIAS].astype("Float64"),
        items_amenidades(u["amenidades"]).map(lambda xs: "|".join(xs) or None)
                                          .where(u["amenidades"].notna()),
        u[[OBJETIVO]],
    ], axis=1)
    assert out[OBJETIVO].notna().all(), "hay filas sin precio"
    return out


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Arma data/dataset_modelado.csv")
    p.add_argument("--entrada", type=Path, default=ENTRADA)
    p.add_argument("--salida", type=Path, default=SALIDA)
    args = p.parse_args(argv)

    df = pd.read_csv(args.entrada)
    out = preparar(df)
    out.to_csv(args.salida, index=False, encoding="utf-8")
    n_grupos = out["grupo"].nunique()
    en_edificios = out["grupo"].duplicated(keep=False).sum()
    print(f"✔ {len(out)} filas, {out.shape[1]} columnas -> {args.salida}")
    print(f"  {n_grupos} grupos; {en_edificios} avisos comparten edificio/conjunto con otro")
    n_items = out["amenidades"].str.split("|").explode().nunique()
    print(f"  {n_items} amenidades distintas; {out['amenidades'].isna().mean():.1%} de avisos sin lista")


if __name__ == "__main__":
    main()
