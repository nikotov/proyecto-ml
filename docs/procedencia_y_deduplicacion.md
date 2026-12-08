# Procedencia, filtros y deduplicación

## Flujo de los datos

```
plusvalia.com
  ├─ scrapers/listado_casas.py           → data/raw/casas_listado_progreso.json        → data/interim/casas_listado.csv
  ├─ scrapers/listado_departamentos.py   → data/raw/departamentos_listado_progreso.json → data/interim/departamentos_listado.csv
  └─ python -m scrapers.fichas           → data/raw/fichas_progreso*.json               → data/interim/fichas.csv
                                              (HTML comprimido fuera del repo: ~/scraping_cache)
procesamiento/anonimizar_crudos.py       limpia datos personales de data/raw y data/interim
procesamiento/consolidar_datos.py        → data/propiedades_plusvalia.csv  + data/reportes/*.csv
procesamiento/preparar_modelado.py       → data/dataset_modelado.csv
notebooks/proyecto_ml_grupo8.ipynb       EDA, modelos, evaluación
```

Fuentes, URLs de búsqueda, fechas y prácticas de extracción: [extraccion.md](extraccion.md).

## Unidad de análisis

**Una fila = una propiedad.** Se llega a eso en dos niveles:

1. **Mismo aviso en varias búsquedas.** Los scrapers usan el `id` del aviso como clave, así que un aviso que
   aparece en dos zonas o en dos páginas se guarda una sola vez. En las casas, las tres búsquedas sumaron 1 717
   ids y 1 717 avisos únicos: no hubo repetidos entre zonas. El scraper de departamentos descarta los repetidos al
   vuelo sin contarlos.
2. **Misma propiedad publicada en varios avisos** (distintos agentes o republicaciones), con `id` distintos:
   deduplicación difusa, descrita abajo.

## Filtros y conteos

Cada filtro se aplica en orden; una fila se cuenta en el primer filtro que la excluye. Las filas excluidas **no se
borran** del consolidado: quedan con `excluir = True` y el motivo en `problemas`. Los duplicados sí se eliminan, y la
copia conservada lista sus ids. Generado en `data/reportes/conteos_filtros.csv`:

| Paso | Filas antes | Filas después | Eliminadas |
|---|---:|---:|---:|
| Avisos de venta en los listados (ids únicos) | 2 505 | 2 505 | 0 |
| Solo operación de venta | 2 505 | 2 505 | 0 |
| Con precio en USD | 2 505 | 2 505 | 0 |
| Precio ≥ $20 000 (fuera alquileres y errores) | 2 505 | 2 498 | 7 |
| Sin terrenos | 2 498 | 2 495 | 3 |
| Dentro del sector (Cumbayá, Tumbaco, Puembo) | 2 495 | 2 495 | 0 |
| Sin duplicados (misma propiedad en varios avisos) | 2 495 | **2 397** | 98 |

Los filtros que no eliminan nada se mantienen como salvaguarda: las búsquedas ya eran solo de venta, en USD y por zona.

### Casos ambiguos

* **Alquileres.** 7 avisos de "venta" con precio menor a $20 000 (la venta más barata real ronda los $60 000): son
  cánones mensuales o errores de tipeo. Se excluyen.
* **Terrenos.** Se excluyen los avisos cuyo título **empieza** por "terreno" o "lote" y **no menciona** una vivienda
  (casa, departamento, suite, villa):
  * 151089993 "Terreno Comercial 1632 m² en Venta en Cumbaya" (publicado como casa)
  * 147558599 "Terreno de Venta Ideal Para Construcción de Proyecto…" (publicado como casa)
  * 151110486 "Terreno en Venta, Puembo…" (publicado como departamento, sin áreas)

  Se **conservan** como vivienda los terrenos que incluyen una casa, porque el precio incluye la construcción:
  * 151500023 "Terreno de Venta en Jacarandá, 1400 m². Incluye Casa Para Remodelar." (casa)
  * 150861315 "Terreno de 716 m² con Casa de 348 m² con 3 Habitaciones…" (casa)
  * 149854725 "Terreno con Casa de Venta en Cumbayá" (publicado como **departamento**; se conserva el tipo del
    portal, pero probablemente es una casa)
* **Casas de "construida = terreno".** 222 casas publican la misma cifra como área construida y como terreno; casi
  siempre es el terreno repetido. El área construida queda vacía (se imputa en el modelo).
* **Pines compartidos.** 409 avisos marcados con ubicación "exacta" comparten pin con 15 o más avisos (el punto por
  defecto de la zona). Se tratan como aproximados.

## Deduplicación difusa

La misma propiedad suele publicarse varias veces, por distintos agentes y con datos algo distintos.
`marcar_duplicados` en `procesamiento/consolidar_datos.py`:

1. **Candidatos:** solo se comparan avisos del **mismo tipo** y con el **mismo precio exacto**.
2. Dos avisos son la misma propiedad (`es_la_misma`) si **nada se contradice**:
   * habitaciones y baños iguales (o alguno vacío),
   * áreas construida y total dentro del **3 %** (o alguna vacía),
   * si ambos tienen pin exacto, a menos de **500 m**,

   **y algo coincide en positivo:** área total dentro del 3 %, o el mismo pin exacto.
3. **Sin encadenamiento:** dentro de cada grupo de candidatos, los avisos se ordenan del más completo al menos
   completo (con ficha, pin exacto, campos llenos). Cada uno se compara **solo con la copia conservada** de cada grupo
   ya formado. Así, si A≈B y B≈C, no se fusionan A y C cuando A y C difieren. (Una primera versión, con
   encadenamiento, eliminaba 360 avisos, varios de ellos casas distintas de un mismo conjunto.)
4. Se conserva la copia más completa, que lista en `problemas` los ids eliminados (`tiene_duplicados (ids …)`).

**Resultado:** 98 avisos eliminados, fusionados en 78 propiedades.

**Limitaciones.** Si dos agentes publican la misma casa con precios distintos, no se detecta (precio exacto como
condición). Si publican casas distintas e idénticas en un conjunto (mismo precio, áreas y pin), se fusionan. Para
reducir el riesgo de fuga entre entrenamiento y prueba, además, las unidades con el mismo pin exacto (mismo
edificio o conjunto) se mantienen juntas al partir los datos (columna `grupo`).

## Cobertura

`data/reportes/cobertura.csv`, filas utilizables:

| Zona | Casa | Departamento | Total |
|---|---:|---:|---:|
| Cumbayá | 771 | 504 | 1 275 |
| Tumbaco | 645 | 241 | 886 |
| Puembo | 222 | 14 | 236 |
| **Total** | **1 638** | **759** | **2 397** |

* Todas las filas tienen ficha. 97–98 % tienen coordenadas, y 63–73 % de ellas exactas según tipo y zona.
* **Fuente única** (Plusvalía): no hay cobertura de otros portales; ver el sesgo en el notebook (sección 13).

## ¿Es suficiente el tamaño?

2 397 propiedades (~1 900 de entrenamiento) para ~60 variables tras el preprocesamiento: alrededor de 30
observaciones por variable, suficiente para modelos regularizados y ensambles de árboles con validación cruzada
10×10. La curva de aprendizaje del notebook muestra si el error de validación sigue bajando con más datos. El
segmento débil son los **departamentos en Puembo (14)**: sus predicciones son poco confiables.
