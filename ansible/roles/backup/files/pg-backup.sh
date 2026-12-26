#!/usr/bin/env bash
# Takes a consistent PostgreSQL dump and records row counts from the same snapshot.
set -Eeuo pipefail
umask 027

name="homelab-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p /var/backups/homelab-pg/.work
cd /var/backups/homelab-pg/.work

# This session keeps the snapshot open, so the dump and the counts see the same data.
coproc SNAPSHOT { psql -qAtX -v ON_ERROR_STOP=1 -d homelab; }
psql_pid="${SNAPSHOT_PID}"

echo "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SELECT pg_export_snapshot();" >&"${SNAPSHOT[1]}"
read -r -t 30 snapshot <&"${SNAPSHOT[0]}"

pg_dump --format=custom --snapshot="${snapshot}" --file="${name}.dump" homelab

{ cat /usr/local/share/homelab-row-counts.sql; printf '%s\n' '\echo END'; } >&"${SNAPSHOT[1]}"
complete=no
while read -r -t 300 line <&"${SNAPSHOT[0]}"; do
  if [[ "${line}" == "END" ]]; then
    complete=yes
    break
  fi
  printf '%s\n' "${line}"
done > "${name}.counts"

if [[ "${complete}" != "yes" || ! -s "${name}.counts" ]]; then
  echo "Row counts are missing, backup rejected" >&2
  exit 1
fi
printf '%s\n' '\q' >&"${SNAPSHOT[1]}"
wait "${psql_pid}"

# The checksum file is moved last: its presence marks a complete backup.
sha256sum "${name}.dump" "${name}.counts" > "${name}.sha256"
mv "${name}.dump" "${name}.counts" /var/backups/homelab-pg/
mv "${name}.sha256" /var/backups/homelab-pg/

# Old backups are removed only after a new one has been completed.
find /var/backups/homelab-pg -maxdepth 1 -type f -name 'homelab-*' -mtime +7 -delete
find /var/backups/homelab-pg/.work -type f -name 'homelab-*' -mtime +1 -delete

echo "Backup complete: ${name}"
