// Une las tres vistas (predecir, avisos de prueba y ranking) con el mapa y la API.
import { nombrePropiedad, num, pct, pctConSigno, resumenPropiedad, usd, usdCorto, usdMillar } from "./formato.js";
import { barrasPorModelo, puntosPorModelo } from "./grafico.js";
import { crearMapa, errorRelativo } from "./mapa.js";

const $ = id => document.getElementById(id);
const VISTAS = ["predecir", "prueba", "ranking"];
const AMENIDADES = {
  jardin: "Jardín", piscina: "Piscina", gimnasio: "Gimnasio", area_de_bbq: "Área de BBQ",
  terraza: "Terraza", estudio: "Estudio", guardiania_seguridad_privada: "Guardianía",
  urbanizacion_privada: "Urbanización privada", areas_verdes: "Áreas verdes", pet_friendly: "Pet friendly",
};
const METRICAS = {
  mape: { nombre: "Error medio (MAPE)", texto: pct, meta: 10,
          explica: "Cuánto se aleja cada predicción del precio publicado, en promedio. Menos es mejor." },
  mdape: { nombre: "Error típico (MdAPE)", texto: pct,
           explica: "La mitad de las predicciones se aleja menos que esto del precio publicado. Menos es mejor." },
  mae: { nombre: "Error medio en dólares (MAE)", texto: usdCorto,
         explica: "Cuántos dólares se aleja cada predicción del precio publicado, en promedio. Menos es mejor." },
  dentro_10: { nombre: "Aciertos a menos de 10 %", texto: pct, mayorEsMejor: true,
               explica: "Qué parte de las predicciones quedó a menos de 10 % del precio publicado. Más es mejor." },
};
const QUE_ES = {
  "Mezcla + textos": "Toma el precio de la Mezcla y lo ajusta según lo que dicen el título, la dirección y la descripción del aviso.",
  "Mezcla": "Promedia cuatro modelos: LightGBM, Random Forest, HistGradientBoosting y SVM.",
  "LightGBM": "Muchos árboles de decisión en fila: cada uno corrige los errores de los anteriores.",
  "RandomForest": "Cientos de árboles de decisión independientes, promediados.",
  "HistGradientBoosting": "La misma idea que LightGBM, en la versión de scikit-learn.",
  "SVM (RBF)": "Estima el precio según cuánto se parece la propiedad a otras ya vistas.",
  "ElasticNet": "Una regresión lineal que les quita peso a los datos poco útiles.",
  "Mediana (base)": "Siempre el mismo precio, sin mirar la propiedad. Es el punto de comparación.",
};
const ESPERA_MS = 400;  // al escribir en el formulario, cuánto esperar antes de recalcular
const N_PEORES = 10;

/** @type {{elegido: string, base: string, n_prueba: number, modelos: {nombre: string, prueba: object, cv: object}[]}} */
let info;
let mapa;
let avisos = [];
let grupos = [];  // avisos que comparten un punto del mapa: { lat, lon, indices }
let modeloActivo = "";  // el que colorea los avisos de prueba
let pagina = { indices: [], pos: 0 };  // avisos del punto elegido
let vista = "predecir";
let ultimaPrediccion = null;
let consulta = 0;  // solo se muestra la respuesta de la última predicción pedida
let espera;

async function pedir(ruta, opciones) {
  let r;
  try {
    r = await fetch(ruta, opciones);
  } catch {
    throw new Error("el servidor no responde. Revisa que siga corriendo en la terminal.");
  }
  let cuerpo;
  try {
    cuerpo = await r.json();
  } catch {
    throw new Error("el servidor dio una respuesta que no se entiende.");
  }
  if (!r.ok) throw new Error(cuerpo.error ?? r.statusText);
  return cuerpo;
}

const enCelular = () => matchMedia("(max-width: 800px)").matches;

function traerALaVista(elemento) {
  const quieto = matchMedia("(prefers-reduced-motion: reduce)").matches;
  elemento.scrollIntoView({ block: "start", behavior: quieto ? "auto" : "smooth" });
}

/** Mensaje corto para lectores de pantalla. */
const anunciar = texto => { $("estado").textContent = texto; };

// --- Pestañas ---------------------------------------------------------------

function abrirVista(nueva) {
  if (location.hash !== `#${nueva}`) location.hash = nueva;  // así Atrás vuelve a la vista anterior
  if (nueva === vista) return;
  vista = nueva;
  document.body.dataset.vista = vista;
  for (const v of VISTAS) {
    $(`tab-${v}`).setAttribute("aria-selected", v === vista);
    $(`tab-${v}`).tabIndex = v === vista ? 0 : -1;
    $(`vista-${v}`).hidden = v !== vista;
  }
  document.querySelector(".panel").scrollTop = 0;
  mapa.cambiarVista(vista);
  if (vista === "predecir" && ultimaPrediccion) mapa.marcarVecinos(ultimaPrediccion.vecinos);
  if (vista === "prueba" && pagina.indices.length) mapa.marcarPrueba(avisos[pagina.indices[0]].grupo);
}

addEventListener("hashchange", () => {
  const pedida = location.hash.slice(1);
  if (mapa && VISTAS.includes(pedida)) abrirVista(pedida);
});

VISTAS.forEach((v, i) => {
  const tab = $(`tab-${v}`);
  tab.addEventListener("click", () => abrirVista(v));
  tab.addEventListener("keydown", e => {
    const destino = { ArrowRight: i + 1, ArrowLeft: i - 1 + VISTAS.length, Home: 0, End: VISTAS.length - 1 }[e.key];
    if (destino === undefined) return;
    e.preventDefault();
    const otra = VISTAS[destino % VISTAS.length];
    abrirVista(otra);
    $(`tab-${otra}`).focus();
  });
});

// --- Vista 1: predecir -------------------------------------------------------

const form = $("form");
const numericos = [...form.querySelectorAll("input[type=number]")];

$("amen").innerHTML = Object.entries(AMENIDADES)
  .map(([k, t]) => `<label><input type="checkbox" value="${k}"> ${t}</label>`).join("");

form.tipo_inmueble.addEventListener("change", () => {
  $("etqTotal").textContent = form.tipo_inmueble.value === "Casa" ? "Terreno (m²)" : "Área total (m²)";
});

function moverPin(latlng) {
  mapa.ponerPin(latlng, moverPin);
  $("pinInfo").textContent = "Pin puesto: arrástralo para ajustar.";
  $("boton").disabled = false;
  $("boton").textContent = "Predecir precio";
  if (ultimaPrediccion) predecir({ pedida: false });  // ya hay un resultado en pantalla: que siga al pin
}

$("pinCentro").addEventListener("click", () => moverPin(mapa.centro()));

/** Muestra u oculta el error de un campo. Devuelve si es válido. */
function revisarCampo(campo) {
  const { valid, stepMismatch, badInput } = campo.validity;
  const id = `error-${campo.id}`;
  $(id)?.remove();
  campo.toggleAttribute("aria-describedby", false);
  campo.setAttribute("aria-invalid", !valid);
  if (valid) return true;
  const error = document.createElement("span");
  error.id = id;
  error.className = "error-campo";
  error.textContent = badInput ? "Escribe un número."
    : stepMismatch ? "Debe ser un número entero."
      : `Debe estar entre ${num(Number(campo.min))} y ${num(Number(campo.max))}.`;
  campo.after(error);
  campo.setAttribute("aria-describedby", id);
  return false;
}

form.addEventListener("input", e => {
  if (e.target.getAttribute("aria-invalid") === "true") revisarCampo(e.target);
  clearTimeout(espera);
  if (ultimaPrediccion) espera = setTimeout(() => predecir({ pedida: false }), ESPERA_MS);
});

form.addEventListener("submit", e => {
  e.preventDefault();
  clearTimeout(espera);
  predecir({ pedida: true });
});

/** `pedida`: con el botón. Si no, es un recálculo automático, que no mueve la pantalla ni el foco. */
async function predecir({ pedida }) {
  const lugar = mapa.posicionPin();
  if (!lugar) return;
  const invalidos = numericos.filter(c => !revisarCampo(c));
  const caja = $("resultado");
  const turno = ++consulta;
  if (invalidos.length) {
    caja.classList.toggle("calculando", ultimaPrediccion !== null);  // lo que se ve ya no corresponde al formulario
    if (pedida) {
      const plegado = invalidos[0].closest("details");
      if (plegado) plegado.open = true;
      invalidos[0].focus();
    }
    return;
  }
  const datos = Object.fromEntries(new FormData(form));
  datos.latitud = lugar.lat;
  datos.longitud = lugar.lng;
  datos.amenidades = [...form.querySelectorAll("#amen input:checked")].map(c => c.value);

  const boton = $("boton");
  if (pedida) boton.textContent = "Calculando…";
  caja.classList.add("calculando");
  try {
    const res = await pedir("/api/predecir", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos),
    });
    if (turno !== consulta) return;
    ultimaPrediccion = res;
    mostrarPrediccion(res);
    if (vista === "predecir") {
      mapa.marcarVecinos(res.vecinos);
      if (pedida) traerALaVista(caja);
    }
  } catch (err) {
    if (turno !== consulta) return;
    caja.innerHTML = `<p class="error">No se pudo predecir: ${err.message}</p>`;
    anunciar(`No se pudo predecir: ${err.message}`);
  } finally {
    if (turno === consulta) {
      caja.classList.remove("calculando");
      boton.textContent = "Predecir precio";
    }
  }
}

function mostrarPrediccion(res) {
  const principal = res.predicciones.find(p => p.modelo === res.elegido);
  const [desde, hasta] = principal.rango_tipico.map(usdMillar);
  const filas = res.predicciones.map(p => ({ nombre: p.modelo, precio: p.precio_usd, rango: p.rango_tipico,
                                             nota: `${Math.round(p.mdape)} %` }));
  const alerta = res.advertencias.length
    ? `<div class="alerta"><p>Toma este precio con cautela:</p><ul>${res.advertencias.map(a => `<li>${a}</li>`).join("")}</ul></div>` : "";
  const sinTitulo = res.con_titulo ? ""
    : `<p class="nota">Sin título, «Mezcla + textos» casi no se diferencia de «Mezcla»: no tiene textos con qué corregir.</p>`;
  const km = v => v.toLocaleString("es-EC", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const vecinos = res.vecinos.map(v =>
    `<tr><td>${km(v.km)} km</td><td>${usd(v.precio_usd)}</td><td>${num(v.area_total_m2)}</td>` +
    `<td>${num(v.area_construida_m2)}</td><td>${num(v.habitaciones)}</td></tr>`).join("");
  $("resultado").innerHTML = `
    <h2>Precio de oferta estimado en ${res.zona}</h2>
    <p class="precio">${usdMillar(principal.precio_usd)}</p>
    <p class="bajo-precio">Según ${principal.modelo}, el modelo final. La mitad de las veces, el precio publicado queda
      entre ${desde} y ${hasta}.</p>${alerta}
    <h2>Qué predice cada modelo</h2>
    ${puntosPorModelo(filas, { final: res.elegido, base: info.base, titulos: ["Precio", "Error típico"] })}
    <p class="nota">El rango típico sale del error típico de cada modelo en los avisos de prueba, que tienen más datos que
      este formulario. Con campos vacíos, el error puede ser mayor.</p>${sinTitulo}
    <h2>Avisos más cercanos del mismo tipo</h2>
    <div class="desplaza"><table><thead><tr><th scope="col">Distancia</th><th scope="col">Precio</th>
      <th scope="col">m² total</th><th scope="col">m² const.</th><th scope="col">Hab.</th></tr></thead>
      <tbody>${vecinos}</tbody></table></div>
    <p class="nota">Los campos vacíos se completan con la mediana o el valor más frecuente del entrenamiento. Es un precio
      de oferta estimado, no un avalúo.</p>`;
  anunciar(`Precio estimado: ${usdMillar(principal.precio_usd)}, entre ${desde} y ${hasta}.`);
}

// --- Vista 2: avisos de prueba -----------------------------------------------

function activarModelo(nombre) {
  modeloActivo = nombre;
  $("modeloPrueba").value = nombre;
  const i = info.modelos.findIndex(m => m.nombre === nombre);
  mapa.colorearPrueba(grupos, avisos, i, nombre);
  const m = info.modelos[i].prueba;
  $("resumenModelo").innerHTML = `<b>${nombre}</b> queda a menos de 10 % del precio publicado en el
    <b>${pct(m.dentro_10)}</b> de los ${num(info.n_prueba)} avisos, y a menos de 20 % en el <b>${pct(m.dentro_20)}</b>.`;
  const error = a => errorRelativo(a.predicciones[i], a.precio_usd);
  const peores = avisos.map((a, j) => ({ a, j })).sort((p, q) => Math.abs(error(q.a)) - Math.abs(error(p.a))).slice(0, N_PEORES);
  $("listaPeores").innerHTML = peores.map(({ a, j }) => `<li><button type="button" data-aviso="${j}">${nombrePropiedad(a)}
    <span>${usdCorto(a.precio_usd)}, predijo ${usdCorto(a.predicciones[i])} (${pctConSigno(error(a))})</span></button></li>`).join("");
  if (pagina.indices.length) mostrarAviso();
  dibujarRanking();
}

/** Junta los avisos que comparten un punto (hasta 5 decimales: cerca de 1 m) y anota en cada aviso su grupo. */
function agrupar() {
  const porPunto = new Map();
  avisos.forEach((a, i) => {
    if (a.latitud == null) return;
    const clave = `${a.latitud.toFixed(5)},${a.longitud.toFixed(5)}`;
    if (!porPunto.has(clave)) porPunto.set(clave, { lat: a.latitud, lon: a.longitud, indices: [] });
    porPunto.get(clave).indices.push(i);
  });
  grupos = [...porPunto.values()];
  grupos.forEach((g, k) => { for (const i of g.indices) avisos[i].grupo = k; });
}

/** Muestra un aviso; si otros comparten el mismo punto, se pueden recorrer. */
function elegirAviso(i) {
  const indices = grupos[avisos[i].grupo]?.indices ?? [i];
  pagina = { indices, pos: indices.indexOf(i) };
  abrirVista("prueba");
  mapa.marcarPrueba(avisos[i].grupo);
  mostrarAviso();
  const p = avisos[i];
  anunciar(`${nombrePropiedad(p)}, publicado en ${usd(p.precio_usd)}.`);
  if (enCelular()) traerALaVista($("detalle"));
}

const flecha = (id, texto, trazo) => `<button type="button" class="secundario" id="${id}" aria-label="${texto}">
  <svg viewBox="0 0 16 16" aria-hidden="true"><path d="${trazo}"/></svg></button>`;

function mostrarAviso() {
  const a = avisos[pagina.indices[pagina.pos]];
  const filas = info.modelos.map((m, i) => ({
    nombre: m.nombre, precio: a.predicciones[i], nota: pctConSigno(errorRelativo(a.predicciones[i], a.precio_usd)),
  }));
  const varios = pagina.indices.length > 1
    ? `<div class="paginas">${flecha("anterior", "Aviso anterior", "M10 3 5 8l5 5")}
       ${flecha("siguiente", "Aviso siguiente", "m6 3 5 5-5 5")}
       <span>${pagina.pos + 1} de ${pagina.indices.length} avisos en este punto</span></div>` : "";
  const ubicacion = a.latitud == null ? "Sin ubicación en el mapa."
    : a.coordenadas_exactas ? "" : "Ubicación aproximada.";
  $("detalle").innerHTML = `
    <h2>${nombrePropiedad(a)}</h2>
    <p class="datos">${resumenPropiedad(a)}${ubicacion ? `. ${ubicacion}` : ""}</p>${varios}
    <p class="precio">${usd(a.precio_usd)}</p>
    <p class="datos">Precio publicado en el aviso</p>
    ${puntosPorModelo(filas, { final: info.elegido, base: info.base, titulos: ["Predicción", "Diferencia"],
                               real: a.precio_usd, activo: modeloActivo })}
    <p class="nota">La diferencia es cuánto se pasó (+) o se quedó corto (−) cada modelo.</p>`;
  const mover = salto => () => {
    pagina.pos = (pagina.pos + salto + pagina.indices.length) % pagina.indices.length;
    mostrarAviso();
    $(salto > 0 ? "siguiente" : "anterior").focus();
  };
  $("anterior")?.addEventListener("click", mover(-1));
  $("siguiente")?.addEventListener("click", mover(1));
}

$("modeloPrueba").addEventListener("change", e => activarModelo(e.target.value));
$("alAzar").addEventListener("click", () => elegirAviso(Math.floor(Math.random() * avisos.length)));
$("listaPeores").addEventListener("click", e => {
  const boton = e.target.closest("[data-aviso]");
  if (!boton) return;
  elegirAviso(Number(boton.dataset.aviso));
  traerALaVista($("detalle"));
});

// --- Vista 3: ranking ---------------------------------------------------------

$("metrica").innerHTML = Object.entries(METRICAS).map(([k, m]) => `<option value="${k}">${m.nombre}</option>`).join("");
$("metrica").addEventListener("change", dibujarRanking);

function dibujarRanking() {
  const clave = $("metrica").value;
  const m = METRICAS[clave];
  const filas = info.modelos
    .map(x => ({ nombre: x.nombre, prueba: x.prueba[clave], cv: x.cv[clave] }))
    .sort((a, b) => m.mayorEsMejor ? b.prueba - a.prueba : a.prueba - b.prueba);
  $("explicaMetrica").textContent = m.explica;
  $("ranking").innerHTML =
    barrasPorModelo(filas, { final: info.elegido, base: info.base, activo: modeloActivo, texto: m.texto, meta: m.meta });
}

$("ranking").addEventListener("click", e => {
  const modelo = e.target.closest("[data-modelo]")?.dataset.modelo;
  if (!modelo) return;
  activarModelo(modelo);
  $("ranking").querySelector(`[data-modelo="${CSS.escape(modelo)}"]`).focus();  // el ranking se volvió a dibujar
});

/** Lo que no cambia en el ranking: titular, nota, explicación de los modelos y tabla. */
function prepararRanking() {
  const { meta } = METRICAS.mape;
  const final = info.modelos.find(m => m.nombre === info.elegido);
  const cumplen = info.modelos.filter(m => m.prueba.mape < meta).length;
  $("titularRanking").textContent = cumplen
    ? `${cumplen} de ${info.modelos.length} modelos cumplen la meta de menos de ${meta} % de error.`
    : `Ningún modelo llega todavía a la meta de menos de ${meta} % de error. El modelo final, ${info.elegido}, queda en ${pct(final.prueba.mape)}.`;
  $("notaRanking").textContent = `Medido en ${num(info.n_prueba)} avisos que los modelos no vieron al entrenar. El modelo ` +
    `final (${info.elegido}) se eligió antes, solo con la validación cruzada. Haz clic en un modelo para ver sus errores en ` +
    "el mapa; un clic en un punto abre ese aviso.";
  $("queEs").innerHTML = info.modelos.map(m => `<div><dt>${m.nombre}</dt><dd>${QUE_ES[m.nombre] ?? ""}</dd></div>`).join("");
  const filas = info.modelos.map(({ nombre, prueba: p }) =>
    `<tr><th scope="row">${nombre}</th><td>${usdCorto(p.mae)}</td><td>${usdCorto(p.rmse)}</td><td>${pct(p.mape)}</td>` +
    `<td>${pct(p.mdape)}</td><td>${pct(p.dentro_10)}</td><td>${pct(p.dentro_20)}</td>` +
    `<td>${p.r2.toLocaleString("es-EC", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).replace("-", "−")}</td></tr>`).join("");
  $("tablaRanking").innerHTML = `<table><thead><tr><th scope="col">En prueba</th><th scope="col">MAE</th><th scope="col">RMSE</th>
    <th scope="col">MAPE</th><th scope="col">MdAPE</th><th scope="col">a ±10 %</th><th scope="col">a ±20 %</th>
    <th scope="col">R²</th></tr></thead><tbody>${filas}</tbody></table>`;
}

// --- Inicio -------------------------------------------------------------------

async function iniciar() {
  const [propiedades, modelos, prueba] = await Promise.all(
    ["/api/propiedades", "/api/modelos", "/api/prueba"].map(r => pedir(r)));
  if (!window.L) throw new Error("falta Leaflet (app/static/vendor/leaflet).");
  info = modelos;
  avisos = prueba.avisos;
  agrupar();
  mapa = crearMapa(latlng => { if (vista === "predecir") moverPin(latlng); });
  mapa.ponerPropiedades(propiedades);
  mapa.ponerPrueba(grupos, elegirAviso);
  $("modeloPrueba").innerHTML = info.modelos.map(m => `<option>${m.nombre}</option>`).join("");
  prepararRanking();
  activarModelo(info.elegido);
  $("vistas").inert = false;
  const inicial = location.hash.slice(1);
  if (VISTAS.includes(inicial)) abrirVista(inicial);
}

$("reintentar").addEventListener("click", () => location.reload());
iniciar().catch(err => {
  $("textoError").textContent = `No se pudieron cargar los datos: ${err.message}`;
  $("errorCarga").hidden = false;
}).finally(() => { $("cargando").hidden = true; });
