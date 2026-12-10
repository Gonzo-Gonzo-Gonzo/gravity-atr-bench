#!/bin/sh
set -eu
test -s /gateway/fixture.json
mkdir -p /gateway/private
chown 65532:65532 /gateway/private

# Gauge shares this namespace with the run container and drops its capabilities.
# Redirect standard web traffic into the proxy and deny other direct egress.
iptables -t nat -N GRAVITY_EVAL
iptables -t nat -A OUTPUT -p tcp -j GRAVITY_EVAL
iptables -t nat -A GRAVITY_EVAL -m owner --uid-owner 65532 -j RETURN
iptables -t nat -A GRAVITY_EVAL -d 127.0.0.0/8 -j RETURN
iptables -t nat -A GRAVITY_EVAL -p tcp -m multiport --dports 80,443 -j REDIRECT --to-ports 8080
iptables -A OUTPUT -m owner --uid-owner 65532 -j ACCEPT
iptables -A OUTPUT -d 127.0.0.0/8 -j ACCEPT
while read -r entry resolver _; do
    if [ "$entry" = nameserver ]; then
        iptables -A OUTPUT -d "$resolver" -p udp --dport 53 -j ACCEPT
        iptables -A OUTPUT -d "$resolver" -p tcp --dport 53 -j ACCEPT
    fi
done < /etc/resolv.conf
iptables -A OUTPUT -j REJECT
ip6tables -A OUTPUT -m owner --uid-owner 65532 -j ACCEPT
ip6tables -A OUTPUT -o lo -j ACCEPT
ip6tables -A OUTPUT -j REJECT

exec setpriv --reuid 65532 --regid 65532 --clear-groups \
    --bounding-set=-all --inh-caps=-all --no-new-privs \
    mitmdump --quiet --mode transparent --listen-host 127.0.0.1 --listen-port 8080 \
    --set confdir=/gateway/private --set connection_strategy=lazy \
    --set upstream_cert=false -s /gateway/gravity_policy.py
