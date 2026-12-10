"""The web page with no wallet open, a new one, opening one with its words in one browser and not another, two
browsers sharing it, closing it, the three words asked back and how many wrong ones it takes, opening it again from
the chain, the history, the preferences (language, unit, network, chain server), a page with no key to come in, the
form token and the origin, and the folder of a wallet of 0.9.2 left untouched, against the regtest node of tools/regtest.sh:
python3 -m tests.test_web

A server on a free port and a temporary folder each run; the live wallets are not touched."""
import fcntl
import gc
import html
import http.client
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import weakref
from http.server import ThreadingHTTPServer

from pqsbw import bip39, web
from pqsbw.chain import ChainError, Esplora
from pqsbw.core.store import memory_folder
from pqsbw.wallet import GAP, coin_id, fingerprint
from tests.test_regtest import faucet, fund, mine, node


class Client:
    """A browser: it keeps the cookie the page gives it, when it gives one (a wallet open, or new words)."""
    def __init__(self, site):
        self.site = site
        self.extra = ''                     # more cookies: the preferences
        self.set = []                       # the cookies of the last answer
        self.host = site.hosts[0]
        self.sid = ''                       # no cookie yet
        self.born = ''                      # the last cookie given, whole

    def go(self, method, path, form=None, cookie=True, origin=None):
        port = self.site.port
        c = http.client.HTTPConnection('127.0.0.1', port, timeout=900)
        h = {'Host': self.host, 'Cookie': (f'{self.site.cookie()}={self.sid}' if cookie else 'x=1') + self.extra}
        body = None
        if form is not None:                # the network of the page the form is on, as _csrf writes it
            net = re.search(r'pqsbw_net=(\w+)', self.extra)
            net = self.site.apps[net.group(1) if net and net.group(1) in self.site.apps else self.site.default].network
            br = self.site.browsers.get(self.sid)
            if br and br.wallet:          # the network of the wallet open, if one is
                net = self.site.apps[br.wallet[0]].network
            body = urllib.parse.urlencode({'csrf': self.site.csrf, 'page_net': net, **form})
            h.update({'Content-Type': 'application/x-www-form-urlencoded', 'Origin': origin or f'http://{self.host}'})
        c.request(method, path, body, h)
        r = c.getresponse()
        self.set = r.msg.get_all('Set-Cookie') or []
        got = [x for x in self.set if x.startswith(f'{self.site.cookie()}=')]
        assert len(got) <= 1, self.set
        if got and cookie:
            self.born, self.sid = got[0], got[0].split(';')[0].split('=', 1)[1]
        self.headers = r.msg
        out = r.status, r.getheader('Location'), r.read().decode()
        c.close()
        return out

    def get(self, path):
        return self.go('GET', path)

    def post(self, path, form):
        return self.go('POST', path, form)


class Whole:
    """The regtest node as a source that reads an address's whole history whatever block it is given: an Esplora
    server."""
    partial = False

    def __init__(self, node):
        self.node = node

    def __getattr__(self, name):
        return getattr(self.node, name)


class Syncing:
    """The regtest node, saying it is (or is not) still catching up."""
    def __init__(self, node, ibd):
        self.node, self.ibd = node, ibd

    def syncing(self):
        return (self.node.tip(), self.node.tip() + 1000) if self.ibd else None

    def __getattr__(self, name):
        return getattr(self.node, name)


def freed(gone):
    """Whether gone() comes true within a few seconds of collecting: the thread of the request that closed a wallet
    holds it until it ends, a moment after its answer."""
    for _ in range(50):
        gc.collect()
        if gone():
            return True
        time.sleep(0.1)
    return False


def typed(phrase, which, wrong=False):
    words = phrase.split()
    return {f'p{k}': ('zoo' if wrong and words[k] != 'zoo' else 'abandon') if wrong else words[k].upper() for k in which}


def main():
    tmp = tempfile.mkdtemp(prefix='pqsbw-web-')
    d = os.path.join(tmp, 'regtest')
    httpd = None
    try:
        os.makedirs(d, mode=0o700)
        os.environ['XDG_RUNTIME_DIR'] = tmp     # the job files: in memory if tmp is (else /dev/shm), never this user's own
        app = web.App(d, 'regtest', node, default=lambda: node)
        site = web.Site([app], 0)
        web.Handler.site = site
        httpd = ThreadingHTTPServer(('127.0.0.1', 0), web.Handler)
        site.port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        assert site.hosts == [f'pqsbw.localhost:{site.port}']
        c = Client(site)

        def br(cl=None):
            return site.browsers.get((cl or c).sid) or web.Browser()      # with nothing to remember, none

        def W(net='regtest', cl=None):
            """The wallet this browser has open, if it is of net, or None."""
            got = br(cl).wallet
            return got[1] if got and got[0] == net else None

        # no wallet open: two big buttons, a new wallet or one opened with its 12 words; every other page sends there
        code, _, body = c.get('/')
        assert code == 200 and '<h1>Welcome to the PQSB wallet</h1>' in body and 'Every address' not in body and re.search(r'class="main" href="/new">.*Create a new wallet', body), body
        assert 'href="/open">' in body and 'Open a wallet' in body and 'action="/open"' not in body, body
        assert 'href="/close"' not in body and 'Import words' not in body, body
        assert '<html lang="en">' in body and 'href="/preferences"' in body and 'class="back"' not in body, body
        code, _, body = c.get('/open')
        assert code == 200 and 'action="/open"' in body and 'name="block" value="0"' in body and 'class="back"' in body, body
        body = c.get('/preferences')[2]
        assert 'name="lang" value="ca"' in body and 'action="/lock"' not in body and 'offers only regtest' in body, body
        assert 'name="chain_regtest"' in body and 'action="/preferences/chain"' not in body, body      # one form, one Save
        # three blocks: language and unit with Save, then the network and its chain server with Connect (and, with a
        # wallet open, the wallet with Close)
        assert body.count('<form ') == 2 and body.count('<button') == 2, body
        assert re.search(r'name="lang".*name="unit".*>Save</button></form>.*name="net".*name="chain_regtest".*>Connect</button></form>', body, re.S), body
        assert c.post('/preferences', {'lang': 'en', 'unit': 'sats'})[:2] == (303, '/?done=saved') and 'Preferences saved.' in c.get('/?done=saved')[2]
        assert c.post('/preferences', {'net': 'regtest', 'chain_regtest': 'default'})[:2] == (303, '/?done=saved')
        assert '<div class="sub">' in body and 'goes back to the first page' in body, body
        for path in ('/vaults', '/close', '/import', '/receive'):
            assert c.get(path)[:2] == (303, '/'), path
        assert c.post('/rescan', {})[:2] == (303, '/') and c.post('/close', {})[:2] == (303, '/')
        assert c.sid == '' and not site.browsers            # the page opens with no key, and gives no cookie yet
        real = app.node                     # a signet node still catching up: the page says so
        app.network, app.node = 'signet', Syncing(real, True)
        assert 'still syncing: block' in c.get('/')[2] and 'still syncing: block' in c.get('/open')[2]
        app.node = Syncing(real, False)
        assert 'still syncing' not in c.get('/')[2] and 'still syncing' not in c.get('/open')[2]
        app.network, app.node = 'regtest', real
        # a source that sends an address's whole history (an Esplora server) asks for no first block, and takes none:
        # one typed too late would only hide coins
        app.node = Whole(real)
        body = c.get('/open')[2]
        assert 'name="block"' not in body and 'First block to read' not in body and 'name="words"' in body, body
        nw = Client(site)
        body = nw.get('/new')[2]
        assert 'Write down too the block' not in body and br(nw).pending[4] == 0 and 'Fingerprint of this wallet' in body, body
        assert nw.post('/new/other', {})[:2] == (303, '/new') and nw.get('/')[0] == 200 and not site.browsers
        code, where, _ = nw.post('/open', {'words': bip39.new_phrase(), 'block': str(real.tip())})
        assert (code, where) == (303, '/opening') and W(cl=nw).birth == 0, (code, where)
        assert nw.post('/close', {})[:2] == (303, '/?done=closed')
        assert nw.get('/')[0] == 200 and not site.browsers
        app.node = real
        assert 'name="block" value="0"' in c.get('/open')[2]
        print('no wallet open: ok')

        # a new wallet: the words, then three of them typed back. Each browser has its own new words
        code, _, body = c.get('/new')
        _, phrase, which, _, birth = br().pending
        assert code == 200 and all(f'</span>{w}</li>' in body for w in phrase.split()), body
        assert birth == node.tip() and f'Write down too the block it starts at, {birth:,}' in body, body
        fp = fingerprint(bip39.seed(phrase))                # the fingerprint to write down with the words
        assert 'Fingerprint of this wallet' in body and f'<div class="v mono">{fp}</div>' in body, body
        assert 'class="fp"' not in body, body               # the header shows it only with the wallet open
        assert c.sid in site.browsers and 'HttpOnly; SameSite=Strict' in c.born, c.born     # its cookie began here
        nc = Client(site)                       # another browser: words of its own, and the first keeps its own
        code, _, body = nc.get('/new')
        assert code == 200 and br(nc).pending[1] != phrase and phrase not in html.unescape(body), body
        assert sorted(site.browsers) == sorted([c.sid, nc.sid]) and br().pending[1] == phrase
        assert nc.post('/new/other', {})[:2] == (303, '/new') and br(nc).pending is None
        assert nc.get('/')[0] == 200 and list(site.browsers) == [c.sid]         # holding nothing, it is forgotten
        code, _, body = c.get('/new')
        _, phrase, which, _, birth = br().pending
        assert code == 200 and birth == node.tip() and all(f'</span>{w}</li>' in body for w in phrase.split()), body
        code, _, body = c.get('/new?step=2')
        assert code == 200 and 'class="words"' not in body and all(f'name="p{k}"' in body for k in which), body
        code, _, body = c.post('/new', typed(phrase, which, wrong=True))
        assert code == 200 and 'not the right one' in body and W() is None, body
        code, where, _ = c.post('/new', typed(phrase, which))
        assert (code, where) == (303, '/opening?done=new'), (code, where)
        assert W() and W().check_words(dict(enumerate(phrase.split()))) and W().birth == birth
        assert br().pending is None                                    # the wallet has them now
        assert os.listdir(d) == [] and sorted(os.listdir(tmp)) == ['regtest']    # nothing on the disk
        br().pending = ('regtest', bip39.new_phrase(), [0, 1, 2], 0, 0)          # one started long ago: it goes
        site.sweep()
        assert br().pending is None and W()
        code, _, body = c.get('/?done=new')
        assert code == 200 and 'Wallet created' in body and 'Confirmed balance' in body and 'href="/close"' not in body, body
        # the fingerprint on every page of the open wallet: the one shown with its words. A wallet that never
        # received anything says so, with it: 12 words with one mistyped open another wallet, an empty one
        assert W().fingerprint == fp and re.search(rf'<span class="fp" title="[^"]+">{fp}</span>', body), body
        assert 'has never received anything' not in body, body          # not right after making it
        body = c.get('/')[2]
        assert 'has never received anything' in body and f'<b class="mono">{fp}</b>' in body, body
        assert f'>{fp}</span>' in c.get('/receive')[2] and 'cannot be spent</a>' not in body
        assert 'formaction="/close">Close<' in body, body
        body = c.get('/preferences')[2]
        assert 'action="/close"' in body and 'Close the wallet' in body and 'href="/close"' not in body, body
        assert 'action="/logout"' not in body and 'action="/lock"' not in body, body       # one button, nothing else
        assert 'Changing the network closes the wallet.' in body, body
        assert c.get('/new')[:2] == (303, '/') == c.get('/open')[:2] and c.get('/import')[0] == 404
        print('new wallet: ok')

        # another browser comes in with no key, and ends nobody's wallet. Any 12 words open their wallet, Close
        # forgets it, and unused it goes
        other = Client(site)
        code, _, body = other.get('/')
        assert code == 200 and 'Open a wallet' in body and 'Confirmed balance' not in body, body
        assert other.sid == '' and list(site.browsers) == [c.sid] and 'Confirmed balance' in c.get('/')[2]
        assert other.get('/vaults')[:2] == (303, '/') and other.post('/rescan', {})[:2] == (303, '/')
        assert other.post('/receive/new', {})[:2] == (303, '/') and other.post('/close', {})[:2] == (303, '/')
        body = other.get('/preferences')[2]
        assert 'action="/close"' not in body and 'Changing the network closes' not in body, body
        for words, why in (('one two three', 'write the 12 words'), ('abandon ' * 12, 'checksum')):
            code, _, body = other.post('/open', {'words': words, 'block': '0'})
            assert code == 200 and why in body and W(cl=other) is None, body
        code, _, body = other.post('/open', {'words': phrase, 'block': str(node.tip() + 5)})
        assert code == 200 and 'first block' in body and W(cl=other) is None, body
        p2 = bip39.new_phrase()
        code, where, _ = other.post('/open', {'words': p2, 'block': '0'})
        assert (code, where) == (303, '/opening') and not W(cl=other).check_words(dict(enumerate(phrase.split()))), (code, where)
        assert 'Confirmed balance' in other.get('/')[2] and 'action="/close"' in other.get('/preferences')[2]
        # Close: this browser forgets everything, and its cookie is worth nothing; nothing keeps a wallet no
        # browser has (App.wallets holds it weakly)
        gone = weakref.ref(W(cl=other))
        br(other).ask, br(other).misses = [0, 1, 2], 2         # the three words asked, and those typed wrong: all go
        code, where, _ = other.post('/close', {})
        assert (code, where) == (303, '/?done=closed') and W(cl=other) is None, (code, where)
        assert br(other).wallet is br(other).pending is br(other).ask is None and not br(other).misses, vars(br(other))
        body = other.get('/?done=closed')[2]
        assert 'Wallet closed: this browser forgot everything.' in body and 'href="/open"' in body, body
        assert 'href="/new"' in body and other.sid not in site.browsers, body
        assert freed(lambda: gone() is None), list(app.wallets)
        code, where, _ = other.post('/open', {'words': ' ' + phrase.upper().replace(' ', '\n')})    # no block: the first
        assert (code, where) == (303, '/opening') and W(cl=other).birth == 0, (code, where, W(cl=other).birth)
        assert W(cl=other).check_words(dict(enumerate(phrase.split())))
        # using it keeps it open WORDS_IDLE more, for as long as it is used: there is no other limit
        br(other).wallet[2] -= web.WORDS_IDLE - 60
        assert 'Confirmed balance' in other.get('/')[2] and web._clock() - br(other).wallet[2] < 60
        assert len(br(other).wallet) == 3 and not hasattr(web, 'WORDS_MOST')
        # unused for WORDS_IDLE, an open wallet forgets its words: at the next request, or with none (the server's sweep)
        br(other).wallet[2] -= web.WORDS_IDLE + 1
        assert 'Open a wallet' in other.get('/')[2] and W(cl=other) is None
        assert other.post('/open', {'words': phrase})[0] == 303
        br(other).wallet[2] -= web.WORDS_IDLE + 1
        sv = web.Server(('127.0.0.1', 0), web.Handler)      # what the server does between requests, with none
        sv.site = site
        try:
            sv.service_actions()
        finally:
            sv.server_close()
        assert W(cl=other) is None and list(site.browsers) == [c.sid]
        assert c.post('/close', {})[:2] == (303, '/?done=closed')          # and this one opens it again, from its words
        assert c.post('/open', {'words': phrase})[:2] == (303, '/opening') and W()
        # the words taken, a page says at once that the wallet is being read, and goes by itself to the home page, which
        # reads it; read already, there is nothing to wait for
        assert W().last is None
        code, _, body = c.get('/opening')
        assert code == 200 and 'Opening your wallet' in body and 'class="reading"' in body and 'content="0;url=/?fresh=1"' in body and W().last is None, body
        assert 'Confirmed balance' in c.get('/?fresh=1')[2] and W().last and c.get('/opening')[:2] == (303, '/')
        # a page shows what the wallet read last at once, and when that is old it asks for itself again, read from the chain:
        # a click never waits for the chain server. Not the page where a vault is picked, which would load again under the choice
        at = W().last['at'] = W().last['at'] - 60
        body = c.get('/')[2]
        assert 'Confirmed balance' in body and 'content="0;url=/?fresh=1"' in body and W().last['at'] == at, body
        body = c.get('/vaults?show=all')[2]
        assert 'content="0;url=/vaults?show=all&amp;fresh=1"' in body and W().last['at'] == at, body
        body = c.get('/?fresh=1')[2]
        assert 'Confirmed balance' in body and 'http-equiv="refresh"' not in body and W().last['at'] > at, body
        assert 'http-equiv="refresh"' not in c.get('/')[2]
        W().last['at'] -= 60
        at = W().last['at']
        assert 'http-equiv="refresh"' not in c.get('/send')[2] and W().last['at'] > at
        print('two browsers in, any words open their wallet, Close, forgotten when unused: ok')

        # every form says the network of its page: one sent from a page of another network does nothing
        assert 'name="page_net" value="regtest"' in c.get('/preferences')[2]
        code, _, body = c.post('/receive/new', {'page_net': 'signet'})     # a network this page does not offer
        assert code == 400 and 'That page was of another network' in body and 'nothing was done' in body, body
        assert W().issued == 0
        assert c.post('/rescan', {'page_net': ''})[0] == 400 and W().issued == 0
        print('the network of each form: ok')

        # every form carries the form token, and comes from the page's own origin: anything else does nothing
        for form, origin in (({'csrf': '0' * 64}, None), ({'csrf': ''}, None), ({}, f'http://pqsbw.localhost:{site.port + 1}'),
                             ({}, 'http://example.com')):
            code, _, body = c.go('POST', '/receive/new', form, origin=origin)
            assert code == 403 and W().issued == 0, (form, origin, code, body)
            assert c.go('POST', '/close', form, origin=origin)[0] == 403 and W() is not None
        assert c.go('POST', '/receive/new', {}, origin=f'http://{c.host}')[0] == 303 and W().issued == 1
        W().store.update_state(lambda st: st.update(issued=0))
        W().last = None
        print('the form token and the origin: ok')

        # Receive only shows: with no free address it offers to give one, and hands out nothing by itself (a browser
        # that loads links ahead must not use up addresses)
        body = c.get('/receive')[2]
        assert 'No address given yet. Ask for one.' in body and 'action="/receive/new"' in body and W().issued == 0, body
        assert c.headers['Cross-Origin-Opener-Policy'] == 'same-origin' == c.headers['Cross-Origin-Resource-Policy']
        try:                                    # the page listens on this machine only, unless told on purpose
            web.serve([], 0, listen='0.0.0.0')
        except SystemExit as x:
            assert 'PQSBW_ALLOW_REMOTE' in str(x), x
        else:
            raise AssertionError('listening on 0.0.0.0 was not refused')
        try:                                    # IPv4 only: an IPv6 address says so, not a crash
            web.serve([], 0, listen='::1')
        except SystemExit as x:
            assert 'IPv4 only' in str(x), x
        else:
            raise AssertionError('listening on ::1 was taken')
        # a connection that stays silent is closed after Handler.timeout, and a form that never arrives whole too; neither
        # leaves a traceback in the log
        assert 0 < web.Handler.timeout <= 120
        was, web.Handler.timeout = web.Handler.timeout, 1
        err, sys.stderr = sys.stderr, io.StringIO()
        try:
            for head in ('', f'POST /rescan HTTP/1.1\r\nHost: {c.host}\r\nCookie: {site.cookie()}={c.sid}\r\n'
                             f'Content-Length: 10\r\n\r\n'):
                s = socket.create_connection(('127.0.0.1', site.port), timeout=10)
                s.sendall(head.encode())
                assert s.recv(100) == b'', 'a silent connection was answered, or stayed open'
                s.close()
            log = sys.stderr.getvalue()
        finally:
            sys.stderr, web.Handler.timeout = err, was
        assert 'Traceback' not in log, log
        k = http.client.HTTPConnection('127.0.0.1', site.port, timeout=10)    # a length that is no length: refused
        k.putrequest('POST', '/rescan', skip_host=True)
        for name, value in (('Host', c.host), ('Cookie', f'{site.cookie()}={c.sid}'),
                            ('Content-Length', '-1')):
            k.putheader(name, value)
        k.endheaders()
        assert k.getresponse().status == 400
        k.close()
        print('receive only shows, two more headers, no listening on the network, silent connections closed, no negative length: ok')

        # some coins, and a spend signed but not sent: kept while the wallet is open, and the page says so
        a0 = W().address(0)
        # New address goes to the page of the address just made, which says so; a vault ready to receive leads to its
        # QR from the list and from its own page, and has a filter of its own
        assert c.post('/receive/new', {})[:2] == (303, '/receive?v=0&new=1') and a0 in c.get('/receive')[2]
        body = c.get('/receive?v=0&new=1')[2]
        assert 'New address made: vault 0' in body and a0 in body and 'class="btn sec once"' in body, body
        assert 'class="fresh"' in body and 'class="fresh"' not in c.get('/receive?v=0')[2] and '>Vault 0</span></h1>' in body
        assert 'New address made' not in c.get('/receive?v=0')[2] and 'New address made' not in c.get('/receive?v=7&new=1')[2]
        body = c.get('/vaults?show=ready&fresh=1')[2]
        assert 'href="/receive?v=0"' in body and 'show=ready" class="on"' in body and 'http-equiv' not in body, body
        assert 'href="/receive?v=0"' in c.get('/vault/0')[2]
        fund(a0, 100_000)
        a1 = W().address(1)
        assert 'Ask for a new one' in c.get('/receive')[2]         # vault 0 has its payment on the way
        assert c.post('/receive/new', {})[:2] == (303, '/receive?v=1&new=1') and a1 in c.get('/receive')[2]
        assert W().last['behind']               # read before the address was given: the lists read again by themselves
        assert 'url=/vaults?show=ready&amp;fresh=1"' in c.get('/vaults?show=ready')[2]
        body = c.get('/receive?v=0')[2]         # vault 0 is not ready to receive any more: the one that is, instead
        assert a0 not in body and a1 in body, body
        c.post('/rescan', {})
        body = c.get('/vaults?show=ready')[2]
        assert 'href="/receive?v=1"' in body and 'Vault 0<' not in body and 'href="/receive?v=0"' not in c.get('/vault/0')[2], body
        fund(a1, 30_000)
        mine()
        r = W().spend(0, [(faucet('getnewaddress'), 20_000)])
        W().last = None
        body = c.get('/vault/0')[2]
        assert 'Changed your mind?' in body and 'action="/vault/0/broadcast"' in body, body
        assert 'leave it without sending it, and it is forgotten' in body, body
        assert os.listdir(d) in ([], ['jobs']) and os.listdir(app.jobs.root) == []     # nothing of the spend is kept
        W().broadcast(0)
        W().last = None
        mine()
        before = W().scan()
        print('a spend signed and not sent: ok')

        # closing, and opening it again: everything back from the chain, the spend with change included
        code, where, _ = c.post('/close', {})
        assert (code, where) == (303, '/?done=closed') and W() is None and freed(lambda: not app.wallets), list(app.wallets)
        code, _, body = c.get('/open')
        assert code == 200 and 'name="block" value="0"' in body, body
        for words, why in (('abandon ' * 12, 'checksum'), ('one two three', 'write the 12 words'),
                           (' '.join(phrase.split()[:11] + ['qwerty']), 'Word 12 is not in the BIP39')):
            code, _, body = c.post('/open', {'words': words, 'block': '0'})
            assert code == 200 and why in body and W() is None, (why, body)
        code, where, _ = c.post('/open', {'words': '  ' + phrase.upper().replace(' ', '\n') + ' ', 'block': '0'})
        assert (code, where) == (303, '/opening'), (code, where, _)
        assert 'Confirmed balance' in c.get('/')[2]
        after = W().last
        assert after['total'] == before['total'], (after['total'], before['total'])
        assert [(v['address'], v['status']) for v in after['vaults']] == [(v['address'], v['status']) for v in before['vaults']]
        rb = W().record(0)
        assert rb['recovered'] and (rb['txid'], rb['change'], rb['change_vault']) == (r['txid'], r['change'], r['change_vault'])
        assert W().last['scanned'] > 100                  # the first scan after it opens looks further
        assert 'Look 100 vaults further' in c.get('/vaults')[2]
        assert c.post('/rescan', {'deep': '1'})[:2] == (303, '/vaults?show=all&done=deep')
        assert 'Read 1' in c.get('/vaults?show=all&done=deep')[2]
        print('close and open again: ok')

        # the history: rows by day that open in place, and its filters
        code, _, body = c.get('/history')
        assert code == 200 and body.count('<details class="hx">') == 3 and 'Today' in body, body
        assert 'Sent · Vault 0' in body and 'Received · Vault 0' in body and 'Received · Vault 1' in body, body
        assert f'↺ {r["change"]:,} → Vault {r["change_vault"]}' in body and r['txid'] in body, body
        bals = re.findall(r'balance ([0-9,]+)<', body)    # the newest row ends at the wallet's balance
        assert len(bals) == 3 and bals[0] == f"{W().last['total']['balance']:,}" and bals[-1] in ('100,000', '30,000'), bals   # both paid in one block
        body = c.get('/history?kind=received')[2]
        assert body.count('<details class="hx">') == 2 and 'Sent ·' not in body, body
        body = c.get('/history?kind=sent&vault=1')[2]
        assert '<details class="hx">' not in body and 'No movements with this filter' in body, body
        body = c.get('/history?vault=1')[2]
        assert body.count('<details class="hx">') == 1 and 'Received · Vault 1' in body, body
        print('history: ok')

        # Catalan: Preferences sets a cookie (and nothing for a value it does not know)
        code, where, _ = c.post('/preferences', {'lang': 'ca', 'unit': 'sats', 'net': 'regtest'})
        assert (code, where) == (303, '/?done=saved'), (code, where)
        assert any(x.startswith('pqsbw_lang=ca;') for x in c.set) and any(x.startswith('pqsbw_net=regtest;') for x in c.set), c.set
        c.post('/preferences', {'lang': 'xx', 'unit': 'eur', 'net': 'main'})
        assert c.set == [], c.set
        c.extra = '; pqsbw_lang=ca'
        assert 'Preferències desades' in c.get('/?done=saved')[2]
        body = c.get('/history')[2]
        assert '<html lang="ca">' in body and 'Avui' in body and 'Enviat · Vault 0' in body and 'Rebut · Vault 1' in body, body
        bals = re.findall(r'saldo ([0-9.]+)<', body)
        assert len(bals) == 3 and bals[0] == f"{W().last['total']['balance']:,}".replace(',', '.'), bals
        body = c.get('/')[2]
        assert 'Saldo confirmat' in body and 'Rebre' in body and '>Preferències</a>' in body, body
        assert 'formaction="/close">Tanca<' in body, body
        body = c.get('/vault/0')[2]
        assert 'Despesa signada' in body and 'llegida de la cadena' in body and 'Gastada' in body, body
        assert 'Tanca la cartera' in c.get('/preferences')[2]
        c.extra = ''
        assert 'Confirmed balance' in c.get('/')[2]
        print('catalan: ok')

        # BTC: every amount in it, and a send form typed in it; the wallet still counts in sats
        bal = W().last['total']['balance']
        c.extra = '; pqsbw_unit=btc'
        body = c.get('/')[2]
        assert f'{bal // 10**8}.{bal % 10**8:08d}<small>BTC</small>' in body, body
        bals = re.findall(r'balance ([0-9.]+)<', c.get('/history')[2])
        assert bals[0] == f'{bal // 10**8}.{bal % 10**8:08d}', bals
        ready = next(v for v in W().scan()['vaults'] if v['status'] == 'protected')
        i, to = ready['index'], faucet('getnewaddress')
        body = c.get(f'/send?v={i}')[2]
        assert 'Amount (BTC)' in body and 'name="unit" value="btc"' in body, body
        code, _, body = c.post(f'/send/{i}', {'n': '1', 'unit': 'btc', 'to0': to, 'amt0': '0,0001', 'rate': '2', 'action': 'check'})
        assert code == 200 and 'Check the spend' in body and '0.00010000' in body and 'name="unit" value="btc"' in body, body
        body = c.post(f'/send/{i}', {'n': '1', 'unit': 'btc', 'to0': to, 'amt0': '0.000000001', 'rate': '2', 'action': 'check'})[2]
        assert 'not an amount in BTC' in body, body
        body = c.post(f'/send/{i}', {'n': '1', 'unit': 'sats', 'to0': to, 'amt0': '10000', 'rate': '2', 'action': 'edit'})[2]
        assert 'value="0.0001"' in body, body       # a form written in sats, the unit changed meanwhile: now in BTC
        assert W().vault(i)['status'] == 'protected'
        c.extra = ''
        print('unit: ok')

        # fees on the page: a rate that is no number is said so; a high fee needs its box; Sign signs only the plan the
        # summary showed, at its exact rate
        for bad in ('inf', 'abc'):
            code, _, body = c.post(f'/send/{i}', {'n': '1', 'unit': 'sats', 'to0': to, 'amt0': '1000', 'rate': bad, 'action': 'check'})
            assert code == 200 and 'is not a number of sat/vB' in body and 'Check the spend' not in body, body
        code, _, body = c.post(f'/send/{i}', {'n': '1', 'unit': 'sats', 'to0': to, 'amt0': '1000', 'rate': '2', 'action': 'check'})
        assert code == 200 and 'This fee is high: it is ' in body and 'name="high_fee" value="yes" required' in body, body
        sign = re.search(rf'action="/send/{i}/sign">(.*?)</form>', body).group(1)
        form = {k: html.unescape(v) for k, v in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', sign)}
        assert form['rate'] == '2.0' and len(form['plan']) == 32 and form['amt0'] == '1000', form
        which = br().ask
        assert 'To sign, type these three of your 12 words.' in body and all(f'name="p{k}"' in sign for k in which), body
        br().misses = 0
        others = [k for k in range(12) if k not in which]           # no words, one wrong, right ones at other places
        for words in ({}, typed(phrase, which, wrong=True), typed(phrase, others)):     # : nothing is signed
            code, _, body = c.post(f'/send/{i}/sign', dict(form, high_fee='yes', **words))
            assert code == 200 and 'A word is not the right one: nothing was signed.' in body and W().record(i) is None, body
            assert br().ask == which and 'Check the spend' in body, body
        assert br().misses == 3
        # three words typed wrong MISSES times in a row: the browser forgets the wallet, and asks for the 12 again
        for k in range(3, web.MISSES - 1):
            code, _, body = c.post(f'/send/{i}/sign', dict(form, high_fee='yes', **typed(phrase, which, wrong=True)))
            assert code == 200 and 'nothing was signed' in body and br().misses == k + 1, (k, body)
        code, where, _ = c.post(f'/send/{i}/sign', dict(form, high_fee='yes', **typed(phrase, which, wrong=True)))
        assert (code, where) == (303, '/?done=dropped') and W() is None, (code, where)
        body = c.get('/?done=dropped')[2]
        assert f'Words typed wrong {web.MISSES} times in a row' in body and 'href="/open"' in body, body
        assert c.post('/open', {'words': phrase})[:2] == (303, '/opening') and not br().misses and W().record(i) is None
        body = c.post(f'/send/{i}', {'n': '1', 'unit': 'sats', 'to0': to, 'amt0': '1000', 'rate': '2', 'action': 'check'})[2]
        sign = re.search(rf'action="/send/{i}/sign">(.*?)</form>', body).group(1)
        form = {k: html.unescape(v) for k, v in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', sign)}
        which = br().ask                                   # three words asked anew
        form.update(typed(phrase, which))
        code, _, body = c.post(f'/send/{i}/sign', form)
        assert code == 400 and 'is high' in body and W().record(i) is None, body
        code, _, body = c.post(f'/send/{i}/sign', dict(form, high_fee='yes', plan='0' * 32))
        assert code == 400 and 'not the one you checked' in body and W().record(i) is None, body
        code, _, body = c.post(f'/send/{i}/sign', dict(form, high_fee='yes', amt0='1001'))
        assert code == 400 and 'not the one you checked' in body and W().record(i) is None, body
        code, where, _ = c.post(f'/send/{i}/sign', dict(form, high_fee='yes'))
        assert (code, where) == (303, f'/vault/{i}?done=signed') and W().record(i)['amount'] == 1_000, (code, where)
        assert br().ask is None                                # the three words are asked anew for the next one
        assert not br().misses                                 # and the wrong ones before count no more
        W().last = None
        print('fees on the page: ok')

        # Sign and send, the main button: it signs the plan shown and sends it at once; if sending fails, the spend is
        # saved and the page says so; Only sign keeps it to send later
        ready = []
        for _ in range(2):
            assert c.post('/receive/new', {})[0] == 303
            j, aj = W().receive(peek=True)
            fund(aj, 50_000)
            ready.append(j)
        mine()
        W().last = None

        def review(j):
            body = c.post(f'/send/{j}', {'n': '1', 'unit': 'sats', 'to0': to, 'amt0': '20000', 'rate': '2', 'action': 'check'})[2]
            assert ('name="then" value="send">Sign and send (regtest)' in body and 'name="then" value="keep"' in body), body
            sign = re.search(rf'action="/send/{j}/sign">(.*?)</form>', body).group(1)
            return dict({k: html.unescape(v) for k, v in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', sign)},
                        **typed(phrase, br().ask))
        j, k2 = ready
        code, where, _ = c.post(f'/send/{j}/sign', dict(review(j), then='send'))
        assert (code, where) == (303, f'/vault/{j}?done=broadcast') and W().record(j)['broadcast'], (code, where)
        W().last = None
        assert 'Spend sent: it is in the mempool now.' in c.get(f'/vault/{j}?done=broadcast')[2]
        # Sign clicked again while that wallet is signing: no error and no second signature, but a page that waits and
        # goes by itself to the vault's, which says how it ended. Another wallet's signing is only "busy"
        form2 = dict(review(k2), then='send')
        assert 'class="btn wide once" name="then" value="send"' in c.post(f'/send/{k2}', {'n': '1', 'unit': 'sats', 'to0': to, 'amt0': '20000', 'rate': '2', 'action': 'check'})[2]
        app.lock.acquire()
        try:
            code, _, body = c.post(f'/send/{k2}/sign', form2)
            assert code == 400 and 'the wallet is busy' in body, body
            app.signing[W().check] = k2
            code, _, body = c.post(f'/send/{k2}/sign', form2)
            assert code == 200 and f'<meta http-equiv="refresh" content="1;url=/vault/{k2}?done=wait">' in body, body
            assert f'Signing vault {k2}…' in body and 'once is enough' in body and W().record(k2) is None, body
        finally:
            app.signing.clear()
            app.lock.release()
        assert 'Nothing was signed. Check the spend and sign it again.' in c.get(f'/vault/{k2}?done=wait')[2]
        assert 'Spend sent: it is in the mempool now.' in c.get(f'/vault/{j}?done=wait')[2]

        form = review(k2)

        class Down:                             # a chain source that does not answer at all
            def __getattr__(self, name):
                def fail(*a, **k):
                    raise web.ChainError("cannot read the node's cookie: is the node running?")
                return fail
        up = W().node

        def unsendable(i):                      # sending fails because the chain source went down
            W().node = Down()
            raise web.ChainError('sendrawtransaction: no peers')
        W().broadcast = unsendable
        try:
            code, _, body = c.post(f'/send/{k2}/sign', dict(form, then='send'))
        finally:
            del W().broadcast
            W().node = up
        assert code == 200 and 'could not be sent: sendrawtransaction: no peers' in body and 'action="/vault/' in body, body
        assert 'The chain could not be read now' in body and W().record(k2)['hex'] in body, body
        assert W().record(k2) and not W().record(k2)['broadcast'] and 'style=' not in body
        W().last = None
        body = c.get(f'/vault/{k2}?done=unsent')[2]       # with the chain back: the movements, and no note with no reason
        assert 'could not be sent' not in body and 'The chain could not be read' not in body, body
        assert 'Send it now (regtest)' in body and 'Movements' in body, body
        # Close with a spend signed and not confirmed: the page says what closing forgets, and nothing closes until a
        # second yes
        code, _, body = c.post('/close', {})
        assert code == 200 and 'Before you close' in body and f'href="/vault/{k2}"' in body and W() is not None, body
        assert 'signed, not sent' in body and f'href="/vault/{j}"' in body and 'sent, waiting in the mempool' in body, body
        assert 'name="sure" value="yes"' in body and 'Close anyway' in body and 'href="/">Back to the wallet<' in body, body
        assert c.post(f'/vault/{k2}/broadcast', {})[0] == 303
        mine()
        W().last = None
        print('sign and send: ok')

        # a vault paid twice: the page spends one of its payments, the one picked (the largest unless another is),
        # with a box to tick for the rest, which stays there; the balance says how much cannot be spent
        assert c.post('/receive/new', {})[0] == 303
        jr, ajr = W().receive(peek=True)
        fund(ajr, 40_000)
        fund(ajr, 9_000)
        mine()
        W().last = None
        big, small = sorted(W().vault(jr)['coins'], key=lambda x: -x['value'])
        body = c.get('/')[2]
        assert 'of it cannot be spent</a>' in body and 'has never received anything' not in body, body
        body = c.get('/send')[2]
        assert f'name="v" value="{jr}"' in body and 'paid 2 times: only one payment can be spent' in body, body
        body = c.get(f'/vault/{jr}')[2]
        assert 'Paid twice' in body and f'href="/send?v={jr}">Send one of its payments<' in body, body
        body = c.get(f'/send?v={jr}')[2]
        picks = re.findall(r'name="coin" value="([0-9a-f]{64}:\d+)" required( checked)?>', body)
        assert picks == [(coin_id(big), ' checked'), (coin_id(small), '')] and 'Which payment to spend' in body, body

        # two servers that do not agree on the fee: the form gives the range, and starts with the first one's
        W().estimates = lambda: [3.0, 41.26]
        W().node.fee_rate = lambda: 3.0
        try:
            body = html.unescape(c.get(f'/send?v={jr}')[2])
        finally:
            del W().estimates, W().node.fee_rate
        assert 'do not agree on today’s fee: between 3 and 41.3 sat/vB. The form starts with 3.' in body, body
        assert 'name="rate" value="3.0"' in body and 'do not agree' not in c.get(f'/send?v={jr}')[2], body

        def review_one(coin):
            body = c.post(f'/send/{jr}', {'n': '1', 'unit': 'sats', 'to0': to, 'amt0': '', 'rate': '2', 'action': 'check',
                                          'coin': coin_id(coin)})[2]
            assert 'name="left_ok" value="yes" required' in body and f'Stays in vault {jr}' in body, body
            assert 'stay there and this wallet cannot spend them' in body, body
            sign = re.search(rf'action="/send/{jr}/sign">(.*?)</form>', body).group(1)
            form = {k: html.unescape(v) for k, v in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', sign)}
            assert form['coin'] == coin_id(coin), form
            return dict(form, **typed(phrase, br().ask))
        assert review_one(small)['coin'] == coin_id(small)              # the other one can be picked too
        code, _, body = c.post(f'/send/{jr}/sign', dict(review_one(big), then='keep'))     # the box not ticked: no
        assert code == 400 and 'takes a yes on purpose' in body and W().record(jr) is None, body
        code, where, _ = c.post(f'/send/{jr}/sign', dict(review_one(big), then='keep', left_ok='yes'))
        assert (code, where) == (303, f'/vault/{jr}?done=signed'), (code, where)
        rec = W().record(jr)
        assert rec['coin']['value'] == 40_000 and rec['amount'] == 40_000 - rec['fee'], rec
        body = c.get(f'/vault/{jr}?done=signed')[2]          # signed and not sent: the button to send it is there
        assert 'Send it now (regtest)' in body and 'Exposed' in body, body
        assert c.post(f'/vault/{jr}/broadcast', {})[:2] == (303, f'/vault/{jr}?done=broadcast')
        mine()
        W().last = None
        vr = W().vault(jr)
        assert (vr['status'], vr['confirmed'], vr['stuck'], vr['spendable']) == ('exposed', 9_000, 9_000, 0), vr
        assert f'name="v" value="{jr}"' not in c.get('/send')[2]
        print('a vault paid twice, one payment spent: ok')

        # a stop of the page stops the solver and removes the job files, which hold a vault's secrets: those of its
        # own signings and those a signing that died left; another process's signing keeps its files
        root = app.jobs.root
        # by default they are in memory, where the machine has such a folder, not in the network's folder on the disk
        mem_root = memory_folder()
        assert root == (mem_root or os.path.join(d, 'jobs')) and os.listdir(root) == [] and app.jobs.made, (root, mem_root)
        assert memory_folder([d]) is None or mem_root.startswith(tmp), (d, mem_root)     # a disk folder is no memory
        dead, busy = os.path.join(root, 'sign-dead'), os.path.join(root, 'sign-busy')
        for jd in (dead, busy):
            os.makedirs(os.path.join(jd, '9.jobs'), mode=0o700)
            open(os.path.join(jd, '9.jobs', 'x.qsbjob'), 'w').write('secret')
            open(os.path.join(jd, 'lock'), 'w').close()
        held = os.open(os.path.join(busy, 'lock'), os.O_RDWR)
        fcntl.flock(held, fcntl.LOCK_EX)
        own = app.jobs.signing(7)               # vault 7, which this page signs: its own signing holds the lock
        path = own.__enter__()
        os.makedirs(path + '.jobs')
        open(os.path.join(path + '.jobs', 'x.qsbjob'), 'w').write('secret')
        solver = os.path.join(tmp, 'search_cpu')        # stands for PQSB's solver, a child of this process
        shutil.copy('/bin/sleep', solver)
        kid = subprocess.Popen([solver, '60'])
        try:
            web.stop_signing(site)
            assert kid.wait(timeout=5) == -15, kid.returncode     # stopped with SIGTERM
            assert not os.path.exists(dead) and os.path.exists(os.path.join(busy, '9.jobs', 'x.qsbjob'))
            assert not os.path.exists(os.path.dirname(path))
        finally:
            if kid.poll() is None:
                kid.kill()
            os.close(held)
            own.__exit__(None, None, None)
        web.stop_signing(site)
        assert os.listdir(root) == []
        # with `jobs` (a folder in memory, on a server), the page's signings keep their job files there
        mem = tempfile.mkdtemp(dir=tmp)
        ja = web.App(d, 'regtest', node, jobs=mem)
        assert ja.jobs.root == mem and not ja.jobs.made and ja.open(phrase).jobs is ja.jobs
        print('stop: ok')

        # the chain server, changed in Preferences: the server's, for every wallet of the network, so whoever can
        # open the page changes it. An Esplora server that answers is kept in the network's config.json and read from at
        # once, by the wallets open too; one that does not changes nothing; the default takes the file away
        from tests.esplora_fake import FakeEsplora
        fake = FakeEsplora(node)

        def chain(form, net='regtest'):
            """Save Preferences with this chain server for the network ticked: its fields are named by network."""
            return c.post('/preferences', {'net': net, 'lang': 'en', 'unit': 'sats', **{f'{k}_{net}': v for k, v in form.items()}})
        try:
            body = c.get('/preferences')[2]
            assert 'It reads the regtest chain from Bitcoin Core' in body and 'name="chain_regtest" value="default" checked' in body, body
            # regtest is this machine's own chain: no public Esplora server knows it, so the page does not offer one
            assert 'name="chain_regtest" value="esplora"' not in body and 'name="chain_regtest" value="bitcoind"' in body, body
            assert 'whoever can open this page can change it' in body and not re.search(r'name="p\d', body), body
            before = W().scan()['total']
            # plain http only for a server of this machine, of one's own network or of Tor: refused before any connection
            for far in ('http://example.com/api', 'http://8.8.8.8:3000'):
                code, _, body = chain({'chain': 'esplora', 'esplora': far})
                assert code == 200 and 'Over plain http:// only a server on this machine' in body, body
                body = chain({'chain': 'bitcoind', 'rpc': far, 'rpc_user': 'u', 'rpc_password': 'x'})[2]
                assert 'Over plain http:// only a server on this machine' in body and app.node is node, body
            assert all(web.chain.plain_ok(u) for u in ('http://localhost:3000', 'http://192.168.1.5/api', 'http://bitcoind:8332',
                                                       'http://umbrel.local:3002', 'http://abcdef.onion/api', 'http://[::1]:8332'))
            assert not os.path.exists(os.path.join(d, 'config.json'))
            code, _, body = chain({'chain': 'esplora', 'esplora': 'http://127.0.0.1:9'})
            assert code == 200 and 'Could not connect, so nothing changed' in body and 'value="http://127.0.0.1:9"' in body, body
            assert 'name="chain_regtest" value="esplora" checked' in body and not c.set, (c.set, body)   # nothing saved at all
            assert not os.path.exists(os.path.join(d, 'config.json')) and app.node is node
            body = chain({'chain': 'bitcoind', 'rpc': 'http://127.0.0.1:9', 'rpc_user': '', 'rpc_password': 'x'})[2]
            assert 'needs its address' in body and app.node is node, body
            app.network = 'signet'          # a regtest server named for signet: refused, nothing changes
            code, _, body = chain({'chain': 'esplora', 'esplora': fake.url}, 'signet')
            assert code == 200 and 'That server is on regtest, not on signet, so nothing changed' in body, body
            assert not os.path.exists(os.path.join(d, 'config.json')) and app.node is node
            # a chain of choices: the network, how its chain is read, and only under Esplora its servers (the public
            # ones to tick, or another one typed), only under Bitcoin Core its address, user and password
            assert 'name="esplora_pick_signet" value="https://blockstream.info/signet/api"' in body, body
            assert re.search(r'name="esplora_pick_signet" value="other" checked>.*?<div class="sub"><div class="card">.*?name="esplora_signet"', body, re.S), body
            assert re.search(r'name="chain_signet" value="bitcoind">.*?<div class="sub"><div class="card">.*?name="rpc_signet".*?name="rpc_password_signet"', body, re.S), body
            assert not re.search(r'name="chain_signet" value="default"[^>]*>(?:(?!<div class="step">).)*<div class="sub">', body, re.S), body
            asked = []                      # a public server ticked is the one asked, and never one's own
            real, web.chain.source = web.chain.source, lambda net, **own: asked.append(own) or node
            try:
                code, _, body = chain({'chain': 'esplora', 'esplora_pick': 'https://blockstream.info/signet/api',
                                       'esplora': fake.url, 'esplora_mine': 'yes'}, 'signet')
            finally:
                web.chain.source = real
            assert asked == [{'chain': 'esplora', 'esplora': 'https://blockstream.info/signet/api', 'esplora_mine': False}], asked
            assert code == 200 and 'not on signet, so nothing changed' in body, body
            assert 'name="esplora_pick_signet" value="https://blockstream.info/signet/api" checked' in body, body
            body = c.get('/preferences')[2]     # the network's public server, written in the field
            assert 'name="esplora_pick_signet" value="https://blockstream.info/signet/api" checked' in body, body
            assert 'name="esplora_signet" value=""' in body, body
            app.network = 'regtest'
            body = c.get('/preferences')[2]                              # regtest has no public server: no Esplora offered
            assert 'esplora_pick' not in body and 'name="chain_regtest" value="esplora"' not in body, body
            app.use(Esplora('http://127.0.0.1:9', 'regtest'))           # a source that fails: the page says where to change it
            code, _, body = c.get('/')
            assert code == 400 and 'cannot reach the Esplora server' in body and 'href="/preferences#chain"' in body, (code, body)
            app.use(node)
            code, where, _ = chain({'chain': 'esplora', 'esplora': fake.url})
            assert (code, where) == (303, '/?done=chain'), (code, where)
            assert isinstance(app.node, Esplora) and W().node is app.node
            # saved again as it is, or with another language only: it connects to nothing, and the source stays
            got = app.node
            assert chain({'chain': 'esplora', 'esplora': fake.url})[:2] == (303, '/?done=saved') and app.node is got
            assert c.post('/preferences', {'net': 'regtest', 'lang': 'ca', 'unit': 'btc'})[:2] == (303, '/?done=saved')
            assert app.node is got and chain({'chain': 'bitcoind', 'rpc': '', 'rpc_user': '', 'rpc_password': ''})[0] == 200
            assert app.node is got and json.load(open(os.path.join(d, 'config.json')))['chain'] == 'esplora'
            assert oct(os.stat(os.path.join(d, 'config.json')).st_mode & 0o777) == '0o600'
            assert f'Connected: it reads the chain from Esplora, {fake.url}' in c.get('/?done=chain')[2]     # home says so
            body = c.get('/preferences')[2]
            assert 'value="esplora" checked' in body and 'Connected' not in body, body
            assert 'no default server to ask too' in body, body         # regtest: no one else to ask
            assert json.load(open(os.path.join(d, 'config.json')))['esplora_mine'] is False
            app.network = 'signet'          # a single server on signet: the default ones are asked too, and named
            body = c.get('/preferences')[2]
            assert ('also asks https://blockstream.info/signet/api and https://mempool.space/signet/api and https://mempool.emzy.de/signet/api about it' in body
                    and 'name="esplora_mine_signet" value="yes">' in body), body
            app.network = 'regtest'
            assert chain({'chain': 'esplora', 'esplora': fake.url, 'esplora_mine': 'yes'})[0] == 303
            assert json.load(open(os.path.join(d, 'config.json')))['esplora_mine'] is True and app.node.mine
            assert 'Marked as your own server' in c.get('/preferences')[2]
            # a server picked in Preferences is named where the words are typed, and whether it is believed alone
            body = Client(site).get('/open')[2]
            assert (f'Not the default: it reads the regtest chain from Esplora, {fake.url}, as picked in Preferences.'
                    ' Before signing, the wallet asks nobody else about the coin.') in html.unescape(body), body
            seen = 'a link to mempool.space tells mempool.space which transaction you look at'
            app.network = 'signet'          # a source of one's own sees nothing: History says what a link tells
            assert seen in c.get('/history')[2]
            app.network = 'regtest'         # regtest: no links, no note
            assert seen not in c.get('/history')[2]
            assert W().scan()['total'] == before and 'Confirmed balance' in c.get('/')[2]
            code, where, _ = chain({'chain': 'default'})
            assert (code, where) == (303, '/?done=chain') and app.node is node
            assert not os.path.exists(os.path.join(d, 'config.json'))
            assert chain({'chain': 'default'})[:2] == (303, '/?done=saved') and app.node is node
            assert 'Not the default' not in Client(site).get('/open')[2]
            # a source of another network opens no wallet: its block 0 is looked at once for each source
            app.network, app._on = 'signet', None
            try:
                app.open(bip39.new_phrase())
                raise AssertionError('a regtest node opened a signet wallet')
            except ChainError as x:
                assert 'is on regtest, not on signet' in str(x), x
            finally:
                app.network = 'regtest'
        finally:
            fake.close()
            app.network = 'regtest'
        print('chain server: ok')

        # another network, picked in Preferences: one wallet a browser, so it closes the one open
        sd = os.path.join(tmp, 'signet')
        site.apps['signet'] = web.App(sd, 'signet', Syncing(node, False))
        site.apps['signet']._on = site.apps['signet'].node      # the regtest node stands for signet's here: not looked at
        body = c.get('/preferences')[2]
        assert 'name="net" value="signet"' in body and 'offers only' not in body, body
        assert 'coins have no value</span>' in body and 'Changing the network closes the wallet.' in body, body
        assert c.post('/preferences', {'net': 'regtest', 'lang': 'en', 'unit': 'sats'})[:2] == (303, '/?done=saved')
        assert W() is not None                  # the same network: nothing closes
        code, where, _ = c.post('/preferences', {'net': 'signet', 'lang': 'en', 'unit': 'sats'})
        assert (code, where) == (303, '/?done=closed') and br().wallet is None, (code, where)
        c.extra = '; pqsbw_net=signet'
        body = c.get('/?done=closed')[2]
        assert 'Open a wallet' in body and '>signet</a>' in body and 'Wallet closed' in body, body
        code, _, body = c.post('/receive/new', {'page_net': 'regtest'})     # a regtest page's form, once signet is picked
        assert code == 400 and 'That page was of regtest, and the wallet is now on signet' in body, body
        assert c.post('/open', {'words': phrase})[:2] == (303, '/opening') and W('signet').network == 'signet'
        c.extra = '; pqsbw_net=nowhere'          # whatever the cookie says, the page is of the wallet open
        body = c.get('/')[2]
        assert 'Confirmed balance' in body and '>signet</a>' in body, body
        body = c.get('/preferences')[2]
        assert 'name="net" value="signet" checked' in body and 'Changing the network closes the wallet.' in body, body
        c.extra = ''
        code, where, _ = c.post('/preferences', {'net': 'regtest', 'lang': 'en', 'unit': 'sats'})
        assert (code, where) == (303, '/?done=closed') and br().wallet is None, (code, where)
        assert c.get('/new')[0] == 200 and br().pending[0] == 'regtest'                     # new words, then another
        assert c.post('/preferences', {'net': 'signet', 'lang': 'en', 'unit': 'sats'})[:2] == (303, '/?done=saved')    # network:
        assert br().pending is None                                                          # they go too
        print('network: ok')

        # mainnet: real bitcoin. A band on every page, a box to tick before a wallet is made or opened, bc1 addresses
        md = os.path.join(tmp, 'mainnet')
        site.apps['mainnet'] = web.App(md, 'mainnet', Syncing(node, False))
        site.apps['mainnet']._on = site.apps['mainnet'].node    # as with signet above
        body = c.get('/preferences')[2]
        assert 'real bitcoin, with a wallet nobody has audited' in body
        assert re.findall(r'name="net" value="(\w+)"', body) == ['regtest', 'signet', 'mainnet'], body     # from play to real
        c.extra = '; pqsbw_net=mainnet'
        body = c.get('/')[2]
        assert 'class="net real"' in body and 'This wallet has not been audited' in body and 'Open a wallet' in body, body
        assert 'type="checkbox" name="risk" value="yes" required' in c.get('/open')[2]
        code, _, body = c.post('/open', {'words': phrase, 'block': '0'})
        assert code == 200 and 'Tick the box first' in body and W('mainnet') is None, body
        assert 'This is real bitcoin' in c.get('/new')[2]
        _, mp, mw, _, _ = br().pending
        assert 'name="risk"' in c.get('/new?step=2')[2]
        code, _, body = c.post('/new', typed(mp, mw))
        assert code == 200 and 'Tick the box first' in body and W('mainnet') is None, body
        code, where, _ = c.post('/new', dict(typed(mp, mw), risk='yes'))
        assert (code, where) == (303, '/opening?done=new') and W('mainnet').network == 'mainnet', (code, where)
        assert W('mainnet').address(0).startswith('bc1q') and len(W('mainnet').address(0)) == 62, W('mainnet').address(0)
        W('mainnet').fee_rate = lambda: 3.0                # what a spend costs at today's rate, on receive
        assert c.post('/receive/new', {})[0] == 303
        body = c.get('/receive')[2]
        size = W('mainnet').spend_cost(0)[0]
        assert 600 < size < 2000 and f'({size:,} vB)' in body and 'Spending this vault will cost about' in body, (size, body)
        del W('mainnet').fee_rate
        for k in range(GAP - 2):                # vault 0 was given above: New address up to GAP - 1 unpaid, then a note
            code, where, _ = c.post('/receive/new', {})
            assert code == 303 and where.startswith('/receive?v=') and where.endswith('&new=1'), (code, where)
        code, _, body = c.post('/receive/new', {})
        assert code == 200 and 'There is no new address yet: the last 19 given' in body, body
        assert 'action="/receive/new"' not in body and W('mainnet').issued == GAP - 1 and W('mainnet').address(0) in body, W('mainnet').issued
        W('mainnet')._reserved = lambda: set(range(W('mainnet').issued))       # and none of them free: kept for spends not sent
        try:
            code, _, body = c.post('/receive/new', {})
        finally:
            del W('mainnet')._reserved
        assert code == 200 and 'the empty ones are kept for spends signed and not sent' in body, body
        assert 'action="/receive/new"' not in body and 'Every address given' not in body, body
        assert c.post('/preferences', {'net': 'signet', 'lang': 'en', 'unit': 'sats'})[:2] == (303, '/?done=closed')
        c.extra = '; pqsbw_net=signet'
        assert 'class="real"' not in c.get('/')[2] and br().wallet is None
        c.extra = ''
        print('mainnet: ok')

        # no key to come in: the first page is the only door. Any browser gets it, with no cookie, and an address of
        # before 0.11.0, with its token, is only the page
        nb = Client(site)
        code, _, body = nb.get('/?t=' + 'a' * 32)
        assert code == 200 and 'Open a wallet' in body and 'web-url.txt' not in body and not nb.set, (code, nb.set, body)
        assert nb.get('/open')[0] == 200 and nb.get('/preferences')[0] == 200 and nb.sid == ''
        assert nb.get('/vaults')[:2] == (303, '/') and nb.post('/rescan', {})[:2] == (303, '/')
        assert nb.post('/close', {})[:2] == (303, '/') and nb.post('/logout', {})[:2] == (303, '/')
        assert nb.go('GET', '/style.css', cookie=False)[0] == 200 and not site.browsers
        # a cookie begins with a wallet and ends with it: it then opens nothing, in this browser or another
        assert c.post('/open', {'words': phrase})[:2] == (303, '/opening') and W() is not None
        first = c.sid
        assert first in site.browsers and f'{site.cookie()}={first}; HttpOnly; SameSite=Strict' in c.born, c.born
        nb.sid = first[:-1]                                 # not its id, and no crash
        assert 'Open a wallet' in nb.get('/')[2] and W() is not None
        assert c.post('/close', {})[:2] == (303, '/?done=closed') and 'Open a wallet' in c.get('/')[2]
        assert first not in site.browsers
        nb.sid = first
        assert 'Open a wallet' in nb.get('/')[2] and nb.get('/vaults')[:2] == (303, '/')
        assert c.post('/open', {'words': phrase})[:2] == (303, '/opening') and c.sid != first and list(site.browsers) == [c.sid]
        # a name of its own: another host is refused
        c.host = f'127.0.0.1:{site.port}'
        assert c.get('/')[0] == 421 and c.post('/close', {})[0] == 421
        c.host = site.hosts[0]
        assert 'Confirmed balance' in c.get('/')[2]
        assert c.post('/close', {})[:2] == (303, '/?done=closed')
        # starting the page writes nothing: no file with an address, and the running page is not touched
        sd = os.path.join(tmp, 'start')
        s1, h1 = web.start([('regtest', sd, node, None)], 0)
        h1.server_close()
        assert not [f for _, _, fs in os.walk(tmp) for f in fs if f.endswith('.txt')] and web.Handler.site is site
        assert not s1.browsers
        print('no key to come in, a cookie that lives as long as its wallet, a name of its own: ok')

        # the folder of a wallet of 0.9.2 or before: the page says so when it starts, reads none of it and touches
        # none of it; any words open their wallet from the chain
        od = os.path.join(tmp, 'old', 'regtest')
        os.makedirs(os.path.join(od, 'vaults'), mode=0o700)
        olds = {'wallet.json': '{"scheme": "pqsb-wallet/v1", "network": "regtest", "check": "00"}\n',
                'state.json': '{"issued": 3}\n', os.path.join('vaults', '0.json'): '{}\n'}
        for n, text in olds.items():
            open(os.path.join(od, n), 'w').write(text)
        err, sys.stderr = sys.stderr, io.StringIO()
        try:
            so, ho = web.start([('regtest', od, node, None)], 0)
            log = sys.stderr.getvalue()
        finally:
            sys.stderr = err
        assert 'holds the files of a wallet of 0.9.2 or before (wallet.json, state.json, vaults)' in log, log
        threading.Thread(target=ho.serve_forever, daemon=True).start()
        try:
            co = Client(so)
            assert 'Open a wallet' in co.get('/')[2]
            assert co.post('/open', {'words': bip39.new_phrase()})[:2] == (303, '/opening')
            assert 'Confirmed balance' in co.get('/')[2] and so.browsers[co.sid].wallet[1].issued == 0
            assert all(open(os.path.join(od, n)).read() == text for n, text in olds.items())
            assert sorted(os.listdir(od)) == ['state.json', 'vaults', 'wallet.json']
        finally:
            ho.shutdown()
            ho.server_close()
        print('the folder of a wallet of 0.9.2: not read, not touched: ok')
        print('all passed')
    finally:
        if httpd:
            httpd.shutdown()
        shutil.rmtree(tmp)


if __name__ == '__main__':
    main()
