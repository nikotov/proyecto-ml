// El mapa: propiedades del dataset, avisos de prueba, pin nuevo y leyendas. Usa Leaflet (global `L`).
import { nombrePropiedad, num, pctConSigno, resumenPropiedad, usd, usdCorto } from "./formato.js";

const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const QUINTILES = ["--q1", "--q2", "--q3", "--q4", "--q5"].map(css);
const ACENTO = css("--accent");
const TINTA = css("--text-primary");
const BORDE = { weight: 1, color: "#333333", opacity: 0.75 };  // oscuro: los puntos claros no se pierden en el mapa

// Error con signo: azul = predijo de menos, rojo = predijo de más
const ERRORES = [
  { hasta: -0.2, color: css("--bajo2"), texto: "más de 20 % por debajo" },
  { hasta: -0.1, color: css("--bajo1"), texto: "10 a 20 % por debajo" },
  { hasta: 0.1, color: css("--cerca"), texto: "a menos de 10 %" },
  { hasta: 0.2, color: css("--alto1"), texto: "10 a 20 % por encima" },
  { hasta: Infinity, color: css("--alto2"), texto: "más de 20 % por encima" },
];
const colorError = e => ERRORES.find(r => e <= r.hasta).color;

/** (predicción − precio publicado) / precio publicado */
export const errorRelativo = (prediccion, real) => (prediccion - real) / real;

function mediana(valores) {
  const orden = [...valores].sort((a, b) => a - b);
  const mitad = orden.length >> 1;
  return orden.length % 2 ? orden[mitad] : (orden[mitad - 1] + orden[mitad]) / 2;
}

const muestra = color => `<span class="muestra" style="background:${color}"></span>`;
const aproximada = p => p.coordenadas_exactas ? "" : "<br><i>ubicación aproximada</i>";

/**
 * Crea el mapa.
 * @param {(latlng: {lat: number, lng: number}) => void} alHacerClic clic en cualquier punto del mapa
 */
export function crearMapa(alHacerClic) {
  const mapa = L.map("mapa", {
    renderer: L.canvas({ tolerance: 6 }),  // se acierta aunque el clic o el dedo caiga un poco fuera del punto
    zoomControl: false,
    doubleClickZoom: false,  // cada clic pone el pin
  }).setView([-0.205, -78.415], 13);
  L.control.zoom({ zoomInTitle: "Acercar", zoomOutTitle: "Alejar" }).addTo(mapa);

  const sinMapa = L.DomUtil.create("div", "sin-mapa");
  sinMapa.textContent = "No se pudo cargar el mapa base (¿sin internet?). Los puntos y las predicciones sí funcionan.";
  sinMapa.hidden = true;
  const avisoSinMapa = L.control({ position: "topright" });
  avisoSinMapa.onAdd = () => sinMapa;
  avisoSinMapa.addTo(mapa);

  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; colaboradores de <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  }).on("tileerror", () => { sinMapa.hidden = false; }).on("tileload", () => { sinMapa.hidden = true; }).addTo(mapa);
  mapa.on("click", e => alHacerClic(e.latlng));

  const capas = { predecir: L.layerGroup(), prueba: L.layerGroup() };
  const leyendas = { predecir: null, prueba: null };  // cada una: { titulo, cuerpo }
  const marcas = L.layerGroup().addTo(mapa);  // vecinos del pin o aviso elegido
  let puntosPrueba = [];  // un círculo por grupo de avisos
  let pin = null;
  let capaVisible = "predecir";

  const cajaLeyenda = L.DomUtil.create("div", "leyenda");
  const leyenda = L.control({ position: "bottomright" });
  leyenda.onAdd = () => cajaLeyenda;
  L.DomEvent.disableClickPropagation(cajaLeyenda);  // un clic en la leyenda no es un clic en el mapa
  let leyendaAbierta = innerWidth > 800;  // en el celular taparía buena parte del mapa
  cajaLeyenda.addEventListener("toggle", e => { leyendaAbierta = e.target.open; }, true);
  leyenda.addTo(mapa);

  function refrescar() {
    for (const [nombre, capa] of Object.entries(capas)) {
      if (nombre === capaVisible) capa.addTo(mapa);
      else capa.remove();
    }
    if (capaVisible === "predecir") pin?.addTo(mapa);
    else pin?.remove();
    const actual = leyendas[capaVisible];
    cajaLeyenda.hidden = !actual;
    if (actual) {
      cajaLeyenda.innerHTML =
        `<details ${leyendaAbierta ? "open" : ""}><summary>${actual.titulo}</summary>${actual.cuerpo}</details>`;
    }
  }
  refrescar();

  return {
    /** "predecir" muestra todo el dataset; "prueba" y "ranking", los avisos de prueba. */
    cambiarVista(vista) {
      capaVisible = vista === "predecir" ? "predecir" : "prueba";
      marcas.clearLayers();
      refrescar();
    },

    /** Todas las propiedades, coloreadas por quintil de precio. */
    ponerPropiedades(props) {
      const precios = props.map(p => p.precio_usd).sort((a, b) => a - b);
      const cortes = [0.2, 0.4, 0.6, 0.8].map(q => precios[Math.floor(q * (precios.length - 1))]);
      const quintil = v => cortes.filter(c => v > c).length;
      for (const p of props) {
        L.circleMarker([p.latitud, p.longitud], {
          ...BORDE, radius: 5, fillColor: QUINTILES[quintil(p.precio_usd)], fillOpacity: 0.95,
        }).bindTooltip(
          `<b>${usd(p.precio_usd)}</b> · ${nombrePropiedad(p)}<br>${resumenPropiedad(p)}${aproximada(p)}`,
          { direction: "top", offset: [0, -4] },
        ).addTo(capas.predecir);
      }
      const textos = [`hasta ${usdCorto(cortes[0])}`,
        ...cortes.slice(1).map((c, i) => `${usdCorto(cortes[i])} a ${usdCorto(c)}`), `más de ${usdCorto(cortes[3])}`];
      leyendas.predecir = {
        titulo: "Precio de oferta",
        cuerpo: QUINTILES.map((c, i) => `<div>${muestra(c)}${textos[i]}</div>`).join("") +
          `<div><span class="muestra aro"></span>avisos más cercanos al pin</div>` +
          `<div class="pie">${num(props.length)} propiedades</div>`,
      };
      refrescar();
    },

    /**
     * Los avisos de prueba: un círculo por punto, más grande si hay varios avisos en él.
     * @param {{lat: number, lon: number, indices: number[]}[]} grupos
     * @param {(indice: number) => void} alElegir recibe el primer aviso del punto
     */
    ponerPrueba(grupos, alElegir) {
      puntosPrueba = grupos.map(g => L.circleMarker([g.lat, g.lon], {
        ...BORDE, radius: 6 + 1.5 * Math.log2(g.indices.length), fillOpacity: 0.95, bubblingMouseEvents: false,
      }).bindTooltip("", { direction: "top", offset: [0, -4] })
        .on("click", () => alElegir(g.indices[0])).addTo(capas.prueba));
    },

    /** Colorea cada punto según el error de un modelo; si tiene varios avisos, según el error mediano. */
    colorearPrueba(grupos, avisos, indiceModelo, nombreModelo) {
      grupos.forEach((g, i) => {
        const error = mediana(g.indices.map(j => errorRelativo(avisos[j].predicciones[indiceModelo], avisos[j].precio_usd)));
        const a = avisos[g.indices[0]];
        puntosPrueba[i].setStyle({ fillColor: colorError(error) });
        puntosPrueba[i].setTooltipContent(g.indices.length > 1
          ? `<b>${g.indices.length} avisos en este punto</b><br>${nombreModelo}: error mediano ${pctConSigno(error)}`
          : `<b>Publicado en ${usd(a.precio_usd)}</b> · ${nombrePropiedad(a)}<br>${nombreModelo}: ${pctConSigno(error)}${aproximada(a)}`);
      });
      const total = grupos.reduce((n, g) => n + g.indices.length, 0);
      leyendas.prueba = {
        titulo: `${nombreModelo}: predicción frente al precio publicado`,
        cuerpo: ERRORES.map(r => `<div>${muestra(r.color)}${r.texto}</div>`).join("") +
          `<div class="pie">${num(total)} avisos en ${num(grupos.length)} puntos. Los más grandes tienen varios avisos y el
           color de su error mediano.</div>`,
      };
      refrescar();
    },

    /** Marca el punto de un grupo de avisos (o ninguno) y lo trae a la vista si quedó fuera. */
    marcarPrueba(indiceGrupo) {
      marcas.clearLayers();
      const punto = puntosPrueba[indiceGrupo];
      if (!punto) return;
      const lugar = punto.getLatLng();
      L.circleMarker(lugar, { radius: punto.getRadius() + 5, weight: 3, color: TINTA, fill: false, interactive: false }).addTo(marcas);
      if (!mapa.getBounds().pad(-0.1).contains(lugar)) mapa.panTo(lugar);
    },

    /** Crea el pin o lo mueve. */
    ponerPin(latlng, alMover) {
      if (pin) {
        pin.setLatLng(latlng);
        return;
      }
      const icono = L.divIcon({ className: "", iconSize: [22, 22], iconAnchor: [11, 11], html: '<div class="pin"></div>' });
      pin = L.marker(latlng, { draggable: true, icon: icono, zIndexOffset: 1000, title: "Propiedad nueva" }).addTo(mapa);
      pin.on("dragend", () => alMover(pin.getLatLng()));
    },

    marcarVecinos(vecinos) {
      marcas.clearLayers();
      for (const v of vecinos) {
        L.circleMarker([v.latitud, v.longitud],
          { radius: 9, weight: 3, color: ACENTO, fill: false, interactive: false }).addTo(marcas);
      }
    },

    centro: () => mapa.getCenter(),
    posicionPin: () => pin?.getLatLng() ?? null,
  };
}
