"""A small Esplora server over the regtest node, for the tests: the calls of pqsbw.chain.Esplora, answered from Bitcoin
Core (scanblocks for the blocks of an address, getblock 3 and getrawtransaction 2 for the transactions with what
their inputs spend). Not a real Esplora: only what the wallet asks, in the same shapes.

    fake = FakeEsplora(node, page=2)      # a small page, so the wallet must ask for the older ones
    ... Esplora(fake.url, 'regtest') ...
    fake.close()
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pqsbw.chain import ChainError

SATS = 100_000_000


class FakeEsplora:
    def __init__(self, node, page=25, busy=0):
        self.node, self.page, self.busy = node, page, busy      # busy: the first requests answered 429
        self.lock = threading.Lock()                            # Core runs one scanblocks at a time
        self.where = {}                                         # txid: the hash of its block
        self.requests = 0
        self.mangle = None                                      # a function over an address's transactions: answers in
        self.fees = {'1': 3.5, '6': 2.0, '144': 1.0}            # another shape, as a broken server might give
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code, text, ctype='text/plain'):
                data = text.encode()
                self.send_response(code)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                fake.requests += 1
                if fake.busy:
                    fake.busy -= 1
                    return self._send(429, 'Too Many Requests')
                try:
                    code, text, ctype = fake.get(self.path)
                except ChainError as e:
                    code, text, ctype = 400, str(e), 'text/plain'
                self._send(code, text, ctype)

            def do_POST(self):
                fake.requests += 1
                raw = self.rfile.read(int(self.headers.get('Content-Length', 0))).decode()
                try:
                    self._send(200, fake.node.call('sendrawtransaction', raw))
                except ChainError as e:
                    self._send(400, f'sendrawtransaction RPC error: {e}')

        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.httpd.server_address[1]}'
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()

    def get(self, path):
        parts = path.strip('/').split('/')
        if parts == ['blocks', 'tip', 'height']:
            return 200, str(self.node.tip()), 'text/plain'
        if len(parts) == 2 and parts[0] == 'block-height' and parts[1].isdigit():
            return 200, self.node.call('getblockhash', int(parts[1])), 'text/plain'
        if parts == ['fee-estimates']:
            return 200, json.dumps(self.fees), 'application/json'
        if len(parts) == 2 and parts[0] == 'tx':          # as a real one: 404 for a transaction it does not know
            block = self.where.get(parts[1])
            try:
                tx = self.node.call('getrawtransaction', parts[1], 2, block) if block else self.node.call('getrawtransaction', parts[1], 2)
            except ChainError:
                return 404, 'Transaction not found', 'text/plain'
            block = block or tx.get('blockhash')
            return 200, json.dumps(self.tx_json(tx, self.node.call('getblockheader', block) if block else None)), 'application/json'
        if len(parts) == 4 and parts[0] == 'tx' and parts[2] == 'outspend' and parts[3].isdigit():
            return 200, json.dumps({'spent': self.node.call('gettxout', parts[1], int(parts[3]), True) is None}), 'application/json'
        if len(parts) == 3 and parts[0] == 'tx' and parts[2] == 'hex':
            block = self.where.get(parts[1])
            raw = self.node.call('getrawtransaction', parts[1], 0, block) if block else self.node.call('getrawtransaction', parts[1], 0)
            return 200, raw, 'text/plain'
        if len(parts) >= 3 and parts[0] == 'address' and parts[2] == 'txs':
            mem, chain = self.address_txs(parts[1])
            if len(parts) == 3:
                got = mem + chain[:self.page]
                return 200, json.dumps(self.mangle(got) if self.mangle else got), 'application/json'
            if len(parts) == 5 and parts[3] == 'chain':
                ids = [t['txid'] for t in chain]
                after = ids.index(parts[4]) + 1 if parts[4] in ids else len(ids)
                return 200, json.dumps(chain[after:after + self.page]), 'application/json'
        return 404, 'not found', 'text/plain'

    def address_txs(self, addr):
        """(the mempool's, the chain's newest first) transactions that pay addr or spend from it."""
        spk = self.node.call('validateaddress', addr)['scriptPubKey']

        def spends(i):
            """The script an input spends. Bitcoin Core writes it (prevout) for a block's transactions, not for the
            mempool's: there it is the output still unspent in the chain, or one of a parent in the mempool."""
            if 'prevout' in i:
                return i['prevout'].get('scriptPubKey', {}).get('hex')
            if 'txid' not in i:
                return None
            out = self.node.call('gettxout', i['txid'], i['vout'], False)
            if out:
                return out['scriptPubKey']['hex']
            try:
                return self.node.call('getrawtransaction', i['txid'], 1)['vout'][i['vout']]['scriptPubKey']['hex']
            except ChainError:
                return None

        def touches(tx):
            return any(o['scriptPubKey']['hex'] == spk for o in tx['vout']) or any(spends(i) == spk for i in tx['vin'])
        with self.lock:
            found = self.node.call('scanblocks', 'start', [f'raw({spk})'], 0)
        chain = []
        for block_hash in found['relevant_blocks']:
            block = self.node.call('getblock', block_hash, 3)
            chain += [(tx, block) for tx in block['tx'] if touches(tx)]
        chain.sort(key=lambda x: -x[1]['height'])
        mem = []
        for txid in self.node.call('getrawmempool'):
            try:
                tx = self.node.call('getrawtransaction', txid, 2)
            except ChainError:
                continue
            if touches(tx):
                mem.append((tx, None))
        for tx, block in chain:
            self.where[tx['txid']] = block['hash']
        return [self.tx_json(*x) for x in mem], [self.tx_json(*x) for x in chain]

    @staticmethod
    def tx_json(tx, block):
        return {'txid': tx['txid'],
                'vin': [{'txid': i['txid'], 'vout': i['vout']} for i in tx['vin'] if 'txid' in i],
                'vout': [{'scriptpubkey': o['scriptPubKey']['hex'], 'scriptpubkey_address': o['scriptPubKey'].get('address'),
                          'value': int(o['value'] * SATS)} for o in tx['vout']],
                'weight': tx['weight'],
                'status': ({'confirmed': True, 'block_height': block['height'], 'block_hash': block['hash'],
                            'block_time': block['time']} if block else {'confirmed': False})}
