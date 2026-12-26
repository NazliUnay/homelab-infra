#!/usr/bin/env bash
# Drops a table on purpose, finds the moment in the WAL, recovers the table and
# puts it back. Uses its own table, so the sample data is not touched.
# Usage: scripts/recovery-experiment.sh [repeats]
set -Eeuo pipefail

repeats="${1:-3}"
results="docs/experiments/recovery.csv"
table="recovery_experiment"
expected=10000

remote() {
  local host="$1"
  shift
  ssh -i "${HOME}/.ssh/homelab" -o BatchMode=yes -o ConnectTimeout=5 "vagrant@${host}" "$@"
}
on_app() { remote 192.168.56.12 "$@"; }
on_mon() { remote 192.168.56.13 "$@"; }
live() { on_app "cd / && sudo -u postgres psql -qAtX -v ON_ERROR_STOP=1 -d homelab"; }

# Seconds of changes that would be lost if app-01 disappeared right now.
exposure() {
  on_mon "echo \$(( \$(date +%s) - \$(awk '/^homelab_wal_newest/ { print \$2 }' /var/lib/prometheus/node-exporter/homelab_wal.prom) ))" < /dev/null
}

clean_up() {
  live <<< "DROP TABLE IF EXISTS ${table};" 2> /dev/null || true
  on_mon "sudo pg-pitr-restore --stop" < /dev/null > /dev/null 2>&1 || true
}
trap clean_up EXIT

measure() {
  local run="$1" before exposed dropped="" start archived output restored rows total deadline
  live <<SQL
DROP TABLE IF EXISTS ${table};
CREATE TABLE ${table} AS SELECT n AS id, now() AS created_at FROM generate_series(1, ${expected}) AS n;
SQL
  sleep 3
  before="$(live <<< "SELECT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS') || '+00';")"
  exposed="$(exposure)"
  sleep 2

  start="$(date +%s)"
  live <<< "DROP TABLE ${table};"

  deadline=$((start + 300))
  until [[ -n "${dropped}" ]]; do
    if (( $(date +%s) > deadline )); then
      echo "The drop did not reach the archive within five minutes" >&2
      return 1
    fi
    sleep 5
    dropped="$(on_mon "sudo pg-find-drops '${before}'" < /dev/null | tail -n 1 | cut -d ' ' -f 1,2)"
  done
  archived="$(( $(date +%s) - start ))"

  # Half a second before the drop. Rows were written at least five seconds earlier.
  # The archive may need to grow a little further before the restore accepts it.
  until output="$(on_mon "sudo pg-pitr-restore \"\$(date -u -d '${dropped} 0.5 seconds ago' '+%F %T.%6N+00')\"" < /dev/null 2>&1)"; do
    if (( $(date +%s) > deadline )); then
      echo "${output}" >&2
      return 1
    fi
    sleep 5
  done
  restored="$(sed -nE 's/^RECOVERED in ([0-9.]+) seconds$/\1/p' <<< "${output}")"

  on_mon "cd / && sudo -u postgres pg_dump -h /var/lib/homelab-pitr -p 5599 -t ${table} homelab" < /dev/null \
    | on_app "cd / && sudo -u postgres psql -qX -v ON_ERROR_STOP=1 --single-transaction -d homelab" > /dev/null
  rows="$(live <<< "SELECT count(*) FROM ${table};")"
  total="$(( $(date +%s) - start ))"

  echo "$(date +%Y-%m-%dT%H:%M:%S),${run},${expected},${rows},${exposed},${archived},${restored},${total}" >> "${results}"
  echo "  #${run}: ${rows}/${expected} rows, at risk ${exposed} s, archived after ${archived} s, restored in ${restored} s, total ${total} s"
  if [[ "${rows}" != "${expected}" ]]; then
    echo "Rows are missing" >&2
    return 1
  fi
}

mkdir -p docs/experiments
[[ -f "${results}" ]] || echo "time,run,expected_rows,recovered_rows,at_risk_s,archived_s,restore_s,total_s" > "${results}"
for run in $(seq "${repeats}"); do
  measure "${run}"
done
echo "Results: ${results}"
