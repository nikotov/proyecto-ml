// Gráficos de una fila por modelo: puntos en una escala de precios y barras de error.
import { usdCorto, usdMillar } from "./formato.js";

const PASOS = [5, 2.5, 2, 1];
const CORTE = 1.25;  // la barra de la línea base se corta si supera en esto a la más larga de las demás

/** Escala lineal con 2 o 3 marcas redondas: más no caben en la pista. */
function escala(min, max) {
  const potencia = 10 ** Math.floor(Math.log10(max - min));
  // del paso más grande al más chico, hasta que entren al menos dos marcas
  const pasos = [1, 0.1].flatMap(e => PASOS.map(p => p * e * potencia));
  let marcas = [];
  for (const paso of pasos) {
    marcas = [];
    for (let m = Math.ceil(min / paso) * paso; m <= max; m += paso) marcas.push(m);
    if (marcas.length >= 2) break;
  }
  return { x: v => (v - min) / (max - min) * 100, marcas };
}

const limitar = pos => Math.min(100, Math.max(0, pos));
const en = pos => `left:${pos}%`;

/**
 * Los precios de todos los modelos en una misma escala. La línea base no fija la escala: aplastaría a los demás.
 * @param {{nombre: string, precio: number, rango?: [number, number], nota: string}[]} filas `nota` va junto al precio
 * @param {{final: string, base: string, titulos: [string, string], real?: number, activo?: string}} opciones
 *   `titulos` encabeza las dos columnas de valores, `real` dibuja una línea con el precio publicado y `activo` resalta
 *   una fila
 * @returns {string} HTML
 */
export function puntosPorModelo(filas, { final, base, titulos, real, activo }) {
  const valores = filas.filter(f => f.nombre !== base).flatMap(f => [f.precio, ...(f.rango ?? [])]).concat(real ?? []);
  const [bajo, alto] = [Math.min(...valores), Math.max(...valores)];
  const margen = Math.max((alto - bajo) * 0.08, alto * 0.02);
  const { x, marcas } = escala(Math.max(0, bajo - margen), alto + margen);
  const guias = marcas.map(m => `<i class="linea-guia" style="${en(x(m))}"></i>`).join("");
  const linea = real == null ? "" : `<i class="referencia" style="${en(x(real))}"></i>`;
  let hayFuera = false;
  const cuerpo = filas.map(f => {
    const pos = x(f.precio);
    const fuera = pos < 0 || pos > 100;
    hayFuera ||= fuera;
    let rango = "";
    if (f.rango) {
      const [desde, hasta] = f.rango.map(v => limitar(x(v)));
      rango = `<i class="rango" style="${en(desde)};width:${hasta - desde}%"></i>`;
    }
    const clases = ["fila", f.nombre === final && "final", f.nombre === activo && "activa"].filter(Boolean).join(" ");
    return `<li class="${clases}">
      <span class="nombre">${f.nombre}</span>
      <span class="pista" aria-hidden="true">${guias}${linea}${rango}<i class="punto${fuera ? " fuera" : ""}" style="${en(limitar(pos))}"></i></span>
      <span class="valor"><b>${usdMillar(f.precio)}</b> <span>${f.nota}</span></span>
    </li>`;
  }).join("");
  const eje = `<li class="fila eje" aria-hidden="true"><span></span><span class="pista">${
    marcas.map(m => `<span style="${en(x(m))}">${usdCorto(m)}</span>`).join("")}</span><span></span></li>`;
  const cabeza = `<li class="fila cabeza" aria-hidden="true"><span></span><span class="pista"></span>
    <span class="valor">${titulos[0]}<span>${titulos[1]}</span></span></li>`;
  const clave = `<p class="clave"><span><i class="c-final"></i>modelo final</span><span><i class="c-punto"></i>los demás</span>` +
    (real == null ? `<span><i class="c-rango"></i>rango típico</span>` : `<span><i class="c-ref"></i>precio publicado</span>`) +
    (hayFuera ? `<span><i class="c-fuera"></i>fuera de la escala</span>` : "") + `</p>`;
  return `<ul class="grafico">${cabeza}${cuerpo}${eje}</ul>${clave}`;
}

/**
 * Una barra por modelo con su error en prueba; al lado, el de la validación cruzada.
 * @param {{nombre: string, prueba: number, cv: number}[]} filas
 * @param {{final: string, base: string, activo: string, texto: (v: number) => string, meta?: number}} opciones
 * @returns {string} HTML; cada fila es un botón con `data-modelo`
 */
export function barrasPorModelo(filas, { final, base, activo, texto, meta }) {
  const mayor = Math.max(...filas.filter(f => f.nombre !== base).map(f => f.prueba), meta ?? 0);
  const deBase = filas.find(f => f.nombre === base)?.prueba ?? 0;
  const cortar = deBase > mayor * CORTE;
  const max = cortar ? mayor * CORTE : Math.max(mayor, deBase);
  const x = v => limitar(v / max * 100);
  const lineaMeta = meta == null ? "" : `<i class="meta" style="${en(x(meta))}"></i>`;
  const cuerpo = filas.map(f => {
    const cortada = cortar && f.nombre === base;
    return `
    <button type="button" class="fila ${f.nombre === final ? "final" : ""}" data-modelo="${f.nombre}" aria-pressed="${f.nombre === activo}">
      <span class="nombre">${f.nombre}</span>
      <span class="pista" aria-hidden="true">
        <i class="barra-dato${cortada ? " cortada" : ""}" style="width:${x(f.prueba)}%"></i><i class="base"></i>${lineaMeta}
      </span>
      <span class="valor"><b><span class="oculto">prueba </span>${texto(f.prueba)}</b>
        <span><span class="oculto">validación </span>${texto(f.cv)}</span></span>
    </button>`;
  }).join("");
  const cabeza = `<div class="fila cabeza" aria-hidden="true"><span></span><span class="pista"></span>
    <span class="valor">Prueba<span>Validación cruzada</span></span></div>`;
  const eje = meta == null ? ""
    : `<div class="fila eje"><span></span><span class="pista"><span style="${en(x(meta))}">meta: ${texto(meta)}</span></span><span></span></div>`;
  return `<div class="grafico ranking">${cabeza}${cuerpo}${eje}</div>`;
}
