# scraper_v2 — fichas de casas (Plusvalía)

## Propósito

Completa las casas que el scraper v1 sacó del listado (`progreso_scraper.json`) visitando la **ficha** de cada una, para obtener lo que el listado no trae:

- coordenadas (`latitud`, `longitud`) y si el pin es exacto (`ubicacion_visibilidad = EXACT`)
- **m² de construcción** (`area_construida_m2`) separados del terreno (`area_terreno_m2`)
- antigüedad / a estrenar, número de pisos, medios baños
- alícuota, fecha de publicación y días publicada
- amenidades por grupo (Servicios, Ambientes, Exteriores, Características generales)
- título y descripción completos

El HTML de cada ficha se guarda comprimido (`.html.gz`, ~110 KB c/u, ~190 MB para todas) **fuera de OneDrive**, para poder re-parsear sin volver al sitio.

```mermaid
flowchart LR
    V1[progreso_scraper.json<br/>listado v1] --> UC[EnriquecerCasasConFicha]
    UC -->|FuentePaginas| NAV[Chrome + ritmo anti-bloqueo]
    NAV --> CACHE[(HTML .gz<br/>fuera de OneDrive)]
    CACHE --> P[ParserFichaPlusvalia<br/>avisoInfo JSON → HTML → regex]
    P --> DET[(detalles_fichas.json)]
    DET --> CSV[data/casas_detalle.csv]
```

Estructura (hexagonal):

```text
scraper_v2/
├── domain/            # CasaListado, DetalleFicha, fusión, parseo de texto, puertos (sin I/O)
├── application/       # caso de uso EnriquecerCasasConFicha
├── infrastructure/
│   ├── plusvalia/     # navegador (Playwright) + parser de la ficha
│   └── persistencia/  # caché gzip, checkpoint JSON, exportador CSV
├── config.py          # rutas desde variables de entorno
└── __main__.py        # CLI (composition root)
```

## Setup

```bash
pip install -r scraper_v2/requirements.txt
```

Usa el Google Chrome instalado. Si no hay Chrome: `python -m playwright install chromium`.

## Variables de entorno

Todas opcionales (ver `.env.example`; copiar a `scraper_v2/.env`). Rutas relativas se resuelven desde la raíz del proyecto.

| Variable | Default | Qué es |
|---|---|---|
| `PROGRESO_V1_PATH` | `progreso_scraper.json` | Listado de v1 (solo lectura) |
| `DETALLES_JSON_PATH` | `scraper_v2/data/detalles_fichas.json` | Checkpoint de fichas visitadas |
| `HTML_CACHE_DIR` | `~/scraping_cache/plusvalia_casas/html` | HTML crudo comprimido — **fuera de OneDrive** |
| `PERFIL_NAVEGADOR_DIR` | `~/scraping_cache/plusvalia_casas/perfil_chrome` | Perfil de Chrome (cookie de Cloudflare) — **fuera de OneDrive** |
| `SALIDA_CSV_PATH` | `scraper_v2/data/casas_detalle.csv` | Dataset final |

## Cómo correr

Desde la raíz del proyecto:

```bash
python -m scraper_v2 --limite 5 --semilla 42   # prueba
python -m scraper_v2                           # todas las pendientes (máx. 500 por corrida; repetir para seguir)
python -m scraper_v2 --reparsear               # tras mejorar el parser: re-lee el caché, sin navegador
python -m scraper_v2 --solo-exportar           # regenerar el CSV
```

Se abre una ventana de Chrome; si aparece un captcha, resolverlo ahí. Ctrl+C en cualquier momento: lo visitado ya quedó guardado. Opciones anti-bloqueo iguales a v1 (`--delay`, `--pausa-cada`, `--max-solicitudes`, `--ligero`, `--proxy`).

`precio_m2_usd` no se exporta a propósito: se calcula con el precio y filtraría la variable objetivo al modelo.
