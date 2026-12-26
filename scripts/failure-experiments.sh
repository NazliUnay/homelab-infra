#!/usr/bin/env bash
# Causes three kinds of failure on the lab and measures detection and recovery times.
# Usage: scripts/failure-experiments.sh [crash|disk|backup|all] [repeats]
set -Eeuo pipefail

scenario="${1:-all}"
repeats="${2:-3}"
vbox="/mnt/c/Program Files/Oracle/VirtualBox/VBoxManage.exe"
results="docs/experiments/results.csv"

remote() {
  local host="$1"
  shift
  ssh -n -i "${HOME}/.ssh/homelab" -o BatchMode=yes -o ConnectTimeout=3 \
    -o ServerAliveInterval=2 -o ServerAliveCountMax=2 "vagrant@${host}" "$@"
}
on_app() { remote 192.168.56.12 "$@"; }
on_mon() { remote 192.168.56.13 "$@"; }

# Succeeds when the Prometheus query returns at least one result.
prometheus() {
  on_mon "curl -s --get http://127.0.0.1:9090/api/v1/query --data-urlencode '$1'" \
    | grep -q '"value"'
}
firing() { prometheus "query=ALERTS{alertname=\"$1\",alertstate=\"firing\"}"; }
quiet() { prometheus 'query=absent(ALERTS)'; }
app_ready() {
  prometheus 'query=up{job="node",instance="app-01"} == 1' && on_app pg_isready -q
}
restorable() { prometheus 'query=homelab_restore_success == 1'; }

# Waits until a check succeeds and prints the seconds since the given moment.
seconds_until() {
  local start="$1" limit="$2"
  shift 2
  until "$@" 2> /dev/null; do
    if (( $(date +%s) - start > limit )); then
      echo "Timed out while waiting for: $*" >&2
      return 1
    fi
    sleep 1
  done
  echo "$(( $(date +%s) - start ))"
}

record() {
  echo "$(date +%Y-%m-%dT%H:%M:%S),$1,$2,$3,$4" >> "${results}"
  echo "  $1 #$2: detected in $3 s, recovered in $4 s"
}

crash() {
  local start detected recovered
  start="$(date +%s)"
  "${vbox}" controlvm homelab-app-01 poweroff > /dev/null 2>&1
  detected="$(seconds_until "${start}" 600 firing ServerDown)"
  start="$(date +%s)"
  "${vbox}" startvm homelab-app-01 --type headless > /dev/null 2>&1
  recovered="$(seconds_until "${start}" 600 app_ready)"
  record crash "$1" "${detected}" "${recovered}"
}

remove_filler() { on_app "sudo rm -f /var/tmp/homelab-disk-experiment"; }

disk() {
  local start detected recovered
  trap remove_filler EXIT
  start="$(date +%s)"
  # Leaves 8 percent free, below the 15 percent alert threshold.
  # shellcheck disable=SC2016
  on_app 'size=$(df -B1 --output=size / | tail -1); free=$(df -B1 --output=avail / | tail -1)
    sudo fallocate -l $((free - size * 8 / 100)) /var/tmp/homelab-disk-experiment'
  detected="$(seconds_until "${start}" 600 firing DiskAlmostFull)"
  start="$(date +%s)"
  remove_filler
  recovered="$(seconds_until "${start}" 600 quiet)"
  trap - EXIT
  record disk "$1" "${detected}" "${recovered}"
}

backup() {
  local start detected recovered
  on_app "sudo systemctl start pg-backup"
  start="$(date +%s)"
  # shellcheck disable=SC2016
  on_app 'sudo sh -c "f=\$(ls /var/backups/homelab-pg/*.dump | tail -1); printf X | dd of=\$f bs=1 seek=5000 conv=notrunc status=none"'
  on_mon "sudo systemctl start pg-restore-test" 2> /dev/null || true
  detected="$(seconds_until "${start}" 600 firing RestoreTestFailed)"
  start="$(date +%s)"
  on_app "sudo systemctl start pg-backup"
  on_mon "sudo systemctl start pg-restore-test"
  recovered="$(seconds_until "${start}" 600 restorable)"
  record backup "$1" "${detected}" "${recovered}"
}

case "${scenario}" in
  crash | disk | backup) scenarios=("${scenario}") ;;
  all) scenarios=(crash disk backup) ;;
  *)
    echo "Unknown scenario: ${scenario}" >&2
    exit 2
    ;;
esac

mkdir -p docs/experiments
[[ -f "${results}" ]] || echo "time,scenario,run,detected_s,recovered_s" > "${results}"
for item in "${scenarios[@]}"; do
  echo "Scenario: ${item}"
  for run in $(seq "${repeats}"); do
    seconds_until "$(date +%s)" 300 quiet > /dev/null
    "${item}" "${run}"
  done
done
echo "Results: ${results}"
