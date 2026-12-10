# Modelado: qué se hizo, qué se probó y qué falta

Bitácora del modelo para el equipo y sus agentes de IA. El informe formal es el
[notebook](../notebooks/proyecto_ml_grupo8.ipynb); aquí está lo que no entra en él: los experimentos descartados,
con sus números, para no repetirlos. Última actualización: **10 dic 2026**.

## Resumen

* El modelo elegido ahora es **LightGBM** (antes Random Forest).
* **Meta: error menor a 10 %** (5 % sería un bonus). Hoy el error relativo medio (MAPE) es **16,1 %** en validación
  cruzada y **17,9 %** en prueba; el mediano (MdAPE), 12,3 % y 12,6 %. Falta confirmar con el profesor a cuál de los dos
  se refiere la meta.
* Se probaron las **descripciones de los avisos**, con etiquetas de un modelo de lenguaje y con embeddings.
  **Nada de eso está en el modelo:** las etiquetas no fueron confiables, y los embeddings bajan el error solo
  ~0,4 puntos, igual que contar palabras.
* Cambiar de algoritmo ya casi no ayuda. Lo que falta es **información sobre cada casa** (acabados, estado, vista).

## Qué cambió en la rama `light-bgm`

| Archivo | Cambio |
|---|---|
| `notebooks/proyecto_ml_grupo8.ipynb` | Se agregan SVM (RBF), LightGBM y una mezcla (SVM + Random Forest + HistGradientBoosting). Re-ejecutado completo, con los textos actualizados |
| `requirements.txt` | Nueva dependencia: `lightgbm>=4.0`. **Hay que reinstalar:** `pip install -r requirements.txt` |
| `README.md` | Tabla de resultados y enlaces a esta documentación |
| `.gitignore` | Ignora los `.zip` |
| `docs/modelado.md`, `AGENTS.md`, `CLAUDE.md` | Esta documentación |

Los datos y el preprocesamiento no cambiaron.

## El modelo: LightGBM

**Qué es.** *Gradient boosting*: muchos árboles pequeños en secuencia, donde cada uno corrige el error que dejaron
los anteriores. Random Forest, en cambio, entrena árboles independientes y los promedia.

**Configuración** (elegida por `GridSearchCV` en la sección 7 del notebook):

```python
LGBMRegressor(n_estimators=600, learning_rate=0.02, num_leaves=31, min_child_samples=5,
              colsample_bytree=0.7, subsample=0.8, subsample_freq=1, random_state=42)
```

Se entrena sobre log(precio) con el mismo pipeline que los demás modelos (sección 5 del notebook) y usa todas las variables.

**Por qué se eligió.** Tiene el menor MAE en la validación 10×10 ($77 842) y supera de forma significativa a todos
(t corregida de Nadeau–Bengio con Holm: p = 0,029 contra HistGradientBoosting; p < 0,001 contra Random Forest), menos a la
mezcla (p = 0,46). Ante un empate, la regla del notebook prefiere el modelo más simple. La tabla completa está en el
[README](../README.md).

> **Pendiente:** la app de la rama `feat/mapa-prediccion` (`app/modelo.py`) todavía entrena el Random Forest anterior.

## Experimento: descripciones de los avisos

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
  los embeddings no justifican instalar Ollama. Si se adopta algo, conviene **TF-IDF**.
* Con grupos más estrictos (juntando también avisos del mismo proyecto) la mejora con palabras se mantiene:
  15,86 → 15,47 % (p = 0,015).
* Los α se compararon en estos mismos pliegues, así que los números son algo optimistas.
* **No se evaluó en la prueba.**

### Antes de usar descripciones

1. **Tapar el precio: es obligatorio.** El texto original contiene el precio exacto del aviso en 627 de 1 880 casos: sin
   taparlo, el modelo copia la respuesta. Con esta función quedan 2:

   ```python
   def ocultar_numeros(texto: str) -> str:
       texto = re.sub(r"\$\s*\d[\d.,]*", "[N]", texto)
       texto = re.sub(r"\d[\d.,]*\s*(?:usd|d[oó]lares|dolares)", "[N]", texto, flags=re.IGNORECASE)
       return re.sub(r"\d[\d.,\s-]{4,}\d", "[N]", texto)  # 350.000, 0991234567, 099-123-4567
   ```

2. **Decidir en equipo.** El proyecto declara que no guarda la descripción libre, porque suele traer nombres y teléfonos
   ([extraccion.md](extraccion.md)). El experimento leyó las descripciones de un zip local que no se sube al repo. Qwen3
   y bge-m3 corrieron en la propia computadora, pero Claude Code (servicio externo) sí vio fragmentos al revisar el
   piloto. Adoptarlo exige cambiar esa política.

## Qué más se probó y no sirvió

Todo con validación cruzada por grupos sobre el entrenamiento. "Base" es LightGBM sin el cambio.

| Prueba | MAPE base → con el cambio | Conclusión |
|---|---|---|
| Precio de los 5, 10 o 20 vecinos más cercanos | 16,08 → 16,20–16,25 % | Solo ayuda a ElasticNet, que sigue siendo peor |
| Precio de vecinos, permitiendo ver el mismo edificio (pliegues sin grupos) | 15,92 → 16,01 % | Ni así ayuda |
| Barrio y distancias (Scala, USFQ, parque, Ruta Viva, Interoceánica) | 15,86 → 15,95 % | La latitud y longitud ya lo capturan |
| Áreas corregidas del zip | 15,86 → 16,05 % | Sin mejora |
| Datos extraídos del texto con reglas (28 columnas del zip) | 15,86 → 15,87 % | Sin mejora |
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

1. **No usar la prueba** (500 propiedades) para decidir nada. Ya se consultó más de una vez, con versiones anteriores del modelo.
2. Comparar solo en entrenamiento, con `RepeatedGroupKFold` y los **mismos pliegues** que la base (`SEED = 42`).
   Los pliegues al azar separan avisos del mismo edificio y muestran un error más bajo que el real.
3. Todo lo que aprende de los datos (imputación, TF-IDF, vecinos) va **dentro** de cada pliegue.
4. Declarar mejora solo si la t corregida da p < 0,05, y reportar MAPE y MdAPE, además del MAE.
5. Anotar el resultado aquí, **aunque no sirva**.

## Qué sigue

Por ahora **no se hace más scraping**. Pendientes, en orden:

1. Revisar el HTML de las fichas que ya está guardado (`~/scraping_cache`, fuera del repo) en busca de campos sin usar, como
   el piso del departamento o el área construida que falta.
2. Buscar datos públicos que sumen, como el valor municipal del suelo (no se ha encontrado un archivo listo para descargar).
3. Decidir si se adoptan las descripciones (TF-IDF).
