"""Configuración leída de variables de entorno (opcionalmente desde scrapers/fichas/.env)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PAQUETE_DIR = Path(__file__).resolve().parent
PROYECTO_DIR = PAQUETE_DIR.parents[1]
DATA_DIR = PROYECTO_DIR / "data"
# Fuera de OneDrive a propósito: el caché de HTML y el perfil del navegador son miles de
# archivos que saturan la sincronización y pueden bloquear escrituras del scraper.
CACHE_BASE_DEFAULT = Path.home() / "scraping_cache" / "plusvalia_casas"


@dataclass(frozen=True)
class Config:
    """Rutas del scraper de fichas."""

    listado_casas: Path  # entrada: progreso de scrapers/listado_casas.py (solo lectura)
    listado_departamentos: Path  # entrada: progreso de scrapers/listado_departamentos.py (solo lectura)
    detalles_json: Path  # checkpoint de fichas visitadas (casas y departamentos)
    html_cache_dir: Path
    perfil_base_dir: Path  # se agrega el navegador: perfil_chrome / perfil_firefox
    salida_csv: Path

    def perfil_navegador(self, navegador: str) -> Path:
        return self.perfil_base_dir / f"perfil_{navegador}"

    @classmethod
    def desde_entorno(cls) -> "Config":
        """Construye la configuración; cada ruta tiene un default razonable."""
        load_dotenv(PAQUETE_DIR / ".env")

        def ruta(var: str, default: Path) -> Path:
            p = Path(os.environ.get(var) or default).expanduser()
            return p if p.is_absolute() else PROYECTO_DIR / p

        return cls(
            listado_casas=ruta("LISTADO_CASAS_PATH", DATA_DIR / "raw" / "casas_listado_progreso.json"),
            listado_departamentos=ruta("LISTADO_DEPARTAMENTOS_PATH",
                                       DATA_DIR / "raw" / "departamentos_listado_progreso.json"),
            detalles_json=ruta("DETALLES_JSON_PATH", DATA_DIR / "raw" / "fichas_progreso.json"),
            html_cache_dir=ruta("HTML_CACHE_DIR", CACHE_BASE_DEFAULT / "html"),
            perfil_base_dir=ruta("PERFIL_NAVEGADOR_DIR", CACHE_BASE_DEFAULT),
            salida_csv=ruta("SALIDA_CSV_PATH", DATA_DIR / "interim" / "fichas.csv"),
        )
