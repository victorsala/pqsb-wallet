"""python3 -m pqsbw COMMAND: the wallet from the command line. `python3 -m pqsbw -h` lists the commands.

Nothing of a wallet is kept between two commands: each one that needs a vault asks for the 12 words and reads the
wallet from the chain again (--birth: from which block). So `send` signs and sends at once: a spend signed and not
sent would be gone when the command ends."""
import argparse
import getpass
import json
import os
import sys

from . import PQSB_APP, PQSB_COMMIT, VERSION, bip39, qsb2_changed
from .chain import Bitcoind, ChainError, check_network, connect, default_source
from .config import NETWORKS, TEST_NETWORKS, Config, ConfigError
from .core.store import job_folder, memory_folder, write_private
from .wallet import (HIGH_FEE_RATE, HIGH_FEE_SHARE, HIGH_FEE_TIMES, Wallet, WalletError, fingerprint, payments_of,
                     plan_id)


def _datadir(a):
    return a.datadir or Config(a.network).datadir


def _node(datadir, network):
    """The chain source of the folder's config.json (the page's Preferences writes it), if it names one, else the one
    of pqsbw/config.py."""
    return connect(network, datadir)


def _words():
    """The 12 words, typed: they are kept nowhere, so each command that needs a vault asks for them (from a pipe too)."""
    return getpass.getpass('12 words: ') if sys.stdin.isatty() else sys.stdin.readline()


def _wallet(a):
    """The wallet of the words typed, its coins read from block --birth on (by default, the first the chain source
    has)."""
    d, c = _datadir(a), Config(a.network)
    node = _node(d, a.network)
    check_network(node, a.network)
    jobs = job_folder(c.jobs, d)
    jobs.clean()                                # job files a signing left when its command died
    w = Wallet(a.network, node, _words(), node.first_block() if a.birth is None else a.birth, jobs)
    print(f'wallet {w.fingerprint}: if that is not the fingerprint you wrote down, a word is wrong', file=sys.stderr)
    return w


def sats(v):
    return f'{v:,}'.replace(',', '.')


def cmd_new(a):
    """New 12 words, and the block their wallet starts at. Nothing is kept: write both down."""
    birth = _node(_datadir(a), a.network).tip()
    phrase = bip39.new_phrase()
    if a.network not in TEST_NETWORKS:
        print('mainnet: real bitcoin, and this wallet has not been audited. Put in only what you can afford to lose.',
              file=sys.stderr)
    print('nothing is kept: every command that needs a vault asks for the words. Give it --birth '
          f'{birth} too, and it reads the chain from there, faster', file=sys.stderr)
    print('the 12 words' + (' (a test network):' if a.network in TEST_NETWORKS else ' (write them down by hand):'),
          bip39.normalize(phrase))
    print(f'its fingerprint: {fingerprint(bip39.seed(phrase))}')
    print(f'its first block: {birth}')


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
    """The first vault that never got anything; with --count, that many, each a new one."""
    w = _wallet(a)
    w.scan()
    for k in range(max(1, a.count)):
        i, addr = w.receive(new=k > 0)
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
    p = w.plan(a.vault, pays, a.fee_rate, a.coin)
    for o in p['payments']:
        print(f"  pay {sats(o['amount'])} to {o['to']}")
    paid = f", {p['paid_rate']:.1f} paid with the change" if p['change_to_fee'] else ''
    print(f"vault {a.vault}: fee {sats(p['fee'])} ({p['fee_rate']:g} sat/vB{paid}), change {sats(p['change'])}"
          f"{' to a new vault' if p['change'] else ''}")
    if p['change_to_fee']:
        print(f"  the change, {sats(p['change_to_fee'])} sats, could not pay for its own spend even at 1 sat/vB: it goes to the fee")
    yes = ('y', 's', 'yes', 'si', 'sí')
    left_ok = a.leave_rest
    if p['left']:
        print(f"  the other coins of vault {a.vault}, {sats(p['left'])} sats, stay there: this wallet cannot spend them")
        if not left_ok and not a.yes:
            left_ok = input('leave them there for good? [y/N] ').strip().lower() in yes
        if not left_ok:
            sys.exit('not signed: leaving coins in the vault takes --leave-rest, or a yes')
    ok = a.high_fee_ok
    if p['high_fee']:
        print(f"  a high fee: {', '.join(k for k, _ in p['high_fee'])} (more than {HIGH_FEE_SHARE:.0%} of what leaves the "
              f"wallet, {HIGH_FEE_TIMES} times the estimate or {HIGH_FEE_RATE} sat/vB)")
        if not ok and not a.yes:
            ok = input('pay this fee? [y/N] ').strip().lower() in yes
        if not ok:
            sys.exit('not signed: a high fee takes --high-fee-ok, or a yes')
    if not a.yes:
        what = 'sign it?' if a.no_send else 'sign and send it?'
        if input(f'{what} a vault is signed once [y/N] ').strip().lower() not in yes:
            sys.exit('not signed')
    r = w.spend(a.vault, pays, p['fee_rate'], log=print, expect=plan_id(p), high_fee_ok=ok, coin=a.coin, left_ok=left_ok)
    print(f"signed {r['txid']}: {r['vsize']:,} vB, {r['tries']:,} tries in {r['seconds']} s")
    if r['change_vault'] is not None:
        print(f"change: {sats(r['change'])} sats to vault {r['change_vault']}, {w.address(r['change_vault'])}")
    if a.no_send:
        print(r['hex'])
        print('not sent: the hex above is the spend, to send from a node of your own. It is kept nowhere',
              file=sys.stderr)
        return
    try:
        print('broadcast', w.broadcast(a.vault))
    except (ChainError, WalletError) as x:
        print(r['hex'])
        sys.exit(f'error: signed, but it could not be sent ({x}). The hex above is the spend: send it from a node of '
                 'your own, as it is kept nowhere')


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
        wallets = [(a.network, a.datadir, _node(a.datadir, a.network))]
    else:
        wallets = [(n, Config(n).datadir, _node(Config(n).datadir, n)) for n in c.networks]
    wallets = [(n, d, node, lambda n=n: default_source(n)) for n, d, node in wallets]
    web.serve(wallets, a.port or c.port, listen=c.listen, hosts=c.hosts, lang=c.lang,
              allow_remote=c.allow_remote, jobs=c.jobs)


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


def cmd_doctor(a):
    """Whether this machine has what the wallet needs, each on a line; it asks for no words and signs nothing."""
    from qsb2 import check, solver
    bad = []

    def say(what, ok, text):
        print(f"{'ok ' if ok else 'BAD'}  {what}: {text}")
        if not ok:
            bad.append(what)
    print(f'pqsb-wallet {VERSION}, on {a.network}; PQSB in {PQSB_APP}')
    changed = qsb2_changed()
    say('qsb2', not changed, '; '.join(changed) or f'the files of PQSB {PQSB_COMMIT[:7]}')
    path = solver.default_solver()
    say('solver', path, path or 'not built: run solver/build.sh in PQSB')
    say('verifier', os.path.exists(check.VERIFIER), check.VERIFIER if os.path.exists(check.VERIFIER) else
        'not built: run cargo build --release in PQSB\'s verifier/ (nothing is signed without it)')
    c, d = Config(a.network), _datadir(a)
    jobs = c.jobs or memory_folder()
    say('job files', jobs, f'{jobs}, {"named in the config" if c.jobs else "in memory"}' if jobs else
        f'no folder in memory: they would go to the disk, under {d}')
    try:
        node = _node(d, a.network)
        check_network(node, a.network)
        say('chain', True, f'{node.describe()}, at block {node.tip()}')
    except ChainError as x:
        say('chain', False, str(x))
    if bad:
        sys.exit(f'error: not right: {", ".join(bad)}')


def main():
    p = argparse.ArgumentParser(prog='pqsbw', description=f'a PQSB wallet, {VERSION}')
    p.add_argument('--network', default=os.environ.get('PQSBW_NETWORK', 'regtest'), choices=NETWORKS)
    p.add_argument('--datadir', help='the folder of the chain server picked (config.json) and of the solver\'s job files')
    p.add_argument('--birth', type=int, help='the first block to read: the one `new` gave (by default, the first the '
                                             'chain source has)')
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('new', help='new 12 words, and the block their wallet starts at; nothing is kept')
    s.set_defaults(f=cmd_new)
    s = sub.add_parser('scan', help='every vault, its coins and its status')
    s.add_argument('--deep', action='store_true', help='look RESTORE_GAP vaults past the last one used, not GAP')
    s.set_defaults(f=cmd_scan)
    s = sub.add_parser('receive', help='an address to be paid at: the first vault that never got anything')
    s.add_argument('--count', type=int, default=1, help='that many addresses, each a new one'); s.set_defaults(f=cmd_receive)
    s = sub.add_parser('show', help='one vault'); s.add_argument('vault', type=int); s.set_defaults(f=cmd_show)
    s = sub.add_parser('send', help='sign the one spend of a vault, and send it: send N ADDRESS SATS [ADDRESS SATS ...]')
    s.add_argument('vault', type=int); s.add_argument('pays', nargs='+', help='ADDRESS SATS pairs; SATS all takes what is left')
    s.add_argument('--fee-rate', type=float); s.add_argument('--yes', action='store_true')
    s.add_argument('--high-fee-ok', action='store_true', help='sign even with a high fee (see plan)')
    s.add_argument('--no-send', action='store_true', help='print its hex instead, to send from a node of your own')
    s.add_argument('--coin', metavar='TXID:VOUT', help='of a vault paid more than once, the one coin to spend (see show)')
    s.add_argument('--leave-rest', action='store_true', help="with --coin: yes, the vault's other coins stay there for good")
    s.set_defaults(f=cmd_send)
    s = sub.add_parser('lock-json', help="a vault as PQSB's lock.json, written 600")
    s.add_argument('vault', type=int); s.add_argument('out'); s.set_defaults(f=cmd_lock_json)
    s = sub.add_parser('serve', help='the web page'); s.add_argument('--port', type=int); s.set_defaults(f=cmd_serve)
    s = sub.add_parser('dev', help='regtest: fund ADDR SATS, mine [N], address')
    s.add_argument('what', choices=('fund', 'mine', 'address')); s.add_argument('args', nargs='*'); s.set_defaults(f=cmd_dev)
    s = sub.add_parser('doctor', help='whether this machine has what the wallet needs: PQSB, its solver and '
                                      'verifier, a folder in memory, the chain'); s.set_defaults(f=cmd_doctor)
    a = p.parse_args()
    changed = qsb2_changed()
    if changed and a.cmd != 'doctor' and not os.environ.get('PQSBW_QSB2_ANY'):
        sys.exit(f"error: PQSB's code in {PQSB_APP} is not the one this version was checked with ({'; '.join(changed)}). "
                 'Nothing runs on it: get the commit the README names, or set PQSBW_QSB2_ANY=1 if you mean to try another')
    try:
        a.f(a)
    except (WalletError, ChainError, ConfigError, ValueError) as e:
        sys.exit(f'error: {e}')


if __name__ == '__main__':
    main()
