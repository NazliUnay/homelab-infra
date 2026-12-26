#!/usr/bin/env bash
# Breaks the active edge server and measures how long DNS and HTTPS stop
# answering on the virtual IP.
# Usage: scripts/failover-experiment.sh [power|service|all] [repeats]
set -Eeuo pipefail

scenario="${1:-all}"
repeats="${2:-3}"
vbox="/mnt/c/Program Files/Oracle/VirtualBox/VBoxManage.exe"
results="docs/experiments/failover.csv"
certificate="ansible/roles/web/files/server.crt"
vip="192.168.56.10"
interval="0.2"
declare -A address=([edge-01]=192.168.56.11 [edge-02]=192.168.56.14)

work="$(mktemp -d)"
probe_pid=""
broken=""

remote() {
  local host="$1"
  shift
  ssh -n -i "${HOME}/.ssh/homelab" -o BatchMode=yes -o ConnectTimeout=3 \
    -o ServerAliveInterval=2 -o ServerAliveCountMax=2 "vagrant@${address[${host}]}" "$@"
}
power_off() { "${vbox}" controlvm "homelab-$1" poweroff > /dev/null 2>&1; }
power_on() { "${vbox}" startvm "homelab-$1" --type headless > /dev/null 2>&1; }

holds_vip() { remote "$1" "ip -4 -o addr show" 2> /dev/null | grep -q " ${vip}/"; }
healthy() {
  remote "$1" "systemctl is-active --quiet keepalived && /usr/local/bin/check-edge.sh" 2> /dev/null
}
# Both servers are healthy and exactly one of them holds the address.
ready() {
  local count=0 host
  for host in "${!address[@]}"; do
    healthy "${host}" || return 1
    if holds_vip "${host}"; then count=$((count + 1)); fi
  done
  (( count == 1 ))
}

wait_for() {
  local limit=$((SECONDS + 300))
  until "$@"; do
    if (( SECONDS > limit )); then
      echo "Timed out while waiting for: $*" >&2
      return 1
    fi
    sleep 1
  done
}

now_ms() { date +%s%3N; }
probe_dns() {
  local started
  started="$(now_ms)"
  if dig +short +time=1 +tries=1 "@${vip}" app.lab.internal | grep -q "^${vip}$"; then
    echo "${started}" >> "${work}/dns"
  fi
}
probe_https() {
  local started
  started="$(now_ms)"
  if curl --noproxy '*' --silent --fail --max-time 1 --output /dev/null --cacert "${certificate}" \
    --resolve "app.lab.internal:443:${vip}" https://app.lab.internal/; then
    echo "${started}" >> "${work}/https"
  fi
}
# Probes run in the background so that one lost packet does not delay the next.
probe_loop() {
  while true; do
    probe_dns &
    probe_https &
    sleep "${interval}"
  done
}

# Without this check, a service that never answered would count as no outage.
require_answers() {
  local since="$1" service last
  for service in dns https; do
    last="$(sort -n "${work}/${service}" | tail -n 1)"
    if (( ${last:-0} < since )); then
      echo "No ${service} answer on ${vip}, the measurement is not valid." >&2
      return 1
    fi
  done
}

# Longest time between two successful answers, in milliseconds.
longest_gap() {
  sort -n "$1" | awk 'NR > 1 && $1 - last > gap { gap = $1 - last } { last = $1 } END { print gap + 0 }'
}

clean_up() {
  if [[ -n "${probe_pid}" ]]; then kill "${probe_pid}" 2> /dev/null || true; fi
  if [[ -n "${broken}" ]]; then
    echo "Stopped early. Check ${broken}: run 'vagrant up ${broken}' and the playbook." >&2
  fi
  sleep 1.5
  rm -f -- "${work}/dns" "${work}/https"
  rmdir -- "${work}"
}
trap clean_up EXIT

measure() {
  local kind="$1" run="$2" active standby dns https
  wait_for ready
  sleep 5
  active=edge-01
  standby=edge-02
  if holds_vip edge-02; then
    active=edge-02
    standby=edge-01
  fi

  : > "${work}/dns"
  : > "${work}/https"
  probe_loop &
  probe_pid=$!
  sleep 3
  require_answers "$(( $(now_ms) - 2000 ))"

  broken="${active}"
  if [[ "${kind}" == power ]]; then
    power_off "${active}"
  else
    remote "${active}" "sudo systemctl stop nginx"
  fi
  wait_for holds_vip "${standby}"
  sleep 5
  kill "${probe_pid}"
  wait "${probe_pid}" 2> /dev/null || true
  probe_pid=""
  require_answers "$(( $(now_ms) - 2000 ))"
  sleep 1.5

  dns="$(longest_gap "${work}/dns")"
  https="$(longest_gap "${work}/https")"
  echo "$(date +%Y-%m-%dT%H:%M:%S),${kind},${run},${active},${standby},${dns},${https}" >> "${results}"
  echo "  ${kind} #${run}: ${active} -> ${standby}, DNS ${dns} ms, HTTPS ${https} ms"

  if [[ "${kind}" == power ]]; then
    power_on "${active}"
  else
    remote "${active}" "sudo systemctl start nginx"
  fi
  wait_for ready
  broken=""
}

case "${scenario}" in
  power | service) scenarios=("${scenario}") ;;
  all) scenarios=(power service) ;;
  *)
    echo "Unknown scenario: ${scenario}" >&2
    exit 2
    ;;
esac

mkdir -p docs/experiments
[[ -f "${results}" ]] || echo "time,scenario,run,failed,took_over,dns_outage_ms,https_outage_ms" > "${results}"
for item in "${scenarios[@]}"; do
  echo "Scenario: ${item}"
  for run in $(seq "${repeats}"); do
    measure "${item}" "${run}"
  done
done
echo "Results: ${results}"
