"""The whole wallet against the regtest node of tools/regtest.sh: python3 -m tests.test_regtest

New 12 words each run, the wallet in memory: receive, balances, the errors before signing, a spend with change, a spend
of all, the one-spend rule, a vault paid twice, a vault paid after its spend, the wallet opened again from the words
alone, and the same wallet read from an Esplora server (tests/esplora_fake.py) instead of the node."""
import fcntl
import math
import os
import shutil
import tempfile
import time

from pqsbw import bip39
from pqsbw.chain import Bitcoind, ChainError, Esplora, Failover, Unreachable, _esplora_tx, network_of
from pqsbw.core.store import JobFolder, MemoryStore, memory_folder
from pqsbw.wallet import GAP, RESTORE_GAP, Unpaid, Wallet, WalletError, coin_id, fingerprint, plan_id
from qsb2 import p2wsh_tags, solver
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


JOBS = None                 # the JobFolder of the run, in its temporary folder
SIGNED = ['txid', 'hex', 'vault', 'coin', 'payments', 'to', 'amount', 'fee', 'change', 'change_vault', 'vsize', 'tries',
          'seconds', 'signed', 'broadcast']                         # a spend signed here
READ = SIGNED[:-1] + ['broadcast', 'recovered', 'recovered_by']     # one read from the chain


def opened(phrase, src=None, birth=0, jobs=None, like=None):
    """The wallet of phrase, read through src (the node by default). like: a wallet open already, whose memory it
    shares: the same open wallet read through another source, as the browsers of the page share one."""
    w = Wallet('regtest', src or node, phrase, birth, jobs or JOBS)
    if like is not None:
        w.store = like.store
    return w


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


class Down:
    """A chain source that does not answer about any coin."""
    def __init__(self, node):
        self.node = node

    def unspent(self, txid, vout):
        raise Unreachable('down')

    def history(self, spks, start=0):
        raise Unreachable('down')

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
    global JOBS
    tmp = tempfile.mkdtemp(prefix='pqsbw-test-')
    try:
        JOBS = JobFolder(os.path.join(tmp, 'jobs'), made=True)
        phrase = bip39.new_phrase()
        w = opened(phrase)
        assert w.issued == 0 and w.record(0) is None and w.store.state() == dict(issued=0, adopt=True)
        assert os.listdir(tmp) == []                # nothing of a wallet on the disk
        try:
            opened(' '.join(phrase.split()[:11]))
            raise AssertionError('opened with 11 words')
        except ValueError as e:
            assert '12 words' in str(e), e
        refused(lambda: Wallet('testnet', node, phrase), 'runs on regtest, signet, mainnet only')
        assert opened(phrase.upper().replace(' ', '\n')).address(0) == w.address(0)
        assert opened(phrase).check == w.check != opened(bip39.new_phrase()).check
        ws = phrase.split()
        assert w.check_words({0: ws[0].upper(), 5: ws[5], 11: ws[11]})
        assert not w.check_words({0: ws[0], 5: 'zoo' if ws[5] != 'zoo' else 'abandon'}) and not w.check_words({})
        assert not w.check_words({12: 'abandon'})
        print('any 12 words open their wallet, in memory only: ok')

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
        assert s['total'] == dict(confirmed=150_000, incoming=0, incoming_change=0, outgoing=0, with_balance=2, stuck=0, signed=0,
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
        with w.store.vault_lock(0):             # another signing of vault 0 (another browser): this one waits for none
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
        wf = opened(phrase, Estimate(node, 0.4), like=w)     # under 1: counts as 1, the least it signs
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
        wl = opened(phrase, Liar(node, w.spk(1), 10), like=w)
        assert wl.vault(1)['balance'] == 500_000
        refused(lambda: wl.spend(1, [(to, 100_000)]), 'not the one it names')
        wl = opened(phrase, Liar(node, w.spk(1), 10, hex_too=False), like=w)   # the real funding transaction
        refused(lambda: wl.spend(1, [(to, 100_000)]), 'does not pay this vault')
        assert w.record(1) is None and status(w, 1) == 'protected' and w.issued == 2, (w.record(1), w.issued)
        print('a chain source that lies about an amount: ok (nothing signed)')

        # a spend to two addresses, with change to a new vault
        to2 = faucet('getnewaddress')
        r = w.spend(0, [(to, 30_000), (to2, 12_000)])
        assert r['change'] == 100_000 - 42_000 - r['fee'] and r['change_vault'] == 2, r
        assert [p['amount'] for p in r['payments']] == [30_000, 12_000] and r['amount'] == 42_000, r
        assert r['fee'] >= r['vsize'], r
        assert w.record(0) == r and list(r) == SIGNED, list(r)          # kept in memory, before it was returned
        assert os.listdir(JOBS.root) == []      # the solver's job files went with their folder
        assert status(w, 0) == 'signed'
        i_free, _ = w.receive()
        assert i_free not in (0, 2), i_free             # never the change of a spend signed but not broadcast
        refused(lambda: w.spend(0, [(to, 1000)]), 'signed already')
        assert w.scan()['history'][0]['state'] == 'signed'
        w.broadcast(0)
        assert w.record(0) == dict(r, broadcast=w.record(0)['broadcast']) and w.record(0)['broadcast']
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
        # what no spend takes: the smaller coin of the vault paid twice, and the coin paid after the spend
        assert s['total']['stuck'] == 20_000 + 5_000, s['total']
        assert (s['vaults'][i3]['spendable'], s['vaults'][i3]['stuck']) == (21_000, 20_000), s['vaults'][i3]
        assert (s['vaults'][0]['spendable'], s['vaults'][0]['stuck']) == (0, 5_000), s['vaults'][0]
        print('paid twice, paid after the spend: ok')

        # the lock.json of PQSB's tools
        d = w.lock_json(0)
        assert p2wsh_tags.from_json(d).script == w.lock(0).script and d['spent_by'] == r['txid']
        assert w.lock_json(2)['spent_by'] is None
        print('lock.json: ok')

        # the wallet opened again from the words alone (another browser, or after closing): every spend already on the
        # chain is this wallet's
        b = opened(phrase)
        sb = b.scan()
        assert sb['total'] == s['total'], (sb['total'], s['total'])
        assert [v['address'] for v in sb['vaults']] == [v['address'] for v in s['vaults']]
        got = {v['index']: v['status'] for v in sb['vaults']}
        assert got[0] == 'exposed' and got[1] == 'spent' and got[2] == 'protected' and got[i3] == 'repeated', got
        rb = b.record(0)
        assert rb['recovered_by'] == 'import' and rb['txid'] == r['txid'] and rb['hex'] == r['hex'], rb
        assert [(p['to'], p['amount']) for p in rb['payments']] == [(to, 30_000), (to2, 12_000)], rb
        assert (rb['fee'], rb['change'], rb['change_vault'], rb['vsize']) == (r['fee'], r['change'], 2, r['vsize']), rb
        assert list(rb) == READ, list(rb)
        rb1 = b.record(1)                                   # all sent away, no change: still this wallet's
        assert rb1['recovered_by'] == 'import' and rb1['txid'] == r1['txid'], rb1
        assert (rb1['amount'], rb1['fee'], rb1['change'], rb1['change_vault']) == (r1['amount'], r1['fee'], 0, None), rb1
        assert [(p['to'], p['amount']) for p in rb1['payments']] == [(to, r1['amount'])], rb1
        key = lambda h: [(e['kind'], e['txid'], e['vault'], e['amount'], e['height'], e['state']) for e in h]
        assert key(sb['history']) == key(s['history']), (sb['history'], s['history'])
        ho = next(e for e in sb['history'] if e['txid'] == r['txid'])
        assert (ho['kind'], ho['change'], ho['change_vault']) == ('out', r['change'], 2), ho
        assert b.store.state() == dict(issued=b.issued)          # its first scan took the chain's spends
        nxt, _ = b.receive()
        assert nxt == len(sb['vaults']), (nxt, len(sb['vaults']))
        refused(lambda: b.plan(0, [(to, 1000)]), 'signed already')
        refused(lambda: b.plan(1, [(to, 1000)]), 'signed already')
        assert b.scan()['vaults'][0]['record']['recovered'] == rb['recovered']    # a second scan keeps the record
        mine()
        late = opened(phrase, birth=node.tip())         # read from a block after it all: nothing, until it reads earlier
        assert late.scan()['total']['confirmed'] == 0
        late.read_from(0)
        assert late.scan()['total'] == s['total'] and late.record(0)['txid'] == r['txid']
        late.read_from(node.tip())                      # never later than it reads already
        assert late.birth == 0
        # a first block typed too late hides what came before it. The node reads from that block, but a vault is read
        # whole before its address is given and before it is signed: one used earlier is never handed out, and one
        # signed earlier is never signed again. The wallet then reads from the first block
        late = opened(phrase, birth=node.tip())
        assert late.scan()['total']['confirmed'] == 0 and late.issued == 0
        got, _ = late.receive()
        assert late.birth == 0 and got == nxt, (late.birth, got, nxt)
        late = opened(phrase, birth=node.tip())
        refused(lambda: late.plan(0, [(to, 1000)]), 'signed already')
        assert late.birth == 0 and late.record(0)['txid'] == r['txid']
        late = opened(phrase, birth=node.tip())         # and a new one is not one used before that block either
        got, _ = late.receive(new=True)
        assert late.birth == 0 and got == nxt, (late.birth, got, nxt)
        # the fingerprint: of the words alone, the same every time, and another for other words
        assert late.fingerprint == w.fingerprint == fingerprint(bip39.seed(phrase)), (late.fingerprint, w.fingerprint)
        assert len(w.fingerprint) == 9 and w.fingerprint[4] == '-' and w.fingerprint != opened(bip39.new_phrase()).fingerprint
        print('opened again from the words: ok (every spend already on the chain rebuilt, with change or not)')

        # after it opened, spends this copy did not sign: one with change to a new vault comes from another copy of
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
        print('spends from another copy after it opened: ok')

        # a vault paid twice spends one of its coins, the one picked, with a yes to leaving the other: its one
        # signature takes that coin alone, and the other stays there, counted as money that cannot be spent
        phrase2 = bip39.new_phrase()
        w2 = opened(phrase2)
        j, aj = w2.receive()
        fund(aj, 30_000)
        fund(aj, 8_000)
        mine()
        vj = w2.vault(j)
        big, small = sorted(vj['coins'], key=lambda c: -c['value'])
        assert (vj['status'], vj['spendable'], vj['stuck']) == ('repeated', 30_000, 8_000), vj
        refused(lambda: w2.plan(j, [(to, None)]), 'say which')
        refused(lambda: w2.plan(j, [(to, None)], coin='00' * 32 + ':0'), 'has no coin')
        pj = w2.plan(j, [(to, None)], coin=coin_id(big))
        assert pj['coin']['value'] == 30_000 and pj['left'] == 8_000 and pj['amount'] == 30_000 - pj['fee'], pj
        assert plan_id(pj) != plan_id(w2.plan(j, [(to, None)], coin=coin_id(small)))
        refused(lambda: w2.spend(j, [(to, None)], coin=coin_id(big)), 'takes a yes on purpose')
        assert w2.record(j) is None
        rj = w2.spend(j, [(to, None)], coin=coin_id(big), left_ok=True, expect=plan_id(pj))
        assert rj['coin'] == dict(txid=big['txid'], vout=big['vout'], value=30_000) and rj['amount'] == pj['amount'], rj
        vj = w2.vault(j)                                    # signed and not sent: it still shows, to send it
        assert vj['unsent'] and vj['status'] == 'exposed' and w2.scan()['total']['signed'] == 1, vj
        refused(lambda: w2.plan(j, [(to, None)], coin=coin_id(small)), 'signed already')
        w2.broadcast(j)
        mine()
        sj = w2.scan()
        vj = sj['vaults'][j]
        assert (vj['status'], vj['unsent'], vj['confirmed'], vj['spendable'], vj['stuck']) == ('exposed', False, 8_000, 0, 8_000), vj
        assert (sj['total']['confirmed'], sj['total']['stuck'], sj['total']['signed']) == (8_000, 8_000, 0), sj['total']
        o = node.call('getrawtransaction', rj['txid'], 1)
        assert [(i['txid'], i['vout']) for i in o['vin']] == [(big['txid'], big['vout'])], o['vin']
        assert opened(phrase2).scan()['total'] == sj['total']     # and opened again, the same
        # a vault with one coin takes no other coin, and one in the mempool is not picked
        j2, aj2 = w2.receive(new=True)
        fund(aj2, 9_000)
        mine()
        fund(aj2, 7_000)
        c9 = next(c for c in w2.vault(j2)['coins'] if c['value'] == 9_000)
        c7 = next(c for c in w2.vault(j2)['coins'] if c['value'] == 7_000)
        assert (w2.vault(j2)['status'], w2.vault(j2)['spendable']) == ('repeated', 9_000)
        refused(lambda: w2.plan(j2, [(to, None)], coin=coin_id(c7)), 'needs a confirmation first')
        assert w2.plan(j2, [(to, None)], coin=coin_id(c9))['left'] == 7_000
        mine()
        print('a vault paid twice spends the coin picked, the other stays: ok')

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
            assert norm(ex.history(spks, node.tip())) == norm(node.history(spks, 0))   # a server reads it whole, always
            wl = opened(phrase, ex, birth=node.tip())       # so a first block typed too late hides nothing there
            assert wl.scan()['total'] == w.scan()['total'] and wl.record(0)['txid'] == r['txid']
            assert sum(len(t) > 2 for t in [fake.address_txs(ex._address(s))[1] for s in spks]) >= 1   # one took 2 pages
            we = opened(phrase, ex, like=w)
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
            # and a first that did not answer is left alone for a while: each call to it would wait its whole timeout
            assert fo._rest[id(fo.first)] > time.time()
            def never(*a):
                raise AssertionError('a server that is resting was asked first')
            fo.first.tip = never
            assert fo.tip() == node.tip()
            # a queue of any length: the first that answers, and down means no connection in Esplora.CONNECT seconds
            down = Esplora('http://127.0.0.1:9', 'regtest')
            assert Failover(down, Esplora('http://127.0.0.1:9', 'regtest'), ex).tip() == node.tip()
            t0 = time.time()
            try:
                Esplora('http://10.255.255.1:9', 'regtest').tip()       # an address nothing answers at
                raise AssertionError('an address of nobody answered')
            except ChainError as x:
                assert 'cannot reach' in str(x) and time.time() - t0 < Esplora.CONNECT + 2, (x, time.time() - t0)
            try:                                            # a refusal is an answer: not passed to the backup
                Failover(ex, Esplora('http://127.0.0.1:9', 'regtest')).broadcast('00')
                raise AssertionError('broadcast a transaction of one byte')
            except ChainError as x:
                assert 'HTTP 400' in str(x) and 'cannot reach' not in str(x), x
        finally:
            fake.close()
        print('an Esplora server: ok (the same as the node, and a spend sent through it)')

        # leaving forgets: a spend signed and not sent is kept nowhere else, and the wallet opened again does not know
        # it (if it never reaches the chain, the vault is signed again: the price of keeping nothing). Once it is on
        # the chain, in the mempool already, the wallet opened again takes it as its own
        pd = bip39.new_phrase()
        wd = opened(pd)
        fund(wd.receive()[1], 40_000)
        mine()
        rd = wd.spend(0, [(to, 10_000)])
        assert opened(pd).vault(0)['status'] == 'protected' and opened(pd).record(0) is None
        wd.broadcast(0)
        again = opened(pd)
        assert again.scan()['vaults'][0]['status'] == 'outgoing', again.last['vaults'][0]
        assert again.record(0)['txid'] == rd['txid'] and again.record(0)['recovered_by'] == 'import', again.record(0)
        refused(lambda: again.plan(0, [(to, 1_000)]), 'signed already')
        mine()
        assert again.scan()['vaults'][0]['status'] == 'spent'
        print('a spend not sent is forgotten with the wallet, one on the chain is read again: ok')

        # new addresses stop at GAP - 1 unpaid in a row, so the wallet opened again finds every payment; the first
        # scan after it opens, and scan(deep=True), look RESTORE_GAP vaults past the last one used
        pe = bip39.new_phrase()
        we = opened(pe)
        assert we.scan()['total']['confirmed'] == 0                 # its first scan, the one that looks further, is done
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
        assert opened(pe).scan()['total']['confirmed'] == 1_520_000
        print('new addresses stop at GAP - 1 unpaid, and opening looks further: ok')

        # a coin made up by the first server of a Failover: the backup does not show it, so nothing is signed; with
        # both servers honest, it signs
        made = Tx(2, 0)
        made.inputs.append(Input('11' * 32, 0))
        made.outputs.append((5_000_000, we.spk(5)))
        wi = opened(pe, Failover(Inventor(node, we.spk(5), made), node), like=we)
        assert wi.vault(5)['status'] == 'protected' and wi.vault(5)['balance'] == 5_000_000
        refused(lambda: wi.spend(5, [(to, 1_000_000)]), 'does not show the coin of vault 5 confirmed and unspent')
        assert we.record(5) is None and we.vault(5)['status'] == 'waiting'
        # and its job files go to a folder of that signing's own in the folder `jobs` names (one in memory, on a
        # server), 700, removed after
        mem, seen, real = tempfile.mkdtemp(dir=tmp), [], solver.signing_jobs

        def spy(path):
            seen.append((path, oct(os.stat(os.path.dirname(path)).st_mode & 0o777)))
            return real(path)
        solver.signing_jobs = spy
        try:
            rf = opened(pe, Failover(node, node), jobs=JobFolder(mem), like=we).spend(far, [(to, None)])
        finally:
            solver.signing_jobs = real
        assert rf['amount'] == 20_000 - rf['fee'], rf
        assert len(seen) == 1 and os.path.dirname(os.path.dirname(seen[0][0])) == mem, seen
        assert os.path.basename(os.path.dirname(seen[0][0])).startswith('sign-') and seen[0] == (
            os.path.join(os.path.dirname(seen[0][0]), str(far)), '0o700'), seen
        assert os.listdir(mem) == [] and os.listdir(JOBS.root) == []
        we.broadcast(far)
        mine()
        print('a coin one server makes up is not signed: ok')

        # a restore whose source says a coin was spent, by a transaction it made up: its witness does not pass the
        # vault's script, so no record is written, and an honest source shows the coin as it is
        c18 = we.vault(GAP - 2)['coins'][0]
        forged = Tx(2, 0)
        forged.inputs.append(Input(c18['txid'], c18['vout'], witness=[bytes(71), we.lock(GAP - 2).script]))
        forged.outputs.append((1_400_000, bytes.fromhex('0014' + '22' * 20)))
        wg = opened(pe, Forger(node, we.spk(GAP - 2), forged))
        assert wg.scan()['vaults'][GAP - 2]['status'] == 'elsewhere' and wg.record(GAP - 2) is None
        assert opened(pe).vault(GAP - 2)['status'] == 'protected'
        t0 = time.time()
        assert opened(pe)._signed_with_words(far, we.vault(far)['coins'][0]) is not None
        print(f'a spend a source makes up is not adopted: ok (a real one checked in {time.time() - t0:.2f} s)')

        # job files left by a signing whose process died hold a vault's secrets: they go (JobFolder.clean), except
        # those of a signing still running (its lock held) and of one just starting (no lock yet, a new folder)
        root = tempfile.mkdtemp(dir=tmp)
        jf = JobFolder(root)
        dead, busy, young = (os.path.join(root, n) for n in ('sign-dead', 'sign-busy', 'sign-young'))
        for jd in (dead, busy, young):
            os.makedirs(os.path.join(jd, '3.jobs'), mode=0o700)
            open(os.path.join(jd, '3.jobs', 'x.qsbjob'), 'w').write('secret')
        for jd in (dead, busy):
            open(os.path.join(jd, 'lock'), 'w').close()
        fd = os.open(os.path.join(busy, 'lock'), os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            jf.clean()
        finally:
            os.close(fd)
        assert sorted(os.listdir(root)) == ['sign-busy', 'sign-young'], os.listdir(root)
        long_ago = time.time() - JobFolder.STALE - 5
        os.utime(young, (long_ago, long_ago))
        jf.clean()
        assert os.listdir(root) == []
        with jf.signing(5) as path:             # a signing of this process holds its folder: stop() removes it
            os.makedirs(path + '.jobs')
            open(os.path.join(path + '.jobs', 'x.qsbjob'), 'w').write('secret')
            jf.clean()
            assert os.path.exists(os.path.join(path + '.jobs', 'x.qsbjob'))
            jf.stop()
            assert os.listdir(root) == []
        # a vault is signed by one process at a time: its lock, by a name, in the folder both share; it goes after
        with jf.signing(0, 'abc'):
            assert os.listdir(root).count('vault-abc.lock') == 1
            refused(lambda: JobFolder(root).signing(0, 'abc').__enter__(), 'another copy of the wallet is signing that vault')
            with JobFolder(root).signing(1, 'def'):
                pass
        with JobFolder(root).signing(0, 'abc'):
            pass
        assert os.listdir(root) == []
        # a folder in memory is one on a tmpfs: /dev/shm on Linux, never one on a disk
        assert memory_folder(['/proc', None, os.path.join(tmp, 'nowhere')]) is None
        if os.path.isdir('/dev/shm'):
            assert memory_folder(['/dev/shm']) == f'/dev/shm/pqsbw-jobs-{os.getuid()}'
        home = JobFolder(os.path.join(tmp, 'net', 'jobs'), made=True)     # with none, in the network's folder
        with home.signing(0) as path:
            assert os.stat(home.root).st_mode & 0o777 == 0o700 and os.path.dirname(os.path.dirname(path)) == home.root
        # and nothing is signed with a folder of jobs that is not there, a link, or one other users can read, nor
        # with none: before the change vault is reserved
        refused(lambda: JobFolder(os.path.join(tmp, 'nowhere')).signing(0).__enter__(), 'is not there')
        os.chmod(root, 0o750)
        refused(lambda: jf.signing(0).__enter__(), "not a folder of this user's alone")
        os.chmod(root, 0o700)
        os.symlink(root, os.path.join(tmp, 'link'))
        refused(lambda: JobFolder(os.path.join(tmp, 'link')).signing(0).__enter__(), "not a folder of this user's alone")
        for jobs, why in ((JobFolder(os.path.join(tmp, 'nowhere')), 'is not there'), (None, 'no folder for the solver')):
            wn = Wallet('regtest', node, pe, 0, jobs)
            wn.scan()
            n0 = wn.issued
            refused(lambda: wn.spend(GAP - 2, [(to, 1_000)], 2, high_fee_ok=True), why)
            assert wn.issued == n0 and wn.record(GAP - 2) is None, (wn.issued, n0)
        print('job files: a folder for each signing, and those left behind removed: ok')

        # the memory of an open wallet keeps one spend a vault, whatever asks: a second is refused, the first stays
        ms = MemoryStore()
        ms.add_record(3, {'txid': 'ab' * 32})
        refused(lambda: ms.add_record(3, {'txid': 'cd' * 32}), 'vault 3 has a signed spend already')
        assert ms.record(3) == {'txid': 'ab' * 32} and list(ms.records()) == [3]
        print('one spend a vault in memory: ok')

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
            wl = opened(pe, Inventor(lone, we.spk(5), made), like=we)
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
        ph = bip39.new_phrase()
        wh = opened(ph)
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
        wd = opened(ph, Failover(Hider(node, second), node), like=wh)
        assert wd.vault(j)['status'] == 'protected'
        refused(lambda: wd.spend(j, [(to, 10_000)], 2), 'shows 2 coins paid to vault')
        assert wh.record(j) is None
        print('a second payment one server hides is seen: ok')

        # a spend signed and not sent does not make room for more empty addresses: opening again sees only the chain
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

            mine()

            # the second opinion also wants the coin confirmed, with its amount and script, from every server
            for change in ({'confirmed': False}, {'value': c2['value'] + 1}, {'script': '00' * 34}):
                refused(lambda: opened(ph, Failover(node, Unsure(node, c2['txid'], change)), like=wh).spend(2, [(to, 10_000)], 2),
                        'does not show the coin of vault 2 confirmed and unspent')
            # a server that is down says nothing either way: the others decide, as long as one answers; what a
            # server says still stops it, whoever else is down
            for src in (Failover(node, Down(node)), Failover(Down(node), node, Down(node))):
                opened(ph, src, like=wh)._second_opinion(2, c2)
            refused(lambda: opened(ph, Failover(Down(node), Down(node)), like=wh)._second_opinion(2, c2), 'no chain server answers')
            refused(lambda: opened(ph, Failover(Down(node), Unsure(node, c2['txid'], {'confirmed': False})), like=wh)._second_opinion(2, c2),
                    'does not show the coin of vault 2 confirmed and unspent')
            for liar in (Hider(node, c2['txid']), Forger(node, wh.spk(2), made)):    # no coin there, or spent
                refused(lambda: opened(ph, Failover(node, liar), like=wh).spend(2, [(to, 10_000)], 2),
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

        # another phrase sees none of it
        assert opened(bip39.new_phrase()).scan()['vaults'] == []
        print('all passed')
    finally:
        shutil.rmtree(tmp)


if __name__ == '__main__':
    main()
