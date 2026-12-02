"""Lectura del progreso v1 (solo lectura) y checkpoint propio de v2."""

# Prompt IA (Claude Code), modificaciones de este archivo:
#   "We are gonna run it in 4 separate machines" (un archivo de progreso por parte)
from __future__ import annotations

import json
from dataclasses import asdict, fields
from pathlib import Path

from scrapers.fichas.domain.casa import CasaListado
from scrapers.fichas.domain.detalle_ficha import DetalleFicha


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


class RepositorioDepartamentos:
    """Lee los departamentos desde el progreso de scrapers/listado_departamentos.py. Nunca lo modifica."""

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta

    def listar(self) -> list[CasaListado]:
        data = json.loads(self.ruta.read_text(encoding="utf-8"))
        avisos = []
        for d in data.get("datos", {}).values():
            avisos.append(CasaListado(
                id=str(d["id"]), url=d["url"], tipo_inmueble="Departamento",
                zona_busqueda=d.get("zona_busqueda", ""), operacion=d.get("operacion", "venta"),
                precio_usd=d.get("precio_usd"),
                area_total_m2=d.get("area_total_m2"),
                area_construida_m2=d.get("area_construida_m2") or d.get("area_cubierta_m2"),
                habitaciones=d.get("habitaciones"), banos=d.get("banos"), parqueaderos=d.get("parqueaderos"),
                antiguedad_anios=d.get("antiguedad_anios"),
                latitud=d.get("latitud"), longitud=d.get("longitud"),
                fecha_scraping=d.get("fecha_scraping", ""),
            ))
        return avisos


class RepositorioAvisos:
    """Une varios repositorios de listado; ignora los que aún no tienen archivo."""

    def __init__(self, *repos) -> None:
        self.repos = repos

    def listar(self) -> list[CasaListado]:
        avisos = []
        for repo in self.repos:
            if repo.ruta.exists():
                avisos.extend(repo.listar())
        return avisos


class RepositorioDetallesJson:
    """Checkpoint de fichas visitadas: id -> {detalle, fecha}. Se guarda tras cada ficha.

    Cuando el trabajo se reparte entre varias máquinas (`--parte`), cada una escribe su
    propio archivo (`fichas_progreso_parte2de4.json`) y lee también los de las demás que
    estén en la misma carpeta: así nada se visita dos veces y la exportación las une todas.
    """

    def __init__(self, ruta: Path, leer_tambien: list[Path] | None = None) -> None:
        self.ruta = ruta
        self._datos: dict[str, dict] = {}
        self._otros: dict[str, dict] = {}
        if ruta.exists():
            self._datos = json.loads(ruta.read_text(encoding="utf-8")).get("detalles", {})
        for otra in leer_tambien or []:
            if otra != ruta and otra.exists():
                self._otros.update(json.loads(otra.read_text(encoding="utf-8")).get("detalles", {}))

    @classmethod
    def con_partes(cls, base: Path, propia: Path | None = None) -> "RepositorioDetallesJson":
        """Escribe en `propia` (o en `base`) y lee `base` más todas sus partes."""
        hermanas = [base, *sorted(base.parent.glob(f"{base.stem}_parte*.json"))]
        return cls(propia or base, leer_tambien=hermanas)

    def _todos(self) -> dict[str, dict]:
        return {**self._otros, **self._datos}

    def obtenidos(self) -> dict[str, tuple[DetalleFicha, str]]:
        nombres = {f.name for f in fields(DetalleFicha)}
        return {
            k: (DetalleFicha(**{c: v for c, v in d["detalle"].items() if c in nombres}), d.get("fecha", ""))
            for k, d in self._todos().items()
        }

    def registrar(self, id_aviso: str, detalle: DetalleFicha, fecha: str, url_final: str = "") -> None:
        anterior = self._todos().get(id_aviso, {})
        # al re-parsear desde caché no hay navegación: se conserva la URL final original
        self._datos[id_aviso] = {"detalle": asdict(detalle), "fecha": fecha,
                                 "url_final": url_final or anterior.get("url_final", "")}

    def url_final(self, id_aviso: str) -> str:
        return self._todos().get(id_aviso, {}).get("url_final", "")

    def guardar(self) -> None:
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps({"detalles": self._datos}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.ruta)  # atómico
