#!/usr/bin/env bash
# Rebuilds the database as it was at a given moment, next to the live one.
# Usage: pg-pitr-restore "2026-12-26 14:59:00+03" | pg-pitr-restore --stop
set -Eeuo pipefail
umask 077

pitr=/var/backups/homelab-pg/pitr
bin=/usr/lib/postgresql/16/bin
port=5599

as_postgres() { (cd / && runuser -u postgres -- "$@"); }
stop_recovered() {
  if [[ -f /var/lib/homelab-pitr/data/postmaster.pid ]]; then
    as_postgres "${bin}/pg_ctl" -D /var/lib/homelab-pitr/data stop -m fast > /dev/null || true
  fi
  find /var/lib/homelab-pitr -mindepth 1 -delete
}

case "${1:-}" in
  "")
    echo 'Usage: pg-pitr-restore "2026-12-26 14:59:00+03" | --stop' >&2
    exit 2
    ;;
  --stop)
    stop_recovered
    echo "The recovered database is removed"
    exit 0
    ;;
esac
target="$(date -u -d "$1" '+%Y-%m-%d %H:%M:%S.%6N+00')"
target_epoch="$(date -d "$1" +%s)"

newest="$(find "${pitr}/wal" -name '*.gz' -printf '%T@\n' | sort -n | tail -n 1 | cut -d . -f 1)"
if (( ${newest:-0} <= target_epoch )); then
  echo "Changes up to ${target} are not archived yet, try again in two minutes" >&2
  exit 1
fi

# The newest base backup that was finished before the target.
base=""
for candidate in "${pitr}"/base/base-*; do
  [[ -f "${candidate}/SHA256SUMS" ]] || continue
  if (( $(stat -c %Y "${candidate}/SHA256SUMS") < target_epoch )); then
    base="${candidate}"
  fi
done
if [[ -z "${base}" ]]; then
  echo "No base backup is older than ${target}" >&2
  exit 1
fi
stamp="$(basename "${base}")"
stamp="${stamp#base-}"
base_epoch="$(date -u -d "${stamp:0:8} ${stamp:9:2}:${stamp:11:2}:${stamp:13:2}" +%s)"

stop_recovered
start="$(date +%s.%N)"
echo "Base backup: $(basename "${base}")"
(cd "${base}" && sha256sum --check --quiet SHA256SUMS)
mkdir /var/lib/homelab-pitr/data /var/lib/homelab-pitr/wal
tar --extract --gzip --file="${base}/base.tar.gz" --directory=/var/lib/homelab-pitr/data
find "${pitr}/wal" -name '*.gz' -newermt "@$((base_epoch - 60))" \
  -exec cp --preserve=timestamps -t /var/lib/homelab-pitr/wal {} +

cat > /var/lib/homelab-pitr/data/postgresql.conf <<CONFIG
port = ${port}
listen_addresses = ''
unix_socket_directories = '/var/lib/homelab-pitr'
hba_file = '/var/lib/homelab-pitr/data/pg_hba.conf'
shared_buffers = 64MB
restore_command = 'gzip --decompress --stdout /var/lib/homelab-pitr/wal/%f.gz > "%p"'
recovery_target_time = '${target}'
recovery_target_action = 'promote'
CONFIG
echo "local all postgres peer" > /var/lib/homelab-pitr/data/pg_hba.conf
touch /var/lib/homelab-pitr/data/recovery.signal
chown -R postgres:postgres /var/lib/homelab-pitr

echo "Replaying changes up to ${target}"
query() { as_postgres psql -h /var/lib/homelab-pitr -p "${port}" -qAtX -v ON_ERROR_STOP=1 "$@"; }
recovered=no
if as_postgres "${bin}/pg_ctl" -D /var/lib/homelab-pitr/data \
  -l /var/lib/homelab-pitr/server.log -t 600 -w start > /dev/null; then
  for _ in $(seq 600); do
    if [[ "$(query -c 'SELECT pg_is_in_recovery()' 2> /dev/null)" == f ]]; then
      recovered=yes
      break
    fi
    sleep 1
  done
fi
if [[ "${recovered}" != yes ]]; then
  echo "Recovery failed:" >&2
  tail -n 5 /var/lib/homelab-pitr/server.log >&2
  exit 1
fi
seconds="$(awk -v a="${start}" -v b="$(date +%s.%N)" 'BEGIN { printf "%.1f", b - a }')"

echo "Rows at that moment:"
query -d homelab < /usr/local/share/homelab-row-counts.sql
echo "RECOVERED in ${seconds} seconds"
echo "Connect: sudo -u postgres psql -h /var/lib/homelab-pitr -p ${port} homelab"
