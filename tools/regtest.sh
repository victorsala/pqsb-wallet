#!/usr/bin/env bash
# A private regtest node for trying the wallet: no real money, no network.
#   tools/regtest.sh start     start it (the pqsbw-regtest service when installed) and make sure the faucet is ready
#   tools/regtest.sh stop
#   tools/regtest.sh cli ...   bitcoin-cli against it
#   tools/regtest.sh conf      write bitcoin.conf if missing          (the service runs it before starting)
#   tools/regtest.sh setup     load or make the faucet, mine 101 blocks the first time (the service runs it after)
set -euo pipefail
BIN=${BITCOIN_BIN:-$(dirname "$(command -v bitcoind 2>/dev/null || echo /nowhere/bitcoind)")}
DIR=${REGTEST_DIR:-$HOME/regtest}
UNIT=pqsbw-regtest
need_bin() { [ -x "$BIN/bitcoind" ] || { echo "no bitcoind: put it on the PATH or set BITCOIN_BIN" >&2; exit 1; }; }
cli() { need_bin; "$BIN/bitcoin-cli" -datadir="$DIR" -regtest ${REGTEST_COOKIE:+-rpccookiefile="$REGTEST_COOKIE"} "$@"; }
has_unit() { systemctl cat "$UNIT.service" >/dev/null 2>&1; }

conf() {
    mkdir -p "$DIR"; chmod 700 "$DIR"
    [ -f "$DIR/bitcoin.conf" ] || cat > "$DIR/bitcoin.conf" <<CONF
regtest=1
[regtest]
server=1
listen=0
rpcbind=127.0.0.1
rpcallowip=127.0.0.1
txindex=1
blockfilterindex=1
fallbackfee=0.0001
CONF
}

setup() {
    cli -rpcwait getblockcount >/dev/null
    cli listwallets | grep -q '"faucet"' || cli loadwallet faucet >/dev/null 2>&1 || cli createwallet faucet >/dev/null
    if [ "$(cli getblockcount)" -lt 101 ]; then
        cli -rpcwallet=faucet generatetoaddress 101 "$(cli -rpcwallet=faucet getnewaddress)" >/dev/null
    fi
    echo "regtest up: height $(cli getblockcount), faucet $(cli -rpcwallet=faucet getbalance) BTC"
}

case "${1:-}" in
start)
    conf
    if has_unit; then systemctl start "$UNIT"
    else need_bin; pgrep -f "bitcoind -datadir=$DIR" >/dev/null || "$BIN/bitcoind" -datadir="$DIR" -daemon; fi
    setup
    ;;
stop) if has_unit; then systemctl stop "$UNIT"; else cli stop; fi ;;
conf) conf ;;
setup) setup ;;
cli) shift; cli "$@" ;;
*) echo "usage: $0 start|stop|cli ...|conf|setup" >&2; exit 2 ;;
esac
