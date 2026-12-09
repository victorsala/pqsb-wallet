#!/bin/sh
# The container's commands:
#   serve        the wallet's page (the default), for PQSBW_NETWORKS (opening on PQSBW_NETWORK), on PQSBW_LISTEN:PQSBW_PORT
#   url          print the page's address with its token (it opens the wallet once; then this prints the next one)
#   bitcoind     a pruned signet node with block filters, its data in /bitcoin (writes bitcoin.conf the first time);
#                only with docker/compose.node.yaml: by default the wallet reads a public Esplora server
#   test         the three test suites, against a regtest node of their own in /tmp
#   anything else: a command of the wallet, python3 -m pqsbw ... (init, scan, receive, show, send, hex, ...)
set -e

# The solver takes its build with the SHA-256 instructions whenever that file is executable: only where the CPU has
# the instructions, or its first hash would stop it.
shani=/opt/pqsb/solver/search_shani_cpu
if [ -f "$shani" ]; then
    if grep -qw sha_ni /proc/cpuinfo 2>/dev/null; then chmod 755 "$shani"; else chmod 644 "$shani"; fi
fi

cmd=${1:-serve}
[ $# -gt 0 ] && shift
case "$cmd" in
serve)
    exec python3 -m pqsbw serve "$@"
    ;;
url)
    cat "${PQSBW_DATA:-/data}/web-url.txt"
    ;;
bitcoind)
    # Reachable only inside the compose network: no port of it is published. Its cookie authenticates the wallet,
    # which reads it from the shared volume.
    [ -f /bitcoin/bitcoin.conf ] || cat > /bitcoin/bitcoin.conf <<CONF
signet=1
[signet]
server=1
rpcbind=0.0.0.0
rpcallowip=0.0.0.0/0
prune=6000
blockfilterindex=1
disablewallet=1
dbcache=1000
CONF
    exec bitcoind -datadir=/bitcoin -printtoconsole "$@"
    ;;
test)
    # the compose file's signet settings are not for the tests' own regtest node
    unset PQSBW_NETWORK PQSBW_NETWORKS PQSBW_RPC PQSBW_COOKIE PQSBW_RPC_USER PQSBW_RPC_PASSWORD PQSBW_PORT PQSBW_HOSTS
    export REGTEST_DIR=/tmp/regtest PQSBW_DATA=/tmp/pqsbw
    /app/tools/regtest.sh start
    for t in test_derive test_format test_regtest test_web test_cli; do
        echo "== $t"
        python3 -m "tests.$t"
    done
    /app/tools/regtest.sh stop >/dev/null
    ;;
*)
    exec python3 -m pqsbw "$cmd" "$@"
    ;;
esac
