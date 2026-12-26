#!/usr/bin/env bash
# Lists when table or index files were deleted, read from the archived WAL.
# The WAL stores file paths, not table names.
# Usage: pg-find-drops ["2 hours ago"]
set -Eeuo pipefail
umask 077

since="$(date -d "${1:-24 hours ago}" +%s)"
since_utc="$(date -u -d "@${since}" '+%Y-%m-%d %H:%M:%S')"
work="$(mktemp -d)"
trap 'rmdir -- "${work}"' EXIT

find /var/backups/homelab-pg/pitr/wal -regextype egrep -regex '.*/[0-9A-F]{24}\.gz' \
  -newermt "@${since}" | sort | while read -r archived; do
  segment="${work}/$(basename "${archived}" .gz)"
  gzip --decompress --stdout "${archived}" > "${segment}"
  # pg_waldump also fails at the normal end of a partly filled file.
  { TZ=UTC /usr/lib/postgresql/16/bin/pg_waldump --rmgr=Transaction "${segment}" 2> /dev/null || true; } \
    | sed -nE 's/.*COMMIT ([0-9-]+ [0-9:.]+) UTC;.* rels: ([^;]+).*/\1+00  \2/p'
  rm -f -- "${segment}"
done | awk -v since="${since_utc}" '$1 " " $2 >= since'
