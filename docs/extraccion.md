# Extracción de datos

## Fuente y alcance

| | |
|---|---|
| Portal | [plusvalia.com](https://www.plusvalia.com) (única fuente) |
| Sector | Cumbayá, Tumbaco y Puembo (Distrito Metropolitano de Quito, Pichincha) |
| Inmuebles | Casas y departamentos **en venta** con precio en **USD** |
| Excluidos | Alquileres, terrenos, avisos fuera del sector (ver [procedencia_y_deduplicacion.md](procedencia_y_deduplicacion.md)) |

## Búsquedas y fechas

| Paso | Script | URLs | Fecha de extracción (2026) | Avisos |
|---|---|---|---|---|
| 1a. Listado de casas | `scrapers/listado_casas.py` | `https://www.plusvalia.com/casas-en-venta-en-{cumbaya,tumbaco,puembo}.html`, que redirige a `/venta/casas/pichincha/quito/{zona}`, paginado con `?page=N` | 23 nov, 14:45–15:07 | 1 717 |
| 1b. Listado de departamentos | `scrapers/listado_departamentos.py` | `https://www.plusvalia.com/venta/departamentos/pichincha/quito/{cumbaya,tumbaco,puembo}`, paginado con `?page=N` | 29 nov, 00:24–12:13 | 788 |
| 2. Ficha de cada aviso | `python -m scrapers.fichas` | URL de cada aviso (`/propiedades/...`) | 30 nov – 2 dic (repartido en 4 máquinas con `--parte N/4`) | 2 505 |

Cada fila del dataset guarda la `fuente`, la `url` del aviso y la fecha de extracción (`fecha_scraping`: la de la
ficha si se visitó, si no la del listado).

## Extracción responsable

| Práctica | Cómo se cumple |
|---|---|
| **robots.txt** | Los tres scrapers descargan `https://www.plusvalia.com/robots.txt` al iniciar (`scrapers/robots.py`). Si no se puede leer, no empiezan. Una URL no permitida no se pide; si el portal redirige a una ruta no permitida, la corrida se detiene. |
| **Términos de uso** | Revisados por el equipo el 10 de diciembre de 2026, después de la extracción. Protegen el contenido y las bases de datos del portal, por lo que el uso es exclusivamente académico, sin fines comerciales, y los datos no se publican ni se redistribuyen. |
| **Ritmo de solicitudes** | Normal: 3–7 s aleatorios entre páginas y una pausa de 1–2,5 min cada 25 páginas. `--rapido` (solo fichas): 1–2,5 s y una pausa de 20–40 s cada 100. Departamentos: ≥ 5 s y ≥ 60 s cada 25. Máximo 500 páginas por ejecución. Una sola sesión de navegador por máquina. |
| **Sin evasión de bloqueos** | El navegador **no oculta** que está automatizado (no se modifica `navigator.webdriver` ni se usan banderas anti-detección), no usa proxies, no rota identidades y **no resuelve ni evade CAPTCHA**. Ante HTTP 403/429/503 o una página de verificación, la corrida **se detiene** sin reintentar; `correr_fichas.sh` tampoco lanza otra tanda. Solo se reintentan errores de red (timeouts). |
| **Sin autenticación** | No se inicia sesión; solo se leen páginas públicas. |
| **Sin datos personales** | No se extrae el nombre del anunciante ni la descripción libre (suele traer nombres y teléfonos de agentes). Los correos, teléfonos, enlaces de WhatsApp y @usuarios que aparezcan en títulos o direcciones se reemplazan por marcadores (`quitar_contactos` en `scrapers/fichas/domain/texto.py`). `procesamiento/anonimizar_crudos.py` limpió los archivos de corridas anteriores. `data/embeddings_descripciones.npz` guarda solo embeddings (números) de las descripciones, calculados en local con `procesamiento/embeddings_descripciones.py`; el texto no está en el repo. Como de un embedding se puede reconstruir parte del texto, el archivo tampoco debe publicarse. |
| **Sin páginas ni capturas en el repo** | El HTML de las fichas se guarda comprimido **fuera del repositorio** (`~/scraping_cache/plusvalia_casas/html`), solo para poder re-parsear sin volver a pedir páginas. No se toman capturas de pantalla. `data/debug/` (HTML de diagnóstico) está en `.gitignore`. |
| **Repositorio privado** | El repositorio de GitHub es privado. |
| **Mínima carga** | Cada página se pide una sola vez: el progreso se guarda tras cada página y una nueva ejecución continúa donde quedó. `--ligero`/`--rapido` no descargan imágenes ni fuentes. |

> **Nota sobre el historial de git.** Versiones anteriores de `data/raw/` incluían el nombre del anunciante y la
> descripción libre. Los archivos actuales ya no los tienen, pero esas versiones siguen en el historial del
> repositorio privado. Para borrarlas por completo se puede reescribir el historial con `git filter-repo` antes
> de compartir el repositorio con terceros.

## Navegador

Plusvalía arma el contenido con JavaScript, así que se usa un navegador real controlado con
[Playwright](https://playwright.dev/python/) (Firefox por defecto), con un perfil persistente
(`.perfil_firefox/`, fuera de git). En escritorios Wayland, Firefox se abre con XWayland y con preferencias que
evitan que el navegador frene la página cuando la ventana está en otro escritorio. Esto es solo para que la página
termine de cargar en segundo plano; no tiene que ver con la detección de bots.

## Reproducir

Ver el [README](../README.md#pipeline). En resumen:

```bash
python -m scrapers.listado_casas
python -m scrapers.listado_departamentos --detalles
python -m scrapers.fichas                     # o scrapers/correr_fichas.sh [N/TOTAL]
python -m procesamiento.anonimizar_crudos
python -m procesamiento.consolidar_datos
python -m procesamiento.preparar_modelado
```
