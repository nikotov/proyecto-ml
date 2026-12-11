// Formato de números en español (Ecuador): $312.000, 12,1 %.
const ENTERO = new Intl.NumberFormat("es-EC", { maximumFractionDigits: 0 });
const DECIMAL = new Intl.NumberFormat("es-EC", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

/** 312000 -> "$312.000" */
export const usd = v => v == null ? "—" : "$" + ENTERO.format(v);

/** Una predicción no es exacta al dólar: se redondea al millar. 312345 -> "$312.000" */
export const usdMillar = v => usd(Math.round(v / 1000) * 1000);

/** 312000 -> "$312k"; 1250000 -> "$1,25M" */
export const usdCorto = v => v >= 999_500
  ? `$${(v / 1e6).toLocaleString("es-EC", { maximumFractionDigits: 2 })}M`
  : `$${ENTERO.format(v / 1e3)}k`;

/** 12.13 -> "12,1 %", con un espacio que no se parte entre dos líneas */
export const pct = v => `${DECIMAL.format(v)}\u00a0%`;

/** 0.123 -> "+12 %"; -0.04 -> "−4 %" */
export function pctConSigno(v) {
  const n = Math.round(v * 100);
  return `${n > 0 ? "+" : n < 0 ? "−" : ""}${ENTERO.format(Math.abs(n))}\u00a0%`;
}

export const num = v => v == null ? "—" : ENTERO.format(v);

/** "Casa en Cumbayá": identifica a una propiedad sin mostrar su título ni dirección. */
export const nombrePropiedad = p => `${p.tipo_inmueble} en ${p.zona}`;

/** Resumen de una propiedad en una línea; omite lo que no se sabe. */
export function resumenPropiedad(p) {
  return [
    p.area_total_m2 != null && `${p.tipo_inmueble === "Casa" ? "terreno" : "total"} ${num(p.area_total_m2)} m²`,
    p.area_construida_m2 != null && `construida ${num(p.area_construida_m2)} m²`,
    p.habitaciones != null && `${num(p.habitaciones)} hab.`,
    p.banos != null && `${num(p.banos)} ${p.banos === 1 ? "baño" : "baños"}`,
  ].filter(Boolean).join(" · ");
}
