"""Caso de uso: completar los avisos del listado (casas y departamentos) con los datos de su ficha."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime

from scrapers.fichas.domain.casa import CasaListado, fusionar
from scrapers.fichas.domain.detalle_ficha import EstadoAviso
from scrapers.fichas.domain.ports import CacheHtml, FuentePaginas, ParserFicha, RepositorioCasas, RepositorioDetalles


@dataclass
class ResumenEjecucion:
    """Métricas de una corrida, para decidir si seguir (p. ej. tamaño proyectado del caché)."""

    pendientes_al_inicio: int = 0
    visitadas: int = 0
    no_disponibles: int = 0
    bytes_crudos: list[int] = field(default_factory=list)
    bytes_disco: list[int] = field(default_factory=list)

    def proyeccion_mb(self, total_fichas: int) -> tuple[float, float]:
        """(MB sin comprimir, MB comprimidos) proyectados para `total_fichas`."""
        if not self.bytes_disco:
            return 0.0, 0.0
        prom_crudo = sum(self.bytes_crudos) / len(self.bytes_crudos)
        prom_disco = sum(self.bytes_disco) / len(self.bytes_disco)
        return prom_crudo * total_fichas / 1e6, prom_disco * total_fichas / 1e6


class EnriquecerCasasConFicha:
    """Visita la ficha de cada casa pendiente, guarda su HTML y extrae los campos nuevos.

    Reanudable: lo ya visitado queda en el repositorio de detalles y no se vuelve a pedir.
    """

    def __init__(self, casas: RepositorioCasas, detalles: RepositorioDetalles, cache: CacheHtml,
                 parser: ParserFicha, fuente: FuentePaginas | None = None) -> None:
        self.casas, self.detalles, self.cache, self.parser, self.fuente = casas, detalles, cache, parser, fuente
        self.resumen = ResumenEjecucion()

    def pendientes(self, tipo: str | None = None, parte: tuple[int, int] | None = None) -> list[CasaListado]:
        """Avisos en venta con URL que aún no tienen ficha registrada.

        Args:
            tipo: "Casa" o "Departamento" para limitar; None = todos.
            parte: (n, total) para repartir el trabajo entre máquinas: cada aviso cae
                siempre en la misma parte según su id, así ninguna repite el de otra.
        """
        hechos = self.detalles.obtenidos()
        return [c for c in self.casas.listar()
                if c.url and c.id and c.operacion == "venta" and c.id not in hechos
                and (tipo is None or c.tipo_inmueble == tipo)
                and (parte is None or int(c.id) % parte[1] == parte[0] - 1)]

    def ejecutar(self, limite: int | None = None, semilla: int | None = None,
                 tipo: str | None = None, parte: tuple[int, int] | None = None) -> ResumenEjecucion:
        """Visita fichas pendientes en orden aleatorio.

        Las excepciones de bloqueo/límite de la infraestructura se propagan; lo visitado
        hasta ese momento ya quedó guardado.

        Args:
            limite: Máximo de fichas a visitar en esta corrida (None = todas).
            semilla: Semilla del orden aleatorio (para reproducir una prueba).

        Returns:
            Resumen de la corrida.
        """
        if self.fuente is None:
            raise ValueError("Se necesita una FuentePaginas para visitar fichas.")
        pendientes = self.pendientes(tipo, parte)
        # orden aleatorio: un recorrido secuencial fijo es fácil de detectar como bot
        random.Random(semilla).shuffle(pendientes)
        self.resumen.pendientes_al_inicio = len(pendientes)
        if limite is not None:
            pendientes = pendientes[:limite]
        for i, casa in enumerate(pendientes, 1):
            pagina = self.fuente.obtener(casa.url)
            crudo, disco = self.cache.guardar(casa.id, pagina.html)
            detalle = self.parser.parsear(pagina.html, casa.id, pagina.url_final)
            self.detalles.registrar(casa.id, detalle, datetime.now().isoformat(timespec="seconds"),
                                    pagina.url_final)
            self.detalles.guardar()  # checkpoint por ficha: el archivo es chico y un corte no pierde nada
            self.resumen.visitadas += 1
            self.resumen.bytes_crudos.append(crudo)
            self.resumen.bytes_disco.append(disco)
            if detalle.estado_aviso == EstadoAviso.NO_DISPONIBLE:
                self.resumen.no_disponibles += 1
            print(f"  {i}/{len(pendientes)} {casa.tipo_inmueble} id={casa.id} [{detalle.estado_aviso}] "
                  f"construida={detalle.area_construida_m2} terreno={detalle.area_terreno_m2} "
                  f"lat={detalle.latitud} lon={detalle.longitud} antig={detalle.antiguedad_anios} "
                  f"html={crudo / 1e3:.0f}KB→{disco / 1e3:.0f}KB")
        return self.resumen

    def reparsear_desde_cache(self) -> int:
        """Vuelve a parsear todo el HTML guardado sin tocar el sitio (tras mejorar el parser).

        Returns:
            Cantidad de fichas re-parseadas.
        """
        previos = self.detalles.obtenidos()
        ids = self.cache.ids()
        for id_aviso in ids:
            detalle = self.parser.parsear(self.cache.cargar(id_aviso), id_aviso, self.detalles.url_final(id_aviso))
            fecha = previos[id_aviso][1] if id_aviso in previos else ""
            self.detalles.registrar(id_aviso, detalle, fecha)
        self.detalles.guardar()
        return len(ids)

    def filas_dataset(self, solo_con_ficha: bool = False) -> list[dict]:
        """Fusiona listado + ficha para exportar.

        Args:
            solo_con_ficha: Si True, incluye solo casas cuya ficha ya se visitó.

        Returns:
            Filas listas para el CSV.
        """
        detalles = self.detalles.obtenidos()
        filas = []
        for casa in self.casas.listar():
            par = detalles.get(casa.id)
            if solo_con_ficha and par is None:
                continue
            filas.append(fusionar(casa, par[0] if par else None, par[1] if par else ""))
        return filas
