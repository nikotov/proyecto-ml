"""Lectura del progreso v1 (solo lectura) y checkpoint propio de v2."""
from __future__ import annotations

import json
from dataclasses import asdict, fields
from pathlib import Path

from scraper_v2.domain.casa import CasaListado
from scraper_v2.domain.detalle_ficha import DetalleFicha


class RepositorioCasasV1:
    """Lee las casas del listado desde `progreso_scraper.json` de v1. Nunca lo modifica."""

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta

    def listar(self) -> list[CasaListado]:
        """Devuelve las casas de venta del listado v1.

        Raises:
            FileNotFoundError: si no existe el progreso de v1.
        """
        data = json.loads(self.ruta.read_text(encoding="utf-8"))
        return [CasaListado.desde_dict(v) for v in data.get("casas", {}).values()]


class RepositorioDetallesJson:
    """Checkpoint de fichas visitadas: id -> {detalle, fecha}. Se guarda tras cada ficha."""

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta
        self._datos: dict[str, dict] = {}
        if ruta.exists():
            self._datos = json.loads(ruta.read_text(encoding="utf-8")).get("detalles", {})

    def obtenidos(self) -> dict[str, tuple[DetalleFicha, str]]:
        nombres = {f.name for f in fields(DetalleFicha)}
        return {
            k: (DetalleFicha(**{c: v for c, v in d["detalle"].items() if c in nombres}), d.get("fecha", ""))
            for k, d in self._datos.items()
        }

    def registrar(self, id_aviso: str, detalle: DetalleFicha, fecha: str, url_final: str = "") -> None:
        anterior = self._datos.get(id_aviso, {})
        # al re-parsear desde caché no hay navegación: se conserva la URL final original
        self._datos[id_aviso] = {"detalle": asdict(detalle), "fecha": fecha,
                                 "url_final": url_final or anterior.get("url_final", "")}

    def url_final(self, id_aviso: str) -> str:
        return self._datos.get(id_aviso, {}).get("url_final", "")

    def guardar(self) -> None:
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps({"detalles": self._datos}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.ruta)  # atómico
