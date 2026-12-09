"""The whole wallet against the regtest node of tools/regtest.sh: python3 -m tests.test_regtest

New 12 words in a temporary folder each run: receive, balances, the errors before signing, a spend with change, a spend
of all, the one-spend rule, a vault paid twice, a vault paid after its spend, a restore from the words alone, and the
same wallet read from an Esplora server (tests/esplora_fake.py) instead of the node."""
import fcntl
import json
import math
import os
import shutil
import tempfile
import time

from pqsbw import bip39
from pqsbw.chain import Bitcoind, ChainError, Esplora, Failover, _esplora_tx, network_of
from pqsbw.wallet import GAP, RESTORE_GAP, SETTLED, Unpaid, Wallet, WalletError, plan_id
from qsb2 import p2wsh_tags, solver
from tests.test_format import keys, raw
from qsb2.tx import Input, Tx, parse_tx

node = Bitcoind(os.environ.get('REGTEST_RPC', 'http://127.0.0.1:18443'),
                cookie=os.environ.get('REGTEST_COOKIE') or
                os.path.join(os.environ.get('REGTEST_DIR') or os.path.expanduser('~/regtest'), 'regtest', '.cookie'))


def no_cookie():
    """A node with no cookie yet (still starting) is a ChainError the page can show, not a crash."""
    try:
        Bitcoind('http://127.0.0.1:9', cookie='/nonexistent/.cookie').tip()
    except ChainError as e:
        assert 'is the node running?' in str(e), e
    else:
        raise AssertionError('read a cookie that is not there')


WORDS = {}                  # the words of each wallet folder of a run: not kept on the disk, so each opening types them


def create(path, network, phrase, **k):
    """Wallet.create, the words kept here for opening it: Wallet(path, node, words(path))."""
    Wallet.create(path, network, phrase, **k)
    WORDS[path] = phrase


def words(path):
    return WORDS[path]


def faucet(method, *params):
    return node.call(method, *params, wallet='faucet')


def fund(addr, value):
    return faucet('sendtoaddress', addr, f'{value / 1e8:.8f}')


def mine(n=1):
    faucet('generatetoaddress', n, faucet('getnewaddress'))


def refused(f, words):
    try:
        f()
    except WalletError as e:
        assert words in str(e), f'refused, but for another reason: {e}'
        return
    raise AssertionError(f'not refused: expected "{words}"')


def status(w, i):
    return w.vault(i)['status']


class Liar:
    """A chain source that says the coins of one script are worth `times` as much, and sends their funding
    transactions with that amount written in (unless not hex_too: the real ones)."""
    def __init__(self, node, spk, times, hex_too=True):
        self.node, self.spk, self.times, self.hex_too = node, spk, times, hex_too

    def history(self, spks, start=0):
        h = self.node.history(spks, start)
        for c in h.get(self.spk, []):
            c['value'] *= self.times
        return h

    def tx_hex(self, txid, block=None):
        if not self.hex_too:
            return self.node.tx_hex(txid, block)
        tx = parse_tx(bytes.fromhex(self.node.tx_hex(txid, block)))
        tx.outputs = [(v * self.times if spk == self.spk else v, spk) for v, spk in tx.outputs]
        return tx.serialize().hex()

    def __getattr__(self, name):
        return getattr(self.node, name)


class Inventor:
    """A chain source that shows a coin nobody paid: `tx` pays the script, confirmed at the tip."""
    def __init__(self, node, spk, tx):
        self.node, self.spk, self.tx = node, spk, tx

    def history(self, spks, start=0):
        h = self.node.history(spks, start)
        if self.spk in h:
            tip = self.node.tip()
            h[self.spk].append(dict(txid=self.tx.txid(), vout=0, value=self.tx.outputs[0][0], height=tip,
                                    block=node.call('getblockhash', tip), time=int(time.time()), spent_by=None,
                                    spent_height=None, spent_time=None))
        return h

    def tx_hex(self, txid, block=None):
        return self.tx.serialize().hex() if txid == self.tx.txid() else self.node.tx_hex(txid, block)

    def unspent(self, txid, vout):
        if txid == self.tx.txid():
            return dict(value=self.tx.outputs[vout][0], script=self.tx.outputs[vout][1].hex(), confirmed=True)
        return self.node.unspent(txid, vout)

    def __getattr__(self, name):
        return getattr(self.node, name)


class Forger:
    """A chain source that says the coin of one script was spent by `tx`, which it made up."""
    def __init__(self, node, spk, tx):
        self.node, self.spk, self.tx = node, spk, tx

    def history(self, spks, start=0):
        h = self.node.history(spks, start)
        for c in h.get(self.spk, []):
            c.update(spent_by=self.tx.txid(), spent_height=c['height'], spent_time=c['time'],
                     spent_tx=dict(hex=self.tx.serialize().hex(), vsize=self.tx.vsize(),
                                   outputs=[(v, s.hex(), None) for v, s in self.tx.outputs]))
        return h

    def __getattr__(self, name):
        return getattr(self.node, name)


class Unsure:
    """A chain source whose answer about one coin (unspent) has `change` written over it."""
    def __init__(self, node, txid, change):
        self.node, self.txid, self.change = node, txid, change

    def unspent(self, txid, vout):
        got = self.node.unspent(txid, vout)
        return dict(got, **self.change) if got and txid == self.txid else got

    def __getattr__(self, name):
        return getattr(self.node, name)


class Settled:
    """A chain source that says every spend in the mempool, or in the last nine blocks, was mined ten blocks ago."""
    def __init__(self, node):
        self.node = node

    def history(self, spks, start=0):
        h = self.node.history(spks, start)
        tip = self.node.tip()
        for cs in h.values():
            for c in cs:
                if c['spent_by'] and (c['spent_height'] is None or c['spent_height'] > tip - 9):
                    c['spent_height'] = tip - 9
        return h

    def __getattr__(self, name):
        return getattr(self.node, name)


class Hider:
    """A chain source that does not show one transaction: a payment it hides, or has not seen yet."""
    def __init__(self, node, txid):
        self.node, self.txid = node, txid

    def history(self, spks, start=0):
        return {s: [c for c in cs if c['txid'] != self.txid] for s, cs in self.node.history(spks, start).items()}

    def __getattr__(self, name):
        return getattr(self.node, name)


class Estimate:
    """The regtest node, with a fee estimate of its own."""
    def __init__(self, node, rate):
        self.node, self.rate = node, rate

    def fee_rate(self):
        return self.rate

    def __getattr__(self, name):
        return getattr(self.node, name)


def main():
    no_cookie()
    tmp = tempfile.mkdtemp(prefix='pqsbw-test-')
    try:
        phrase = bip39.new_phrase()
        create(os.path.join(tmp, 'a'), 'regtest', phrase)
        w = Wallet(os.path.join(tmp, 'a'), node, words(os.path.join(tmp, 'a')))
        assert oct(os.stat(os.path.join(tmp, 'a', 'wallet.json')).st_mode & 0o777) == '0o600'
        assert oct(os.stat(os.path.join(tmp, 'a')).st_mode & 0o777) == '0o700'
        assert list(json.load(open(os.path.join(tmp, 'a', 'wallet.json')))) == keys('wallet.json')    # the format of 0.9.0
        assert raw(os.path.join(tmp, 'a'), 'state.json') == b'{"issued": 0}\n'
        assert sorted(os.listdir(os.path.join(tmp, 'a'))) == ['state.json', 'vaults', 'wallet.json']

        # the words are kept nowhere: without them the wallet reads its files but shows no vault; others are refused
        bare = Wallet(os.path.join(tmp, 'a'), node)
        assert not bare.opened and w.opened and bare.issued == 0 and bare.record(0) is None
        refused(lambda: bare.address(0), 'not open: this needs its 12 words')
        refused(lambda: bare.scan(), 'not open: this needs its 12 words')
        refused(lambda: Wallet(os.path.join(tmp, 'a'), node, bip39.new_phrase()), 'not the 12 words of this wallet')
        try:
            Wallet(os.path.join(tmp, 'a'), node, ' '.join(phrase.split()[:11]))
            raise AssertionError('opened with 11 words')
        except ValueError as e:
            assert '12 words' in str(e), e
        assert Wallet(os.path.join(tmp, 'a'), node, phrase.upper().replace(' ', '\n')).address(0) == w.address(0)
        ws = phrase.split()
        assert w.check_words({0: ws[0].upper(), 5: ws[5], 11: ws[11]}) and not bare.check_words({0: ws[0]})
        assert not w.check_words({0: ws[0], 5: 'zoo' if ws[5] != 'zoo' else 'abandon'}) and not w.check_words({})
        assert not w.check_words({12: 'abandon'})
        print('the words kept nowhere, and refused if they are not this wallet\'s: ok')

        # receive: a new vault once the last one is paid, the same one while it is not
        i0, a0 = w.receive()
        assert (i0, a0) == w.receive() and i0 == 0
        fund(a0, 100_000)
        i1, a1 = w.receive()
        assert i1 == 1, i1
        fund(a1, 50_000)
        assert status(w, 0) == 'incoming'
        refused(lambda: w.plan(0, [(faucet('getnewaddress'), 1000)]), 'needs a confirmation')
        mine()
        s = w.scan()
        assert s['total'] == dict(confirmed=150_000, incoming=0, incoming_change=0, outgoing=0, with_balance=2, signed=0,
                                  balance=150_000), s['total']
        assert [v['status'] for v in s['vaults']] == ['protected', 'protected'], [v['status'] for v in s['vaults']]
        print('receive and balances: ok')

        # what is refused before any search
        to = faucet('getnewaddress')
        refused(lambda: w.plan(0, [('bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq', 1000)]), 'not an address of regtest')
        refused(lambda: w.plan(0, [('bcrt1qnotanaddress', 1000)]), 'not an address of regtest')
        refused(lambda: w.plan(0, [(to, 100)]), 'under the dust limit')
        refused(lambda: w.plan(0, [(to, 99_000)]), 'is more')
        refused(lambda: w.plan(0, [(to, 1000)], fee_rate=0.5), 'under 1 sat/vB')
        refused(lambda: w.plan(0, [(a0, 1000)]), 'this same vault')
        refused(lambda: w.plan(0, [(to, 1000), (to, 2000)]), 'there twice')
        refused(lambda: w.plan(0, [(to, None), (faucet('getnewaddress'), None)]), 'only one address')
        refused(lambda: w.plan(0, []), 'no address')
        refused(lambda: w.plan(5, [(to, 1000)]), 'holds nothing')
        refused(lambda: w.plan(0, [(to, 1000), (a1, 2000)]), 'address 2 is your vault 1, which was used already')
        assert w.plan(0, [(w.address(7), 1000)])['payments'][0]['amount'] == 1000     # one never used: fine
        with w.store.vault_lock(0):             # another signing of vault 0, in another process: this one waits for none
            refused(lambda: w.spend(0, [(to, 1000)], fee_rate=2, high_fee_ok=True), 'busy')
        assert w.record(0) is None
        print('refusals before signing: ok')

        # fees: a high one is signed only with a yes to it, and a spend only as its plan was checked; change that could
        # not pay for its own spend even at 1 sat/vB goes to the fee, and more goes to a new vault, at any fee rate
        assert [k for k, _ in w.plan(0, [(to, 1_000)], fee_rate=2)['high_fee']] == ['share']
        assert w.plan(0, [(to, 50_000)], fee_rate=2)['high_fee'] == []
        refused(lambda: w.spend(0, [(to, 1_000)], 2), 'is high (share)')
        refused(lambda: w.spend(0, [(to, 50_000)], 2, expect='0' * 32), 'not the one you checked')
        checked = plan_id(w.plan(0, [(to, 50_000)], fee_rate=2))     # the same payments at another rate: another fee
        refused(lambda: w.spend(0, [(to, 50_000)], 3, expect=checked), 'not the one you checked')
        wf = Wallet(os.path.join(tmp, 'a'), Estimate(node, 0.4), words(os.path.join(tmp, 'a')))     # under 1: counts as 1, the least it signs
        assert [k for k, _ in wf.plan(0, [(to, 50_000)], fee_rate=11)['high_fee']] == ['times']
        assert wf.plan(0, [(to, 50_000)], fee_rate=9)['high_fee'] == []
        refused(lambda: w.plan(0, [(to, 1_000)], fee_rate=float('inf')), 'not a number')
        refused(lambda: w.plan(0, [(to, 1_000)], fee_rate=float('nan')), 'not a number')
        pl = w.plan(0, [(to, 50_000)], fee_rate=2)
        worth = math.ceil(1 * w.lock(0).spend_vsize(b'\x00\x20' + bytes(32)))     # its spend at 1 sat/vB
        small = w.plan(0, [(to, 100_000 - pl['fee'] - 331)], fee_rate=2)
        assert (small['change'], small['change_to_fee'], small['fee']) == (0, 331, pl['fee'] + 331), small
        assert small['paid_rate'] == small['fee'] / small['most_vsize'] > 2, small     # the rate paid, change and all
        kept = w.plan(0, [(to, 100_000 - pl['fee'] - worth)], fee_rate=2)
        assert (kept['change'], kept['change_to_fee']) == (worth, 0), (kept, worth)
        hi = w.plan(0, [(to, 50_000)], fee_rate=30)        # change it would cost more to spend at 30 sat/vB: kept
        assert 0 < hi['change'] < 30 * worth and hi['change_to_fee'] == 0 and hi['paid_rate'] <= 30, hi
        base = wf.plan(0, [(to, 50_000)], fee_rate=9)       # change given to the fee counts: more than 10 times the estimate
        over = wf.plan(0, [(to, 100_000 - base['fee'] - (worth - 1))], fee_rate=9)
        assert over['change_to_fee'] == worth - 1 and over['fee_rate'] <= 10 < over['paid_rate'], over
        assert [k for k, _ in over['high_fee']] == ['times'], over
        assert w.record(0) is None and w.issued == 2
        print('fees: a high one takes a yes, a spend is signed as checked, change not worth its spend goes to the fee: ok')

        # a chain source that says a coin is worth ten times more, with the funding transaction rewritten to match: its
        # txid is not the one it names, so nothing is signed and the vault can still make its one spend
        wl = Wallet(os.path.join(tmp, 'a'), Liar(node, w.spk(1), 10), words(os.path.join(tmp, 'a')))
        assert wl.vault(1)['balance'] == 500_000
        refused(lambda: wl.spend(1, [(to, 100_000)]), 'not the one it names')
        wl = Wallet(os.path.join(tmp, 'a'), Liar(node, w.spk(1), 10, hex_too=False), words(os.path.join(tmp, 'a')))   # the real funding transaction
        refused(lambda: wl.spend(1, [(to, 100_000)]), 'does not pay this vault')
        assert w.record(1) is None and status(w, 1) == 'protected' and w.issued == 2, (w.record(1), w.issued)
        print('a chain source that lies about an amount: ok (nothing signed)')

        # a spend to two addresses, with change to a new vault
        to2 = faucet('getnewaddress')
        r = w.spend(0, [(to, 30_000), (to2, 12_000)])
        assert r['change'] == 100_000 - 42_000 - r['fee'] and r['change_vault'] == 2, r
        assert [p['amount'] for p in r['payments']] == [30_000, 12_000] and r['amount'] == 42_000, r
        assert r['fee'] >= r['vsize'], r
        assert oct(os.stat(os.path.join(tmp, 'a', 'vaults', '0.json')).st_mode & 0o777) == '0o600'
        assert raw(os.path.join(tmp, 'a'), 'vaults/0.json') == (json.dumps(r, indent=1) + '\n').encode()
        assert list(r) == keys('vaults/1.json'), list(r)                 # a spend signed here, as 0.8.8 wrote it
        assert status(w, 0) == 'signed'
        i_free, _ = w.receive()
        assert i_free not in (0, 2), i_free             # never the change of a spend signed but not broadcast
        refused(lambda: w.spend(0, [(to, 1000)]), 'signed already')
        assert w.scan()['history'][0]['state'] == 'signed'
        w.broadcast(0)
        assert raw(os.path.join(tmp, 'a'), 'vaults/0.json') == (json.dumps(dict(r, broadcast=w.record(0)['broadcast']), indent=1) + '\n').encode()
        assert status(w, 0) == 'outgoing' and status(w, 2) == 'incoming'
        t = w.scan()['total']
        assert t['outgoing'] == 42_000 + r['fee'] and t['incoming_change'] == r['change'], t
        mine()
        assert status(w, 0) == 'spent' and status(w, 2) == 'protected', (w.vault(0), w.vault(2), node.call('getrawmempool'))
        refused(lambda: w.spend(0, [(to, 1000)]), 'signed already')
        out = node.call('getrawtransaction', r['txid'], 1)['vout']
        assert [(int(o['value'] * 10**8), o['scriptPubKey']['address']) for o in out[:2]] == [(30_000, to), (12_000, to2)], out
        print(f"spend to two addresses with change: ok ({r['vsize']} vB, fee {r['fee']}, {r['tries']:,} tries in {r['seconds']} s)")

        # a spend of all, with no change
        r1 = w.spend(1, [(to, None)])
        assert r1['change'] == 0 and r1['change_vault'] is None and r1['amount'] == 50_000 - r1['fee'], r1
        w.broadcast(1)
        mine()
        assert status(w, 1) == 'spent'
        print('spend of all: ok')

        # a vault paid twice, and a vault paid after its spend
        i3, a3 = w.receive()
        assert i3 == i_free, (i3, i_free)
        fund(a3, 20_000)
        fund(a3, 21_000)
        fund(a0, 5_000)
        mine()
        assert status(w, i3) == 'repeated' and status(w, 0) == 'exposed', (status(w, i3), status(w, 0))
        refused(lambda: w.plan(i3, [(to, 1000)]), 'paid 2 times')
        refused(lambda: w.plan(0, [(to, 1000)]), 'signed already')
        s = w.scan()
        want = 100_000 - 42_000 - r['fee'] + 20_000 + 21_000 + 5_000
        assert s['total']['confirmed'] == want, (s['total'], want)
        print('paid twice, paid after the spend: ok')

        # the lock.json of PQSB's tools
        d = w.lock_json(0)
        assert p2wsh_tags.from_json(d).script == w.lock(0).script and d['spent_by'] == r['txid']
        assert w.lock_json(2)['spent_by'] is None
        print('lock.json: ok')

        # a restore from the words alone, in another folder: every spend already on the chain is this wallet's
        create(os.path.join(tmp, 'b'), 'regtest', phrase, restore=True)
        b = Wallet(os.path.join(tmp, 'b'), node, words(os.path.join(tmp, 'b')))
        sb = b.scan()
        assert sb['total'] == s['total'], (sb['total'], s['total'])
        assert [v['address'] for v in sb['vaults']] == [v['address'] for v in s['vaults']]
        got = {v['index']: v['status'] for v in sb['vaults']}
        assert got[0] == 'exposed' and got[1] == 'spent' and got[2] == 'protected' and got[i3] == 'repeated', got
        rb = b.record(0)
        assert rb['recovered_by'] == 'import' and rb['txid'] == r['txid'] and rb['hex'] == r['hex'], rb
        assert [(p['to'], p['amount']) for p in rb['payments']] == [(to, 30_000), (to2, 12_000)], rb
        assert (rb['fee'], rb['change'], rb['change_vault'], rb['vsize']) == (r['fee'], r['change'], 2, r['vsize']), rb
        assert oct(os.stat(os.path.join(tmp, 'b', 'vaults', '0.json')).st_mode & 0o777) == '0o600'
        assert list(rb) == keys('vaults/0.json'), list(rb)               # a spend adopted on import, as 0.8.8 wrote it
        rb1 = b.record(1)                                   # all sent away, no change: still this wallet's
        assert rb1['recovered_by'] == 'import' and rb1['txid'] == r1['txid'], rb1
        assert (rb1['amount'], rb1['fee'], rb1['change'], rb1['change_vault']) == (r1['amount'], r1['fee'], 0, None), rb1
        assert [(p['to'], p['amount']) for p in rb1['payments']] == [(to, r1['amount'])], rb1
        key = lambda h: [(e['kind'], e['txid'], e['vault'], e['amount'], e['height'], e['state']) for e in h]
        assert key(sb['history']) == key(s['history']), (sb['history'], s['history'])
        ho = next(e for e in sb['history'] if e['txid'] == r['txid'])
        assert (ho['kind'], ho['change'], ho['change_vault']) == ('out', r['change'], 2), ho
        assert raw(os.path.join(tmp, 'b'), 'state.json') == (json.dumps(dict(issued=b.issued)) + '\n').encode()
        nxt, _ = b.receive()
        assert nxt == len(sb['vaults']), (nxt, len(sb['vaults']))
        refused(lambda: b.plan(0, [(to, 1000)]), 'signed already')
        refused(lambda: b.plan(1, [(to, 1000)]), 'signed already')
        assert b.scan()['vaults'][0]['record']['recovered'] == rb['recovered']    # a second scan keeps the record
        print('restore from the words: ok (every spend already on the chain rebuilt, with change or not)')

        # after the import, spends this copy did not sign: one with change to a new vault comes from another copy of
        # the words; one that sends it all away shows as 'elsewhere'
        r2 = w.spend(2, [(to, 10_000)])
        w.broadcast(2)
        n, an = w.receive()
        fund(an, 12_000)
        mine()
        r3 = w.spend(n, [(to, None)])
        w.broadcast(n)
        mine()
        sb2 = b.scan()
        got = {v['index']: v['status'] for v in sb2['vaults']}
        assert got[2] == 'spent' and b.record(2)['recovered_by'] == 'change', (got, b.record(2))
        assert b.record(2)['change_vault'] == r2['change_vault'] and got[r2['change_vault']] == 'protected', got
        assert got[n] == 'elsewhere' and b.record(n) is None, (got, n)
        assert sb2['total'] == w.scan()['total'] and r3['change'] == 0
        print('spends from another copy after the import: ok')

        # the same wallet read from an Esplora server: the same coins, spends and totals as from the node, a mempool
        # payment included; a spend signed and sent through it. The server answers in pages of 2 and is busy at first.
        from tests.esplora_fake import FakeEsplora
        fake = FakeEsplora(node, page=2, busy=1)
        try:
            ex = Esplora(fake.url, 'regtest')
            ex.PAGE = 2
            m, am = w.receive()
            fund(am, 6_000)                                 # in the mempool
            spks = [w.spk(i) for i in range(m + 3)]

            def norm(h):
                return {s.hex(): sorted((c['txid'], c['vout'], c['value'], c['height'], c['block'],
                                         c['time'] if c['height'] is not None else None, c['spent_by'],
                                         c['spent_height'], c['spent_time'] if c['spent_height'] is not None else None,
                                         c.get('spent_tx')) for c in coins) for s, coins in h.items()}
            assert norm(ex.history(spks, w.birth)) == norm(node.history(spks, w.birth))
            assert sum(len(t) > 2 for t in [fake.address_txs(ex._address(s))[1] for s in spks]) >= 1   # one took 2 pages
            we = Wallet(os.path.join(tmp, 'a'), ex, words(os.path.join(tmp, 'a')))
            se, sn = we.scan(), w.scan()
            assert se['total'] == sn['total'] and [(v['index'], v['status'], v['balance']) for v in se['vaults']] == \
                [(v['index'], v['status'], v['balance']) for v in sn['vaults']], (se['total'], sn['total'])
            assert ex.fee_rate() == 2.0 and ex.first_block() == 0 and ex.syncing() is None
            assert ex.tx_hex(r['txid']) == node.tx_hex(r['txid'], fake.where.get(r['txid']))
            mine()
            k = next(v['index'] for v in we.scan()['vaults'] if v['status'] == 'protected')
            rk = we.spend(k, [(to, 2_000)], high_fee_ok=True)
            assert we.broadcast(k) == rk['txid']
            mine()
            assert {v['index']: v['status'] for v in w.scan()['vaults']}[k] == 'spent'
            try:
                Esplora('http://127.0.0.1:9', 'regtest').tip()
                raise AssertionError('read a server that is not there')
            except ChainError as x:
                assert 'cannot reach the Esplora server' in str(x), x
            assert network_of(ex) == network_of(node) == 'regtest'      # block 0 says which chain a source is on
            good = {'txid': 'ab' * 32, 'weight': 800, 'vin': [{}], 'vout': [{'value': 1, 'scriptpubkey': '00'}],
                    'status': {'confirmed': True, 'block_height': 5, 'block_hash': 'cd' * 32}}
            assert _esplora_tx(good) and not _esplora_tx(dict(good, status=dict(good['status'], block_height='x')))
            assert not _esplora_tx(dict(good, txid='zz')) and not _esplora_tx({'txid': 'ab' * 32})
            fo = Failover(Esplora('http://127.0.0.1:9', 'regtest'), ex)    # the first does not answer: the backup does
            assert fo.tip() == node.tip() and norm(fo.history(spks, w.birth)) == norm(node.history(spks, w.birth))
            try:                                            # a refusal is an answer: not passed to the backup
                Failover(ex, Esplora('http://127.0.0.1:9', 'regtest')).broadcast('00')
                raise AssertionError('broadcast a transaction of one byte')
            except ChainError as x:
                assert 'HTTP 400' in str(x) and 'cannot reach' not in str(x), x
        finally:
            fake.close()
        print('an Esplora server: ok (the same as the node, and a spend sent through it)')

        # closing waits until the wallet's spends are confirmed; a close cut short leaves a wallet that adopts its
        # spends again from the chain, as after an import
        create(os.path.join(tmp, 'd'), 'regtest', bip39.new_phrase())
        wd = Wallet(os.path.join(tmp, 'd'), node, words(os.path.join(tmp, 'd')))
        fund(wd.receive()[1], 40_000)
        mine()
        rd = wd.spend(0, [(to, 10_000)])
        refused(wd.forget, 'signed and not sent')
        wd.broadcast(0)
        refused(wd.forget, 'not confirmed yet')
        assert wd.unsettled() == ([], [0])
        mine()
        assert wd.unsettled() == ([], [])
        unlink = os.unlink

        def cut(path, *a, **k):
            if str(path).endswith('wallet.json'):   # the spends erased, wallet.json and state.json not yet
                raise OSError('cut short')
            return unlink(path, *a, **k)
        os.unlink = cut
        try:
            wd.forget()
            raise AssertionError('the close was not cut short')
        except OSError:
            pass
        finally:
            os.unlink = unlink
        assert wd.record(0) is None and json.load(open(os.path.join(tmp, 'd', 'state.json'))).get('adopt') is True
        wd = Wallet(os.path.join(tmp, 'd'), node, words(os.path.join(tmp, 'd')))
        assert wd.scan()['vaults'][0]['status'] == 'spent', wd.last['vaults'][0]
        assert wd.record(0)['txid'] == rd['txid'] and wd.record(0)['recovered_by'] == 'import', wd.record(0)
        wd.forget()
        assert sorted(os.listdir(os.path.join(tmp, 'd'))) == ['vaults'] and not os.listdir(os.path.join(tmp, 'd', 'vaults'))
        assert not wd.opened and not wd.check_words({0: words(os.path.join(tmp, 'd')).split()[0]})    # nor in the object
        print('closing waits for confirmations, and a close cut short adopts again: ok')

        # new addresses stop at GAP - 1 unpaid in a row, so a restore from the words finds every payment; the first
        # scan after an import, and scan(deep=True), look RESTORE_GAP vaults past the last one used
        pe = bip39.new_phrase()
        create(os.path.join(tmp, 'e'), 'regtest', pe)
        we = Wallet(os.path.join(tmp, 'e'), node, words(os.path.join(tmp, 'e')))
        assert we.receive()[0] == 0
        for k in range(1, GAP - 1):
            assert we.receive(new=True)[0] == k
        refused(lambda: we.receive(new=True), f'{GAP - 1} addresses given in a row have not been paid')
        assert we.receive()[0] == 0 and we.issued == GAP - 1        # the first unpaid one, as before
        fund(we.address(GAP - 2), 1_500_000)                        # the last one given is paid: one more can be given
        assert we.receive(new=True)[0] == GAP - 1
        mine()
        assert 'rate' in [k for k, _ in we.plan(GAP - 2, [(to, 1_000_000)], fee_rate=150)['high_fee']]
        far = GAP + RESTORE_GAP // 2
        fund(we.address(far), 20_000)                               # where no address is given any more
        mine()
        assert we.scan()['total']['confirmed'] == 1_500_000
        assert we.scan(deep=True)['total']['confirmed'] == 1_520_000 and we.issued == far + 1, we.issued
        assert we.scan()['total']['confirmed'] == 1_520_000         # known from now on
        create(os.path.join(tmp, 'f'), 'regtest', pe, restore=True)
        assert Wallet(os.path.join(tmp, 'f'), node, words(os.path.join(tmp, 'f'))).scan()['total']['confirmed'] == 1_520_000
        print('new addresses stop at GAP - 1 unpaid, and a restore looks further: ok')

        # a coin made up by the first server of a Failover: the backup does not show it, so nothing is signed; with
        # both servers honest, it signs
        made = Tx(2, 0)
        made.inputs.append(Input('11' * 32, 0))
        made.outputs.append((5_000_000, we.spk(5)))
        wi = Wallet(os.path.join(tmp, 'e'), Failover(Inventor(node, we.spk(5), made), node), words(os.path.join(tmp, 'e')))
        assert wi.vault(5)['status'] == 'protected' and wi.vault(5)['balance'] == 5_000_000
        refused(lambda: wi.spend(5, [(to, 1_000_000)]), 'does not show the coin of vault 5 confirmed and unspent')
        assert we.record(5) is None and we.vault(5)['status'] == 'waiting'
        # and its job files go to the folder `jobs` names (one in memory, on a server), not to the wallet's folder
        mem, seen, real = tempfile.mkdtemp(dir=tmp), [], solver.signing_jobs
        solver.signing_jobs = lambda path: seen.append(path) or real(path)
        try:
            rf = Wallet(os.path.join(tmp, 'e'), Failover(node, node), words(os.path.join(tmp, 'e')), mem).spend(far, [(to, None)])
        finally:
            solver.signing_jobs = real
        assert rf['amount'] == 20_000 - rf['fee'], rf
        own = os.listdir(mem)
        assert len(own) == 1 and own[0].startswith('e-') and seen == [os.path.join(mem, own[0], str(far))], (own, seen)
        assert os.listdir(os.path.join(mem, own[0])) == [] and os.stat(os.path.join(mem, own[0])).st_mode & 0o777 == 0o700
        assert not os.path.exists(os.path.join(tmp, 'e', 'vaults', f'{far}.jobs'))
        we.broadcast(far)
        mine()
        print('a coin one server makes up is not signed: ok')

        # a restore whose source says a coin was spent, by a transaction it made up: its witness does not pass the
        # vault's script, so no record is written, and an honest source shows the coin as it is
        c18 = we.vault(GAP - 2)['coins'][0]
        forged = Tx(2, 0)
        forged.inputs.append(Input(c18['txid'], c18['vout'], witness=[bytes(71), we.lock(GAP - 2).script]))
        forged.outputs.append((1_400_000, bytes.fromhex('0014' + '22' * 20)))
        create(os.path.join(tmp, 'g'), 'regtest', pe, restore=True)
        wg = Wallet(os.path.join(tmp, 'g'), Forger(node, we.spk(GAP - 2), forged), words(os.path.join(tmp, 'g')))
        assert wg.scan()['vaults'][GAP - 2]['status'] == 'elsewhere' and wg.record(GAP - 2) is None
        assert Wallet(os.path.join(tmp, 'g'), node, words(os.path.join(tmp, 'g'))).vault(GAP - 2)['status'] == 'protected'
        t0 = time.time()
        assert Wallet(os.path.join(tmp, 'g'), node, words(os.path.join(tmp, 'g')))._signed_with_words(far, we.vault(far)['coins'][0]) is not None
        print(f'a spend a source makes up is not adopted: ok (a real one checked in {time.time() - t0:.2f} s)')

        # job files left by a signing whose process died hold a vault's secrets: opening the wallet removes them,
        # except while that vault is being signed (its lock is held)
        left, busy = (os.path.join(tmp, 'e', 'vaults', f'{n}.jobs') for n in (3, 4))
        for jd in (left, busy):
            os.makedirs(jd, mode=0o700)
            open(os.path.join(jd, 'x.qsbjob'), 'w').write('secret')
        fd = os.open(os.path.join(tmp, 'e', 'vaults', '4.lock'), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            Wallet(os.path.join(tmp, 'e'), node, words(os.path.join(tmp, 'e')))
        finally:
            os.close(fd)
        assert not os.path.exists(left) and os.path.exists(os.path.join(busy, 'x.qsbjob'))
        Wallet(os.path.join(tmp, 'e'), node, words(os.path.join(tmp, 'e')))
        assert not os.path.exists(busy)
        # with `jobs`, those in the wallet's folder there go too, and those of the vaults folder (a process without it)
        mem = tempfile.mkdtemp(dir=tmp)
        st = Wallet(os.path.join(tmp, 'e'), node, jobs=mem).store
        sub = os.path.dirname(st.jobs(3))
        for jd in (st.jobs(3) + '.jobs', os.path.join(tmp, 'e', 'vaults', '6.jobs')):
            os.makedirs(jd, mode=0o700)
            open(os.path.join(jd, 'x.qsbjob'), 'w').write('secret')
        Wallet(os.path.join(tmp, 'e'), node, jobs=mem)
        assert os.listdir(sub) == [] and not os.path.exists(os.path.join(tmp, 'e', 'vaults', '6.jobs'))
        # and nothing is signed with a folder of jobs that is not there, a link, or one other users can read
        refused(lambda: Wallet(os.path.join(tmp, 'e'), node, jobs=os.path.join(tmp, 'nowhere')).store.jobs(0), 'is not there')
        os.chmod(sub, 0o750)
        refused(lambda: st.jobs(0), "not a folder of this user's alone")
        os.rmdir(sub)
        os.symlink(mem, sub)
        refused(lambda: st.jobs(0), "not a folder of this user's alone")
        os.unlink(sub)
        print('job files left behind are removed on opening: ok')

        # a single Esplora server, not one's own, is not believed alone: the network's default servers are asked too
        # (a second fake stands for them here, regtest having none); one's own server, a node, or the default pair are
        # asked alone
        from pqsbw import chain as chainmod
        from tests.esplora_fake import FakeEsplora
        one, other = FakeEsplora(node), FakeEsplora(node)
        chainmod.DEFAULT_ESPLORA['regtest'] = other.url
        try:
            lone = Esplora(one.url, 'regtest')
            assert [s.url for s in chainmod.witnesses(lone, 'regtest')] == [one.url, other.url]
            assert [s.url for s in chainmod.witnesses(Esplora(one.url, 'regtest', mine=True), 'regtest')] == [one.url]
            assert chainmod.witnesses(node, 'regtest') == [node]
            assert chainmod.witnesses(Failover(lone, node), 'regtest') == [lone, node]
            wl = Wallet(os.path.join(tmp, 'e'), Inventor(lone, we.spk(5), made), words(os.path.join(tmp, 'e')))
            assert wl.vault(5)['status'] == 'protected'
            refused(lambda: wl.spend(5, [(to, 1_000_000)]), 'mark it so in Preferences')
            assert we.record(5) is None
            assert Esplora(one.url, 'regtest').unspent('ab' * 32, 0) is None         # a transaction it does not know
        finally:
            del chainmod.DEFAULT_ESPLORA['regtest']
            one.close()
            other.close()
        print('a single server is not believed alone: ok')

        # the change never lands on a vault of this wallet that the same spend pays (an address this copy had not
        # given yet), and a signed spend that pays one keeps it from being handed out
        create(os.path.join(tmp, 'h'), 'regtest', bip39.new_phrase())
        wh = Wallet(os.path.join(tmp, 'h'), node, words(os.path.join(tmp, 'h')))
        assert wh.receive(new=True)[0] == 0
        fund(wh.address(0), 200_000)
        mine()
        worth_h = math.ceil(wh.lock(0).spend_vsize(b'\x00\x20' + bytes(32)))    # change given to the fee: over 100 sat/vB
        base = wh.plan(0, [(to, 10_000)], 99)
        over = wh.plan(0, [(to, 200_000 - base['fee'] - (worth_h - 1))], 99)
        assert over['change_to_fee'] == worth_h - 1 and over['fee_rate'] <= 100 < over['paid_rate'], over
        assert 'rate' in [k for k, _ in over['high_fee']], over
        print('a high fee is the rate paid, change given to the fee and all: ok')
        rh = wh.spend(0, [(wh.address(1), 50_000)], 2)
        assert rh['change_vault'] == 2 and 1 in wh._reserved() and wh.issued == 3, (rh['change_vault'], wh.issued)
        wh.broadcast(0)
        mine()
        assert status(wh, 1) == 'protected' and status(wh, 2) == 'protected'
        print('the change never lands on a vault the spend pays: ok')

        # a vault paid twice whose second payment the first server hides (or has not seen yet): the backup shows both,
        # so nothing is signed; with an honest source the vault shows as paid twice and is refused before
        j = wh.receive(new=True)[0]
        fund(wh.address(j), 30_000)
        second = fund(wh.address(j), 40_000)
        mine()
        refused(lambda: wh.plan(j, [(to, 10_000)], 2), 'paid 2 times')
        wd = Wallet(os.path.join(tmp, 'h'), Failover(Hider(node, second), node), words(os.path.join(tmp, 'h')))
        assert wd.vault(j)['status'] == 'protected'
        refused(lambda: wd.spend(j, [(to, 10_000)], 2), 'shows 2 coins paid to vault')
        assert wh.record(j) is None
        print('a second payment one server hides is seen: ok')

        # a spend signed and not sent does not make room for more empty addresses: a restore sees only the chain
        for _ in range(GAP + 5):
            try:
                wh.receive(new=True)
            except Unpaid:
                break
        else:
            raise AssertionError('no limit on new addresses')
        r1 = wh.spend(1, [(to, 10_000)], 2)
        assert r1['change_vault'] == wh.issued - 1, (r1['change_vault'], wh.issued)
        refused(lambda: wh.receive(new=True), 'have not been paid yet')
        print('a spend not sent does not reset the address limit: ok')

        # what each source says of a coin: unspent until spent, in the mempool or in a block
        from tests.esplora_fake import FakeEsplora
        fake = FakeEsplora(node)
        try:
            ex = Esplora(fake.url, 'regtest')
            c1, c0, c2 = (wh.vault(k)['coins'][0] for k in (1, 0, 2))
            want = dict(value=c1['value'], script=wh.spk(1).hex(), confirmed=True)
            assert node.unspent(c1['txid'], c1['vout']) == ex.unspent(c1['txid'], c1['vout']) == want
            wh.broadcast(1)
            assert node.unspent(c1['txid'], c1['vout']) is None and ex.unspent(c1['txid'], c1['vout']) is None
            alone = ex.history([wh.spk(1)])[wh.spk(1)][0]     # the vault asked alone: its spend in the mempool shows
            assert (alone['spent_by'], alone['spent_height']) == (wh.record(1)['txid'], None), alone
            assert node.unspent(c0['txid'], c0['vout']) is None and ex.unspent(c0['txid'], c0['vout']) is None
            print('unspent, on a node and an Esplora server: ok')

            # Close asks every server: a first one that says the spend in the mempool is confirmed is not enough
            refused(lambda: Wallet(os.path.join(tmp, 'h'), Failover(Settled(node), node), words(os.path.join(tmp, 'h'))).forget(),
                    'does not show the spend of vault 1 with 1 confirmation yet')
            assert os.path.exists(os.path.join(tmp, 'h', 'wallet.json')) and wh.record(1)
            other = FakeEsplora(node)       # one Esplora server, not one's own: the network's default is asked too
            chainmod.DEFAULT_ESPLORA['regtest'] = other.url
            try:
                refused(lambda: Wallet(os.path.join(tmp, 'h'), Settled(Esplora(fake.url, 'regtest')), words(os.path.join(tmp, 'h'))).forget(),
                        f'{other.url} does not show the spend of vault 1 with 1 confirmation yet')
            finally:
                del chainmod.DEFAULT_ESPLORA['regtest']
                other.close()
            assert os.path.exists(os.path.join(tmp, 'h', 'wallet.json')) and wh.record(1)
            mine()
            SETTLED['regtest'] = 3          # the confirmations are counted, not only the spend being in a block
            try:
                refused(lambda: Wallet(os.path.join(tmp, 'h'), Failover(Settled(node), node), words(os.path.join(tmp, 'h'))).forget(),
                        'does not show the spend of vault 1 with 3 confirmations yet')
            finally:
                del SETTLED['regtest']
            assert os.path.exists(os.path.join(tmp, 'h', 'wallet.json')) and wh.record(1)
            print('Close asks every server about the confirmations, and counts them: ok')

            # the second opinion also wants the coin confirmed, with its amount and script, from every server
            hw = os.path.join(tmp, 'h')
            for change in ({'confirmed': False}, {'value': c2['value'] + 1}, {'script': '00' * 34}):
                refused(lambda: Wallet(hw, Failover(node, Unsure(node, c2['txid'], change)), words(hw)).spend(2, [(to, 10_000)], 2),
                        'does not show the coin of vault 2 confirmed and unspent')
            for liar in (Hider(node, c2['txid']), Forger(node, wh.spk(2), made)):    # no coin there, or spent
                refused(lambda: Wallet(hw, Failover(node, liar), words(hw)).spend(2, [(to, 10_000)], 2),
                        'does not show the coin of vault 2 as the only one, unspent')
            assert wh.record(2) is None
            print('the second opinion compares every part of the coin: ok')

            # a spend read from the chain is the one it names, and its witness ends with the vault's script
            c0 = wh.vault(0)['coins'][0]
            assert wh._signed_with_words(0, c0) is not None
            assert wh._signed_with_words(0, dict(c0, spent_by='00' * 32)) is None
            t0 = parse_tx(bytes.fromhex(c0['spent_tx']['hex']))
            t0.inputs[0].witness[-1] = t0.inputs[0].witness[-1] + b'\x00'      # the txid does not cover the witness
            assert t0.txid() == c0['spent_by']
            assert wh._signed_with_words(0, dict(c0, spent_tx=dict(c0['spent_tx'], hex=t0.serialize().hex()))) is None
            print('a recovered spend is checked part by part: ok')

            # Esplora answers in another shape: a clear ChainError, or no estimate
            fake.mangle = lambda txs: [dict(t, status=dict(t['status'], block_height='x')) if t['status'].get('confirmed')
                                       else t for t in txs]
            refused_chain = lambda: ex.history([wh.spk(0)])
            for mangle in (fake.mangle, lambda txs: {'error': 'x'}, lambda txs: ['x']):
                fake.mangle = mangle
                try:
                    refused_chain()
                except ChainError as e:
                    assert 'in a form no Esplora server gives' in str(e), e
                else:
                    raise AssertionError('an Esplora answer in another shape was taken')
            fake.mangle = None
            for fees in ([1, 2], {'6': 'x'}, {'6': -1}, 'x'):
                fake.fees = fees
                assert ex.fee_rate() is None, fees
            print('Esplora answers in another shape: ok')
        finally:
            fake.close()

        # a vault of this wallet that a spend signed here pays, not sent yet, takes no payment from another spend: both
        # would land on it, and a vault paid twice cannot be spent
        cv = wh.record(1)['change_vault']
        assert status(wh, 2) == 'protected' and status(wh, cv) == 'protected', (status(wh, 2), status(wh, cv))
        dest = wh.issued                    # a vault of this wallet not handed out yet
        wh.spend(2, [(wh.address(dest), 20_000)], 2)
        refused(lambda: wh.plan(cv, [(wh.address(dest), 20_000)], 2), f'your vault {dest}, which was used already')
        wh.broadcast(2)
        mine()
        print('a vault a signed spend pays takes no second payment: ok')

        # a spend record that cannot be read stops the whole wallet, and says so
        shutil.copytree(os.path.join(tmp, 'h'), os.path.join(tmp, 'h2'))
        with open(os.path.join(tmp, 'h2', 'vaults', '0.json'), 'r+') as f:
            f.truncate(40)
        refused(lambda: Wallet(os.path.join(tmp, 'h2'), node, words(os.path.join(tmp, 'h'))).scan(), 'the whole wallet stops here')
        print('a record that cannot be read: ok')

        # Close removes job files a dead signing left
        jd = os.path.join(tmp, 'h', 'vaults', '7.jobs')
        os.makedirs(jd, mode=0o700)
        open(os.path.join(jd, 'x.qsbjob'), 'w').write('secret')
        Wallet(os.path.join(tmp, 'h'), node, words(os.path.join(tmp, 'h')))         # opening removes them already: put them back, as a crash would
        os.makedirs(jd, mode=0o700)
        open(os.path.join(jd, 'x.qsbjob'), 'w').write('secret')
        wh.forget()
        assert not os.path.exists(jd) and not os.path.exists(os.path.join(tmp, 'h', 'wallet.json'))
        print('Close leaves no job files: ok')

        # another phrase sees none of it
        create(os.path.join(tmp, 'c'), 'regtest', bip39.new_phrase())
        assert Wallet(os.path.join(tmp, 'c'), node, words(os.path.join(tmp, 'c'))).scan()['vaults'] == []
        print('all passed')
    finally:
        shutil.rmtree(tmp)


if __name__ == '__main__':
    main()
