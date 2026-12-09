"""The wallet: vaults from 12 words, their coins from the chain, and one spend per vault.

Files, in the data directory (700), every one written 600:
    seed.json        the 12 words and the network (a prototype: plain, not encrypted)
    state.json       how many addresses have been handed out ('issued'); nothing secret
    vaults/<i>.json  the spend of vault i, written before it is shown: a vault is signed once, ever
    vaults/<i>.lock  held while vault i signs
    vaults/<i>.jobs/ the solver's job files while vault i signs (they hold its secrets): removed after, and on opening

Nothing else is kept: the vaults come back from the words, and their coins from the chain.
"""
import contextlib
import fcntl
import hashlib
import json
import math
import os
import struct
import tempfile
import time

from . import bip39, derive
from .chain import ChainError, sources, witnesses

from .config import NETWORKS, qsb2_network
from qsb2 import check, model, p2wsh_tags, solver           # noqa: E402  (pqsbw puts PQSB on the path)
from qsb2.tx import Input, Tx, dust, parse_tx, script_of_address

GAP = 20                    # unused vaults scanned past the last one used or handed out
RESTORE_GAP = 100           # the same, at the first scan after an import and when asked to look further
CHANGE_VBYTES = 43          # one P2WSH output: 8 bytes of value, 1 of length, 34 of script
FALLBACK_FEE_RATE = {'regtest': 2.0, 'signet': 1.0}   # sat/vB when a test node has no estimate
SETTLED = {'mainnet': 6}    # confirmations before a spend counts as done for closing the wallet; 1 on the test networks
LEAST_RATE = 1                  # sat/vB: change that could not pay its own spend even at this rate goes to the fee
HIGH_FEE_SHARE = 0.25       # a fee above a quarter of what leaves the wallet,
HIGH_FEE_TIMES = 10         # a rate above ten times the chain source's estimate,
HIGH_FEE_RATE = 100         # or above 100 sat/vB is signed only with a yes to it on purpose


class WalletError(Exception):
    pass


class Unpaid(WalletError):
    """No new address: the last ones handed out are not paid yet, and a wallet restored from the words would not look
    past them."""
    def __init__(self, n):
        super().__init__(f'{n} addresses given in a row have not been paid yet: a wallet restored from its words looks '
                         f'{GAP} vaults past the last one used, so there is no new one until one of them is paid')
        self.n = n



def plan_id(p):
    """A fingerprint of what a plan pays: its coin, every output and the fee. A spend is signed only as it was checked."""
    d = [p['coin']['txid'], p['coin']['vout'], p['coin']['value'], [[o['script'], o['amount']] for o in p['payments']],
         p['fee'], p['change']]
    return hashlib.sha256(json.dumps(d).encode()).hexdigest()[:32]


def payments_of(rec):
    """The payments of a spend record: [{'to', 'amount'}] (records of 0.1.0 before several addresses had one)."""
    return rec.get('payments') or [dict(to=rec['to'], amount=rec['amount'])]


def paid(rec):
    return sum(p['amount'] for p in payments_of(rec))


def _write_private(path, text, new=False):
    """Write a file only its owner can read, all at once: a crash leaves the old file or the new one, never half."""
    if new and os.path.lexists(path):
        raise WalletError(f'{path} is already there')
    fd, tmp = tempfile.mkstemp(prefix='.pqsbw-', dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, 'w') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if new:
            os.link(tmp, path)                  # fails if another writer got there first
        else:
            os.replace(tmp, path)
    finally:
        if os.path.lexists(tmp):
            os.unlink(tmp)
    dfd = os.open(os.path.dirname(path), os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def _read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


class Wallet:
    def __init__(self, datadir, node):
        self.dir, self.node = datadir, node
        d = _read_json(os.path.join(datadir, 'seed.json'))
        if not d:
            raise WalletError(f'no wallet in {datadir}: run init first')
        if d.get('scheme') != derive.SCHEME:
            raise WalletError(f"{datadir}: a wallet of {d.get('scheme')}, not {derive.SCHEME}")
        self.network = d['network']
        if self.network not in NETWORKS:
            raise WalletError(f'{datadir} holds a wallet for {self.network}: this version runs on '
                              f'{", ".join(NETWORKS)} only')
        self.birth = d.get('birth', 0)          # the first block that can hold its coins
        self._seed = bip39.seed(d['phrase'], d.get('passphrase', ''))
        self._locks = {}
        self.last = None                        # the last scan
        self._signing = set()                   # the vaults this process is signing now
        self.clean_jobs()

    @staticmethod
    def create(datadir, network, phrase, passphrase='', birth=0, restore=False):
        """A wallet in datadir. restore: the words of a wallet used before, so its first scan takes every spend already
        on the chain as its own (only the words can sign a vault)."""
        if network not in NETWORKS:
            raise WalletError(f'this version runs on {", ".join(NETWORKS)} only, not {network}')
        phrase = bip39.normalize(phrase)
        bip39.check(phrase)
        os.makedirs(os.path.join(datadir, 'vaults'), mode=0o700, exist_ok=True)
        os.chmod(datadir, 0o700)
        if any(n.endswith('.json') for n in os.listdir(os.path.join(datadir, 'vaults'))):
            raise WalletError(f'{datadir}/vaults holds the spends of another wallet')
        d = dict(scheme=derive.SCHEME, network=network, phrase=phrase, birth=int(birth), created=int(time.time()))
        if passphrase:
            d['passphrase'] = passphrase
        _write_private(os.path.join(datadir, 'seed.json'), json.dumps(d, indent=1) + '\n', new=True)
        st = dict(issued=0, adopt=True) if restore else dict(issued=0)
        _write_private(os.path.join(datadir, 'state.json'), json.dumps(st) + '\n')

    def phrase(self):
        """The 12 words, for the one who asks for them on purpose (the web page shows them only on request)."""
        return _read_json(os.path.join(self.dir, 'seed.json'))['phrase']

    def unsettled(self, s=None):
        """The vaults whose spend this copy signed but the chain does not hold firmly yet, as two lists of indexes:
        signed and not on the chain, and on it with fewer confirmations than SETTLED asks. A restore knows only what the
        chain shows: a spend that dropped out of the mempool would leave its vault looking unspent, to be signed a
        second time. s: a scan already made."""
        s = s or self.scan()
        need = SETTLED.get(self.network, 1)
        signed, waiting = [], []
        for v in s['vaults']:
            rec = v['record']
            if not rec:
                continue
            c = next((c for c in v['coins'] if (c['txid'], c['vout']) == (rec['coin']['txid'], rec['coin']['vout'])), None)
            if c is None or not c['spent_by']:
                signed.append(v['index'])
            elif c['spent_height'] is None or s['tip'] - c['spent_height'] + 1 < need:
                waiting.append(v['index'])
        return signed, waiting

    def forget(self):
        """Take this wallet off this machine: its spend records, its state and, last, its words. The coins stay on the
        chain and come back with the words. Refused while a spend is signed and not sent, or sent and not confirmed
        (unsettled): no restore could know about it, and its vault would be signed a second time, which shows more of
        its secrets."""
        signed, waiting = self.unsettled()
        if signed:
            raise WalletError('signed and not sent: vault ' + ', '.join(map(str, signed)))
        if waiting:
            need = SETTLED.get(self.network, 1)
            raise WalletError('sent but not confirmed yet' + (f' ({need} confirmations)' if need > 1 else '') +
                              ': vault ' + ', '.join(map(str, waiting)))
        self._settled_everywhere()
        self.clean_jobs()                   # job files a dead signing left: they hold a vault's secrets
        with self._flock(os.path.join(self.dir, 'state.lock'), wait=True):   # a crash from here on leaves a wallet
            st = self._state()                                                # that adopts the chain's spends again
            st['adopt'] = True
            _write_private(os.path.join(self.dir, 'state.json'), json.dumps(st) + '\n')
        vaults = os.path.join(self.dir, 'vaults')
        for name in os.listdir(vaults):
            if name.endswith(('.json', '.lock')):
                os.unlink(os.path.join(vaults, name))
        for name in ('state.json', 'state.lock', 'seed.json'):     # the words last: a crash before leaves a wallet that works
            with contextlib.suppress(FileNotFoundError):
                os.unlink(os.path.join(self.dir, name))
        self._seed, self._locks, self.last = None, {}, None

    def _settled_everywhere(self):
        """Every server asked before signing (chain.witnesses) must show each spend this copy signed with the
        confirmations SETTLED asks, before the wallet closes: one server that lies or follows a branch about to be
        dropped is not enough to erase the record that keeps a vault from being signed twice."""
        need = SETTLED.get(self.network, 1)
        records = {i: r for i, r in self._records().items() if r}
        if not records:
            return
        spks = {i: self.spk(i) for i in records}
        for src in witnesses(self.node, self.network):
            try:
                tip = src.tip()
                h = src.history(list(spks.values()), self.birth)
            except ChainError as e:
                raise WalletError(f'{src.describe()} could not confirm the spends of this wallet ({e}): it was not '
                                  f'closed. Try again in a while') from None
            for i, r in records.items():
                c = next((c for c in h.get(spks[i], []) if (c['txid'], c['vout']) == (r['coin']['txid'], r['coin']['vout'])), None)
                if not c or not c['spent_by'] or c['spent_height'] is None or tip - c['spent_height'] + 1 < need:
                    raise WalletError(f"{src.describe()} does not show the spend of vault {i} with {need} "
                                      f"confirmation{'s' if need > 1 else ''} yet: it was not closed")

    # ------------------------------------------------------------ vaults
    def clean_jobs(self, force=False):
        """Remove the solver's job files that a signing left behind when its process died: they hold the secrets of
        their vault. Only those of vaults no one is signing now (their lock is free), and with force those this process
        signs too: it is stopping. Another process's signing keeps its files."""
        vaults = os.path.join(self.dir, 'vaults')
        for name in os.listdir(vaults) if os.path.isdir(vaults) else ():
            d = os.path.join(vaults, name)
            if not name.endswith('.jobs') or not name[:-5].isdigit() or not os.path.isdir(d):
                continue
            try:
                ours = force and int(name[:-5]) in self._signing
                with contextlib.nullcontext() if ours else self._flock(os.path.join(vaults, f'{name[:-5]}.lock')):
                    for f in os.scandir(d):
                        if f.name.endswith('.qsbjob') and f.is_file(follow_symlinks=False):
                            with contextlib.suppress(FileNotFoundError):
                                os.unlink(f.path)
                    with contextlib.suppress(OSError):
                        os.rmdir(d)
            except WalletError:             # being signed now
                pass

    def lock(self, i):
        if i not in self._locks:
            self._locks[i] = derive.vault(self._seed, self.network, i)
        return self._locks[i]

    def address(self, i):
        return derive.address(self.lock(i), self.network)

    def spk(self, i):
        return derive.script_pubkey(self.lock(i))

    def lock_json(self, i):
        """Vault i as the lock.json of PQSB's own tools (qsb2 p2wsh-spend), with its spend if it has one."""
        d = p2wsh_tags.to_json(self.lock(i), qsb2_network(self.network))
        rec = self.record(i)
        if rec:
            d.update(spent_by=rec['txid'], spend_hex=rec['hex'])
        return d

    # ------------------------------------------------------------ state
    def _state(self):
        return _read_json(os.path.join(self.dir, 'state.json'), dict(issued=0))

    @property
    def issued(self):
        return self._state()['issued']

    def _set_issued(self, at_least):
        with self._flock(os.path.join(self.dir, 'state.lock'), wait=True):
            st = self._state()
            i = st['issued']
            st['issued'] = max(i, at_least)
            if st['issued'] != i:
                _write_private(os.path.join(self.dir, 'state.json'), json.dumps(st) + '\n')
        return i

    def issue(self):
        """Hand out the next vault: never handed out before, never paid and never signed (a wallet restored from its
        words starts at 0 and learns the rest from the chain). Its index."""
        while True:
            with self._flock(os.path.join(self.dir, 'state.lock'), wait=True):
                st = self._state()
                i = st['issued']
                st['issued'] = i + 1
                _write_private(os.path.join(self.dir, 'state.json'), json.dumps(st) + '\n')
            if not self.record(i) and not self._history(i):
                return i

    def record(self, i):
        try:
            return _read_json(self._record_path(i))
        except ValueError:                  # written all at once, so only a failing disk does this
            raise WalletError(f'{self._record_path(i)} cannot be read (a damaged disk?): the whole wallet stops here, so '
                              f'that vault {i} is never signed a second time. Fix the disk; or, once every spend of this '
                              f'wallet is confirmed, import the words into a new folder') from None

    def _record_path(self, i):
        return os.path.join(self.dir, 'vaults', f'{i}.json')

    def _records(self):
        out = {}
        for name in os.listdir(os.path.join(self.dir, 'vaults')):
            if name.endswith('.json') and name[:-5].isdigit():
                out[int(name[:-5])] = self.record(int(name[:-5]))
        return out

    @contextlib.contextmanager
    def _signs(self, i):
        self._signing.add(i)
        try:
            yield
        finally:
            self._signing.discard(i)

    @contextlib.contextmanager
    def _flock(self, path, wait=False):
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            except BlockingIOError:
                raise WalletError('busy: another signing or another copy of the wallet holds it') from None
            yield
        finally:
            os.close(fd)

    # ------------------------------------------------------------ the chain
    def scan(self, deep=False):
        """Every vault from 0 up to GAP past the last one used or handed out, with its coins and status, the totals and
        the history. RESTORE_GAP instead of GAP at the first scan after an import, and with deep: coins paid far past
        the last vault used (by a wallet that gave out more addresses than GAP in a row) show up then."""
        records = self._records()
        adopt = self._state().get('adopt', False)
        gap = RESTORE_GAP if adopt or deep else GAP
        tip = self.node.tip()
        coins, done, used = {}, 0, -1
        while True:
            end = max(used + 1, self.issued, max(records, default=-1) + 1) + gap
            if done >= end:
                break
            h = self.node.history([self.spk(i) for i in range(done, end)], self.birth)
            for i in range(done, end):
                coins[i] = h[self.spk(i)]
                if coins[i]:
                    used = i
            done = end
        self._set_issued(used + 1)                         # a restored wallet: what the chain shows was handed out
        records.update(self._recover(coins, records, adopt))
        if adopt:
            self._adopted()
        shown = max(used + 1, self.issued, max(records, default=-1) + 1)
        vaults = [self._vault(i, coins[i], records.get(i), tip) for i in range(shown)]
        self.last = dict(tip=tip, vaults=vaults, total=self._totals(vaults, records), history=self._log(vaults, records, tip),
                         scanned=done, at=int(time.time()))
        return self.last

    def _adopted(self):
        with self._flock(os.path.join(self.dir, 'state.lock'), wait=True):
            st = self._state()
            if st.pop('adopt', None):
                _write_private(os.path.join(self.dir, 'state.json'), json.dumps(st) + '\n')

    def _recover(self, coins, records, adopt=False):
        """Rebuild, from the chain, the record of a spend this copy did not sign, and write it to vaults/<i>.json as a
        record signed here would be:
        - adopt (the first scan after the words were imported): every spend already on the chain. Only the words can
          sign a vault, so they are all this wallet's past, sent all away or with change.
        - later: a spend whose change went to a vault of this wallet that first appeared on the chain in that very
          spend, so another copy with the words made it. One sent all away, with no change, stays 'elsewhere': this copy did
          not sign it, and nothing on the chain says another copy of yours did."""
        spk_of = {self.spk(j): j for j in coins}
        first = {}
        for j, cs in coins.items():
            if cs:
                first[j] = min(cs, key=lambda c: (c['height'] is None, c['height'] or 0))['txid']
        made = {}
        for i, cs in coins.items():
            if i in records:
                continue
            for c in cs:
                tx = c.get('spent_tx')
                if not tx:
                    continue
                try:                                # the outputs as the source says, to see first if it is worth more
                    said = [(int(v), bytes.fromhex(h), a) for v, h, a in tx['outputs']]
                except (KeyError, TypeError, ValueError):
                    continue

                def change_of(outs):
                    return next((k for k, (v, spk, a) in enumerate(outs)
                                 if spk in spk_of and spk_of[spk] != i and first.get(spk_of[spk]) == c['spent_by']), None)
                if change_of(said) is None and not adopt:
                    continue
                ptx = self._signed_with_words(i, c)
                if not ptx:                         # not a spend the words made: the source lies, so no record
                    continue
                outs = [(v, spk, said[k][2] if k < len(said) and said[k][:2] == (v, spk) else None)   # its own outputs,
                        for k, (v, spk) in enumerate(ptx.outputs)]                                   # the source's names
                change = change_of(outs)
                if change is None and not adopt:
                    continue
                pays = [dict(to=a or 'script:' + spk.hex(), amount=v) for k, (v, spk, a) in enumerate(outs) if k != change]
                rec = dict(txid=c['spent_by'], hex=tx['hex'], vault=i, coin=dict(txid=c['txid'], vout=c['vout'], value=c['value']),
                           payments=pays, to=pays[0]['to'] if pays else None, amount=sum(p['amount'] for p in pays),
                           fee=c['value'] - sum(v for v, _, _ in outs), change=outs[change][0] if change is not None else 0,
                           change_vault=spk_of[outs[change][1]] if change is not None else None, vsize=ptx.vsize(),
                           tries=None, seconds=None, signed=None, broadcast=c.get('spent_time'), recovered=int(time.time()),
                           recovered_by='import' if adopt else 'change')
                try:
                    _write_private(self._record_path(i), json.dumps(rec, indent=1) + '\n', new=True)
                except WalletError:                 # another copy wrote it meanwhile: keep that one
                    rec = self.record(i)
                made[i] = rec
                break
        return made

    def _signed_with_words(self, i, c):
        """The spend of coin c of vault i, as the chain source gives it (c['spent_tx']), parsed, if it is what it says
        (its txid) and its witness passes the vault's script for that coin and amount: only the words can make one.
        Else None."""
        try:
            tx = parse_tx(bytes.fromhex(c['spent_tx']['hex']))
            if tx.txid() != c['spent_by']:
                return None
            k = next(k for k, x in enumerate(tx.inputs) if (x.txid, x.vout) == (c['txid'], c['vout']))
            lock, wit = self.lock(i), tx.inputs[k].witness
            if not wit or wit[-1] != lock.script:
                return None
            good, _, _ = model.run(lock.script, wit[:-1], tx, k, c['value'], legacy=False)
        except Exception:                   # anything the source sends that cannot be read is no proof either
            return None
        return tx if good else None

    def vault(self, i):
        """One vault, read from the chain now."""
        tip = self.node.tip()
        return self._vault(i, self._history(i), self.record(i), tip)

    def _history(self, i):
        return self.node.history([self.spk(i)], self.birth)[self.spk(i)]

    def _vault(self, i, coins, rec, tip):
        mine = rec['txid'] if rec else None
        unspent = [c for c in coins if not c['spent_by']]
        foreign = [c for c in coins if c['spent_by'] and c['spent_by'] != mine]
        for c in coins:
            c['confirmations'] = tip - c['height'] + 1 if c['height'] is not None else 0
        leaving = rec and any(c['spent_by'] == mine and c['spent_height'] is None for c in coins)
        v = dict(index=i, address=self.address(i), coins=coins, record=rec,
                 confirmed=sum(c['value'] for c in unspent if c['height'] is not None),
                 incoming=sum(c['value'] for c in unspent if c['height'] is None),
                 outgoing=paid(rec) + rec['fee'] if leaving else 0)
        if foreign and rec:
            v['status'] = 'alert'          # spent by a transaction that is not the one this wallet signed
        elif foreign:
            v['status'] = 'elsewhere'            # spent, and this copy has no record of it: another copy, or someone else
        elif rec and unspent and any(c['txid'] != rec['coin']['txid'] or c['vout'] != rec['coin']['vout'] for c in unspent):
            v['status'] = 'exposed'        # coins at a vault whose openings are already signed out
        elif rec:
            spent = [c for c in coins if c['spent_by'] == mine]
            v['status'] = ('spent' if spent[0]['spent_height'] is not None else 'outgoing') if spent else 'signed'
        elif len(coins) > 1:
            v['status'] = 'repeated'        # paid more than once: one spend can only take one of them today
        elif coins:
            v['status'] = 'protected' if coins[0]['height'] is not None else 'incoming'
        else:
            v['status'] = 'waiting' if i < self.issued else 'unused'
        v['balance'] = v['confirmed'] + v['incoming']
        return v

    @staticmethod
    def _totals(vaults, records):
        own = {r['txid'] for r in records.values() if r}
        change = sum(c['value'] for v in vaults for c in v['coins']
                     if not c['spent_by'] and c['height'] is None and c['txid'] in own)
        t = dict(confirmed=sum(v['confirmed'] for v in vaults), incoming=sum(v['incoming'] for v in vaults),
                 incoming_change=change, outgoing=sum(v['outgoing'] for v in vaults),
                 with_balance=sum(1 for v in vaults if v['balance']),
                 signed=sum(1 for v in vaults if v['status'] == 'signed'))
        t['balance'] = t['confirmed'] + t['incoming']
        return t

    @staticmethod
    def _log(vaults, records, tip):
        """The wallet's transactions, newest first: what came in (change from its own spends is part of the spend,
        not an income), what went out, and spends this copy did not sign."""
        own = {r['txid'] for r in records.values() if r}
        out = []
        for v in vaults:
            for c in v['coins']:
                if c['txid'] not in own:
                    out.append(dict(kind='in', txid=c['txid'], vault=v['index'], amount=c['value'], height=c['height'],
                                    time=c.get('time'), confirmations=c['confirmations']))
                if c['spent_by'] and c['spent_by'] != (v['record'] or {}).get('txid'):
                    out.append(dict(kind='elsewhere', txid=c['spent_by'], vault=v['index'], amount=-c['value'],
                                    height=c['spent_height'], time=c.get('spent_time'),
                                    confirmations=tip - c['spent_height'] + 1 if c['spent_height'] is not None else 0))
            r = v['record']
            if r:
                c = next((c for c in v['coins'] if c['spent_by'] == r['txid']), None)
                height = c['spent_height'] if c else None
                state = 'signed' if not c else 'mempool' if height is None else 'confirmed'
                out.append(dict(kind='out', txid=r['txid'], vault=v['index'], amount=-(paid(r) + r['fee']), height=height,
                                time=(c or {}).get('spent_time') or r.get('broadcast') or r.get('signed'), state=state,
                                payments=payments_of(r), fee=r['fee'], vsize=r['vsize'], change=r['change'],
                                change_vault=r['change_vault'], recovered=r.get('recovered_by'),
                                confirmations=tip - height + 1 if height is not None else 0))
        for e in out:
            if e['kind'] != 'out':
                e['state'] = 'mempool' if e['height'] is None else 'confirmed'
        order = {'signed': 0, 'mempool': 1, 'confirmed': 2}
        out.sort(key=lambda e: (order[e['state']], -(e['height'] or 0), -(e['time'] or 0)))
        return out

    def _reserved(self):
        """The vaults signed, those waiting for the change of a spend, and those of this wallet a signed spend pays:
        never handed out again, nor the change of another spend."""
        records = self._records()
        held = set(records) | {r['change_vault'] for r in records.values() if r and r.get('change_vault') is not None}
        return held | self._paid_vaults([p['to'] for r in records.values() if r for p in r.get('payments') or []])

    def _paid_vaults(self, to):
        """The vaults of this wallet among the addresses `to` (or 'script:<hex>', as a recovered spend writes one
        with no address)."""
        spks = set()
        for a in to:
            try:
                spks.add(bytes.fromhex(a[7:]) if a.startswith('script:') else script_of_address(a, qsb2_network(self.network)))
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
        if not spks:
            return set()
        own = self._own_vaults()
        return {own[s] for s in spks if s in own}

    def unpaid(self):
        """How many of the vaults handed out last, in a row, are still empty on the chain, counting up to GAP - 1:
        from there on a restore might not see the next one. A restore sees only the chain, so a vault waiting for the
        change of a spend not sent yet counts as empty until that spend is on the chain."""
        last = list(range(max(0, self.issued - (GAP - 1)), self.issued))
        h = self.node.history([self.spk(j) for j in last], self.birth) if last else {}
        n = 0
        for j in reversed(last):
            if h[self.spk(j)]:
                break
            n += 1
        return n

    def receive(self, new=False, peek=False):
        """An address to be paid at: the first vault handed out that holds nothing, waits for nothing (no payment in
        the mempool, not the change of a spend already signed) and was never signed; or a new one, while fewer than
        GAP - 1 handed out last are unpaid (Unpaid otherwise). peek: only one handed out already, or None."""
        reserved = self._reserved()
        if not new:
            free = [i for i in range(self.issued) if i not in reserved]
            if free:
                h = self.node.history([self.spk(i) for i in free], self.birth)
                for i in free:
                    if not h[self.spk(i)]:
                        return i, self.address(i)
            if peek:
                return None
        else:
            n = self.unpaid()
            if n >= GAP - 1:
                raise Unpaid(n)
        i = self._new_vault(reserved)
        return i, self.address(i)

    def _new_vault(self, reserved):
        while True:
            i = self.issue()
            if i not in reserved:
                return i

    # ------------------------------------------------------------ spending
    def fee_rate(self):
        """The node's estimate in sat/vB, at least 1: Bitcoin Core 30 and later relay down to 0.1 sat/vB, but not
        every node does, and a vault cannot be signed a second time with a higher fee."""
        r = self.node.fee_rate()
        if r:
            return max(1.0, r)
        if self.network in FALLBACK_FEE_RATE:
            return FALLBACK_FEE_RATE[self.network]
        raise WalletError('the node gives no fee estimate: give a fee rate')

    def spend_cost(self, i):
        """What spending vault i would cost at today's fee rate, as (vbytes, sat/vB, sats): one payment and the change.
        None without an estimate. A vault holding little more than this is hardly worth its spend."""
        try:
            rate = self.fee_rate()
        except (WalletError, ChainError):
            return None
        size = self.lock(i).spend_vsize(b'\x00\x20' + bytes(32)) + CHANGE_VBYTES
        return size, rate, math.ceil(rate * size)

    def plan(self, i, pays, fee_rate=None):
        """What the spend of vault i would be, before any search. `pays` is [(address, sats)], one entry or more; one
        of them may have sats None: it takes what is left, and there is no change. Otherwise the change goes to a
        new vault. Checks the coin, the addresses and the sums."""
        v = self.vault(i)
        if v['record']:
            raise WalletError(f"vault {i} is signed already ({v['record']['txid']}): a second spend would show more openings")
        if v['status'] != 'protected':
            raise WalletError({'waiting': f'vault {i} holds nothing', 'unused': f'vault {i} holds nothing',
                               'incoming': f'vault {i}: its coin needs a confirmation first',
                               'repeated': f'vault {i} was paid {len(v["coins"])} times: this version spends a vault '
                                           f'with exactly one coin',
                               'alert': f'vault {i} was spent by a transaction this wallet did not sign',
                               'elsewhere': f'vault {i} was spent already, by a transaction this copy has no record of'}.get(
                v['status'], f"vault {i} is {v['status']}"))
        coin = v['coins'][0]
        if not pays:
            raise WalletError('no address to pay')
        own = self._own_vaults()
        outs, seen, rest = [], set(), None
        for k, (to, amount) in enumerate(pays, 1):
            to = (to or '').strip()
            try:
                spk = script_of_address(to, qsb2_network(self.network))
            except (ValueError, KeyError) as e:
                raise WalletError(f'address {k}: not an address of {self.network} ({e})') from None
            if spk == self.spk(i):
                raise WalletError(f'address {k} is this same vault')
            if spk in own and not self._fresh(own[spk]):
                raise WalletError(f'address {k} is your vault {own[spk]}, which was used already: a second coin there '
                                  f'could not be spent. Ask Receive for a new address')
            if spk in seen:
                raise WalletError(f'address {k} is there twice')
            seen.add(spk)
            if amount is None:
                if rest is not None:
                    raise WalletError('only one address can take what is left')
                rest = len(outs)
            outs.append([to, spk, None if amount is None else int(amount)])
        rate = float(fee_rate) if fee_rate else self.fee_rate()
        if not math.isfinite(rate):
            raise WalletError('the fee rate is not a number of sat/vB')
        if rate < 1:
            raise WalletError('a fee under 1 sat/vB is not relayed')
        size = self.lock(i).spend_vsize(outs[0][1]) + sum(9 + len(o[1]) for o in outs[1:])   # 8 of value, 1 of length
        fixed = sum(o[2] for o in outs if o[2] is not None)
        dropped = 0
        if rest is None:
            fee = math.ceil(rate * (size + CHANGE_VBYTES))
            change = coin['value'] - fixed - fee
            # change that could never pay for its own spend, all of it to one address, not even at the least fee rate,
            # goes to the fee (the dust limit is far lower: an ordinary output is cheap to spend, a vault is not). More
            # goes to a new vault, which can wait for lower fees: a high rate today gives none of it away
            worth = max(dust(b'\x00\x20' + bytes(32)),
                        math.ceil(LEAST_RATE * self.lock(i).spend_vsize(b'\x00\x20' + bytes(32))))
            if 0 <= change < worth:
                fee, change, dropped = fee + change, 0, change
        else:
            fee = math.ceil(rate * size)
            outs[rest][2], change = coin['value'] - fixed - fee, 0
        for k, (to, spk, amount) in enumerate(outs, 1):
            if amount < dust(spk):
                raise WalletError(f'address {k}: {amount:,} sats is under the dust limit of {dust(spk)}' if k - 1 != rest else
                                  f"the vault holds {coin['value']:,} sats: the other payments and a fee of {fee:,} leave "
                                  f'{max(amount, 0):,}')
        if change < 0:
            raise WalletError(f"the vault holds {coin['value']:,} sats: {fixed:,} plus a fee of {fee:,} is more")
        total = sum(o[2] for o in outs)
        vsize = size + (CHANGE_VBYTES if change else 0)
        paid = fee / vsize                                  # the rate paid: more than asked when change went to the fee
        est = self._estimate() if fee_rate else None        # with no rate given, the rate is the estimate
        high = ([('share', fee / (total + fee))] if fee > HIGH_FEE_SHARE * (total + fee) else []) + \
               ([('rate', HIGH_FEE_RATE)] if paid > HIGH_FEE_RATE else []) + \
               ([('times', est)] if est and paid > HIGH_FEE_TIMES * est else [])
        return dict(vault=i, coin=coin, payments=[dict(to=o[0], amount=o[2], script=o[1].hex()) for o in outs],
                    amount=total, fee=fee, fee_rate=rate, paid_rate=paid, change=change, change_to_fee=dropped,
                    high_fee=high, most_vsize=vsize)

    def _estimate(self):
        """The chain source's fee rate in sat/vB, at least 1 (the least this wallet signs), or None."""
        try:
            r = self.node.fee_rate()
        except ChainError:
            return None
        return max(1.0, r) if r else None

    def _own_vaults(self):
        """{script: index} of the vaults this wallet knows: as far as its last scan read, or GAP past what it handed
        out and signed."""
        records = self._records()
        n = max(self.last['scanned'] if self.last else 0, self.issued + GAP, max(records, default=-1) + 1 + GAP)
        return {self.spk(j): j for j in range(n)}

    def _fresh(self, j):
        """Vault j can take a payment: never signed, not the change of a spend, and nothing ever paid to it."""
        records = self._records()
        if j in records or any(r and r.get('change_vault') == j for r in records.values()):
            return False
        return not self._history(j)

    def spend(self, i, pays, fee_rate=None, log=None, expect=None, high_fee_ok=False):
        """Sign the one spend of vault i (pays as in plan), the change to a new vault. The spend is written to
        vaults/<i>.json before it is returned; it is not broadcast. expect: the plan_id of the plan that was checked;
        the plan made now must be the same. high_fee_ok: a yes to a high fee (plan's high_fee)."""
        lock = self.lock(i)
        with self._flock(os.path.join(self.dir, 'vaults', f'{i}.lock')), self._signs(i):
            p = self.plan(i, pays, fee_rate)                # again under the lock: nothing signed it meanwhile
            if expect is not None and plan_id(p) != expect:
                raise WalletError('the spend is not the one you checked: the chain or the fee changed meanwhile. '
                                  'Check it again')
            if p['high_fee'] and not high_fee_ok:
                raise WalletError(f"a fee of {p['fee']:,} sats is high ({', '.join(k for k, _ in p['high_fee'])}): "
                                  f'it takes a yes on purpose')
            coin = p['coin']
            funding = self.node.tx_hex(coin['txid'], coin.get('block'))
            try:
                ftx = parse_tx(bytes.fromhex(funding))
            except (ValueError, IndexError, struct.error):
                raise WalletError('the chain source gives a funding transaction that cannot be read: nothing was signed') from None
            if ftx.txid() != coin['txid']:      # the source names one transaction and sends another: its amount is no proof
                raise WalletError('the chain source gives a funding transaction that is not the one it names: nothing was signed')
            if coin['vout'] >= len(ftx.outputs) or ftx.outputs[coin['vout']] != (coin['value'], self.spk(i)):
                raise WalletError('the chain source gives a funding transaction that does not pay this vault: nothing was signed')
            self._second_opinion(i, coin)
            pays_own = self._paid_vaults([o['to'] for o in p['payments']])         # never the change on top of one
            change_vault = self._new_vault(self._reserved() | pays_own) if p['change'] else None   # no limit: this spend pays it
            tx = Tx(2, 0)
            tx.inputs.append(Input(coin['txid'], coin['vout']))
            for o in p['payments']:
                tx.outputs.append((o['amount'], bytes.fromhex(o['script'])))
            if change_vault is not None:
                tx.outputs.append((p['change'], self.spk(change_vault)))
            jobs = os.path.join(self.dir, 'vaults', str(i))
            with solver.signing_jobs(jobs):
                path = solver.segwit_solver(lock, log=log)
                if not path:
                    raise WalletError('no solver built: run solver/build.sh in PQSB')
                sol, tries, secs = solver.search(lock, tx, coin['value'], path, log=log)
            tx.inputs[0].witness = lock.witness(tx, coin['value'], sol)
            raw = tx.serialize().hex()
            good, why, _ = model.run(lock.script, tx.inputs[0].witness[:-1], tx, 0, coin['value'], legacy=False)
            consensus = check.consensus(raw, funding, coin['vout'])
            relay = model.p2wsh_relay_rules(tx.inputs[0].witness)
            if not good or consensus is not True or relay:
                raise WalletError(f'not written, a check refused it: model {why}; consensus library {consensus}; '
                                  f'relay {relay or "all hold"}')
            if p['fee'] < tx.vsize():
                raise WalletError(f"not written: a fee of {p['fee']:,} is under 1 sat/vB for {tx.vsize():,} vB")
            pays_rec = [dict(to=o['to'], amount=o['amount']) for o in p['payments']]
            rec = dict(txid=tx.txid(), hex=raw, vault=i, coin=dict(txid=coin['txid'], vout=coin['vout'], value=coin['value']),
                       payments=pays_rec, to=pays_rec[0]['to'], amount=p['amount'], fee=p['fee'], change=p['change'],
                       change_vault=change_vault, vsize=tx.vsize(), tries=tries, seconds=round(secs, 1),
                       signed=int(time.time()), broadcast=None)
            _write_private(self._record_path(i), json.dumps(rec, indent=1) + '\n', new=True)
        return rec

    def _second_opinion(self, i, coin):
        """Before the one signature of vault i is spent, every server asked (chain.witnesses: both of the default
        source, and the default ones too when the source is one Esplora server not marked as one's own) must show
        that coin unspent, the mempool counted, confirmed, with its amount and script, and no other coin ever paid to
        the vault: one server that lies, lags behind, invents a coin or hides a second payment is not enough to burn
        it."""
        spk, mine = self.spk(i), sources(self.node)
        for src in witnesses(self.node, self.network):
            more = '' if src in mine else '. If the server you chose is your own, mark it so in Preferences'
            try:
                got = src.unspent(coin['txid'], coin['vout'])
                seen = src.history([spk], self.birth)[spk]
            except ChainError as e:
                raise WalletError(f'{src.describe()} could not confirm the coin of vault {i} ({e}): nothing was signed. '
                                  f'Try again in a while{more}') from None
            if not got or not got['confirmed'] or (got['value'], got['script']) != (coin['value'], spk.hex()):
                raise WalletError(f"{src.describe()} does not show the coin of vault {i} confirmed and unspent, with "
                                  f"{coin['value']:,} sats: nothing was signed{more}")
            if len(seen) > 1:
                raise WalletError(f'{src.describe()} shows {len(seen)} coins paid to vault {i}: a vault paid more than '
                                  f'once is not spent, since one spend could take only one of them. Nothing was signed')
            if [(c['txid'], c['vout'], c['value'], c['spent_by']) for c in seen] != [(coin['txid'], coin['vout'], coin['value'], None)]:
                raise WalletError(f"{src.describe()} does not show the coin of vault {i} as the only one, unspent: "
                                  f"nothing was signed{more}")

    def broadcast(self, i):
        """Send the signed spend of vault i through the chain source (its hex can also go from a node of your own)."""
        rec = self.record(i)
        if not rec:
            raise WalletError(f'vault {i} has no signed spend')
        try:
            txid = self.node.broadcast(rec['hex'])
        except ChainError as e:
            if 'already' not in str(e).lower():
                raise
            txid = rec['txid']
        rec['broadcast'] = int(time.time())
        _write_private(self._record_path(i), json.dumps(rec, indent=1) + '\n')
        return txid
