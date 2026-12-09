#!/usr/bin/env bash
# A pruned signet node for the wallet: the public test network, coins of no value.
#   tools/signet.sh start | stop | status | cli ... | conf
# start and stop go through the pqsbw-signet service when it is installed (tools/install-units.sh).
# Pruned to keep the disk small, with the compact block filters (scanblocks) the wallet reads. A pruned node keeps only
# recent blocks: a wallet made after the node synced finds all its coins; an older one would need an unpruned node.
set -euo pipefail
BIN=${BITCOIN_BIN:-$(dirname "$(command -v bitcoind 2>/dev/null || echo /nowhere/bitcoind)")}
DIR=${SIGNET_DIR:-$HOME/signet}
UNIT=pqsbw-signet
need_bin() { [ -x "$BIN/bitcoind" ] || { echo "no bitcoind: put it on the PATH or set BITCOIN_BIN" >&2; exit 1; }; }
cli() { need_bin; "$BIN/bitcoin-cli" -datadir="$DIR" ${SIGNET_COOKIE:+-rpccookiefile="$SIGNET_COOKIE"} "$@"; }
has_unit() { systemctl cat "$UNIT.service" >/dev/null 2>&1; }

conf() {
    mkdir -p "$DIR"; chmod 700 "$DIR"
    [ -f "$DIR/bitcoin.conf" ] || cat > "$DIR/bitcoin.conf" <<CONF
signet=1
[signet]
server=1
rpcbind=127.0.0.1
rpcallowip=127.0.0.1
prune=6000
blockfilterindex=1
dbcache=1500
disablewallet=1
CONF
}

case "${1:-}" in
start)
    conf
    if has_unit; then systemctl start "$UNIT"
    else need_bin; pgrep -f "bitcoind -datadir=$DIR" >/dev/null || "$BIN/bitcoind" -datadir="$DIR" -daemon; fi
    cli -rpcwait getblockcount >/dev/null && "$0" status
    ;;
conf) conf ;;
status)
    cli getblockchaininfo | python3 -c 'import json,sys; d=json.load(sys.stdin); print(f"signet: {d["blocks"]:,} of {d["headers"]:,} blocks, {100*d["verificationprogress"]:.1f}%, {d["size_on_disk"]/1e9:.1f} GB, pruned to {d.get("pruneheight",0):,}")'
    cli getindexinfo | python3 -c 'import json,sys; d=json.load(sys.stdin); print("filters:", d.get("basic block filter index"))'
    ;;
stop) if has_unit; then systemctl stop "$UNIT"; else cli stop; fi ;;
cli) shift; cli "$@" ;;
*) echo "usage: $0 start|stop|status|cli ...|conf" >&2; exit 2 ;;
esac
