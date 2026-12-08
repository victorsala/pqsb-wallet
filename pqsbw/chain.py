"""Where the wallet reads the chain: Bitcoin Core over RPC, with -blockfilterindex=1 (regtest, signet, or your own
node; it can be pruned, as long as it keeps the blocks since the wallet was made). An Electrum server could come
later behind the same calls:

    tip()            the height of the best block
    history(spks, start)  every output that paid one of the scripts from block `start` on, and what spent it
    tx_hex(txid, block)   a transaction as hex (with its block's hash, a node with no -txindex finds it too)
    broadcast(hex)   send a transaction to the network; its txid
    fee_rate()       the node's estimate in sat/vB, or None
"""
import base64
import json
import time
import urllib.error
import urllib.request
from decimal import Decimal

SATS = 100_000_000


class ChainError(Exception):
    pass


class Bitcoind:
    def __init__(self, url, cookie=None, user=None, password=None, timeout=120):
        self.url, self.cookie, self.timeout = url.rstrip('/'), cookie, timeout
        self.userpass = (user, password) if user else None
        self._id = 0

    def _auth(self):
        if self.cookie:
            try:
                with open(self.cookie) as f:
                    user, password = f.read().strip().split(':', 1)
            except OSError as e:            # a node that has not started yet has written no cookie
                raise ChainError(f"cannot read the node's cookie {self.cookie} ({e.strerror}): is the node running?") from None
        else:
            user, password = self.userpass
        return 'Basic ' + base64.b64encode(f'{user}:{password}'.encode()).decode()

    def call(self, method, *params, wallet=None):
        self._id += 1
        body = json.dumps({'jsonrpc': '1.0', 'id': self._id, 'method': method, 'params': list(params)}).encode()
        url = self.url + (f'/wallet/{wallet}' if wallet else '')
        req = urllib.request.Request(url, body, {'Content-Type': 'application/json', 'Authorization': self._auth()})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                d = json.load(r, parse_float=Decimal)
        except urllib.error.HTTPError as e:                     # Core answers an error with a JSON body
            try:
                d = json.load(e, parse_float=Decimal)
            except ValueError:
                raise ChainError(f'{method}: HTTP {e.code}') from None
        except OSError as e:
            raise ChainError(f'cannot reach the node at {self.url}: {e}') from None
        if d.get('error'):
            raise ChainError(f"{method}: {d['error'].get('message', d['error'])}")
        return d['result']

    def tip(self):
        return self.call('getblockcount')

    def history(self, spks, start=0):
        """{spk: [coin]} for the scripts `spks` (bytes). A coin is a dict: txid, vout, value (sats), height (None in
        the mempool), block (its hash), time (the block's, or when the mempool saw it), spent_by (txid or None),
        spent_height, spent_time and spent_tx (the spending transaction: hex, vsize, outputs as (sats, script hex,
        address)). Blocks come from the node's compact block filters,
        which match both the outputs that pay a script and the inputs that spend from it."""
        want = {s.hex(): bytes(s) for s in spks}
        if not want:
            return {}
        for _ in range(5):                  # a block that comes in while reading: read again, so no transaction is lost
            tip = self.tip()                # between the blocks read and the mempool read after them
            self._filters_at(tip)
            out = self._history(want, start)
            if self.tip() == tip:
                return out
        return out

    def _filters_at(self, tip, wait=10.0):
        """The block filter index catches up with a new block a little after it: wait for it to reach `tip`."""
        end = time.time() + wait
        while True:
            got = self.call('getindexinfo', 'basic block filter index').get('basic block filter index', {})
            if got.get('best_block_height', -1) >= tip:
                return
            if not got:
                raise ChainError('the node has no block filter index: start it with -blockfilterindex=1')
            if time.time() > end:
                raise ChainError(f"the block filter index is at {got.get('best_block_height')}, the chain at {tip}: still syncing?")
            time.sleep(0.1)

    def _history(self, want, start):
        out = {s: [] for s in want.values()}
        found = self.call('scanblocks', 'start', [f'raw({h})' for h in want], start)
        txs = []
        for block_hash in found['relevant_blocks']:
            block = self.call('getblock', block_hash, 2)
            txs += [(tx, block['height'], block_hash, block['time']) for tx in block['tx']]
        for txid, entry in self.call('getrawmempool', True).items():
            try:
                txs.append((self.call('getrawtransaction', txid, 1), None, None, entry.get('time')))
            except ChainError:                                  # it left the mempool meanwhile
                pass
        txs.sort(key=lambda t: float('inf') if t[1] is None else t[1])
        coins = {}
        for tx, height, block, when in txs:                     # the outputs first, then what spends them
            for o in tx['vout']:
                spk = o['scriptPubKey']['hex']
                if spk in want:
                    coin = dict(txid=tx['txid'], vout=o['n'], value=int(o['value'] * SATS), height=height, block=block,
                                time=when, spent_by=None, spent_height=None, spent_time=None)
                    coins[(tx['txid'], o['n'])] = coin
                    out[want[spk]].append(coin)
        for tx, height, _, when in txs:
            for i in tx['vin']:
                coin = coins.get((i.get('txid'), i.get('vout')))
                if coin:
                    coin['spent_by'], coin['spent_height'], coin['spent_time'] = tx['txid'], height, when
                    coin['spent_tx'] = dict(hex=tx['hex'], vsize=tx['vsize'], outputs=[
                        (int(o['value'] * SATS), o['scriptPubKey']['hex'], o['scriptPubKey'].get('address')) for o in tx['vout']])
        return out

    def tx_hex(self, txid, block=None):
        return self.call('getrawtransaction', txid, 0, block) if block else self.call('getrawtransaction', txid, 0)

    def broadcast(self, raw):
        return self.call('sendrawtransaction', raw)

    def fee_rate(self):
        try:
            r = self.call('estimatesmartfee', 6)
        except ChainError:
            return None
        return float(r['feerate']) * SATS / 1000 if r.get('feerate') else None
