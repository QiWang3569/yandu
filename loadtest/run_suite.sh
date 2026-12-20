#!/usr/bin/env bash
# Run S1-S5 single scenarios or the full mixed stepped load test against Docker stress stack.
#
# Usage:
#   bash loadtest/run_suite.sh singles [prefix]   # Runs S1, S2, S3, S4, S5 (~4 min total)
#   bash loadtest/run_suite.sh s4 [prefix]        # Runs S4 alone (50 concurrent reserve race)
#   bash loadtest/run_suite.sh mixed [prefix]     # Runs 5-stage stepped + recovery mixed test (5 min)
#   bash loadtest/run_suite.sh all [prefix]       # Runs singles + mixed

set -euo pipefail

MODE="${1:-all}"
PREFIX="${2:-}"
PFX="${PREFIX:+${PREFIX}_}"
HOST="${STRESS_HOST:-http://127.0.0.1:18080}"
PY=".venv/bin/python"
RES="loadtest/results"
COOLDOWN_SECONDS="${COOLDOWN_SECONDS:-5}"
mkdir -p "$RES"

wait_healthy() {
  for _ in $(seq 1 30); do
    if curl -sf "${HOST}/api/v1/health" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  echo "ERROR: ${HOST}/api/v1/health did not become healthy" >&2
  return 1
}

ensure_app_alive() {
  local state
  state="$(docker inspect -f '{{.State.OOMKilled}} {{.State.Running}}' yandu-stress-app 2>/dev/null || echo 'unknown unknown')"
  echo "[container check] yandu-stress-app OOMKilled/Running = ${state}"
  if [[ "$state" != *"true" ]]; then
    echo "[recovery] Restarting yandu-stress-app..."
    docker start yandu-stress-app >/dev/null
    wait_healthy
  fi
}

run_one() {
  local name="$1"
  local scenario="$2"
  shift 2
  echo ""
  echo "============================================================"
  echo ">>> Running ${name} (STRESS_SCENARIO=${scenario})"
  echo "============================================================"

  ensure_app_alive
  bash loadtest/record_resources.sh "${RES}/${name}_resources.csv" >/dev/null 2>&1 &
  local rec_pid=$!
  trap "kill ${rec_pid} 2>/dev/null || true" RETURN

  set +e
  STRESS_SCENARIO="$scenario" "$PY" -m locust \
    -f loadtest/locustfile.py \
    --host "$HOST" \
    --headless \
    --only-summary \
    --csv "${RES}/${name}" \
    --html "${RES}/${name}.html" \
    "$@"
  local locust_rc=$?
  set -e

  kill "$rec_pid" 2>/dev/null || true
  wait "$rec_pid" 2>/dev/null || true
  trap - RETURN

  echo "[${name}] locust exit code=${locust_rc}"
  ensure_app_alive
  "$PY" loadtest/summarize_report.py \
    --stats "${RES}/${name}_stats.csv" \
    --resources "${RES}/${name}_resources.csv" \
    --out "${RES}/${name}_summary.md"

  if [[ "${COOLDOWN_SECONDS}" -gt 0 ]]; then
    sleep "${COOLDOWN_SECONDS}"
  fi
}

run_s4() {
  wait_healthy
  "$PY" loadtest/seed_loadtest.py --reset-deals
  sleep "${COOLDOWN_SECONDS}"
  run_one "${PFX}s4" s4 -u 50 -r 50 -t 15s
}

run_s3_to_s5() {
  docker restart yandu-stress-app >/dev/null
  wait_healthy

  # S3: Login spike interfering with chat writes + shared-IP 429 check (40 VU, 45s)
  INCLUDE_BAD_PASSWORD=1 run_one "${PFX}s3" s3 -u 40 -r 20 -t 45s
  docker exec yandu-stress-postgres psql -U yandu -d yandu_stress -c "DELETE FROM password_attempts;" >/dev/null

  # S4: 50 concurrent reserve race on a single hot item
  "$PY" loadtest/seed_loadtest.py --reset-deals
  run_one "${PFX}s4" s4 -u 50 -r 50 -t 15s

  # S5: Concurrent 3MB JPEG uploads (15 VU, 45s)
  run_one "${PFX}s5" s5 -u 15 -r 5 -t 45s
}

run_singles() {
  # S1: High-online auto-refresh polling (150 VU, 60s)
  run_one "${PFX}s1" s1 -u 150 -r 15 -t 60s

  # S2: Browse + local keyword search + similar (150 VU, 60s)
  run_one "${PFX}s2" s2 -u 150 -r 15 -t 60s

  run_s3_to_s5
}

run_mixed() {
  docker restart yandu-stress-app >/dev/null
  wait_healthy
  # 5-stage stepped + recovery mixed load: 30 -> 80 -> 150 -> 300 -> 30 VU (60s per stage = 5 min)
  STEPPED=1 STAGE_SECONDS=60 run_one "${PFX}mixed" mixed
}

case "$MODE" in
  singles) run_singles ;;
  s3_to_s5) run_s3_to_s5 ;;
  s4) run_s4 ;;
  mixed) run_mixed ;;
  all) run_singles; run_mixed ;;
  *) echo "Usage: $0 [singles|s3_to_s5|s4|mixed|all]" >&2; exit 2 ;;
esac
