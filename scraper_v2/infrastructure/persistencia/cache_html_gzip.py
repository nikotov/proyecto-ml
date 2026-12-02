"""Caché de HTML crudo comprimido con gzip, un archivo por aviso."""
from __future__ import annotations

import gzip
from pathlib import Path


class CacheHtmlGzip:
    """Implementación de `CacheHtml` en disco.

    Debe vivir fuera de OneDrive: miles de archivos nuevos saturan la sincronización
    y OneDrive puede bloquear un archivo mientras el scraper lo escribe.
    """

    def __init__(self, directorio: Path, nivel: int = 6) -> None:
        self.dir = directorio
        self.nivel = nivel  # 6 = buen balance tamaño/velocidad; 9 casi no comprime más HTML
        self.dir.mkdir(parents=True, exist_ok=True)

    def _ruta(self, id_aviso: str) -> Path:
        return self.dir / f"{id_aviso}.html.gz"

    def existe(self, id_aviso: str) -> bool:
        return self._ruta(id_aviso).exists()

    def guardar(self, id_aviso: str, html: str) -> tuple[int, int]:
        """Escribe el HTML comprimido de forma atómica.

        Returns:
            (bytes sin comprimir, bytes en disco).
        """
        crudo = html.encode("utf-8")
        ruta = self._ruta(id_aviso)
        tmp = ruta.with_suffix(".tmp")
        tmp.write_bytes(gzip.compress(crudo, compresslevel=self.nivel))
        tmp.replace(ruta)  # un corte a mitad nunca deja un .gz corrupto
        return len(crudo), ruta.stat().st_size

    def cargar(self, id_aviso: str) -> str:
        return gzip.decompress(self._ruta(id_aviso).read_bytes()).decode("utf-8")

    def ids(self) -> list[str]:
        return sorted(p.name.removesuffix(".html.gz") for p in self.dir.glob("*.html.gz"))

    def bytes_en_disco(self) -> int:
        return sum(p.stat().st_size for p in self.dir.glob("*.html.gz"))
