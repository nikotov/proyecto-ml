"""
Clean and consolidate all Plusvalia data into one file.

Inputs (nothing is modified):
    data/interim/casas_listado.csv           houses from the listing pages   (scrapers/listado_casas.py)
    data/interim/departamentos_listado.csv   apartments from the listing pages (scrapers/listado_departamentos.py)
    data/interim/fichas.csv                  both, from each listing's own page (scrapers/fichas)

Output:
    data/propiedades_plusvalia.csv           one row per property, houses and apartments
    data/reportes/conteos_filtros.csv        rows before/after each filter (for the report)
    data/reportes/cobertura.csv              usable rows by zone and type
    data/reportes/faltantes.csv              % missing per column, by type

Duplicate listings are removed (see `marcar_duplicados`); the copy that is kept
lists the removed ids in `problemas`. No other row is deleted: rows that should
not be used get excluir=True, and `problemas` says, for every row, what was wrong
or what was changed (separated by "; "). For analysis use:  df[~df.excluir]

Scope (course spec): houses and apartments for sale, priced in USD, in Cumbayá,
Tumbaco and Puembo. Land (terrenos), rentals and listings outside the sector are
excluded, and the reason is recorded in `problemas`.

No personal data: neither the advertiser's name nor the free-text description is
kept (descriptions often carry agents' names and phone numbers); any contact detail
left in titles or addresses is replaced by a placeholder.

Column notes
    area_total_m2       what Plusvalia calls "m² tot.": the LAND for a house, the
                        listing's total area (incl. terraces) for an apartment
    area_construida_m2  built / covered area ("m² cub.")
    coordenadas_exactas False when Plusvalia only gives an approximate (zone) pin
    tiene_ficha         True when the listing's own page was scraped (scrapers/fichas);
                        without it there are no coordinates, description, title, etc.
    precio_m2_usd is not exported on purpose: it is computed from the price and
    would leak the target into a price model.

Usage (from the project root):
    python -m procesamiento.consolidar_datos
    python -m procesamiento.consolidar_datos --excel
"""

# Prompt IA (Claude Code), modificaciones de este archivo:
#   "Write the cleaning script and help me consolidate all into a single file"
#   "Okay can we also get rid of duplicates" (deduplicación difusa sin encadenamiento)
#   "Built area equal to land area should be missing"
#   "Conteos antes/después de cada filtro, excluir terrenos y alquileres, sin datos personales"
#   "Yes please" (reglas de consistencia: tipo y áreas según el título, avisos que no son una
#   sola vivienda, terrenos con dígitos repetidos y precio por m² imposible)
from __future__ import annotations

import argparse
import math
import re
from pathlib import Path

import pandas as pd

from scrapers.fichas.domain.texto import parse_numero, quitar_contactos

PROYECTO = Path(__file__).resolve().parents[1]
INTERIM = PROYECTO / "data" / "interim"
CASAS = INTERIM / "casas_listado.csv"
DEPARTAMENTOS = INTERIM / "departamentos_listado.csv"
FICHAS = INTERIM / "fichas.csv"
SALIDA = PROYECTO / "data" / "propiedades_plusvalia.csv"
REPORTES = PROYECTO / "data" / "reportes"
FUENTE = "plusvalia.com"

COLUMNAS = [
    "id", "fuente", "url", "tipo_inmueble", "operacion", "zona", "precio_usd", "alicuota_usd",
    "area_total_m2", "area_construida_m2", "habitaciones", "banos", "medios_banos",
    "parqueaderos", "pisos", "antiguedad_anios", "a_estrenar",
    "latitud", "longitud", "coordenadas_exactas", "direccion",
    "titulo", "amenidades",
    "fecha_publicacion", "publicado_hace_dias", "fecha_scraping",
    "tiene_ficha", "excluir", "problemas",
]
DATOS = COLUMNAS[COLUMNAS.index("tipo_inmueble"):COLUMNAS.index("fecha_scraping")]  # describe the property

# Rough centres of each zone (median of the exact pins). A pin more than
# MAX_KM from all three is somewhere else (Quito city, Valle de los Chillos...).
CENTROS = {"Cumbayá": (-0.203, -78.433), "Tumbaco": (-0.211, -78.396), "Puembo": (-0.167, -78.373)}
MAX_KM = 8
# An "exact" pin shared by this many listings is a zone's default point, not a real location.
PIN_COMPARTIDO = 15

# Below this the "price" is a monthly rent or a typo (cheapest real sale ~ $60k).
PRECIO_MINIMO_VENTA = 20_000

# Land listed as a house/apartment. The title must START with terreno/lote (a title
# like "Casa con amplio terreno" is a house) and must not mention a dwelling
# ("Terreno con casa de 348 m²" is a house sold with its land: kept, see docs).
TITULO_TERRENO = r"^\s*(?:venta\s+de\s+|se\s+vende\s+)?(?:terreno|lote)s?\b"
TITULO_VIVIENDA = r"\b(?:casa|departamento|depto|suite|vivienda|villa)\b"

# ---- consistency rules (see `reglas_consistencia`; each change is noted in `problemas`)
# Areas stated in the title. Only tight phrasings count: "1.067 m² de terreno",
# "terreno de 3570 m²", "267 m de construcción". Looser ones ("296 m² Const. 408 m².
# Terreno") are ambiguous and are left alone.
_NUM = r"(\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d{1,2})?)"
_M2 = r"\s*m(?:²|2|ts2?)?\.?"
TITULO_TERRENO_M2 = [_NUM + _M2 + r"\s+de\s+terreno\b",
                     r"\bterreno\s+de\s+" + _NUM + _M2 + r"(?!\w)"]
TITULO_CONSTRUIDA_M2 = [_NUM + _M2 + r"\s+de\s+construcci[oó]n\b",
                        r"\bconstrucci[oó]n\s+de\s+" + _NUM + _M2 + r"(?!\w)"]
# A house's land field this close to its built area is the built area typed twice.
TOLERANCIA_TERRENO_ES_CONSTRUIDA = 0.10

# Listed as one type, but the title says the other.
TITULO_ES_CASA = r"\b(?:casa|quinta|villa)\b"
TITULO_ES_DEPARTAMENTO = r"\b(?:departamento|depto|suite|penthouse|loft|d[uú]plex)\b"
TITULO_DEPARTAMENTO_ESTRICTO = r"\b(?:departamento|depto|penthouse)\b"  # "Casa ... con Suite" is a house

# Not the sale of one finished dwelling, so the price is not comparable.
NO_ES_UNA_UNIDAD = [
    (r"\bdepartamentos\b.*\bcasas\b|\bcasas\b.*\bdepartamentos\b", "aviso de varios tipos de unidad"),
    (r"\bpara\s+construir\b", "se vende el terreno/derecho para construir"),
    (r"\bderechos\s+y\s+acciones\b", "venta de derechos y acciones, no de la propiedad completa"),
    (r"\b(?:espa[ñn]a|mediterr[aá]neo|miami|florida)\b", "propiedad fuera del país")  # not "Hacienda Málaga" (Cumbayá),
]
# Price per built m² outside this range is a typo (the 99.9th percentile is ~5,500;
# new luxury builds in the valley sell well below 10,000).
PRECIO_M2_RANGO = (150, 10_000)

# Two listings are the same property when they have the same type and price,
# bedrooms/bathrooms that don't contradict each other, and either areas within
# this fraction of each other or the same exact map pin.
TOLERANCIA_AREA = 0.03

# (column, property type or None for both, min, max): values outside become NaN.
RANGOS = [
    ("area_total_m2", "Casa", 50, 20_000),          # more = digits typed twice (92,795 m² for a $440k house)
    ("area_total_m2", "Departamento", 20, 2_000),   # bigger = the building's lot
    ("area_construida_m2", "Casa", 40, 5_000),
    ("area_construida_m2", "Departamento", 20, 1_000),
    ("habitaciones", "Casa", 1, 15),
    ("banos", "Departamento", 1, 6),
    ("parqueaderos", "Casa", 0, 20),
    ("parqueaderos", "Departamento", 0, 6),
    ("medios_banos", None, 0, 4),
    ("pisos", "Casa", 1, 5),
    ("pisos", "Departamento", 1, 40),
    ("alicuota_usd", None, 2, 3_000),   # $1 is a placeholder; huge = the price typed in
]


# ------------------------------------------------------------------ text fixes

def arreglar_texto(s):
    if not isinstance(s, str):
        return s
    # "3. 500. 000" -> "3.500.000"   (a space was inserted after every period)
    s = re.sub(r"(\d)\. (?=\d{3}\b)", r"\1.", s)
    s = re.sub(r"(\d)\. (?=\d{3}\b)", r"\1.", s)  # second pass for 1. 200. 000
    # "326. 36 m2" -> "326.36 m2"   (decimals followed by a unit)
    s = re.sub(r"(\d)\. (\d{1,2}\s?(?:m2|m²|mts|metros|%))", r"\1.\2", s, flags=re.I)
    # broken encoding seen in the data (the original byte is lost, so fix known words)
    s = re.sub(r"gÃ(?=[ei])", "gü", s)          # AntigÃedad, bilingÃes
    s = s.replace("mÃquinas", "máquinas").replace("Ã", "×")  # 12Ã4 m
    s = s.replace("&quot;", '"').replace("&amp;", "&")
    return s.strip() or None


# ------------------------------------------------------------------ loading

def cargar_listados() -> pd.DataFrame:
    """Both listing exports, renamed to the common columns."""
    c = pd.read_csv(CASAS)
    casas = pd.DataFrame({
        "id": c["id"], "url": c["url"], "tipo_inmueble": "Casa", "operacion": c["operacion"],
        "zona": c["zona_busqueda"], "precio_usd": c["precio_usd"], "alicuota_usd": c["alicuota_usd"],
        "area_total_m2": c["area_total_m2"], "area_construida_m2": c["area_construida_m2"],
        "habitaciones": c["habitaciones"], "banos": c["banos"], "parqueaderos": c["parqueaderos"],
        "direccion": c["direccion"],
        "fecha_scraping": c["fecha_scraping"],
    })
    d = pd.read_csv(DEPARTAMENTOS)
    deptos = pd.DataFrame({
        "id": d["id"], "url": d["url"], "tipo_inmueble": "Departamento", "operacion": d["operacion"],
        "zona": d["zona_busqueda"], "precio_usd": d["precio_usd"],
        "area_total_m2": d["area_total_m2"],
        # the detail page's built area is more precise; fall back to "m² cub."
        "area_construida_m2": d["area_construida_m2"].fillna(d["area_cubierta_m2"]),
        "habitaciones": d["habitaciones"], "banos": d["banos"], "parqueaderos": d["parqueaderos"],
        "antiguedad_anios": d["antiguedad_anios"],
        "a_estrenar": d["antiguedad_fuente"].map({"a_estrenar_ficha": True, "ficha": False}),
        "latitud": d.get("latitud"), "longitud": d.get("longitud"),
        "fecha_scraping": d["fecha_scraping"],
    })
    return pd.concat([casas, deptos], ignore_index=True)


def unir_fichas(lis: pd.DataFrame) -> pd.DataFrame:
    """Listing + detail page. The detail page wins wherever it has a value."""
    f = pd.read_csv(FICHAS) if FICHAS.exists() else pd.DataFrame(columns=["id"])
    f = f[f.get("estado_aviso", pd.Series("activo", index=f.index)).eq("activo")]
    m = lis.merge(f, on="id", how="left", suffixes=("", "_f"), indicator=True)
    ficha = m["_merge"].eq("both")

    def de_ficha(col_ficha, col_lista=None):
        if col_ficha not in m:
            return m[col_lista] if col_lista else pd.Series(None, index=m.index, dtype=object)
        v = m[col_ficha].where(ficha)
        if col_lista is None or col_lista not in m:
            return v
        return v.where(v.notna(), m[col_lista])

    # the detail page's price is newer, unless it failed to parse (e.g. $1)
    precio_ficha_ok = ficha & (m["precio_usd_f"] >= PRECIO_MINIMO_VENTA)

    df = pd.DataFrame({
        "id": m["id"], "fuente": FUENTE, "url": m["url"], "tipo_inmueble": m["tipo_inmueble"],
        "operacion": m["operacion"], "zona": m["zona"],
        "precio_usd": m["precio_usd_f"].where(precio_ficha_ok, m["precio_usd"]),
        "alicuota_usd": de_ficha("alicuota_usd_f", "alicuota_usd"),
        "area_total_m2": de_ficha("area_terreno_m2", "area_total_m2"),
        "area_construida_m2": de_ficha("area_construida_m2_f", "area_construida_m2"),
        "habitaciones": de_ficha("habitaciones_f", "habitaciones"),
        "banos": de_ficha("banos_f", "banos"),
        "medios_banos": de_ficha("medios_banos"),
        "parqueaderos": de_ficha("parqueaderos_f", "parqueaderos"),
        "pisos": de_ficha("pisos"),
        "antiguedad_anios": de_ficha("antiguedad_anios_f", "antiguedad_anios"),
        "a_estrenar": de_ficha("a_estrenar_f", "a_estrenar"),
        "latitud": de_ficha("latitud_f", "latitud"),
        "longitud": de_ficha("longitud_f", "longitud"),
        # nullable: becomes empty when a pin is discarded, even if every row has a value
        "coordenadas_exactas": m["ubicacion_visibilidad"].map({"EXACT": True, "ZONE": False}).astype("boolean"),
        "direccion": de_ficha("direccion_ficha", "direccion"),
        "titulo": de_ficha("titulo"),
        "amenidades": de_ficha("amenidades"),
        "fecha_publicacion": de_ficha("fecha_publicacion"),
        "publicado_hace_dias": de_ficha("publicado_hace_dias"),
        "fecha_scraping": de_ficha("fecha_detalle", "fecha_scraping"),
        "tiene_ficha": ficha,
    })
    cambio = precio_ficha_ok & m["precio_usd_f"].ne(m["precio_usd"])
    roto = ficha & ~precio_ficha_ok
    df["_notas"] = [
        [f"precio_actualizado (listado {a:,.0f} -> ficha {b:,.0f})"] if c
        else [f"precio_ficha_invalido (ficha {b:,.0f}, se usa el del listado)"] if r else []
        for a, b, c, r in zip(m["precio_usd"], m["precio_usd_f"], cambio, roto)
    ]
    return df


# ------------------------------------------------------------------ cleaning

def km_al_centro_mas_cercano(lat, lon) -> float:
    if pd.isna(lat) or pd.isna(lon):
        return float("nan")
    return min(math.hypot(lat - a, (lon - b) * math.cos(math.radians(a))) * 111.32
               for a, b in CENTROS.values())


# Exclusion filters, in the order they are applied and reported (conteos_filtros.csv).
# A row is counted under the first filter that removes it.
FILTROS = [
    ("no_es_venta", "Solo operación de venta"),
    ("sin_precio_usd", "Con precio en USD"),
    ("precio_no_es_venta", f"Precio ≥ ${PRECIO_MINIMO_VENTA:,} (fuera alquileres y errores)"),
    ("terreno", "Sin terrenos"),
    ("no_es_una_unidad", "Una sola vivienda terminada (fuera proyectos mixtos, derechos y acciones, exterior)"),
    ("fuera_del_sector", "Dentro del sector (Cumbayá, Tumbaco, Puembo)"),
    ("precio_m2_implausible", f"Precio por m² construido entre ${PRECIO_M2_RANGO[0]:,} y ${PRECIO_M2_RANGO[1]:,}"),
]


def _area_en_titulo(titulo: pd.Series, patrones: list[str]) -> pd.Series:
    """First area matched by one of the patterns, as a number (NaN when none)."""
    out = pd.Series(float("nan"), index=titulo.index)
    for patron in patrones:
        hallado = titulo.str.extract(patron, flags=re.I)[0].map(
            lambda s: parse_numero(s) if isinstance(s, str) else None).astype(float)
        out = out.fillna(hallado)
    return out


def reglas_consistencia(df: pd.DataFrame, nota) -> None:
    """Fix fields that the listing's own title contradicts (in place; every change noted).

    Applied to every row the same way, before splitting into train/test.
    """
    titulo = df["titulo"].map(arreglar_texto).fillna("")

    # type: an apartment whose title is clearly a house, and the reverse
    a_casa = (df["tipo_inmueble"].eq("Departamento") & titulo.str.contains(TITULO_ES_CASA, case=False)
              & ~titulo.str.contains(TITULO_ES_DEPARTAMENTO, case=False))
    a_depto = (df["tipo_inmueble"].eq("Casa") & titulo.str.contains(TITULO_DEPARTAMENTO_ESTRICTO, case=False)
               & ~titulo.str.contains(r"\bcasas?\b", case=False))
    nota(a_casa, "tipo_corregido (Departamento -> Casa, según el título)")
    nota(a_depto, "tipo_corregido (Casa -> Departamento, según el título)")
    df.loc[a_casa, "tipo_inmueble"] = "Casa"
    df.loc[a_depto, "tipo_inmueble"] = "Departamento"
    casa = df["tipo_inmueble"].eq("Casa")

    # built area written in the title fills a missing field
    t_con = _area_en_titulo(titulo, TITULO_CONSTRUIDA_M2)
    m = df["area_construida_m2"].isna() & t_con.notna()
    nota(m, lambda i: f"construida_desde_titulo (vacío -> {t_con[i]:,.0f})")
    df.loc[m, "area_construida_m2"] = t_con[m]

    # a house's land written in the title: fills a missing field, or replaces a
    # "land" that is really the built area (equal to it within 10%)
    t_ter = _area_en_titulo(titulo, TITULO_TERRENO_M2)
    total, con = df["area_total_m2"], df["area_construida_m2"]
    es_construida = total.notna() & con.notna() & ((total - con).abs() <= TOLERANCIA_TERRENO_ES_CONSTRUIDA * con)
    m = casa & t_ter.notna() & (t_ter > total.fillna(0)) & (total.isna() | es_construida)
    nota(m, lambda i: f"terreno_desde_titulo ({total[i]:,.0f} -> {t_ter[i]:,.0f})" if pd.notna(total[i])
         else f"terreno_desde_titulo (vacío -> {t_ter[i]:,.0f})")
    df.loc[m, "area_total_m2"] = t_ter[m]
    otro = casa & t_ter.notna() & total.notna() & ~m & ~((t_ter - total).abs() <= 0.25 * total)
    nota(otro, lambda i: f"terreno_titulo_distinto (título {t_ter[i]:,.0f} vs {total[i]:,.0f}, se deja el campo: revisar)")


def no_es_una_unidad(df: pd.DataFrame) -> pd.Series:
    """Reason (or "") why a listing is not the sale of one finished dwelling."""
    titulo = df["titulo"].map(arreglar_texto).fillna("")
    motivo = pd.Series("", index=df.index)
    for patron, texto in NO_ES_UNA_UNIDAD:
        m = titulo.str.contains(patron, case=False) & motivo.eq("")
        motivo[m] = texto
    return motivo


def precio_m2(df: pd.DataFrame) -> pd.Series:
    """Price per built m² (an apartment's total area when built is missing)."""
    area = df["area_construida_m2"].fillna(df["area_total_m2"].where(df["tipo_inmueble"].eq("Departamento")))
    return df["precio_usd"] / area


def es_terreno(df: pd.DataFrame) -> pd.Series:
    """Land listings filed as a house or apartment (see TITULO_TERRENO)."""
    titulo = df["titulo"].fillna("")
    return (titulo.str.contains(TITULO_TERRENO, case=False)
            & ~titulo.str.contains(TITULO_VIVIENDA, case=False))


def limpiar(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    notas = df["_notas"]
    motivo = pd.Series("", index=df.index)  # first filter that excludes the row

    def nota(mask, texto):
        for i in df.index[mask]:
            notas[i].append(texto(i) if callable(texto) else texto)

    def excluye(mask, filtro, texto):
        nota(mask, texto)
        motivo[mask & motivo.eq("")] = filtro

    # 1. scope: sale only, USD price, no rentals, no land, inside the sector
    excluye(df["operacion"].ne("venta"), "no_es_venta",
            lambda i: f"no_es_venta (operación {df.at[i, 'operacion']})")
    excluye(df["precio_usd"].isna(), "sin_precio_usd", "sin_precio_usd (sin precio o en otra moneda)")
    m = df["precio_usd"] < PRECIO_MINIMO_VENTA
    excluye(m, "precio_no_es_venta", lambda i: f"precio_no_es_venta ({df.at[i, 'precio_usd']:,.0f}: alquiler o error)")
    excluye(es_terreno(df), "terreno", "terreno (el aviso es de un terreno, no de una vivienda)")
    razon = no_es_una_unidad(df)
    excluye(razon.ne(""), "no_es_una_unidad", lambda i: f"no_es_una_unidad ({razon[i]})")
    excluye(~df["zona"].isin(CENTROS), "fuera_del_sector",
            lambda i: f"fuera_del_sector (zona {df.at[i, 'zona']})")
    m = df["titulo"].str.contains(r"\b(?:arriendo|alquiler|en renta|renta/venta)\b",
                                  case=False, na=False) & motivo.eq("")
    nota(m, "titulo_menciona_renta (revisar)")

    # 2. fields the title contradicts (type, areas), then impossible values -> NaN
    reglas_consistencia(df, nota)
    casa = df["tipo_inmueble"].eq("Casa")
    for col, tipo, lo, hi in RANGOS:
        aplica = df["tipo_inmueble"].eq(tipo) if tipo else pd.Series(True, index=df.index)
        m = aplica & df[col].notna() & ~df[col].between(lo, hi)
        nota(m, lambda i, c=col: f"{c}_invalido ({df.at[i, c]:,.0f} -> vacío)")
        df.loc[m, col] = float("nan")

    # a house's built area identical to its land is almost always the land typed twice
    m = casa & df["area_construida_m2"].notna() & df["area_construida_m2"].eq(df["area_total_m2"])
    nota(m, lambda i: f"construida_igual_a_terreno ({df.at[i, 'area_construida_m2']:,.0f} -> vacío)")
    df.loc[m, "area_construida_m2"] = float("nan")

    m = df["area_construida_m2"] > df["area_total_m2"]
    nota(m & casa, "construida_mayor_que_terreno (posible con varios pisos)")
    nota(m & ~casa, "construida_mayor_que_total")

    # a price per m² no real sale has: a typo in the price or in the area
    ppm = precio_m2(df)
    lo, hi = PRECIO_M2_RANGO
    excluye(ppm.notna() & ~ppm.between(lo, hi), "precio_m2_implausible",
            lambda i: f"precio_m2_implausible ({ppm[i]:,.0f} USD/m²)")

    # 3. coordinates
    for col in ["latitud", "longitud"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    km = pd.Series([km_al_centro_mas_cercano(a, b) for a, b in zip(df["latitud"], df["longitud"])],
                   index=df.index)
    m = km > MAX_KM
    nota(m, lambda i: f"coordenadas_fuera_del_valle ({df.at[i, 'latitud']:.4f}, {df.at[i, 'longitud']:.4f} -> vacío)")
    df.loc[m, ["latitud", "longitud", "coordenadas_exactas"]] = None
    nota(df["coordenadas_exactas"].eq(False), "coordenadas_aproximadas (pin de zona)")
    # Some "exact" pins are a zone's default point (e.g. 53 listings on Tumbaco's centre).
    # A building can hold ~10 listed units, so only heavily shared pins are treated as approximate.
    pin = df["latitud"].round(6).astype(str) + "," + df["longitud"].round(6).astype(str)
    veces = pin.map(pin[df["latitud"].notna()].value_counts()).fillna(0)
    m = df["coordenadas_exactas"].eq(True) & (veces >= PIN_COMPARTIDO)
    nota(m, lambda i: f"pin_compartido ({int(veces[i])} avisos en el mismo punto, se trata como aproximado)")
    df.loc[m, "coordenadas_exactas"] = False
    nota(df["latitud"].isna() & ~m, "sin_coordenadas")

    # 4. old listings (may no longer be for sale)
    nota(df["publicado_hace_dias"] > 3 * 365,
         lambda i: f"aviso_antiguo ({int(df.at[i, 'publicado_hace_dias'])} días publicado)")

    # 5. text and formats
    for col in ["titulo", "direccion", "amenidades"]:
        df[col] = df[col].map(arreglar_texto)
    # no personal data: contact details written into the text are masked
    for col in ["titulo", "direccion"]:
        df[col] = df[col].map(lambda s: quitar_contactos(s) if isinstance(s, str) else s)
    # all scrape dates are Ecuador local time: "2026-11-29T00:24:37-05:00" -> "2026-11-29 00:24"
    df["fecha_scraping"] = df["fecha_scraping"].astype(str).str.replace("T", " ").str[:16]
    for col in ["habitaciones", "banos", "medios_banos", "parqueaderos", "pisos",
                "antiguedad_anios", "publicado_hace_dias"]:
        df[col] = pd.to_numeric(df[col]).round().astype("Int64")
    for col in ["a_estrenar", "coordenadas_exactas", "tiene_ficha"]:
        df[col] = df[col].map({True: True, False: False, "True": True, "False": False}).astype("boolean")

    df["excluir"] = motivo.ne("")
    df["_motivo"] = motivo
    return df


MAX_DISTANCIA_PINES_KM = 0.5


def _compatibles(a, b) -> bool:
    return pd.isna(a) or pd.isna(b) or a == b


def _area_cercana(a, b) -> bool:
    return pd.notna(a) and pd.notna(b) and abs(a - b) <= TOLERANCIA_AREA * max(a, b)


def _area_compatible(a, b) -> bool:
    return pd.isna(a) or pd.isna(b) or _area_cercana(a, b)


def _exacta(v) -> bool:
    return v is not pd.NA and v is not None and bool(v)


def _km_entre(a, b) -> float | None:
    """Distance between two exact pins; None when either pin is missing or approximate."""
    if not (_exacta(a.coordenadas_exactas) and _exacta(b.coordenadas_exactas)):
        return None
    return math.hypot(a.latitud - b.latitud, (a.longitud - b.longitud) * math.cos(math.radians(a.latitud))) * 111.32


def es_la_misma(a, b) -> bool:
    """Two listings (same type and price) describe the same property.

    Nothing may contradict (bedrooms, bathrooms, built area within 3%, exact pins
    within 500 m) and something must positively match (land/total area within 3%,
    or the same exact pin).
    """
    if not (_compatibles(a.habitaciones, b.habitaciones) and _compatibles(a.banos, b.banos)
            and _area_compatible(a.area_construida_m2, b.area_construida_m2)
            and _area_compatible(a.area_total_m2, b.area_total_m2)):
        return False
    km = _km_entre(a, b)
    if km is not None and km > MAX_DISTANCIA_PINES_KM:
        return False
    return _area_cercana(a.area_total_m2, b.area_total_m2) or (km is not None and km < 0.001)


def marcar_duplicados(df: pd.DataFrame) -> pd.Series:
    """The same property listed more than once (usually by different agents).

    Within each (type, price), listings are taken from most to least complete;
    each one joins the first group whose kept listing `es_la_misma`, otherwise it
    starts a new group. Comparing only with the kept listing avoids chaining
    (A~B and B~C merging A and C although they differ).

    Returns:
        True for the rows to drop.
    """
    completo = (df["tiene_ficha"].fillna(False).astype(int) * 100
                + df["coordenadas_exactas"].fillna(False).astype(int) * 10
                + df[DATOS].notna().sum(axis=1))
    quitar = pd.Series(False, index=df.index)
    candidatos = df[~df["excluir"] & df["precio_usd"].notna()].assign(_c=completo)
    for _, g in candidatos.groupby(["tipo_inmueble", "precio_usd"]):
        if len(g) < 2:
            continue
        grupos: list[tuple[object, list[int]]] = []  # (kept row, ids of its duplicates)
        for fila in g.sort_values(["_c", "id"], ascending=False).itertuples():
            for mejor, otros in grupos:
                if es_la_misma(mejor, fila):
                    otros.append(fila.Index)
                    break
            else:
                grupos.append((fila, []))
        for mejor, otros in grupos:
            if otros:
                df.at[mejor.Index, "_notas"].append(
                    "tiene_duplicados (ids " + ", ".join(str(df.at[i, "id"]) for i in otros) + ")")
                quitar[otros] = True
    return quitar


# ------------------------------------------------------------------ main

def resumen(df: pd.DataFrame):
    print(f"\n{len(df)} propiedades  ->  {(~df.excluir).sum()} utilizables, {df.excluir.sum()} excluidas\n")
    u = df[~df.excluir]
    t = u.groupby(["tipo_inmueble", "zona"]).agg(
        propiedades=("id", "size"),
        con_ficha=("tiene_ficha", lambda s: s.fillna(False).mean()),
        con_coordenadas=("latitud", lambda s: s.notna().mean()),
        coordenadas_exactas=("coordenadas_exactas", lambda s: s.fillna(False).mean()),
    )
    print((t.assign(**{c: (t[c] * 100).round().astype(int).astype(str) + "%" for c in t.columns[1:]})).to_string())
    tipos = df["problemas"].str.split("; ").explode().str.extract(r"^([\w_]+)")[0].dropna()
    print("\nProblemas encontrados (filas):")
    print(tipos.value_counts().rename_axis(None).to_string())


def conteos(df: pd.DataFrame, duplicados: pd.Series) -> pd.DataFrame:
    """Rows before and after each filter, in the order they are applied."""
    filas, n = [("Avisos de venta en los listados (ids únicos)", len(df), len(df), 0)], len(df)
    for filtro, paso in FILTROS:
        quitadas = int(df["_motivo"].eq(filtro).sum())
        filas.append((paso, n, n - quitadas, quitadas))
        n -= quitadas
    quitadas = int(duplicados.sum())
    filas.append(("Sin duplicados (misma propiedad en varios avisos)", n, n - quitadas, quitadas))
    return pd.DataFrame(filas, columns=["paso", "filas_antes", "filas_despues", "eliminadas"])


def guardar_reportes(df: pd.DataFrame, pasos: pd.DataFrame, carpeta: Path) -> None:
    carpeta.mkdir(parents=True, exist_ok=True)
    pasos.to_csv(carpeta / "conteos_filtros.csv", index=False, encoding="utf-8")
    u = df[~df.excluir]
    cobertura = (u.groupby(["zona", "tipo_inmueble"]).size().unstack(fill_value=0)
                 .assign(Total=lambda x: x.sum(axis=1)))
    cobertura.loc["Total"] = cobertura.sum()
    cobertura.to_csv(carpeta / "cobertura.csv", encoding="utf-8")
    faltantes = (u[DATOS].isna().groupby(u["tipo_inmueble"]).mean().T * 100).round(1)
    faltantes["Total"] = (u[DATOS].isna().mean() * 100).round(1)
    faltantes.rename_axis("columna").to_csv(carpeta / "faltantes.csv", encoding="utf-8")


def main(argv=None):
    p = argparse.ArgumentParser(description="Limpia y consolida los datos de Plusvalia en un solo archivo")
    p.add_argument("--salida", type=Path, default=SALIDA)
    p.add_argument("--excel", action="store_true", help="Guardar también una copia .xlsx")
    args = p.parse_args(argv)

    lis = cargar_listados()
    assert not lis["id"].duplicated().any(), "the same id appears in houses and apartments"
    df = limpiar(unir_fichas(lis))
    duplicados = marcar_duplicados(df)
    pasos = conteos(df, duplicados)
    df = df[~duplicados].reset_index(drop=True)
    df["problemas"] = df["_notas"].map("; ".join)
    df = df[COLUMNAS]
    print(pasos.to_string(index=False))

    args.salida.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(args.salida, index=False, encoding="utf-8-sig")  # utf-8-sig so Excel shows tildes
    if args.excel:
        df.to_excel(args.salida.with_suffix(".xlsx"), index=False)
    guardar_reportes(df, pasos, REPORTES)
    resumen(df)
    print(f"\n✔ Guardado en {args.salida} (reportes en {REPORTES})")


if __name__ == "__main__":
    main()
