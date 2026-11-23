# House scraper: Cumbayá · Tumbaco · Puembo

Collects house listings (sale and/or rent) from **Plusvalia.com**, the main property portal in Ecuador. Output goes to CSV and Excel.

## Setup (once)

```bash
pip install -r requirements.txt
python -m playwright install chromium   # for Chrome (default)
python -m playwright install firefox    # only if you'll use --navegador firefox
```

### Chrome or Firefox

By default the script uses Google Chrome. To use Firefox, add `--navegador firefox` to any command:

```bash
python scraper_casas.py --navegador firefox
```

Firefox uses Playwright's own copy of Firefox, not the one installed on your computer, so you need the `install firefox` step above. Each browser keeps its own profile folder (`.perfil_chrome/` or `.perfil_firefox/`), and both share the same saved progress, so you can switch browsers between runs. Switching is also worth trying if Cloudflare keeps blocking one of them.

## Run

```bash
python scraper_casas.py                                  # houses for sale in all 3 zones
python scraper_casas.py --operacion ambos                # sale + rent
python scraper_casas.py --zonas cumbaya --max-paginas 2  # quick test first
python scraper_casas.py --detalles                       # also visit each listing (coordinates, full description) — slower
```

A Chrome window opens and pages through the results by itself. Leave it open; Plusvalia's Cloudflare blocks hidden (`--headless`) browsers more often. Press Ctrl+C at any point and it saves what it has so far.

## Avoiding IP blocks

The scraper is built to look and behave like one person browsing:

| What it does | Why |
|---|---|
| Uses a real browser (Chrome or Firefox) with a saved profile (`.perfil_chrome/` or `.perfil_firefox/`) | Cloudflare's clearance cookie is reused, so you're challenged once, not every run |
| Waits 3–7 s (random) between pages, plus a 1–2.5 min break every 25 pages | Steady, fast request rates are what trigger blocks |
| Scrolls and moves the mouse on each page; visits zones and listings in random order | A fixed, sequential, motionless crawl is easy to flag |
| On HTTP 403/429/503 or a challenge, cools down 1 → 2 → 4 min and slows all later requests | Backing off ends soft blocks; pushing through turns them into long bans |
| If blocks continue, **stops and saves** | Wait a few hours, then run the same command again |
| Max 500 pages per run (`--max-solicitudes`) and saves progress after every page (`progreso_scraper.json`) | Big jobs get split over several runs, and nothing is ever downloaded twice |

Running the same command again **continues where it stopped**. Use `--desde-cero` for a fresh scrape (e.g. a new month of data).

If a captcha appears in the window, solve it; the script waits up to 2 minutes.

Extra options: `--delay 5 10` (slower), `--pausa-cada 15`, `--ligero` (skip images/fonts), `--proxy http://user:pass@host:port`.

**Tips:** the full 3-zone sale scrape is roughly 30–90 pages, so it should finish in one run. `--detalles` adds one page per house (often 1,000+), so run it overnight or across a few sessions. A home connection is less likely to be blocked than a university or cloud network.

## Output columns

`id, url, zona_busqueda, operacion, titulo, precio_usd, alicuota_usd, ubicacion, direccion, area_total_m2, area_construida_m2, habitaciones, banos, parqueaderos, precio_m2_usd, caracteristicas, descripcion, anunciante, imagen, latitud, longitud, fecha_scraping`

Listings that appear under two zones are kept once, with both zone names in `zona_busqueda`. `latitud`/`longitud` are filled only with `--detalles`.

## If something goes wrong

- **"No se encontraron avisos"**: the zone URL may have changed. Open plusvalia.com, search *Casas en venta en Cumbayá* (add any filters), copy the URL and run:
  `python scraper_casas.py --urls "https://www.plusvalia.com/....html"`
  The page that failed is saved in `debug/` so you can inspect it.
- **Blocked by Cloudflare / captcha**: solve it in the open window; the script waits up to 30 s. Raise the pause with `--delay 5 10`.
- **Still blocked**: save the result pages from your browser (Ctrl+S, "HTML only") into a folder and run
  `python scraper_casas.py --desde-html carpeta/` — same parser, no browser needed.

## Good practice

Keep the default 2–5 s pause between pages, scrape only what the project needs, and read plusvalia.com's `robots.txt` and terms of use. Don't republish agents' phone numbers or other personal data.
