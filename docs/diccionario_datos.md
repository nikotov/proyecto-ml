# Diccionario de datos

Hay tres archivos procesados:

* [`data/propiedades_plusvalia.csv`](../data/propiedades_plusvalia.csv): dataset consolidado, **una fila por
  propiedad** (2 407 filas: 2 388 utilizables y 19 excluidas con su motivo). Lo genera `procesamiento/consolidar_datos.py`.
* [`data/dataset_modelado.csv`](../data/dataset_modelado.csv): las 2 388 filas utilizables, con solo los predictores,
  el objetivo y las columnas de partición. Lo genera `procesamiento/preparar_modelado.py`.
* `data/embeddings_descripciones.npz`: un embedding (`X`, 1 024 números) por aviso con descripción (`id`; 2 380 de las
  2 388 filas). Lo genera `procesamiento/embeddings_descripciones.py`; el texto original no está en el repo.

**Convenciones**
* **Vacío ≠ cero.** Una celda vacía significa *no publicado en el aviso* o *descartado por imposible* (la razón queda
  en `problemas`); nunca significa cero. Un `0` es un cero declarado (p. ej. `antiguedad_anios = 0` = a estrenar).
* Las coordenadas están en grados decimales WGS84; el dinero en dólares estadounidenses (USD); las áreas en m².
* "Ficha" es la página propia de cada aviso; "listado" es la página de resultados de búsqueda. Cuando un dato
  existe en ambos, gana la ficha.

## `propiedades_plusvalia.csv`

% faltante calculado sobre las 2 388 filas utilizables (`data/reportes/faltantes.csv` lo desglosa por tipo).

| Columna | Tipo | Unidad / valores | Origen | % faltante | Descripción |
|---|---|---|---|---|---|
| `id` | entero | — | listado | 0 | Identificador del aviso en Plusvalía. **No es predictor.** |
| `fuente` | texto | `plusvalia.com` | — | 0 | Portal de origen. |
| `url` | texto | URL | listado | 0 | Dirección del aviso. **No es predictor.** |
| `tipo_inmueble` | categórica | Casa, Departamento | búsqueda | 0 | Tipo según la búsqueda en la que apareció; corregido si el título dice claramente lo contrario (`tipo_corregido`). |
| `operacion` | categórica | venta | búsqueda | 0 | Siempre `venta` (se buscaron solo ventas). |
| `zona` | categórica | Cumbayá, Tumbaco, Puembo | búsqueda | 0 | Zona de la búsqueda. |
| `precio_usd` | real | USD | ficha › listado | 0 | **Objetivo.** Precio de oferta publicado. |
| `alicuota_usd` | real | USD / mes | ficha › listado | 33,3 | Cuota de condominio (expensas). $1 o > $3 000 → vacío. |
| `area_total_m2` | real | m² | ficha › listado | 0,6 | "m² totales": **terreno** en casas; **área total** (con terrazas) en departamentos. Casa > 20 000 m² → vacío; puede venir del título (`terreno_desde_titulo`). |
| `area_construida_m2` | real | m² | ficha › listado | 12,4 | Área construida/cubierta. Vacía si en una casa es igual al terreno (dato repetido); puede venir del título (`construida_desde_titulo`). |
| `habitaciones` | entero | conteo | ficha › listado | 1,9 | Dormitorios. |
| `banos` | entero | conteo | ficha › listado | 1,3 | Baños completos. |
| `medios_banos` | entero | conteo | ficha | 13,0 | Medios baños. El portal solo lo muestra si es > 0: un vacío **probablemente** es 0. |
| `parqueaderos` | entero | conteo | ficha › listado | 3,9 | Estacionamientos. Igual que `medios_banos`. |
| `pisos` | entero | conteo | ficha | 52,1 | Plantas de la casa / del edificio. `0` (campo sin llenar) → vacío. |
| `antiguedad_anios` | entero | años | ficha › listado | 0,0 | Antigüedad declarada; `0` = a estrenar. |
| `a_estrenar` | booleano | True/False | ficha | 0,0 | El aviso dice "a estrenar". |
| `latitud`, `longitud` | real | grados WGS84 | ficha | 2,3 | Pin del aviso. Vacío si está a más de 8 km de los tres centros de zona. |
| `coordenadas_exactas` | booleano | True/False | ficha | 2,1 | True = el anunciante marcó la ubicación exacta. False = pin de zona, o pin compartido por ≥ 15 avisos. |
| `direccion` | texto | — | ficha › listado | 0,1 | Dirección o sector publicado (con datos de contacto enmascarados). Solo lo usa la corrección por textos del notebook (sección 7). |
| `titulo` | texto | — | ficha | 5,6 | Título del aviso (con datos de contacto enmascarados). Solo lo usa la corrección por textos del notebook (sección 7), sin números. |
| `amenidades` | texto | lista separada por `\|` | ficha | 2,6 | "Grupo: ítem", p. ej. `Servicios: Gimnasio \| Exteriores: Piscina`. |
| `fecha_publicacion` | fecha | ISO 8601 | ficha | 0 | Fecha de publicación del aviso según el portal. **No es predictor.** |
| `publicado_hace_dias` | entero | días | ficha | 0 | Días entre la publicación y la extracción. **No es predictor** (depende de cuánto tarda en venderse). |
| `fecha_scraping` | fecha-hora | `AAAA-MM-DD HH:MM`, hora de Ecuador | — | 0 | Fecha de extracción (de la ficha si se visitó, si no del listado). |
| `tiene_ficha` | booleano | True/False | — | 0 | Se visitó la ficha (True en todas las filas actuales). |
| `excluir` | booleano | True/False | — | 0 | True = fuera del alcance (alquiler/error de precio, terreno, no es una sola vivienda, fuera del sector, precio por m² imposible). Analizar con `df[~df.excluir]`. |
| `problemas` | texto | notas separadas por `; ` | — | — | Qué se corrigió o se sospecha en la fila (ver abajo). |

Se excluyen a propósito: `precio_m2_usd` (se calcula con el precio y filtraría el objetivo), el nombre del
anunciante y la descripción libre (datos personales).

### Notas de `problemas`

| Nota | Significado | Efecto |
|---|---|---|
| `precio_no_es_venta` | precio < $20 000: alquiler mensual o error | `excluir = True` |
| `terreno` | el título dice que es un terreno, no una vivienda | `excluir = True` |
| `no_es_una_unidad (motivo)` | varios tipos de unidad, terreno "para construir", derechos y acciones o propiedad en el exterior | `excluir = True` |
| `precio_m2_implausible` | precio por m² construido fuera de $150–10 000 (error de precio o de área) | `excluir = True` |
| `no_es_venta`, `sin_precio_usd`, `fuera_del_sector` | fuera del alcance | `excluir = True` |
| `tipo_corregido` | el título contradice el tipo del portal | `tipo_inmueble` cambia |
| `terreno_desde_titulo`, `construida_desde_titulo` | el título da el área con una frase precisa y el campo falta o es el área construida repetida | se usa la del título |
| `terreno_titulo_distinto` | el título y el campo no coinciden y no se sabe cuál es correcto | solo aviso |
| `tiene_duplicados (ids …)` | esta fila es la copia conservada; los ids listados se eliminaron | — |
| `precio_actualizado`, `precio_ficha_invalido` | el precio de la ficha difiere del listado / no se pudo leer | se usa el de la ficha / el del listado |
| `<columna>_invalido` | valor fuera de rango físico (p. ej. `pisos = 0`, alícuota $1) | el valor queda vacío |
| `construida_igual_a_terreno` | casa con área construida = terreno (dato repetido) | `area_construida_m2` vacío |
| `construida_mayor_que_terreno/total` | posible con varios pisos; solo aviso | — |
| `coordenadas_fuera_del_valle` | pin a más de 8 km del sector | coordenadas vacías |
| `coordenadas_aproximadas`, `pin_compartido` | pin de zona, o pin "exacto" repetido en ≥ 15 avisos | `coordenadas_exactas = False` |
| `sin_coordenadas` | la ficha no trae pin | — |
| `aviso_antiguo` | publicado hace más de 3 años; puede ya no estar disponible | — |
| `titulo_menciona_renta` | el título menciona arriendo; revisar | — |

## `dataset_modelado.csv`

| Columna | Rol | Notas |
|---|---|---|
| `id` | rastreo | **No** es predictor. |
| `grupo` | partición | `tipo\|lat,lon` (pin exacto redondeado a 4 decimales ≈ 11 m) o `id\|<id>` si no hay pin exacto. Mantiene juntas, en train o en test, las unidades del mismo edificio o conjunto. **No** es predictor. |
| `tipo_inmueble`, `zona` | predictor categórico | one-hot en el pipeline. |
| `area_total_m2`, `area_construida_m2`, `alicuota_usd` | predictor numérico | log1p, imputación e indicador de faltante en el pipeline. |
| `habitaciones`, `banos`, `medios_banos`, `parqueaderos`, `pisos`, `antiguedad_anios`, `latitud`, `longitud` | predictor numérico | imputación e indicador de faltante en el pipeline. |
| `a_estrenar`, `coordenadas_exactas` | predictor binario | 0/1. |
| `amenidades` | predictor | lista normalizada `gimnasio\|jardin\|piscina` (vacío = el aviso no trae lista). Las 30 más frecuentes **en entrenamiento** se vuelven columnas 0/1 dentro del pipeline. |
| `precio_usd` | **objetivo** | USD. El modelo trabaja con log(precio) y devuelve USD. |
