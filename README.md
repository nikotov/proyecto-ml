# Precio de viviendas en Cumbayá, Tumbaco y Puembo

**Proyecto ML 202610 · Grupo 8.** Integrantes: Emilio Puga, Nicolás Tovar, Raymond Portilla, Isaac Flores

Predicción del **precio de oferta (USD)** de casas y departamentos en venta en Cumbayá, Tumbaco y Puembo
(Quito, Ecuador), con datos propios extraídos de [plusvalia.com](https://www.plusvalia.com).

**Informe principal (notebook ejecutable):**
[![Abrir en Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/nikotov/proyecto-ml/blob/main/notebooks/proyecto_ml_grupo8.ipynb)
· [`notebooks/proyecto_ml_grupo8.ipynb`](notebooks/proyecto_ml_grupo8.ipynb)

**Resultados** (prueba de 500 propiedades, separada por grupos antes de cualquier ajuste; semilla 42):

| Modelo | MAE CV 10×10 | MAE | RMSE | R² | MAPE | MdAPE | a ±10 % | a ±20 % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Mediana (línea base) | $226k | $259k | $476k | −0,14 | 54,8 % | 48,6 % | 10,0 % | 21,2 % |
| ElasticNet | $95k | $103k | $219k | 0,76 | 21,0 % | 15,9 % | 31,6 % | 60,6 % |
| SVM (RBF) | $87k | $98k | $211k | 0,78 | 19,1 % | 14,9 % | 36,2 % | 64,2 % |
| Random Forest | $82k | $95k | $210k | 0,78 | 18,4 % | 13,6 % | 40,8 % | 66,8 % |
| HistGradientBoosting | $80k | $95k | $206k | 0,79 | 18,6 % | 12,8 % | 40,6 % | 66,8 % |
| LightGBM | $78k | $92k | $200k | 0,80 | 17,9 % | 12,6 % | 41,0 % | 67,6 % |
| Mezcla (SVM + RF + HGB + LightGBM) | $78k | $91k | $201k | 0,80 | 17,6 % | 12,2 % | 41,4 % | 69,2 % |
| **Mezcla + textos (elegido)** | **$75k** | **$87k** | **$191k** | **0,82** | **17,0 %** | **12,1 %** | **42,4 %** | **70,2 %** |

Columnas después de "MAE CV": conjunto de prueba. MdAPE = error relativo mediano; "a ±10 %" = porcentaje de
predicciones a menos de 10 % del precio real.

**Mezcla + textos** promedia los cuatro modelos y corrige el resultado con lo que dicen el título, la dirección y la
descripción de cada aviso (embeddings). Se eligió solo con la validación cruzada: supera de forma significativa a todos los
demás (t corregida de Nadeau–Bengio con Holm, p ≤ 0,002). El MAE en prueba es mayor que en validación en parte porque la prueba
tiene más propiedades caras; las métricas relativas están más cerca (MAPE 15,4 % en CV vs 17,0 % en prueba). Esta misma
prueba ya se había consultado con dos versiones anteriores, que eligieron Random Forest y LightGBM; el historial está en la
sección 10 del notebook.

Qué se probó para bajar el error y qué falta: [`docs/modelado.md`](docs/modelado.md). Para agentes de IA: [`AGENTS.md`](AGENTS.md).

## Contenido

```
proyecto-ml/
├── notebooks/
│   └── proyecto_ml_grupo8.ipynb     informe: EDA, t-SNE, modelos, CV, prueba de hipótesis, evaluación
├── scrapers/
│   ├── listado_casas.py             1. casas desde las páginas de resultados
│   ├── listado_departamentos.py     1. departamentos desde las páginas de resultados
│   ├── fichas/                      2. la ficha de cada aviso: coordenadas, áreas, amenidades…
│   ├── robots.py                       lectura y cumplimiento de robots.txt (los tres scrapers)
│   └── correr_fichas.sh                corre el paso 2 en tandas y luego el 3
├── procesamiento/
│   ├── anonimizar_crudos.py         quita datos personales de data/raw y data/interim
│   ├── consolidar_datos.py          3. une, limpia, filtra y deduplica → un archivo
│   ├── preparar_modelado.py         4. tabla para el modelo (sin fuga del objetivo)
│   └── embeddings_descripciones.py  5. embeddings de las descripciones (opcional; requiere Ollama)
├── docs/
│   ├── extraccion.md                fuentes, URLs, fechas, ritmo, robots.txt, datos personales
│   ├── procedencia_y_deduplicacion.md   filtros con conteos, casos ambiguos, deduplicación
│   ├── diccionario_datos.md         columnas, tipos, unidades, faltante vs. cero
│   └── modelado.md                  modelo actual, experimentos probados y pendientes
├── app/                             dashboard local: mapa, predicción y precisión de los 8 modelos
│   ├── exportar_modelos.py          ejecuta el notebook una vez y guarda los modelos
│   ├── modelo.py                    carga los modelos y arma la fila de una propiedad nueva
│   ├── servidor.py                  servidor y API
│   └── static/                      la página
├── AGENTS.md                        guía corta para agentes de IA (CLAUDE.md la carga en Claude Code)
└── data/
    ├── raw/                         progreso de los scrapers (los scrapers continúan desde aquí)
    ├── interim/                     exportación de cada scraper (.csv / .xlsx)
    ├── reportes/                    conteos por filtro, cobertura, % faltantes
    ├── propiedades_plusvalia.csv    ← dataset consolidado (una fila por propiedad)
    ├── dataset_modelado.csv         ← entrada del notebook
    └── embeddings_descripciones.npz ← entrada del notebook: descripciones convertidas en números
```

## Datos

| | |
|---|---|
| Fuente | plusvalia.com (única), búsquedas de venta de casas y departamentos por zona |
| Fechas de extracción | listados de casas 23 nov 2026; de departamentos 29 nov 2026; fichas 30 nov – 2 dic 2026 |
| Filas | 2 505 avisos → **2 388 propiedades** (−7 alquileres/errores de precio, −3 terrenos, −8 avisos que no son una sola vivienda, −1 precio por m² imposible, −98 duplicados) |
| Cobertura | Cumbayá 1 272 · Tumbaco 881 · Puembo 235; 1 640 casas y 748 departamentos |

Conteos por filtro, casos ambiguos y reglas de deduplicación:
[`docs/procedencia_y_deduplicacion.md`](docs/procedencia_y_deduplicacion.md). Columnas y unidades:
[`docs/diccionario_datos.md`](docs/diccionario_datos.md).

## Reproducir

### Solo el informe

Abrir el notebook con el botón de Colab. Como el repositorio es privado, el notebook necesita **una** de estas dos opciones:

1. **Token (recomendado):** crear un token de GitHub de solo lectura para este repositorio (*fine-grained token*,
   permiso *Contents: Read-only*), guardarlo en Colab → 🔑 *Secrets* con el nombre `GH_TOKEN` y dar acceso al
   notebook. La primera celda clona el repositorio.
2. **Subir archivos:** sin token, la primera celda pide subir `dataset_modelado.csv`, `propiedades_plusvalia.csv` y
   `embeddings_descripciones.npz` (de `data/`), y los tres archivos de `data/reportes/`.

Luego *Entorno de ejecución → Ejecutar todas*. Tarda unos 20–35 min en Colab (estimado) (la validación cruzada 10×10 es la parte lenta).

Localmente:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
jupyter notebook notebooks/proyecto_ml_grupo8.ipynb
```

### Todo el pipeline (desde la extracción)

Desde la raíz del proyecto, con el entorno activo:

```bash
python -m playwright install firefox             # una vez: navegador de los scrapers

# 1. Listados (~30-40 páginas por zona). Continúan donde quedaron.
python -m scrapers.listado_casas
python -m scrapers.listado_departamentos

# 2. Ficha de cada aviso que aún no la tenga (lento). Máx. 500 por ejecución; repetir para seguir.
python -m scrapers.fichas --limite 5             # prueba
python -m scrapers.fichas                        # o: scrapers/correr_fichas.sh  (tandas + paso 3)

# 3. Un solo archivo limpio, y la tabla del modelo
python -m procesamiento.anonimizar_crudos
python -m procesamiento.consolidar_datos         # --excel para una copia .xlsx
python -m procesamiento.preparar_modelado
```

**Repartir el paso 2 entre varias máquinas.** Cada aviso cae siempre en la misma parte (según su id), así que las
máquinas no repiten trabajo y cada una guarda en su propio archivo:

```bash
scrapers/correr_fichas.sh 2/4                    # Linux/macOS: la parte 2 de 4, en tandas
python -m scrapers.fichas --parte 2/4            # cualquier SO; repetir hasta 0 pendientes
```

Cada máquina sube solo su `data/raw/fichas_progreso_parteNde4.json`. Con todos en una máquina:
`python -m scrapers.fichas --solo-exportar` y luego el paso 3. `--rapido` acorta las pausas (1–2,5 s); si el sitio
bloquea, la corrida se detiene igual.

Una corrida larga puede dejarse en segundo plano:
`setsid nohup scrapers/correr_fichas.sh > data/logs/fichas_$(date +%Y%m%d_%H%M).log 2>&1 &`

### Mapa y predicción (dashboard local)

```bash
python -m app.exportar_modelos                   # una sola vez: ejecuta el notebook y guarda los modelos (~8 min)
python -m app.servidor                           # abre http://localhost:8000
```

| Vista | Qué muestra |
|---|---|
| Predecir | Un clic pone un pin; con el formulario se ve el precio según cada uno de los 8 modelos, con su error típico, y los 5 avisos más cercanos del mismo tipo |
| Avisos de prueba | Las 500 propiedades de prueba, coloreadas según cuánto se equivocó cada modelo. Un clic compara el precio publicado con las 8 predicciones |
| Ranking | El error de cada modelo en prueba y en validación cruzada |

Los modelos salen del notebook tal cual: `app/exportar_modelos.py` lo ejecuta hasta la sección 10 sin modificarlo y guarda
`app/artefactos/modelos.pkl.gz` (no se sube al repo). El servidor solo los carga. **Si cambia el notebook o los datos, hay que
exportar de nuevo.** En Windows, joblib imprime avisos `KeyError … joblib_memmapping_folder` al borrar sus archivos
temporales; no afectan el resultado. Solo el mapa base (OpenStreetMap) necesita internet.

## Extracción responsable

| Qué hacen los scrapers | Por qué |
|---|---|
| Leen `robots.txt` al iniciar y no piden rutas no permitidas | Respetar las reglas del sitio |
| 3–7 s aleatorios entre páginas, pausa de 1–2,5 min cada 25; máx. 500 páginas por ejecución | Poca carga sobre el sitio |
| Sin proxies, sin ocultar la automatización, sin resolver CAPTCHA, sin iniciar sesión | El curso prohíbe evadir bloqueos, autenticación o CAPTCHA |
| Ante HTTP 403/429/503 o una página de verificación, se detienen y guardan | Un bloqueo se respeta, no se reintenta |
| No guardan el nombre del anunciante ni la descripción libre (solo sus embeddings); enmascaran teléfonos y correos | No recolectar ni difundir datos personales |
| El HTML se guarda solo fuera del repo; no hay capturas de pantalla; el repo es privado | No publicar páginas originales |

Detalles: [`docs/extraccion.md`](docs/extraccion.md).

Se abre una ventana del navegador. Puede quedar en otro escritorio o detrás de otras ventanas (en Wayland/Sway,
Firefox se abre con XWayland para eso). Cerrarla detiene la corrida; el progreso se conserva.

**Si algo falla**
* *"No se encontraron avisos"*: Plusvalía pudo cambiar sus URLs. Buscar la zona en plusvalia.com y pasar la URL con
  `--urls` (casas). La página que falló queda en `data/debug/`.
* *Solo la página 1 de cada zona*: cambió el formato de paginación (hoy `?page=N`); ver `page_url` en `scrapers/listado_casas.py`.
* *Bloqueo o verificación*: la corrida se detiene a propósito. Esperar varias horas y volver a ejecutar con un ritmo más lento (`--delay 5 10`).

## Uso de IA

Parte del código y de la documentación se escribió con un asistente de IA (Claude Code, Anthropic). Los prompts
usados están como comentarios `# Prompt IA:` al inicio de cada script y en las celdas del notebook.

## Referencias

Lista completa en formato IEEE en la sección 15 del notebook. Principales:

[1] F. Pedregosa *et al.*, "Scikit-learn: Machine learning in Python," *J. Mach. Learn. Res.*, vol. 12, pp. 2825–2830, 2011.

[2] C. Nadeau and Y. Bengio, "Inference for the generalization error," *Mach. Learn.*, vol. 52, no. 3, pp. 239–281, 2003.

[3] L. van der Maaten and G. Hinton, "Visualizing data using t-SNE," *J. Mach. Learn. Res.*, vol. 9, pp. 2579–2605, 2008.

[4] L. Breiman, "Random forests," *Mach. Learn.*, vol. 45, no. 1, pp. 5–32, 2001.

[5] H. Zou and T. Hastie, "Regularization and variable selection via the elastic net," *J. Roy. Statist. Soc. B*, vol. 67, no. 2, pp. 301–320, 2005.

[6] Plusvalía, "Casas y departamentos en venta en Cumbayá, Tumbaco y Puembo." [Online]. Available: https://www.plusvalia.com (accessed Nov. 23–Dec. 2, 2026).
