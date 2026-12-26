#!/usr/bin/env bash
# Copies new WAL files and base backups from app-01 and records how fresh they are.
set -Eeuo pipefail
umask 027

pitr=/var/backups/homelab-pg/pitr
metrics=/var/lib/prometheus/node-exporter/homelab_wal.prom

rsync --recursive --times --exclude='.*' \
  --rsh="ssh -i /root/.ssh/pgbackup -o BatchMode=yes -o ConnectTimeout=10" \
  pgbackup@10.10.20.12:./pitr/ "${pitr}/"

# Kept longer than on app-01. WAL files outlive the base backups that need them.
find "${pitr}/base" -mindepth 1 -type f -mtime +14 -delete
find "${pitr}/base" -mindepth 1 -type d -empty -delete
find "${pitr}/wal" -type f -mtime +15 -delete

newest="$(find "${pitr}/wal" -name '*.gz' -printf '%T@\n' | sort -n | tail -n 1 | cut -d . -f 1)"
umask 022
cat > "${metrics}.tmp" <<METRICS
# HELP homelab_wal_newest_timestamp_seconds When the newest fetched WAL file was archived.
# TYPE homelab_wal_newest_timestamp_seconds gauge
homelab_wal_newest_timestamp_seconds ${newest:-0}
METRICS
mv "${metrics}.tmp" "${metrics}"
