"""Where the wallet reads the chain, a source of one of two kinds behind the same calls:

    Esplora    an Esplora server's REST API: Blockstream's esplora, mempool.space and the copies people run of it
               (Blockstream's is the default on signet and mainnet). Nothing to download; the server sees the
               addresses of the vaults, and you trust it for what it says is on the chain.
    Bitcoind   your own Bitcoin Core node over RPC, with -blockfilterindex=1. It can be pruned, as long as it keeps the
               blocks since the wallet was made. Regtest has only this one.

    tip()            the height of the best block
    history(spks, start)  every output that paid one of the scripts from block `start` on, and what spent it
    tx_hex(txid, block)   a transaction as hex (with its block's hash, a node with no -txindex finds it too)
    unspent(txid, vout)   the output if it is unspent, the mempool counted: {value, script (hex), confirmed}; else None
    broadcast(hex)   send a transaction to the network; its txid
    fee_rate()       the estimate for 6 blocks in sat/vB, or None
    first_block()    the first block whose coins the source can still show (a pruned node has thrown older ones away)
    syncing()        (block, headers) while a node is still catching up, else None
    describe()       what it is and where, for the page (no password)

sources(node) gives every server behind a source (both of a Failover); witnesses(node, network) the servers the wallet
asks before it signs: those, and the network's default ones when the source is one Esplora server not marked as one's
own (esplora_mine), since a server alone could make up a coin.

connect() makes the source of a wallet: its folder's config.json if that names one (the page's Preferences writes it),
else the config's (pqsbw/config.py).
"""
import base64
import ipaddress
import http.client
import json
import math
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from .config import BACKUP_ESPLORA, CHAINS, DEFAULT_ESPLORA, Config, qsb2_network

SATS = 100_000_000


GENESIS = {         # the hash of block 0, which tells which chain a source is on (every signet shares one)
    '000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f': 'mainnet',
    '000000000933ea01ad0ee984209779baaec3ced90fa3f408719526f8d77f4943': 'testnet3',
    '00000000da84f2bafbbc53dee25a72ae507ff4914b867c565be350b0da8bf043': 'testnet4',
    '00000008819873e925422c1ff0f99f7cc9bbb232af63a077a480a3633bee1ef6': 'signet',
    '0f9188f13cb7b2c71f2a335e3a4fc328bf5beb436012afca590b1a11466e2206': 'regtest',
}


class ChainError(Exception):
    pass


class Unreachable(ChainError):
    """The server did not answer, or is too busy: another one may."""


class Bitcoind:
    mine = True                             # a node is one's own: the wallet believes it alone
    partial = True                          # history(spks, start) leaves out what blocks before start hold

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
        elif self.userpass:
            user, password = self.userpass
        else:
            raise ChainError(f'no way to log in to the node at {public_url(self.url)}: give it a cookie, or a user and password')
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

    def genesis(self):
        return self.call('getblockhash', 0)

    def tip(self):
        return self.call('getblockcount')

    def first_block(self):
        info = self.call('getblockchaininfo')
        return info.get('pruneheight', 0) if info.get('pruned') else 0

    def syncing(self):
        info = self.call('getblockchaininfo')
        return (info['blocks'], info['headers']) if info.get('initialblockdownload') else None

    def describe(self):
        return f'Bitcoin Core, {public_url(self.url)}'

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

    def unspent(self, txid, vout):
        r = self.call('gettxout', txid, vout, True)             # None once spent, in a block or in the mempool
        if not r:
            return None
        return dict(value=int(r['value'] * SATS), script=r['scriptPubKey']['hex'], confirmed=r.get('confirmations', 0) > 0)

    def broadcast(self, raw):
        return self.call('sendrawtransaction', raw)

    def fee_rate(self):
        try:
            r = self.call('estimatesmartfee', 6)
        except ChainError:
            return None
        return float(r['feerate']) * SATS / 1000 if r.get('feerate') else None


def public_url(url):
    """url with no user or password in it, to show."""
    u = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(u._replace(netloc=u.hostname + (f':{u.port}' if u.port else ''))) if u.hostname else url


class NoConnection(OSError):
    """No address of a server took the connection in time."""


def _connect_soon(address, timeout=None, source_address=None):
    """socket.create_connection with Esplora.CONNECT seconds for all the addresses of the name together: Python's
    gives each address the whole timeout, and a server with eight addresses that drops this machine took two minutes
    to say nothing. The socket then waits `timeout` for each answer."""
    until, last = time.time() + Esplora.CONNECT, None
    try:
        infos = socket.getaddrinfo(address[0], address[1], type=socket.SOCK_STREAM)
    except OSError as e:
        raise NoConnection(str(e)) from None
    for family, kind, proto, _, addr in infos:
        left = until - time.time()
        if left <= 0:
            break
        sock = socket.socket(family, kind, proto)
        try:
            sock.settimeout(left)
            sock.connect(addr)
            sock.settimeout(timeout)
            return sock
        except OSError as e:
            sock.close()
            last = e
    raise NoConnection(f'no connection in {Esplora.CONNECT} s' + (f' ({last})' if last else ''))


class Esplora:
    partial = False                         # history() is always whole, whatever start it is given
    """An Esplora server: GET /blocks/tip/height, /address/:a/txs (and /txs/chain/:last for the older ones),
    /tx/:id/hex, /fee-estimates; POST /tx. Each script is read as its address, a few at a time, each thread over a
    connection it keeps open: a public server is much faster that way, and cuts less often whoever asks it."""
    PAGE = 25                               # the confirmed transactions of one page of /address/:a/txs/chain
    WORKERS = 3
    CUT = (ConnectionResetError, BrokenPipeError, TimeoutError, http.client.IncompleteRead)
    CONNECT = 2                             # seconds to connect, over all the addresses of its name: then it is down

    def __init__(self, url, network, timeout=15, mine=False):
        self.url, self.network, self.timeout, self.mine = url.rstrip('/'), network, timeout, mine
        u = urllib.parse.urlsplit(self.url)
        if u.scheme not in ('http', 'https') or not u.hostname:
            raise ChainError(f'the Esplora server is an address that starts with https:// or http://, not {url}')
        self._kind = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
        self._host, self._port, self._base = u.hostname, u.port, u.path.rstrip('/')
        self._local = threading.local()     # each thread's open connection
        self._pool = None
        self._hex = {}                      # txid: hex, which never changes

    def _req(self, path, body=None):
        head = {'User-Agent': 'pqsb-wallet'} | ({'Content-Type': 'text/plain'} if body is not None else {})
        slow = 0
        for attempt in range(4):
            conn, reused = getattr(self._local, 'conn', None), True
            if conn is None:
                conn, reused = self._kind(self._host, self._port, timeout=self.timeout), False
                conn._create_connection = _connect_soon
                self._local.conn = conn
            try:
                conn.request('POST' if body is not None else 'GET', self._base + path, body, head)
                r = conn.getresponse()
                text = r.read().decode(errors='replace')
            except (OSError, http.client.HTTPException) as e:
                conn.close()
                self._local.conn = None
                if reused and attempt == 0:     # the server closed a connection kept open: a new one, at once
                    continue
                if isinstance(e, NoConnection):     # down: no second try, so the next server is asked at once
                    raise Unreachable(f'cannot reach the Esplora server at {public_url(self.url)}: {e}') from None
                slow += isinstance(e, TimeoutError)
                if isinstance(e, self.CUT) and attempt < 3 and slow < 2:     # a server that keeps not answering:
                    time.sleep(1 + 2 * attempt)     # give up soon, so the backup is asked; one cut once: again
                    continue
                raise Unreachable(f'cannot reach the Esplora server at {public_url(self.url)}: {e}') from None
            if 200 <= r.status < 300:      # mempool.space answers some reads with 203
                return text
            if r.status in (429, 502, 503, 504) and attempt < 3:      # busy: wait a little and ask again
                time.sleep(1 + 2 * attempt)
                continue
            raise (Unreachable if r.status in (429, 502, 503, 504) else ChainError)(
                f'{public_url(self.url)}{path.split("?")[0]}: HTTP {r.status} {text.strip()[:300]}')

    def _workers(self):
        if self._pool is None:
            self._pool = ThreadPoolExecutor(self.WORKERS, thread_name_prefix='esplora')
        return self._pool

    def _ask(self, path, body=None):
        """_req on one of the pool's threads, whose connections stay open (the threads of the page come and go)."""
        return self._workers().submit(self._req, path, body).result()

    def _json(self, path, here=False):
        """here: on this thread (one of the pool's)."""
        text = self._req(path) if here else self._ask(path)
        try:
            return json.loads(text)
        except ValueError:
            raise ChainError(f'{public_url(self.url)}{path}: not the answer of an Esplora server') from None

    def genesis(self):
        return self._ask('/block-height/0').strip()

    def tip(self):
        text = self._ask('/blocks/tip/height')
        if not text.isdigit():
            raise ChainError(f'{public_url(self.url)}: not an Esplora server (its /blocks/tip/height is not a number)')
        return int(text)

    def first_block(self):
        return 0

    def syncing(self):
        return None

    def describe(self):
        return f'Esplora, {public_url(self.url)}'

    def _address(self, spk):
        from qsb2.tx import segwit_address
        if len(spk) < 4 or not (spk[0] == 0 or 0x51 <= spk[0] <= 0x60) or spk[1] != len(spk) - 2:
            raise ChainError(f'not a segwit script: {spk.hex()}')
        return segwit_address(qsb2_network(self.network), spk[0] - 0x50 if spk[0] else 0, spk[2:])

    def _txs(self, addr):
        """Every transaction that pays or spends from addr: the mempool's and the first page of the chain's, then
        the chain's older pages."""
        txs = self._page(f'/address/{addr}/txs')
        page = [t for t in txs if t['status'].get('confirmed')]
        while len(page) >= self.PAGE:
            page = self._page(f'/address/{addr}/txs/chain/{page[-1]["txid"]}')
            txs += page
        return txs

    def _page(self, path):
        """A list of transactions, each in the shape of an Esplora one, or ChainError."""
        got = self._json(path, here=True)
        if not isinstance(got, list) or not all(_esplora_tx(t) for t in got):
            raise ChainError(f'{public_url(self.url)}: a list of transactions in a form no Esplora server gives '
                             f'({str(got)[:120]})')
        return got

    def history(self, spks, start=0):
        """As Bitcoind.history, but always whole: the server sends every transaction of an address anyway, so
        `start` would save nothing, and leaving out the early ones can make a vault spent long ago look new."""
        want = {bytes(s).hex(): bytes(s) for s in spks}
        out = {s: [] for s in want.values()}
        if not want:
            return out
        addrs = [self._address(s) for s in want.values()]
        for _ in range(5):                  # a block that comes in while reading: read again
            tip = self.tip()
            got = {}
            for txs in self._workers().map(self._txs, addrs):
                got.update((t['txid'], t) for t in txs)
            if self.tip() == tip:
                break
        seen = int(time.time())             # a transaction in the mempool: when this wallet saw it
        rows = []
        for tx in got.values():
            st = tx.get('status', {})
            height = st.get('block_height') if st.get('confirmed') else None
            rows.append((tx, height, st.get('block_hash') if height is not None else None,
                         st.get('block_time') if height is not None else seen))
        rows.sort(key=lambda t: float('inf') if t[1] is None else t[1])
        coins = {}
        for tx, height, block, when in rows:                    # the outputs first, then what spends them
            for n, o in enumerate(tx['vout']):
                if o['scriptpubkey'] in want:
                    coin = dict(txid=tx['txid'], vout=n, value=int(o['value']), height=height, block=block, time=when,
                                spent_by=None, spent_height=None, spent_time=None)
                    coins[(tx['txid'], n)] = coin
                    out[want[o['scriptpubkey']]].append(coin)
        for tx, height, _, when in rows:
            for i in tx['vin']:
                coin = coins.get((i.get('txid'), i.get('vout')))
                if coin:
                    coin['spent_by'], coin['spent_height'], coin['spent_time'] = tx['txid'], height, when
                    coin['spent_tx'] = dict(hex=self.tx_hex(tx['txid']), vsize=(tx['weight'] + 3) // 4, outputs=[
                        (int(o['value']), o['scriptpubkey'], o.get('scriptpubkey_address')) for o in tx['vout']])
        return out

    def tx_hex(self, txid, block=None):
        if txid not in self._hex:
            self._hex[txid] = self._ask(f'/tx/{txid}/hex').strip()
        return self._hex[txid]

    def unspent(self, txid, vout):
        try:
            tx = self._json(f'/tx/{txid}')
        except ChainError as e:
            if 'HTTP 404' in str(e):                # a transaction this server does not know
                return None
            raise
        try:
            out = tx['vout'][vout] if 0 <= vout < len(tx['vout']) else None
            if out is None or self._json(f'/tx/{txid}/outspend/{vout}').get('spent', True):
                return None
            return dict(value=int(out['value']), script=out['scriptpubkey'], confirmed=bool(tx['status'].get('confirmed')))
        except (KeyError, TypeError, ValueError, AttributeError):
            raise ChainError(f'{public_url(self.url)}/tx/{txid}: not the answer of an Esplora server') from None

    def broadcast(self, raw):
        return self._ask('/tx', raw.encode()).strip()

    def fee_rate(self):
        try:
            est = self._json('/fee-estimates')
        except ChainError:
            return None
        try:                                # an answer in another shape: no estimate, as with none
            near = [k for k in est if k.isdigit() and int(k) >= 6]
            r = float(est[min(near, key=int)]) if near else None
        except (TypeError, ValueError, AttributeError):
            return None
        return r if r is not None and math.isfinite(r) and r > 0 else None



def _esplora_tx(t):
    """Whether t has the shape of an Esplora transaction, as far as the wallet reads it."""
    def hex_id(x):
        return isinstance(x, str) and len(x) == 64 and all(ch in '0123456789abcdef' for ch in x)
    try:
        st = t['status']
        return (hex_id(t['txid']) and isinstance(t['weight'], int) and isinstance(st, dict)
                and (not st.get('confirmed') or isinstance(st.get('block_height'), int) and hex_id(st.get('block_hash')))
                and all(isinstance(o['value'], int) and isinstance(o['scriptpubkey'], str) for o in t['vout'])
                and all(isinstance(i, dict) for i in t['vin']))
    except (KeyError, TypeError):
        return False


class Failover:
    """The default Esplora server and its backup: each call goes to the first, and to the backup when the first does
    not answer, so one company's bad evening does not leave the wallet blind. Only for the default: a server someone
    chose is never swapped for another."""
    partial = False                         # both are Esplora servers

    REST = 120                              # seconds a server is left for last once it did not answer

    def __init__(self, *servers):
        self.servers = list(servers)        # a queue: asked in this order
        self._rest = {}                     # id(server): until when it goes after the others

    first = property(lambda self: self.servers[0])
    backup = property(lambda self: self.servers[1])

    def _try(self, name, *args):
        """The call, from the first server that answers: those that did not a moment ago are asked last, so a
        server that is down costs its wait once, not at every call of a page."""
        now, first = time.time(), None
        for s in sorted(self.servers, key=lambda s: self._rest.get(id(s), 0) > now):
            try:
                return getattr(s, name)(*args)
            except Unreachable as x:
                self._rest[id(s)] = time.time() + self.REST
                first = first or x
        raise first

    def tip(self): return self._try('tip')
    def genesis(self): return self._try('genesis')
    def history(self, spks, start=0): return self._try('history', spks, start)
    def tx_hex(self, txid, block=None): return self._try('tx_hex', txid, block)
    def unspent(self, txid, vout): return self._try('unspent', txid, vout)
    def sources(self): return list(self.servers)
    def broadcast(self, raw): return self._try('broadcast', raw)
    def fee_rate(self): return self._try('fee_rate')
    def first_block(self): return 0
    def syncing(self): return None

    def describe(self):
        return f'{self.first.describe()} ({" or ".join(public_url(s.url) for s in self.servers[1:])} when it does not answer)'


def sources(node):
    """Every server behind a source: the first and the backup of a Failover, else the source itself."""
    return node.sources() if isinstance(node, Failover) else [node]


_public = {}                                # url: the Esplora of a default server, asked before signing


def witnesses(node, network):
    """The servers asked about a coin before it is signed: every one behind the source, and the network's default
    server and its backup too when the source is one Esplora server that is not one's own: a server alone, a public
    one or a friend's, could make up a coin and burn a vault's one signature."""
    got = sources(node)
    if isinstance(node, Failover) or getattr(node, 'mine', False):
        return got
    have = {getattr(s, 'url', None) for s in got}
    for url in (DEFAULT_ESPLORA.get(network), *BACKUP_ESPLORA.get(network, ())):
        if url and url.rstrip('/') not in have:
            if (url, network) not in _public:
                _public[(url, network)] = Esplora(url, network)
            got.append(_public[(url, network)])
    return got


def network_of(node):
    """The network a source is on, from its block 0 (mainnet, testnet3, testnet4, signet, regtest), or None."""
    return GENESIS.get(node.genesis())


def check_network(node, network):
    """ChainError unless the source is on `network` (its block 0): a server of another chain would show coins that
    are not there, or hide the ones that are."""
    on = network_of(node)
    if on != network:
        raise ChainError(f'{node.describe()} is on {on or "another chain"}, not on {network}: nothing is read from it')


def plain_ok(url):
    """Whether a server at url may be read over plain http: one on this machine, on a network of one's own (a
    private address, a name with no dot or one that ends in .local) or on Tor. Anywhere else, whoever is in between
    could change what it says."""
    host = urllib.parse.urlsplit(url).hostname or ''
    if host == 'localhost' or host.endswith(('.localhost', '.local', '.onion')) or not set(host) & set('.:'):
        return True
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return False


def source(network, chain, esplora=None, rpc=None, cookie=None, rpc_user=None, rpc_password=None, esplora_mine=False):
    """A chain source from its settings: chain is esplora (with its url; esplora_mine: a server of one's own) or
    bitcoind (with rpc, and a cookie or a user and password). The network's default Esplora server comes with its
    backup."""
    if chain == 'esplora':
        if not esplora:
            raise ChainError(f'{network}: no Esplora server named (esplora = "https://...")')
        if esplora.rstrip('/') == DEFAULT_ESPLORA.get(network) and BACKUP_ESPLORA.get(network):
            return Failover(Esplora(esplora, network), *(Esplora(u, network) for u in BACKUP_ESPLORA[network]))
        return Esplora(esplora, network, mine=bool(esplora_mine))
    if chain == 'bitcoind':
        return Bitcoind(rpc, cookie=None if rpc_user else cookie, user=rpc_user, password=rpc_password)
    raise ChainError(f'{network}: chain is {chain}: it can be {" or ".join(CHAINS)}')


def own_settings(datadir):
    """The chain settings of the wallet's folder (config.json), or {}. One written by init --rpc names no chain: it is
    a node's."""
    path = os.path.join(datadir, 'config.json')
    try:
        own = json.load(open(path))
    except FileNotFoundError:
        return {}
    if 'chain' not in own and ('rpc' in own or 'cookie' in own):
        own['chain'] = 'bitcoind'
    return own


def default_source(network):
    """The source of pqsbw/config.py for the network, whatever a wallet's folder says."""
    c = Config(network)
    return source(network, c.chain, esplora=c.esplora, rpc=c.rpc, cookie=c.cookie, rpc_user=c.rpc_user,
                  rpc_password=c.rpc_password, esplora_mine=c.esplora_mine)


def connect(network, datadir, fallback=None):
    """The chain source of the wallet in datadir: its config.json's if it names one, else `fallback` if given (a
    source already made), else the config's."""
    c, own = Config(network), own_settings(datadir)
    if not own.get('chain'):
        return fallback if fallback is not None else default_source(network)
    keys = ('esplora', 'rpc', 'cookie', 'rpc_user', 'rpc_password', 'esplora_mine')
    if own.get('chain') and own['chain'] != c.chain:        # another kind than the config's: only its own settings
        return source(network, own['chain'], **{k: own.get(k) for k in keys})
    return source(network, own.get('chain') or c.chain, **{k: own.get(k, getattr(c, k)) for k in keys})
