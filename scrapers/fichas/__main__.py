"""CLI del scraper de fichas (composition root: aquí se conectan los adaptadores con el caso de uso).

Ejemplos (desde la raíz del proyecto):
    python -m scrapers.fichas --limite 5                      # prueba: 5 fichas al azar
    python -m scrapers.fichas --tipo departamentos --limite 5 # prueba solo con departamentos
    python -m scrapers.fichas                                 # todas las pendientes (máx. 500 por corrida)
    python -m scrapers.fichas --reparsear                     # re-parsear el HTML guardado, sin navegador
    python -m scrapers.fichas --solo-exportar                 # regenerar el CSV
    python -m scrapers.fichas --parte 2/4                     # 2.ª de 4 máquinas (cada una hace 1/4)
    python -m scrapers.fichas --parte 2/4 --rapido            # lo mismo, ~3-4x más rápido
"""

# Prompt IA (Claude Code), modificaciones de este archivo:
#   "We are gonna run it in 4 separate machines" (--parte N/TOTAL)
#   "Can we add an option so it is less careful?" (--rapido)
#   "No evadan bloqueos" (sin proxy, código de salida 3 ante un bloqueo)
from __future__ import annotations

import argparse
import sys

from scrapers.fichas.application.enriquecer_casas import EnriquecerCasasConFicha
from scrapers.fichas.config import Config
from scrapers.fichas.infrastructure.persistencia.cache_html_gzip import CacheHtmlGzip
from scrapers.fichas.infrastructure.persistencia.exportador_csv import exportar_csv
from scrapers.fichas.infrastructure.persistencia.repositorios_json import (
    RepositorioAvisos, RepositorioCasasV1, RepositorioDepartamentos, RepositorioDetallesJson,
)
from scrapers.fichas.infrastructure.plusvalia.parser_ficha import ParserFichaPlusvalia

TIPOS = {"todos": None, "casas": "Casa", "departamentos": "Departamento"}


def _parte(texto: str) -> tuple[int, int]:
    try:
        n, total = (int(x) for x in texto.split("/"))
    except ValueError:
        raise argparse.ArgumentTypeError("usa el formato N/TOTAL, p. ej. 2/4")
    if not 1 <= n <= total:
        raise argparse.ArgumentTypeError("N debe estar entre 1 y TOTAL")
    return n, total


def _args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Completa casas y departamentos con los datos de su ficha en Plusvalía")
    p.add_argument("--tipo", choices=list(TIPOS), default="todos", help="Qué avisos visitar (por defecto todos)")
    p.add_argument("--parte", type=_parte, default=None, metavar="N/TOTAL",
                   help="Repartir entre varias máquinas: esta hace la parte N de TOTAL (p. ej. 2/4). "
                        "Guarda en su propio archivo, fichas_progreso_parteNdeTOTAL.json")
    p.add_argument("--limite", type=int, default=None, help="Máximo de fichas a visitar (prueba)")
    p.add_argument("--reparsear", action="store_true", help="Re-parsear el HTML del caché, sin navegador")
    p.add_argument("--solo-exportar", action="store_true", help="Solo regenerar el CSV")
    g = p.add_argument_group("ritmo y navegador")
    g.add_argument("--rapido", action="store_true",
                   help="Pausas más cortas (1-2.5 s; pausa larga de 20-40 s cada 100 fichas) y sin imágenes. "
                        "Como siempre, si el sitio bloquea la corrida se detiene")
    g.add_argument("--delay", nargs=2, type=float, default=None, metavar=("MIN", "MAX"),
                   help="Segundos aleatorios entre fichas (por defecto 3 7; con --rapido 1 2.5)")
    g.add_argument("--pausa-cada", type=int, default=None,
                   help="Pausa larga cada N fichas (por defecto 25; con --rapido 100); 0 = nunca")
    g.add_argument("--max-solicitudes", type=int, default=500)
    g.add_argument("--headless", action="store_true")
    g.add_argument("--navegador", default="firefox", choices=["chrome", "firefox"])
    g.add_argument("--ligero", action="store_true", help="No descargar imágenes ni fuentes")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _args(argv)
    cfg = Config.desde_entorno()
    cache = CacheHtmlGzip(cfg.html_cache_dir)
    propia = None
    if args.parte:
        n, total = args.parte
        propia = cfg.detalles_json.with_name(f"{cfg.detalles_json.stem}_parte{n}de{total}.json")
        print(f"Parte {n} de {total}: progreso en {propia}")
    detalles = RepositorioDetallesJson.con_partes(cfg.detalles_json, propia)
    avisos = RepositorioAvisos(RepositorioCasasV1(cfg.listado_casas), RepositorioDepartamentos(cfg.listado_departamentos))
    caso = EnriquecerCasasConFicha(avisos, detalles, cache, ParserFichaPlusvalia())

    codigo = 0
    if args.reparsear:
        print(f"Re-parseadas {caso.reparsear_desde_cache()} fichas desde {cfg.html_cache_dir}")
    elif not args.solo_exportar:
        codigo = _visitar(caso, cfg, args)

    df = exportar_csv(caso.filas_dataset(solo_con_ficha=True), cfg.salida_csv)
    print(f"\n✔ {len(df)} avisos con ficha en {cfg.salida_csv}: {df.tipo_inmueble.value_counts().to_dict()}")
    return codigo


# Código de salida cuando el sitio bloquea: correr_fichas.sh lo usa para no seguir con otra tanda.
SALIDA_BLOQUEADO = 3


def _visitar(caso: EnriquecerCasasConFicha, cfg: Config, args: argparse.Namespace) -> int:
    # Import diferido: --reparsear y --solo-exportar no necesitan Playwright
    from scrapers.fichas.infrastructure.plusvalia.navegador import (
        Bloqueado, FuentePlusvalia, LimiteAlcanzado, Navegador, Ritmo,
    )

    rapido = args.rapido
    ritmo = Ritmo(delay=tuple(args.delay or ((1.0, 2.5) if rapido else (3.0, 7.0))),
                  pausa_cada=args.pausa_cada if args.pausa_cada is not None else (100 if rapido else 25),
                  pausa_larga=(20.0, 40.0) if rapido else (60.0, 150.0),
                  max_solicitudes=args.max_solicitudes)
    nav = Navegador(cfg.perfil_navegador(args.navegador), headless=args.headless,
                    ligero=args.ligero or rapido, navegador=args.navegador)
    if rapido:
        print("Modo rápido: pausas cortas y sin imágenes.")
    caso.fuente = FuentePlusvalia(nav, ritmo)
    print(f"Caché HTML: {cfg.html_cache_dir}")
    try:
        caso.ejecutar(limite=args.limite, tipo=TIPOS[args.tipo], parte=args.parte)
        print("\n✓ Corrida terminada.")
    except LimiteAlcanzado as e:
        print(f"\n⏸ {e} Progreso guardado. Vuelve a ejecutar para continuar.")
    except Bloqueado as e:
        print(f"\n⛔ El sitio bloqueó o pidió verificación ({e}); se detuvo sin insistir. "
              "Progreso guardado; no se evade el bloqueo, vuelve a ejecutar solo horas después.")
        return SALIDA_BLOQUEADO
    except KeyboardInterrupt:
        print("\nInterrumpido — lo visitado ya está guardado.")
    finally:
        nav.close()
        r = caso.resumen
        if r.visitadas:
            total = r.pendientes_al_inicio
            crudo_mb, disco_mb = r.proyeccion_mb(total)
            print(f"\nVisitadas: {r.visitadas} (no disponibles: {r.no_disponibles})")
            print(f"HTML promedio: {sum(r.bytes_crudos) / r.visitadas / 1e3:.0f} KB crudo → "
                  f"{sum(r.bytes_disco) / r.visitadas / 1e3:.0f} KB gzip")
            print(f"Proyección para {total} fichas: {crudo_mb:.0f} MB crudo → {disco_mb:.0f} MB en disco")
    return 0


if __name__ == "__main__":
    sys.exit(main())
