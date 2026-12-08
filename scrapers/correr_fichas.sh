#!/usr/bin/env bash
# Visits every pending detail page (houses and apartments) in batches of 450 with a
# 30-minute pause between batches, then rebuilds data/propiedades_plusvalia.csv.
#
#   scrapers/correr_fichas.sh          # everything, on this machine
#   scrapers/correr_fichas.sh 2/4      # only part 2 of 4 (when splitting across 4 machines)
#   scrapers/correr_fichas.sh 2/4 --rapido   # extra options go to `python -m scrapers.fichas`
#   scrapers/correr_fichas.sh "" --rapido    # everything, fast
#
# Detached, so it survives closing the terminal:
#   setsid nohup scrapers/correr_fichas.sh 2/4 > data/logs/fichas_$(date +%Y%m%d_%H%M).log 2>&1 &
# Prompt IA (Claude Code): "Corre todas las fichas en tandas con pausas y luego consolida";
# "repartir entre 4 máquinas" (parte como primer argumento); "no evadan bloqueos"
# (si el scraper sale con código 3, no se lanza otra tanda).
cd "$(dirname "$0")/.." || exit 1
mkdir -p data/logs
PARTE="${1:-}"
shift || true
OPC=("$@")
[ -n "$PARTE" ] && OPC+=(--parte "$PARTE")

pendientes() {
  .venv/bin/python - "$PARTE" <<'EOF'
import sys
from scrapers.fichas.config import Config
from scrapers.fichas.infrastructure.persistencia.repositorios_json import *
from scrapers.fichas.application.enriquecer_casas import EnriquecerCasasConFicha
c = Config.desde_entorno()
parte = tuple(int(x) for x in sys.argv[1].split("/")) if sys.argv[1] else None
avisos = RepositorioAvisos(RepositorioCasasV1(c.listado_casas), RepositorioDepartamentos(c.listado_departamentos))
print(len(EnriquecerCasasConFicha(avisos, RepositorioDetallesJson.con_partes(c.detalles_json), None, None).pendientes(parte=parte)))
EOF
}

for tanda in 1 2 3 4 5; do
  n=$(pendientes); echo "=== $(date '+%F %T') tanda $tanda: $n pendientes ${PARTE:+(parte $PARTE)}"
  [ "$n" -eq 0 ] && break
  .venv/bin/python -u -m scrapers.fichas "${OPC[@]}" --max-solicitudes 450
  if [ $? -eq 3 ]; then  # the site blocked or asked for verification: stop, never retry
    echo "=== $(date '+%F %T') bloqueado: se detiene sin insistir"; break
  fi
  [ "$(pendientes)" -eq 0 ] && break
  echo "=== $(date '+%F %T') pausa de 30 min"; sleep 1800
done
echo "=== $(date '+%F %T') consolidando"
.venv/bin/python -m procesamiento.consolidar_datos
echo "=== $(date '+%F %T') FIN"
