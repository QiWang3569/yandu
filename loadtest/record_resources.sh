#!/usr/bin/env bash
# Sample CPU, RAM, I/O, and Postgres connection counts during a load test.
#
# Usage:
#   # Docker stress stack mode (default):
#   bash loadtest/record_resources.sh loadtest/results/mixed_resources.csv
#
#   # Local zero-Docker uvicorn PID mode:
#   bash loadtest/record_resources.sh loadtest/results/local_resources.csv --pid <UVICORN_PID>

set -euo pipefail

OUT="${1:-loadtest/results/resources.csv}"
MODE="docker"
TARGET_PID=""

if [[ "${2:-}" == "--pid" && -n "${3:-}" ]]; then
  MODE="pid"
  TARGET_PID="$3"
fi

mkdir -p "$(dirname "$OUT")"

if [[ "$MODE" == "docker" ]]; then
  echo "ts,container,cpu_pct,mem_usage,net_io,block_io,pg_active,pg_total" > "$OUT"
  echo "Recording Docker stress container stats every 2s -> $OUT (Ctrl+C to stop)"
  while true; do
    ts="$(date +%H:%M:%S)"
    pg="$(docker exec yandu-stress-postgres psql -U yandu -d yandu_stress -tAc \
      "SELECT count(*) FILTER (WHERE state='active'), count(*) FROM pg_stat_activity WHERE datname='yandu_stress';" 2>/dev/null | tr '|' ',' || echo "0,0")"
    docker stats --no-stream --format "{{.Name}},{{.CPUPerc}},{{.MemUsage}},{{.NetIO}},{{.BlockIO}}" \
      yandu-stress-app yandu-stress-postgres yandu-stress-caddy yandu-stress-prometheus 2>/dev/null \
      | while IFS= read -r line; do
          echo "${ts},${line},${pg}" >> "$OUT"
        done
    sleep 2
  done
else
  echo "ts,container,cpu_pct,mem_usage,net_io,block_io,pg_active,pg_total" > "$OUT"
  echo "Recording local PID ${TARGET_PID} CPU/RSS every 2s -> $OUT (Ctrl+C to stop)"
  while kill -0 "$TARGET_PID" 2>/dev/null; do
    ts="$(date +%H:%M:%S)"
    stats="$(ps -p "$TARGET_PID" -o %cpu=,rss= | awk '{printf "%.1f%%,%.1fMiB / host", $1, $2/1024}')"
    echo "${ts},local-uvicorn,${stats},0B / 0B,0B / 0B,0,0" >> "$OUT"
    sleep 2
  done
fi
