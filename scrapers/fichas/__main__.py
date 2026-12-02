"""CLI del scraper v2 (composition root: aquí se conectan los adaptadores con el caso de uso).

Ejemplos (desde la raíz del proyecto):
    python -m scraper_v2 --limite 5          # prueba: 5 fichas al azar
    python -m scraper_v2                     # todas las pendientes (máx. 500 por corrida)
    python -m scraper_v2 --reparsear         # re-parsear el HTML guardado, sin navegador
    python -m scraper_v2 --solo-exportar     # regenerar el CSV
"""
from __future__ import annotations

import argparse
import sys

from scraper_v2.application.enriquecer_casas import EnriquecerCasasConFicha
from scraper_v2.config import Config
from scraper_v2.infrastructure.persistencia.cache_html_gzip import CacheHtmlGzip
from scraper_v2.infrastructure.persistencia.exportador_csv import exportar_csv
from scraper_v2.infrastructure.persistencia.repositorios_json import RepositorioCasasV1, RepositorioDetallesJson
from scraper_v2.infrastructure.plusvalia.parser_ficha import ParserFichaPlusvalia


def _args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Completa las casas de v1 con los datos de su ficha en Plusvalía")
    p.add_argument("--limite", type=int, default=None, help="Máximo de fichas a visitar (prueba)")
    p.add_argument("--semilla", type=int, default=None, help="Semilla del orden aleatorio")
    p.add_argument("--reparsear", action="store_true", help="Re-parsear el HTML del caché, sin navegador")
    p.add_argument("--solo-exportar", action="store_true", help="Solo regenerar el CSV")
    g = p.add_argument_group("anti-bloqueo")
    g.add_argument("--delay", nargs=2, type=float, default=[3.0, 7.0], metavar=("MIN", "MAX"))
    g.add_argument("--pausa-cada", type=int, default=25)
    g.add_argument("--max-solicitudes", type=int, default=500)
    g.add_argument("--headless", action="store_true")
    g.add_argument("--navegador", default="chrome", choices=["chrome", "firefox"])
    g.add_argument("--proxy")
    g.add_argument("--ligero", action="store_true", help="No descargar imágenes ni fuentes")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _args(argv)
    cfg = Config.desde_entorno()
    cache = CacheHtmlGzip(cfg.html_cache_dir)
    detalles = RepositorioDetallesJson(cfg.detalles_json)
    caso = EnriquecerCasasConFicha(RepositorioCasasV1(cfg.progreso_v1), detalles, cache, ParserFichaPlusvalia())

    if args.reparsear:
        print(f"Re-parseadas {caso.reparsear_desde_cache()} fichas desde {cfg.html_cache_dir}")
    elif not args.solo_exportar:
        _visitar(caso, cfg, args)

    df = exportar_csv(caso.filas_dataset(solo_con_ficha=True), cfg.salida_csv)
    print(f"\n✔ {len(df)} casas con ficha en {cfg.salida_csv}")
    return 0


def _visitar(caso: EnriquecerCasasConFicha, cfg: Config, args: argparse.Namespace) -> None:
    # Import diferido: --reparsear y --solo-exportar no necesitan Playwright
    from scraper_v2.infrastructure.plusvalia.navegador import (
        Bloqueado, FuentePlusvalia, LimiteAlcanzado, Navegador, Ritmo,
    )

    ritmo = Ritmo(delay=tuple(args.delay), pausa_cada=args.pausa_cada, max_solicitudes=args.max_solicitudes)
    nav = Navegador(cfg.perfil_navegador_dir, headless=args.headless, proxy=args.proxy,
                    ligero=args.ligero, navegador=args.navegador)
    caso.fuente = FuentePlusvalia(nav, ritmo)
    print(f"Caché HTML: {cfg.html_cache_dir}")
    try:
        caso.ejecutar(limite=args.limite, semilla=args.semilla)
        print("\n✓ Corrida terminada.")
    except LimiteAlcanzado as e:
        print(f"\n⏸ {e} Progreso guardado. Vuelve a ejecutar para continuar.")
    except Bloqueado as e:
        print(f"\n⛔ El sitio sigue bloqueando ({e}). Progreso guardado; espera unas horas antes de reintentar.")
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


if __name__ == "__main__":
    sys.exit(main())
