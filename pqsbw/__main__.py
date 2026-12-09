"""python3 -m pqsbw COMMAND: the wallet from the command line. `python3 -m pqsbw -h` lists the commands."""
import argparse
import getpass
import json
import os
import sys

from . import VERSION, bip39
from .chain import Bitcoind, ChainError, Esplora, connect, default_source, network_of
from .config import NETWORKS, TEST_NETWORKS, Config, ConfigError
from .core.store import write_private
from .wallet import (HIGH_FEE_RATE, HIGH_FEE_SHARE, HIGH_FEE_TIMES, Wallet, WalletError, payments_of,
                     plan_id)


def _datadir(a):
    return a.datadir or Config(a.network).datadir


def _node(datadir, network):
    """The chain source of the wallet's own config.json, if it names one, else the one of pqsbw/config.py."""
    return connect(network, datadir)


def _words():
    """The 12 words, typed: they are kept nowhere, so each command that needs a vault asks for them (from a pipe too)."""
    return getpass.getpass('12 words: ') if sys.stdin.isatty() else sys.stdin.readline()


def _wallet(a, words=True):
    """The wallet of the command; words=False for what needs no vault (the hex of a spend signed already, sending it)."""
    d = _datadir(a)
    return Wallet(d, _node(d, a.network), _words() if words else None, Config(a.network).jobs)


def sats(v):
    return f'{v:,}'.replace(',', '.')


def cmd_init(a):
    d = _datadir(a)
    c = Config(a.network)
    named = (Esplora(a.esplora, a.network) if a.esplora else
             Bitcoind(a.rpc or c.rpc, cookie=a.cookie or c.cookie) if a.rpc or a.cookie else None)
    if named is not None:                       # a source on another chain (mainnet for signet, say) is of no use
        on = network_of(named)
        if on != a.network:
            raise ChainError(f'{named.describe()} is on {on or "another chain"}, not on {a.network}')
    if a.restore:
        phrase = _words()
        birth = a.birth or 0                    # from the first block, unless you know when it was made
    else:
        phrase = bip39.new_phrase()
        node = named or _node(d, a.network)
        birth = a.birth if a.birth is not None else node.tip()
    Wallet.create(d, a.network, phrase, birth=birth, restore=a.restore)
    own = ({'chain': 'esplora', 'esplora': a.esplora, 'esplora_mine': a.esplora_mine} if a.esplora else
           dict({k: v for k, v in (('rpc', a.rpc), ('cookie', a.cookie)) if v}, chain='bitcoind') if a.rpc or a.cookie else None)
    if own:
        write_private(os.path.join(d, 'config.json'), json.dumps(own) + '\n')
    print(f'wallet made in {d} ({a.network}), its coins read from block {birth:,}')
    if a.network not in TEST_NETWORKS:
        print('mainnet: real bitcoin, and this wallet has not been audited. Put in only what you can afford to lose.',
              file=sys.stderr)
    print('the words are not kept: every command that needs a vault asks for them', file=sys.stderr)
    if not a.restore:
        print('the 12 words' + (' (a test network):' if a.network in TEST_NETWORKS else ' (write them down by hand):'),
              bip39.normalize(phrase))


def cmd_scan(a):
    w = _wallet(a)
    s = w.scan(deep=a.deep)
    print(f"height {s['tip']}, {s['scanned']} vaults scanned, {len(s['vaults'])} shown")
    for v in s['vaults']:
        extra = f"  -> {v['record']['txid'][:16]}…" if v['record'] else ''
        print(f"  vault {v['index']:>4}  {v['status']:<9}  {sats(v['confirmed']):>14}  {sats(v['incoming']) if v['incoming'] else '':>12}  "
              f"{v['address']}{extra}")
    t = s['total']
    print(f"total: {sats(t['confirmed'])} sats confirmed, {sats(t['incoming'])} incoming, {sats(t['outgoing'])} outgoing")


def cmd_receive(a):
    i, addr = _wallet(a).receive(new=a.new)
    print(f'vault {i}: {addr}')


def cmd_show(a):
    w = _wallet(a)
    v = w.vault(a.vault)
    print(f"vault {v['index']}: {v['address']}  {v['status']}")
    for c in v['coins']:
        print(f"  in   {c['txid']}:{c['vout']}  {sats(c['value'])} sats  "
              f"{'height ' + str(c['height']) if c['height'] is not None else 'mempool'}")
        if c['spent_by']:
            print(f"  out  {c['spent_by']}  {'height ' + str(c['spent_height']) if c['spent_height'] is not None else 'mempool'}")
    r = v['record']
    if r:
        print(f"  signed spend {r['txid']}: fee {sats(r['fee'])}, change {sats(r['change'])} to vault {r['change_vault']}, "
              f"{r['vsize']:,} vB")
        for o in payments_of(r):
            print(f"    paid {sats(o['amount'])} to {o['to']}")


def _pays(items):
    if len(items) % 2:
        sys.exit('give pairs: ADDRESS SATS (SATS can be all, for what is left)')
    return [(items[k], None if items[k + 1] == 'all' else int(items[k + 1])) for k in range(0, len(items), 2)]


def cmd_send(a):
    w = _wallet(a)
    pays = _pays(a.pays)
    p = w.plan(a.vault, pays, a.fee_rate)
    for o in p['payments']:
        print(f"  pay {sats(o['amount'])} to {o['to']}")
    paid = f", {p['paid_rate']:.1f} paid with the change" if p['change_to_fee'] else ''
    print(f"vault {a.vault}: fee {sats(p['fee'])} ({p['fee_rate']:g} sat/vB{paid}), change {sats(p['change'])}"
          f"{' to a new vault' if p['change'] else ''}")
    if p['change_to_fee']:
        print(f"  the change, {sats(p['change_to_fee'])} sats, could not pay for its own spend even at 1 sat/vB: it goes to the fee")
    yes = ('y', 's', 'yes', 'si', 'sí')
    ok = a.high_fee_ok
    if p['high_fee']:
        print(f"  a high fee: {', '.join(k for k, _ in p['high_fee'])} (more than {HIGH_FEE_SHARE:.0%} of what leaves the "
              f"wallet, {HIGH_FEE_TIMES} times the estimate or {HIGH_FEE_RATE} sat/vB)")
        if not ok and not a.yes:
            ok = input('pay this fee? [y/N] ').strip().lower() in yes
        if not ok:
            sys.exit('not signed: a high fee takes --high-fee-ok, or a yes')
    if not a.yes:
        if input('sign it? a vault is signed once, ever [y/N] ').strip().lower() not in yes:
            sys.exit('not signed')
    r = w.spend(a.vault, pays, p['fee_rate'], log=print, expect=plan_id(p), high_fee_ok=ok)
    print(f"signed {r['txid']}: {r['vsize']:,} vB, {r['tries']:,} tries in {r['seconds']} s; written to vaults/{a.vault}.json")
    if r['change_vault'] is not None:
        print(f"change: {sats(r['change'])} sats to vault {r['change_vault']}, {w.address(r['change_vault'])}")


def cmd_hex(a):
    r = _wallet(a, words=False).record(a.vault)
    if not r:
        sys.exit(f'vault {a.vault} has no signed spend')
    print(r['hex'])


def cmd_broadcast(a):
    print('broadcast', _wallet(a, words=False).broadcast(a.vault))


def cmd_lock_json(a):
    w = _wallet(a)
    if os.path.lexists(a.out):
        sys.exit(f'{a.out} is already there')
    write_private(os.path.abspath(a.out), json.dumps(w.lock_json(a.vault), indent=1) + '\n', new=True)
    print(f'{a.out}: vault {a.vault} as a lock.json of PQSB (600). Its contents are secret.')


def cmd_serve(a):
    """One page for every network of the config (only --network with --datadir), opening on --network."""
    from . import web
    c = Config(a.network)
    if a.datadir:
        wallets, url_file = [(a.network, a.datadir, _node(a.datadir, a.network))], os.path.join(a.datadir, 'web-url.txt')
    else:
        wallets = [(n, Config(n).datadir, _node(Config(n).datadir, n)) for n in c.networks]
        url_file = os.path.join(c.data, 'web-url.txt')
    wallets = [(n, d, node, lambda n=n: default_source(n)) for n, d, node in wallets]
    web.serve(wallets, a.port or c.port, url_file, listen=c.listen, hosts=c.hosts, lang=c.lang,
              allow_remote=c.allow_remote, jobs=c.jobs)


def cmd_url(a):
    """A new address with a new token for the page (the one in web-url.txt stops working), printed."""
    from . import web
    c = Config(a.network)
    url_file = os.path.join(a.datadir if a.datadir else c.data, 'web-url.txt')
    now = web.read_url(url_file)            # the host the running page wrote; else the config's
    print(web.write_url(url_file, now[0] if now else c.hosts[0]))
    print(f'(it works once; {url_file} holds it, and then the next one)', file=sys.stderr)


def cmd_dev(a):
    if a.network != 'regtest':
        sys.exit('dev is for regtest only')
    node = _node(_datadir(a), a.network)
    if not isinstance(node, Bitcoind):
        sys.exit('dev needs a Bitcoin Core node: chain = "bitcoind"')
    if a.what == 'fund':
        addr, amount = a.args
        print(node.call('sendtoaddress', addr, f'{int(amount) / 1e8:.8f}', wallet='faucet'))
    elif a.what == 'mine':
        n = int(a.args[0]) if a.args else 1
        node.call('generatetoaddress', n, node.call('getnewaddress', wallet='faucet'), wallet='faucet')
        print('height', node.tip())
    elif a.what == 'address':
        print(node.call('getnewaddress', wallet='faucet'))


def main():
    p = argparse.ArgumentParser(prog='pqsbw', description=f'a PQSB wallet, {VERSION}')
    p.add_argument('--network', default=os.environ.get('PQSBW_NETWORK', 'regtest'), choices=NETWORKS)
    p.add_argument('--datadir')
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('init', help='make a wallet: new 12 words, or --restore yours')
    s.add_argument('--restore', action='store_true')
    s.add_argument('--rpc'); s.add_argument('--cookie'); s.add_argument('--esplora', help='read the chain from this Esplora server')
    s.add_argument('--esplora-mine', action='store_true',
                   help='the Esplora server is your own: believe it alone (else the default servers are asked too before signing)')
    s.add_argument('--birth', type=int, help='the first block to read (new words: the tip now; restored: 0)')
    s.set_defaults(f=cmd_init)
    s = sub.add_parser('scan', help='every vault, its coins and its status')
    s.add_argument('--deep', action='store_true', help='look RESTORE_GAP vaults past the last one used, not GAP')
    s.set_defaults(f=cmd_scan)
    s = sub.add_parser('receive', help='an address to be paid at'); s.add_argument('--new', action='store_true'); s.set_defaults(f=cmd_receive)
    s = sub.add_parser('show', help='one vault'); s.add_argument('vault', type=int); s.set_defaults(f=cmd_show)
    s = sub.add_parser('send', help='sign the one spend of a vault: send N ADDRESS SATS [ADDRESS SATS ...]')
    s.add_argument('vault', type=int); s.add_argument('pays', nargs='+', help='ADDRESS SATS pairs; SATS all takes what is left')
    s.add_argument('--fee-rate', type=float); s.add_argument('--yes', action='store_true')
    s.add_argument('--high-fee-ok', action='store_true', help='sign even with a high fee (see plan)')
    s.set_defaults(f=cmd_send)
    s = sub.add_parser('hex', help='the signed spend of a vault, as hex'); s.add_argument('vault', type=int); s.set_defaults(f=cmd_hex)
    s = sub.add_parser('broadcast', help='send it through the chain source'); s.add_argument('vault', type=int); s.set_defaults(f=cmd_broadcast)
    s = sub.add_parser('lock-json', help="a vault as PQSB's lock.json, written 600")
    s.add_argument('vault', type=int); s.add_argument('out'); s.set_defaults(f=cmd_lock_json)
    s = sub.add_parser('serve', help='the web page'); s.add_argument('--port', type=int); s.set_defaults(f=cmd_serve)
    s = sub.add_parser('url', help='a new address with its token for the page (works once)'); s.set_defaults(f=cmd_url)
    s = sub.add_parser('dev', help='regtest: fund ADDR SATS, mine [N], address')
    s.add_argument('what', choices=('fund', 'mine', 'address')); s.add_argument('args', nargs='*'); s.set_defaults(f=cmd_dev)
    a = p.parse_args()
    try:
        a.f(a)
    except (WalletError, ChainError, ConfigError, ValueError) as e:
        sys.exit(f'error: {e}')


if __name__ == '__main__':
    main()
