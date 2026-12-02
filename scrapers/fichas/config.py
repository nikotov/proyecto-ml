"""Configuración leída de variables de entorno (opcionalmente desde scraper_v2/.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PAQUETE_DIR = Path(__file__).resolve().parent
PROYECTO_DIR = PAQUETE_DIR.parent
# Fuera de OneDrive a propósito: el caché de HTML y el perfil de Chrome son miles de
# archivos que saturan la sincronización y pueden bloquear escrituras del scraper.
CACHE_BASE_DEFAULT = Path.home() / "scraping_cache" / "plusvalia_casas"


@dataclass(frozen=True)
class Config:
    """Rutas del scraper v2."""

    progreso_v1: Path  # entrada: listado de v1 (solo lectura)
    detalles_json: Path  # checkpoint de fichas visitadas
    html_cache_dir: Path
    perfil_navegador_dir: Path
    salida_csv: Path

    @classmethod
    def desde_entorno(cls) -> "Config":
        """Construye la configuración; cada ruta tiene un default razonable."""
        load_dotenv(PAQUETE_DIR / ".env")

        def ruta(var: str, default: Path) -> Path:
            return Path(os.environ.get(var) or default).expanduser()

        return cls(
            progreso_v1=ruta("PROGRESO_V1_PATH", PROYECTO_DIR / "progreso_scraper.json"),
            detalles_json=ruta("DETALLES_JSON_PATH", PAQUETE_DIR / "data" / "detalles_fichas.json"),
            html_cache_dir=ruta("HTML_CACHE_DIR", CACHE_BASE_DEFAULT / "html"),
            perfil_navegador_dir=ruta("PERFIL_NAVEGADOR_DIR", CACHE_BASE_DEFAULT / "perfil_chrome"),
            salida_csv=ruta("SALIDA_CSV_PATH", PAQUETE_DIR / "data" / "casas_detalle.csv"),
        )
