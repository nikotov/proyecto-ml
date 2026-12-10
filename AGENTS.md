# Guía para agentes de IA

Predicción del precio de oferta de casas y departamentos en Cumbayá, Tumbaco y Puembo (Quito), con avisos de Plusvalía.
Proyecto universitario en español: código, comentarios y documentación van en español.

## Qué leer antes de trabajar

| Si vas a… | Lee |
|---|---|
| Cambiar o probar modelos y variables | [`docs/modelado.md`](docs/modelado.md): estado actual, meta y **todo lo que ya se probó y no sirvió** |
| Tocar los datos o la limpieza | [`docs/diccionario_datos.md`](docs/diccionario_datos.md) y [`docs/procedencia_y_deduplicacion.md`](docs/procedencia_y_deduplicacion.md) |
| Tocar los scrapers | [`docs/extraccion.md`](docs/extraccion.md) |
| Instalar o ejecutar algo | [`README.md`](README.md) |

## Estado (10 dic 2026)

* Modelo elegido: **Mezcla + textos** (LightGBM + Random Forest + HistGradientBoosting + SVM, corregidos con el título, la
  dirección y los embeddings de la descripción). Error relativo medio (MAPE): 15,4 % en validación y 17,0 % en prueba.
* Meta: **menos de 10 %**. Todavía no se alcanza.
* Los embeddings ya están en `data/embeddings_descripciones.npz`: no hace falta Ollama para correr el notebook.
* Por ahora **no se hace más scraping**.

## Reglas

1. **No usar el conjunto de prueba** para elegir modelos, variables ni hiperparámetros: solo validación cruzada
   **por grupos** sobre el entrenamiento, con `SEED = 42`.
2. **Sin fuga del precio.** No crear variables a partir de `precio_usd` fuera de cada pliegue. Las descripciones traen
   el precio escrito en un tercio de los avisos: hay que taparlo antes de usarlas (`ocultar_numeros`, en `procesamiento/embeddings_descripciones.py`).
3. **Sin datos personales en el repo:** ni nombres de anunciantes, ni descripciones (solo sus embeddings), ni HTML de
   las páginas.
4. El notebook es el informe final. Si cambias su código, hay que volver a ejecutarlo completo y actualizar los números de
   sus textos, del `README.md` y de `docs/modelado.md`.
5. El código escrito con IA lleva su prompt en un comentario `# Prompt IA:` (lo pide el curso).
