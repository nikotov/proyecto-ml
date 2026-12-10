# Modelado: qué se hizo, qué se probó y qué falta

Bitácora del modelo para el equipo y sus agentes de IA. El informe formal es el
[notebook](../notebooks/proyecto_ml_grupo8.ipynb); aquí está lo que no entra en él: los experimentos descartados,
con sus números, para no repetirlos. Última actualización: **10 dic 2026**.

## Resumen

* El modelo elegido es **Mezcla + textos**: el promedio de cuatro modelos (LightGBM, Random Forest, HistGradientBoosting y SVM),
  corregido con el título, la dirección y los **embeddings de la descripción** de cada aviso.
* **Meta: error menor a 10 %** (5 % sería un bonus). **Todavía no se alcanza.** Hoy el error relativo medio (MAPE) es
  **15,4 %** en validación cruzada y **17,0 %** en prueba; el mediano (MdAPE), 11,5 % y 12,1 %. Falta confirmar con el
  profesor a cuál de los dos se refiere la meta.
* Las **etiquetas** generadas con un modelo de lenguaje no fueron confiables y se descartaron.
* Cambiar de algoritmo ya casi no ayuda. Lo que falta es **información sobre cada casa** (acabados, estado, vista).

## Qué cambió en la rama `light-bgm`

| Archivo | Cambio |
|---|---|
| `notebooks/proyecto_ml_grupo8.ipynb` | Se agregan SVM (RBF), LightGBM, la mezcla de cuatro modelos y la corrección por textos (sección 7). Re-ejecutado completo, con los textos actualizados |
| `procesamiento/embeddings_descripciones.py` | Nuevo: calcula los embeddings con Ollama, en local |
| `data/embeddings_descripciones.npz` | Nuevo: los embeddings (4,5 MB). El notebook lo lee; **no hace falta instalar Ollama para correrlo** |
| `requirements.txt` | Nueva dependencia: `lightgbm>=4.0`. **Hay que reinstalar:** `pip install -r requirements.txt` |
| `.gitignore` | Ignora los `.zip` |
| `README.md`, `docs/`, `AGENTS.md`, `CLAUDE.md` | Documentación |

`data/dataset_modelado.csv` y el preprocesamiento no cambiaron.

## El modelo: Mezcla + textos

1. **Mezcla.** Media geométrica de las predicciones de LightGBM, Random Forest, HistGradientBoosting y SVM, cada uno con sus
   mejores hiperparámetros (sección 7 del notebook).
2. **Corrección por textos.** Dos regresiones Ridge predicen el error de LightGBM a partir de los textos del aviso: una con
   las palabras del título y la dirección (TF-IDF, α = 10) y otra con el embedding de la descripción (α = 3). Se promedian y
   ajustan la predicción de la mezcla. Está en la clase `MezclaConTextos`.

| Validación 10×10 | MAE | MAPE | MdAPE | a ±10 % | p (MAE, Holm) |
|---|---:|---:|---:|---:|---:|
| **Mezcla + textos (elegido)** | **$75 046** | **15,4 %** | **11,5 %** | **44,7 %** | — |
| Mezcla, sin textos | $77 819 | 16,0 % | 12,0 % | 43,2 % | < 0,001 |
| LightGBM (elegido anterior) | $77 842 | 16,1 % | 12,3 % | 42,1 % | 0,002 |

La tabla completa, con la prueba, está en el [README](../README.md).

**Qué es LightGBM.** *Gradient boosting*: muchos árboles pequeños en secuencia, donde cada uno corrige el error que dejaron
los anteriores. Random Forest, en cambio, entrena árboles independientes y los promedia. Configuración elegida:

```python
LGBMRegressor(n_estimators=600, learning_rate=0.02, num_leaves=31, min_child_samples=5,
              colsample_bytree=0.7, subsample=0.8, subsample_freq=1, random_state=42)
```

**Para predecir una casa nueva** hay que calcular el embedding de su descripción con `bge-m3`, ocultando antes los números. Sin
descripción también funciona (se usa un vector de ceros), con menos precisión.

> **Pendiente:** la app de la rama `feat/mapa-prediccion` (`app/modelo.py`) todavía entrena el Random Forest anterior.

## Experimento: descripciones de los avisos

Son las pruebas que llevaron al modelo actual, medidas sobre LightGBM solo.

**La idea.** El texto dice cosas que no están en las columnas ("para remodelar", "acabados de lujo"). Un segundo modelo
lee el texto y predice **el error que dejó LightGBM**, para corregirlo:

1. Predecir cada casa de entrenamiento con un LightGBM que no la vio (`cross_val_predict`, `GroupKFold(5)`).
2. Calcular el residuo: log(precio real) − log(predicción).
3. Entrenar una regresión Ridge que predice ese residuo a partir del texto.
4. Predicción final = predicción de LightGBM × exp(corrección).

```python
oof = cross_val_predict(clone(base), X_tr, y_tr, groups=g_tr, cv=GroupKFold(5))
residuo = np.log(y_tr) - np.log(oof)
tfidf = TfidfVectorizer(min_df=8, max_df=0.6, sublinear_tf=True, ngram_range=(1, 2), strip_accents="unicode")
corrector = Ridge(alpha=3).fit(tfidf.fit_transform(texto_tr), residuo)
pred = clone(base).fit(X_tr, y_tr).predict(X_va) * np.exp(corrector.predict(tfidf.transform(texto_va)))
```

Hay tres formas de convertir el texto en números:

### 1. Etiquetas con un modelo de lenguaje: descartado

Qwen3 de 4B, local con Ollama, llenaba casillas fijas por aviso (estado, acabados, vista, unidad extra, apuro por vender).
Antes de empezar se exigió acertar 27 de 30 avisos en un piloto. La primera versión acertó ~12 y la segunda ~15: el modelo
inventaba etiquetas que el aviso no respaldaba. La tercera (una pregunta por casilla) siguió fallando y habría tardado
~9 horas. **No hay etiquetas generadas.** Un modelo más grande podría funcionar mejor; no se probó.

### 2 y 3. Palabras (TF-IDF) y embeddings: mejora pequeña

Un **embedding** convierte el texto en una lista de números (aquí 1 024) que representa su significado, de modo que
"acabados de primera" y "detalles de lujo" queden cerca. Se usó `bge-m3`, local con Ollama: ~7 minutos para los 2 380
avisos con descripción.

| Entrenamiento, validación 10×3 (mismos 30 pliegues) | MAE | MAPE | MdAPE | a ±10 % | p (MAPE vs. solo LightGBM) |
|---|---:|---:|---:|---:|---:|
| Solo LightGBM | $78 146 | 16,08 % | 12,25 % | 42,3 % | — |
| + palabras (TF-IDF, α = 3) | $74 626 | 15,60 % | 11,82 % | 43,2 % | 0,004 |
| + embeddings (bge-m3, α = 3) | $75 554 | 15,66 % | 11,81 % | 43,6 % | 0,006 |
| + promedio de los dos | $74 642 | 15,49 % | 11,61 % | 43,7 % | < 0,001 |

* La mejora es real pero chica. El promedio no supera de forma significativa a las palabras solas (p = 0,19), así que
  los dos aportan casi lo mismo. **Se adoptaron los embeddings** porque permiten no subir el texto de las
  descripciones al repo: solo se guardan números.
* Con grupos más estrictos (juntando también avisos del mismo proyecto) la mejora con palabras se mantiene:
  15,86 → 15,47 % (p = 0,015).
* Los α se compararon en estos mismos pliegues, así que los números son algo optimistas.

### Cuidados con las descripciones

1. **Tapar el precio es obligatorio.** El texto original contiene el precio exacto del aviso en 627 de 1 880 casos: sin
   taparlo, el modelo copia la respuesta. Lo hace `ocultar_numeros`, en `procesamiento/embeddings_descripciones.py`.
2. **Privacidad.** Las descripciones suelen traer nombres y teléfonos, por eso el repo guarda solo los embeddings. De un embedding
   se puede reconstruir parte del texto, así que el archivo tampoco debe publicarse fuera del repo privado. Qwen3 y
   bge-m3 corrieron en local, pero Claude Code (servicio externo) sí vio fragmentos al revisar el piloto de etiquetas.

## Variantes que bajan un poco más y no se adoptaron

Validación 10×3, los mismos 30 pliegues. Son muchas variantes medidas en los mismos pliegues: los números son algo optimistas.

| Variante | MAPE | MdAPE | Por qué no |
|---|---:|---:|---|
| Adoptada: mezcla + título + embeddings | 15,37 % | 11,45 % | — |
| Sumar las palabras de la descripción (y XGBoost) | 15,15 % | 11,26 % | Obliga a subir al repo el texto de las descripciones |
| Esa misma, ajustada para minimizar el MAPE | 14,94 % | 11,61 % | Además baja todas las predicciones a propósito: empeora el MAE y el MdAPE |

## Qué más se probó y no sirvió

Todo con validación cruzada por grupos sobre el entrenamiento. "Base" es LightGBM sin el cambio.

| Prueba | MAPE base → con el cambio | Conclusión |
|---|---|---|
| Precio de los 5, 10 o 20 vecinos más cercanos | 16,08 → 16,20–16,25 % | Solo ayuda a ElasticNet, que sigue siendo peor |
| Precio de vecinos, permitiendo ver el mismo edificio (pliegues sin grupos) | 15,92 → 16,01 % | Ni así ayuda |
| Barrio y distancias (Scala, USFQ, parque, Ruta Viva, Interoceánica) | 15,86 → 15,95 % | La latitud y longitud ya lo capturan |
| Áreas corregidas del zip | 15,86 → 16,05 % | Sin mejora |
| Datos extraídos del texto con reglas (28 columnas del zip) | 15,86 → 15,87 % | Sin mejora |
| Datos públicos del Municipio: valor del suelo (AIVA 2022–2027) y normativa (PUGS) | 16,08 → 16,16 % | Sin mejora |
| Catastro municipal: áreas y avalúo de los predios cercanos al pin | 16,08 → 16,13 % | Sin mejora: solo la mitad de los pines cae dentro de un predio |
| Censo 2022 (educación y población por zona) | 16,08 → 16,28 % | Sin mejora |
| Elevación y pendiente del terreno | 16,08 → 16,33 % | Empeora (p = 0,03) |
| Campos de la ficha poco usados (acabados de lujo, vista, piso, negociable…) | 16,08 → 16,10 % | Sin mejora |
| Todo lo público y la ficha juntos (81 variables) | 16,08 → 16,28 % | Sin mejora |
| Variables derivadas (construida/total, m² por habitación, número de amenidades) | 16,08 → 16,05 % | Sin mejora |
| 80 amenidades en vez de 30 | 16,08 → 16,10 % | Sin mejora |
| Entrenar LightGBM minimizando el error absoluto | 16,08 → 16,11 % | Sin mejora |
| Mezcla Random Forest + LightGBM + SVM | 16,08 → 16,00 % | No significativo (p = 0,62) |
| XGBoost y CatBoost (versión anterior de los datos) | 17,41 → 17,35 y 17,46 % | Empatan con LightGBM |
| ExtraTrees y KNN (versión anterior de los datos) | 17,41 → 18,43 y 25,79 % | Peores |

Las filas con base 15,86 % usan las 1 870 casas de entrenamiento que también están en el zip
`grupo8_dataset_resumido.zip`. **No reemplazar nuestros datos por ese zip:** le faltan propiedades caras y su columna `particion`
no coincide con nuestra prueba, así que entrenar con ella mezclaría casas de prueba en el entrenamiento.

## De dónde viene el error

* **Las casas caras no son el problema principal.** El 20 % más caro concentra ~61 % del error en dólares, pero sube el
  error relativo solo ~1 punto.
* **Pocos casos pesan mucho.** El 5 % peor predicho suma ~19 % del error; sin él, el MAPE sería ~13,6 %. Muchos son casas con
  terrenos grandes o con áreas mal publicadas.
* **Sin área construida** el MAPE es ~20 %, contra ~15 % cuando está. Falta en el 12 % de los avisos.
* **Hay un piso que ningún modelo puede bajar.** Dos avisos casi iguales (mismo edificio, misma antigüedad, área
  parecida) piden precios por m² que difieren ~10 % en promedio. Si ese ruido se reparte entre los dos, cada aviso
  se aleja ~7 % de su valor "justo". Es una estimación con ~55 pares: sugiere que 10 % es muy difícil, pero no imposible.

## Reglas para comparar experimentos

1. **No usar la prueba** (500 propiedades) para decidir nada. Ya se consultó tres veces, una por cada modelo elegido (Random Forest, LightGBM y Mezcla + textos).
2. Comparar solo en entrenamiento, con `RepeatedGroupKFold` y los **mismos pliegues** que la base (`SEED = 42`).
   Los pliegues al azar separan avisos del mismo edificio y muestran un error más bajo que el real.
3. Todo lo que aprende de los datos (imputación, TF-IDF, vecinos) va **dentro** de cada pliegue.
4. Declarar mejora solo si la t corregida da p < 0,05, y reportar MAPE y MdAPE, además del MAE.
5. Anotar el resultado aquí, **aunque no sirva**.

## Qué sigue

Por ahora **no se hace más scraping**. Pendientes, en orden:

1. Conseguir información nueva de cada casa: es lo único que puede acercar el error al 10 %. Lo más prometedor son las **fotos**
   (acabados, estado, vista), pero exigen volver a Plusvalía.
2. Completar el **área construida** que falta. El HTML de las fichas ya no existe y el zip solo recupera 86 de los 236
   casos del entrenamiento; usarlos no bajó el error.
3. Actualizar la app de `feat/mapa-prediccion` al modelo nuevo.

Los datos públicos ya se probaron y no sumaron. Salieron del [geoportal de Quito](https://geoquito.quito.gob.ec/portal). Si
alguien los retoma: la capa de catastro expone campos del propietario (`identificacion`, `denominacion`), que **no se deben
descargar**.
