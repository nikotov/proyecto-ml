# scrapers/fichas — fichas de casas y departamentos (Plusvalía)

## Propósito

Completa los avisos que sacaron los scrapers de listado (`data/raw/casas_listado_progreso.json` y `data/raw/departamentos_listado_progreso.json`) visitando la **ficha** de cada uno, para obtener lo que el listado no trae:

- coordenadas (`latitud`, `longitud`) y si el pin es exacto (`ubicacion_visibilidad = EXACT`)
- **m² de construcción** (`area_construida_m2`) separados del terreno (`area_terreno_m2`)
- antigüedad / a estrenar, número de pisos, medios baños
- alícuota, fecha de publicación y días publicada
- amenidades por grupo (Servicios, Ambientes, Exteriores, Características generales)
- título y descripción completos

El HTML de cada ficha se guarda comprimido (`.html.gz`, ~110 KB c/u, ~190 MB para todas) **fuera de OneDrive**, para poder re-parsear sin volver al sitio.

```mermaid
flowchart LR
    V1[data/raw/*_listado_progreso.json<br/>casas y departamentos] --> UC[EnriquecerCasasConFicha]
    UC -->|FuentePaginas| NAV[Firefox/Chrome + ritmo de solicitudes]
    NAV --> CACHE[(HTML .gz<br/>fuera de OneDrive)]
    CACHE --> P[ParserFichaPlusvalia<br/>avisoInfo JSON → HTML → regex]
    P --> DET[(data/raw/fichas_progreso.json)]
    DET --> CSV[data/interim/fichas.csv]
```

Estructura (hexagonal):

```text
scrapers/fichas/
├── domain/            # CasaListado (casa o departamento), DetalleFicha, fusión, parseo de texto, puertos (sin I/O)
├── application/       # caso de uso EnriquecerCasasConFicha
├── infrastructure/
│   ├── plusvalia/     # navegador (Playwright) + parser de la ficha
│   └── persistencia/  # caché gzip, checkpoint JSON, exportador CSV
├── config.py          # rutas desde variables de entorno
└── __main__.py        # CLI (composition root)
```

## Setup

Ver el README de la raíz (`pip install -r requirements.txt` y `python -m playwright install firefox`).
Por defecto usa Firefox de Playwright; `--navegador chrome` usa el Google Chrome instalado.

## Variables de entorno

Todas opcionales (ver `.env.example`; copiar a `scrapers/fichas/.env`). Rutas relativas se resuelven desde la raíz del proyecto.

| Variable | Default | Qué es |
|---|---|---|
| `LISTADO_CASAS_PATH` | `data/raw/casas_listado_progreso.json` | Listado de casas (solo lectura) |
| `LISTADO_DEPARTAMENTOS_PATH` | `data/raw/departamentos_listado_progreso.json` | Listado de departamentos (solo lectura) |
| `DETALLES_JSON_PATH` | `data/raw/fichas_progreso.json` | Checkpoint de fichas visitadas |
| `HTML_CACHE_DIR` | `~/scraping_cache/plusvalia_casas/html` | HTML crudo comprimido — **fuera de OneDrive** |
| `PERFIL_NAVEGADOR_DIR` | `~/scraping_cache/plusvalia_casas` | Carpeta de perfiles; se usa `perfil_firefox/` o `perfil_chrome/` (cookie de Cloudflare) — **fuera de OneDrive**. Si tu `.env` apuntaba a `.../perfil_chrome`, quítale esa última parte |
| `SALIDA_CSV_PATH` | `data/interim/fichas.csv` | Casas y departamentos con su ficha |

## Cómo correr

Desde la raíz del proyecto:

```bash
python -m scrapers.fichas --limite 5                    # prueba
python -m scrapers.fichas --tipo departamentos --limite 5 # prueba solo con departamentos
python -m scrapers.fichas                                # todas las pendientes (máx. 500 por corrida; repetir para seguir)
python -m scrapers.fichas --reparsear                    # tras mejorar el parser: re-lee el caché, sin navegador
python -m scrapers.fichas --solo-exportar                # regenerar el CSV
scrapers/correr_fichas.sh                                # todas en tandas de 450 y luego consolida
```

Se abre una ventana del navegador (puede quedar en otro escritorio). Si el sitio bloquea o pide una verificación (CAPTCHA), la corrida se detiene sin intentar evadirla; lo visitado ya quedó guardado. Ctrl+C en cualquier momento también guarda. Opciones de ritmo: `--delay`, `--pausa-cada`, `--max-solicitudes`, `--ligero`, `--rapido`.

`precio_m2_usd` no se exporta a propósito: se calcula con el precio y filtraría la variable objetivo al modelo.
