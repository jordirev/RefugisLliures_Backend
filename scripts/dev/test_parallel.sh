#!/usr/bin/env bash
# Passa els tests repartits per apps entre uns quants processos, cadascun amb la seva BD local de proves.
#
#   scripts/dev/test_parallel.sh [-j processos] [arguments de pytest...]      p. ex.: -j 4 -m "not slow"
#
# Les BD es diuen `<TEST_DB_NAME>_p1`, `_p2`… i les prepara `setup_local_postgres.sh`, amb les mateixes variables.
set -euo pipefail
cd "$(dirname "$0")/../.."

jobs=$(nproc)
if [ "${1:-}" = "-j" ]; then jobs="${2:?cal el nombre de processos}"; shift 2; fi
case "${PGHOST:-localhost}" in
  localhost|127.0.0.1|::1|/*) ;;
  *) echo "Només amb un Postgres local (PGHOST=$PGHOST)" >&2; exit 2;;
esac

base="${TEST_DB_NAME:-refugisdb_test}"
for n in $(seq "$jobs"); do
  urls=$(TEST_DB_NAME="${base}_p$n" scripts/dev/setup_local_postgres.sh | grep '^export')
done
eval "$urls"

export DB_BASE="$base" LOGS
LOGS=$(mktemp -d)
trap 'rm -rf "$LOGS"' EXIT

run_group() {
  local apps="$1" log="$LOGS/log$SLOT" code=0; shift
  # shellcheck disable=SC2086
  TEST_DATABASE_NAME="${DB_BASE}_p$SLOT" python -m pytest -q -p no:cacheprovider $apps "$@" > "$log" 2>&1 || code=$?
  if [ "$code" -ne 0 ] && [ "$code" -ne 5 ]; then cat "$log"; touch "$LOGS/failed"; fi
  echo "$apps: $(grep -v '^$' "$log" | tail -1)"
}
export -f run_group

# Dos grups per procés, repartits pel pes del codi de proves: un grup per app gastaria massa temps a arrencar.
find apps \( -name 'test_*.py' -o -name '*_test.py' \) -printf '%s %P\n' \
  | awk '{split($2, path, "/"); size[path[1]] += $1} END {for (app in size) print size[app], "apps/" app}' \
  | sort -rn \
  | awk -v groups=$((jobs * 2)) '{
      least = 1; for (g = 2; g <= groups; g++) if (load[g] + 0 < load[least] + 0) least = g
      load[least] += $1; apps[least] = apps[least] (apps[least] ? " " : "") $2
    } END {for (g = 1; g <= groups; g++) if (apps[g]) print load[g] "\t" apps[g]}' \
  | sort -rn | cut -f2 \
  | xargs -d '\n' -P "$jobs" -I{} --process-slot-var=XSLOT bash -c 'SLOT=$((XSLOT + 1)) run_group "$@"' _ {} "$@"

[ ! -e "$LOGS/failed" ]
