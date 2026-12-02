# Property prices: Cumbayá · Tumbaco · Puembo

Houses and apartments for sale from **Plusvalia.com**, cleaned into one file for modelling:
[`data/propiedades_plusvalia.csv`](data/propiedades_plusvalia.csv).

## Layout

```
proyecto-ml/
├── scrapers/
│   ├── listado_casas.py           1. houses from the search results pages
│   ├── listado_departamentos.py   1. apartments from the search results pages
│   ├── fichas/                    2. each listing's own page: coordinates, built area, description…
│   └── correr_fichas.sh              runs step 2 in batches, then step 3
├── procesamiento/
│   └── consolidar_datos.py        3. merge, clean and de-duplicate into one file
└── data/
    ├── raw/        scraper progress (source of truth; the scrapers resume from here)
    ├── interim/    each scraper's export (.csv / .xlsx)
    ├── logs/       run logs (not in git)
    └── propiedades_plusvalia.csv   ← final dataset
```

## Setup (once)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install firefox     # default browser for every scraper
```

Google Chrome also works (`--navegador chrome`) if it is installed.

## Run the pipeline

All commands run from the project root, with the venv active.

```bash
# 1. Listings (fast: ~30-40 pages per zone). Both resume where they stopped.
python -m scrapers.listado_casas
python -m scrapers.listado_departamentos

# 2. Detail pages for every listing that doesn't have one yet (slow: ~20 s each).
python -m scrapers.fichas --limite 5          # quick test
python -m scrapers.fichas                     # up to 500 per run; run again to continue
scrapers/correr_fichas.sh                     # or: all of them in batches, then step 3

# 3. One clean file
python -m procesamiento.consolidar_datos      # add --excel for an .xlsx copy
```

### Splitting step 2 across several machines

Each listing always falls in the same part (by its id), so machines never repeat each
other's work. Each one saves to its own file, so pushing them to git doesn't conflict.

1. Everyone pulls the same commit, so all machines have the same listings in `data/raw/`.
2. Each machine runs its own part, for example on machine 2 of 4:
   ```bash
   scrapers/correr_fichas.sh 2/4                 # Linux/macOS: all batches of part 2
   python -m scrapers.fichas --parte 2/4         # any OS: up to 500 pages; run again until 0 are pending
   ```
   Progress goes to `data/raw/fichas_progreso_parte2de4.json`.
   Add `--rapido` (e.g. `scrapers/correr_fichas.sh 2/4 --rapido`) for ~20 min instead of
   ~70 min per part: 1–2.5 s between pages, a short break every 100, no scrolling and no
   images. It is easier to spot as a bot; if Plusvalia starts blocking, the scraper still
   cools down and stops, and you can continue later without `--rapido`.
3. Each machine commits and pushes only its own `fichas_progreso_parteNde4.json`.
4. Once all four are pulled onto one machine, combine them and rebuild the final file:
   ```bash
   python -m scrapers.fichas --solo-exportar      # reads fichas_progreso.json + every part file
   python -m procesamiento.consolidar_datos
   ```

For a fresh monthly snapshot, run step 1 with `--desde-cero` (houses) or delete
`data/raw/departamentos_listado_progreso.json` (apartments), then steps 2 and 3.

A long run can be detached so it survives closing the terminal:

```bash
setsid nohup scrapers/correr_fichas.sh > data/logs/fichas_$(date +%Y%m%d_%H%M).log 2>&1 &
tail -f data/logs/fichas_*.log
```

## The final dataset

One row per property (houses and apartments). Duplicate listings of the same property
are merged; the row that is kept lists the removed ids in `problemas`.

| Column | Meaning |
|---|---|
| `tipo_inmueble` | `Casa` or `Departamento` |
| `area_total_m2` | Plusvalia's "m² tot.": **land** for a house, total listed area for an apartment |
| `area_construida_m2` | built / covered area |
| `latitud`, `longitud` | from the detail page; `coordenadas_exactas` = False for approximate pins |
| `tiene_ficha` | the detail page was scraped |
| `excluir` | True for rows not to use (rentals, typo prices) — filter with `df[~df.excluir]` |
| `problemas` | what was wrong or changed in the row, e.g. `alicuota_usd_invalido (1 -> vacío)` |

The full list of cleaning rules is at the top of
[`procesamiento/consolidar_datos.py`](procesamiento/consolidar_datos.py). `precio_m2_usd` is
left out on purpose: it is computed from the price and would leak the target into a model.

## Avoiding IP blocks

The scrapers behave like one person browsing:

| What they do | Why |
|---|---|
| Real browser with a saved profile | Cloudflare's clearance cookie is reused, so you're challenged once, not every run |
| Random 3–7 s between pages, 1–2.5 min break every 25 pages | Steady, fast request rates trigger blocks |
| Scroll and move the mouse; visit pages in random order | A fixed, motionless crawl is easy to flag |
| On HTTP 403/429/503 or a challenge, cool down 1 → 2 → 4 min | Backing off ends soft blocks |
| If blocks continue, stop and save | Wait a few hours, then run the same command again |
| Max 500 pages per run; progress saved after every page | Big jobs are split, nothing is downloaded twice |

A browser window opens. It can sit on another workspace or behind other windows: the
scrapers keep running at full speed (on Wayland/Sway, Firefox is started through XWayland
for this). Don't close it; closing it stops the run (progress is kept). If a captcha
appears, solve it in that window; the scraper waits up to 2 minutes.

## If something goes wrong

- **"No se encontraron avisos"**: Plusvalia may have changed its URLs. Open plusvalia.com,
  search the zone, copy the URL and pass it with `--urls` (houses). The page that failed is
  saved in `data/debug/`.
- **Only page 1 of each zone**: the paging format changed again (it is currently `?page=N`);
  see `page_url` in `scrapers/listado_casas.py`.
- **Blocked by Cloudflare**: solve the captcha in the window, or wait a few hours and run the
  same command again. Slower pacing: `--delay 5 10`.

## Good practice

Keep the default pacing, scrape only what the project needs, and respect plusvalia.com's
`robots.txt` and terms of use. Don't republish agents' phone numbers or other personal data.
