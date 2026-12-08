#!/bin/bash
# Default-deny outbound firewall for the worker container (FEATURES § 1.3, LOOPSTER_SANDBOX_FIREWALL=1; the same
# approach as Claude Code's reference dev container). Allowed: loopback, DNS, replies to allowed traffic, and
# the IPv4 addresses the hosts in LOOPSTER_FIREWALL_ALLOW (space-separated; the runner puts the Anthropic API hosts
# and LOOPSTER_SANDBOX_NET there) resolve to when the container starts. "*" = no firewall. Wildcard entries
# (*.example.com) cannot be resolved and are skipped with a warning. IPv6 output is dropped.
set -euo pipefail

allow="${LOOPSTER_FIREWALL_ALLOW:-api.anthropic.com claude.ai platform.claude.com}"
for h in $allow; do
  if [ "$h" = "*" ]; then
    echo "init-firewall: LOOPSTER_SANDBOX_NET=* (any host): no firewall" >&2
    exit 0
  fi
done

ipset create loop-allowed hash:net -exist
ipset flush loop-allowed
for h in $allow; do
  case "$h" in
    *'*'*) echo "init-firewall: skipping wildcard host $h" >&2; continue ;;
  esac
  host="${h%%:*}"
  if [[ "$host" =~ ^[0-9.]+(/[0-9]+)?$ ]]; then
    ipset add loop-allowed "$host" -exist
    continue
  fi
  ips=$(getent ahostsv4 "$host" | awk '{print $1}' | sort -u || true)
  if [ -z "$ips" ]; then
    echo "init-firewall: cannot resolve $host" >&2
    continue
  fi
  for ip in $ips; do ipset add loop-allowed "$ip" -exist; done
done

iptables -F OUTPUT
iptables -A OUTPUT -o lo -j ACCEPT
iptables -A OUTPUT -m state --state ESTABLISHED,RELATED -j ACCEPT
iptables -A OUTPUT -p udp --dport 53 -j ACCEPT
iptables -A OUTPUT -p tcp --dport 53 -j ACCEPT
iptables -A OUTPUT -m set --match-set loop-allowed dst -j ACCEPT
iptables -P OUTPUT DROP
iptables -A OUTPUT -j REJECT --reject-with icmp-admin-prohibited 2>/dev/null || true
if command -v ip6tables >/dev/null 2>&1; then
  ip6tables -F OUTPUT 2>/dev/null || true
  ip6tables -A OUTPUT -o lo -j ACCEPT 2>/dev/null || true
  ip6tables -P OUTPUT DROP 2>/dev/null || true
fi
echo "init-firewall: default-deny on; $(ipset list loop-allowed | grep -c '^[0-9]') addresses allowed" >&2
