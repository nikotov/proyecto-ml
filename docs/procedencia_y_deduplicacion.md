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
| Una sola vivienda terminada (fuera proyectos mixtos, derechos y acciones, exterior) | 2 495 | 2 487 | 8 |
| Dentro del sector (Cumbayá, Tumbaco, Puembo) | 2 487 | 2 487 | 0 |
| Precio por m² construido entre $150 y $10 000 | 2 487 | 2 486 | 1 |
| Sin duplicados (misma propiedad en varios avisos) | 2 486 | **2 388** | 98 |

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
  * 149854725 "Terreno con Casa de Venta en Cumbayá" (publicado como **departamento**; la regla de tipo de abajo
    lo corrige a casa)
* **Casas de "construida = terreno".** 220 casas publican la misma cifra como área construida y como terreno; casi
  siempre es el terreno repetido. El área construida queda vacía (se imputa en el modelo).
* **Pines compartidos.** 410 avisos marcados con ubicación "exacta" comparten pin con 15 o más avisos (el punto por
  defecto de la zona). Se tratan como aproximados.

## Reglas de consistencia

Revisar los peores residuos del modelo (solo en entrenamiento) mostró que casi todos eran errores del aviso, no del
modelo. De ahí salen estas reglas. Se aplican **a todas las filas por igual, antes de separar entrenamiento y
prueba**, sin mirar el desempeño en prueba, y cada cambio queda anotado en `problemas`
(`consolidar_datos.reglas_consistencia`, `no_es_una_unidad`, `precio_m2`):

| Regla | Filas | Efecto |
|---|---:|---|
| El tipo contradice al título | 11 | 8 "departamentos" cuyo título es claramente una casa/quinta/villa pasan a `Casa`; 3 "casas" cuyo título es un departamento/penthouse (y no menciona "casa") pasan a `Departamento`. "Casas … con Suite" no se toca. |
| Área de terreno en el título | 5 corregidas, 3 anotadas | Solo frases precisas ("1.067 m² de terreno", "terreno de 2.300 m²"). Se usa el título si el campo está vacío o si el "terreno" es en realidad el área construida (difieren ≤ 10 %). Si el título y el campo simplemente difieren, se deja el campo y se anota `terreno_titulo_distinto`. |
| Área construida en el título | 1 | "267 m de construcción" llena un área construida vacía. |
| Terreno de casa > 20 000 m² | 3 | Dígitos repetidos (92 795, 33 054 y 29 216 m² en casas de ≤ $440 000) → vacío. La casa de 12 600 m² a $5,2 M se conserva. |
| No es una sola vivienda terminada | 8 excluidas | Avisos de varios tipos de unidad ("Departamentos y Casas"), terrenos "para construir", venta de derechos y acciones, propiedades en España. "Hacienda Málaga" (Cumbayá) no cuenta como exterior. |
| Precio por m² construido fuera de $150–10 000 | 1 excluida | Casa de 326 m² a $3,6 M (11 043 USD/m²; el percentil 99,9 es ~5 500). Es la única regla que usa el precio: es un control de validez con umbral fijo y documentado, no un ajuste al modelo. |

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
| Cumbayá | 772 | 500 | 1 272 |
| Tumbaco | 646 | 235 | 881 |
| Puembo | 222 | 13 | 235 |
| **Total** | **1 640** | **748** | **2 388** |

* Todas las filas tienen ficha. 97–98 % tienen coordenadas, y 63–73 % de ellas exactas según tipo y zona.
* **Fuente única** (Plusvalía): no hay cobertura de otros portales; ver el sesgo en el notebook (sección 13).

## ¿Es suficiente el tamaño?

2 388 propiedades (~1 900 de entrenamiento) para ~60 variables tras el preprocesamiento: alrededor de 30
observaciones por variable, suficiente para modelos regularizados y ensambles de árboles con validación cruzada
10×10. La curva de aprendizaje del notebook muestra si el error de validación sigue bajando con más datos. El
segmento débil son los **departamentos en Puembo (13)**: sus predicciones son poco confiables.
