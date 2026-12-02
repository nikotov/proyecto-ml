"""Puertos (interfaces) que el caso de uso necesita; la infraestructura los implementa.

Así la lógica de enriquecimiento no sabe si el HTML viene de Chrome, del caché
en disco o de un test con archivos fijos.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from scrapers.fichas.domain.casa import CasaListado
from scrapers.fichas.domain.detalle_ficha import DetalleFicha


@dataclass
class PaginaObtenida:
    """Resultado de pedir una URL."""

    status: int | None
    html: str
    url_final: str  # tras redirecciones; sirve para detectar avisos dados de baja


class FuentePaginas(Protocol):
    """Descarga páginas respetando el ritmo anti-bloqueo."""

    def obtener(self, url: str) -> PaginaObtenida: ...


class CacheHtml(Protocol):
    """Guarda el HTML crudo para poder re-parsear sin volver al sitio."""

    def existe(self, id_aviso: str) -> bool: ...

    def guardar(self, id_aviso: str, html: str) -> tuple[int, int]:
        """Devuelve (bytes sin comprimir, bytes en disco)."""
        ...

    def cargar(self, id_aviso: str) -> str: ...

    def ids(self) -> list[str]: ...


class ParserFicha(Protocol):
    """Convierte el HTML de una ficha en datos de dominio."""

    def parsear(self, html: str, id_aviso: str, url_final: str = "") -> DetalleFicha: ...


class RepositorioCasas(Protocol):
    """Lee las casas del listado (v1)."""

    def listar(self) -> list[CasaListado]: ...


class RepositorioDetalles(Protocol):
    """Persiste los detalles ya obtenidos (checkpoint para reanudar)."""

    def obtenidos(self) -> dict[str, tuple[DetalleFicha, str]]:
        """id -> (detalle, fecha ISO de la visita)."""
        ...

    def registrar(self, id_aviso: str, detalle: DetalleFicha, fecha: str, url_final: str = "") -> None: ...

    def url_final(self, id_aviso: str) -> str: ...

    def guardar(self) -> None: ...
