"""The wallet's web page: python3 -m pqsbw serve. It listens where pqsbw/config.py says (127.0.0.1 by default).

The address of the page (http://pqsbw.localhost:PORT, a name of its own, so that its cookie does not go to the services
opened as 127.0.0.1 or localhost) carries a token, written to web-url.txt (600) in the data folder. It works once: it opens a session, kept in memory,
that ends after SESSION_IDLE unused, on logging out or when the page restarts; the file then holds the next token. A
Host the config does not list is refused. No JavaScript: the Content-Security-Policy allows none. The lock secrets are never on a
page. The 12 words are on one only when a new wallet is made, and when the one taking it off this machine asks to see
them.

One page serves every network of the config (Site), each with its own wallet, folder and node (App). Preferences, at
the top of every page, picks the network, the language (English or Catalan, pqsbw/i18n.py) and the unit (sats or BTC),
each kept in a cookie; it also logs out (the session ends) and leads to closing the wallet.

With no wallet: make a new one (12 words, then three of them typed back) or import the 12 words (a restore: the vaults,
balances and spends come back from the chain). With one, home has the totals and four big buttons (Receive, Send,
Vaults, History); "Close the wallet", from Preferences, takes the wallet off this machine.
"""
import contextlib
import glob
import hmac
import html
import io
import json
import math
import os
import re
import secrets
import signal
import sys
import threading
import time
import traceback
import urllib.parse
import weakref
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import VERSION, bip39
from . import chain
from .chain import ChainError
from .config import BACKUP_ESPLORA, DEFAULT_ESPLORA, TEST_NETWORKS
from .i18n import (LANGS, UNITS, amount, amount_input, amount_n, count, day_label, lang, num, parse_amount, plural,
                   set_lang, set_unit, short_when, t, unit, unit_code)
from .core.store import FileStore, write_private
from .wallet import (GAP, HIGH_FEE_TIMES, RESTORE_GAP, SETTLED, Unpaid, Wallet, WalletError, payments_of,
                     plan_id)

try:
    import qrcode
    import qrcode.image.svg
except ImportError:                                     # the page works without it, with no QR code
    qrcode = None

MAX_ROWS = 20
STATUS = {                                              # the name of each status, and what it means (in English: see t)
    'waiting': ('Ready to receive', 'address given, no payment yet'),
    'incoming': ('Incoming', 'a payment in the mempool, not confirmed'),
    'protected': ('Protected', 'a confirmed payment: it can be spent once'),
    'signed': ('Signed', 'the spend is signed but not sent'),
    'outgoing': ('Outgoing', 'the spend is in the mempool'),
    'spent': ('Spent', 'the spend is confirmed: this vault is no longer used'),
    'repeated': ('Paid twice', 'it got more than one payment: this version only spends vaults with one'),
    'exposed': ('Exposed', 'it got money after its spend was signed: its openings are already public'),
    'alert': ('ALERT', 'spent by a transaction other than the one this wallet signed'),
    'elsewhere': ('Spent elsewhere', 'spent, after the words were imported, by a transaction this copy did not sign. If '
                                     'you did not make it from another copy of the wallet, someone else has your words'),
    'unused': ('Unused', 'never given'),
}
WARN = ('alert', 'exposed', 'elsewhere', 'repeated')
_SVG = ('<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{}</svg>')
ICON = {                                                # the icon of each status in the list of vaults: inline SVG,
    'lock': '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',   # in the text colour
    'receive': '<path d="M12 4v11"/><path d="m7 10 5 5 5-5"/><path d="M5 20h14"/>',
    'clock': '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>',
    'send': '<path d="M12 20V9"/><path d="m7 14 5-5 5 5"/><path d="M5 4h14"/>',
    'used': '<circle cx="12" cy="12" r="8"/><path d="m6.5 6.5 11 11"/>',
    'warn': '<path d="M12 4 3 20h18z"/><path d="M12 10v4"/><path d="M12 17h.01"/>',
    'free': '<circle cx="12" cy="12" r="7" stroke-dasharray="3 3"/>',
}
STATUS_ICON = {'waiting': ('receive', 'out'), 'incoming': ('clock', 'wait'), 'protected': ('lock', ''),
               'signed': ('send', 'wait'), 'outgoing': ('send', 'wait'), 'spent': ('used', 'dead'), 'unused': ('free', 'dead'),
               **{s: ('warn', 'bad') for s in WARN}}
ORIGIN = {'import': 'rebuilt from the chain when the words were imported: it was already there, and only the one with '
                    'the words can spend a vault',
          'change': 'rebuilt from the chain: this copy did not sign it, but its change goes to a new vault only the one '
                    'with the words knows'}
BIP39_ERRORS = {'a phrase has 12 words': 'write the 12 words',
                'the checksum does not match: a word is wrong': 'the checksum does not match: a word is wrong or out of '
                                                                'place'}
NEW_WORDS_FOR = 30 * 60                                 # seconds a new phrase waits to be written down
LANG_COOKIE, NET_COOKIE, UNIT_COOKIE = 'pqsbw_lang', 'pqsbw_net', 'pqsbw_unit'     # the preferences
KEEP = '; HttpOnly; SameSite=Strict; Path=/; Max-Age=31536000'
ABOUT_NET = {'regtest': 'a private test chain of this machine, with coins made on demand',
             'signet': 'the public test network: its coins have no value',
             'mainnet': 'real bitcoin, with a wallet nobody has audited: only what you can afford to lose'}
EXPLORER = {'signet': 'https://mempool.space/signet/tx/', 'mainnet': 'https://mempool.space/tx/'}   # regtest has none
RISK = 'Real bitcoin. This wallet has not been audited: put in it only what you can afford to lose.'
UNSENT = ('<b>Changed your mind?</b> You can leave it unsent: the coins stay in this vault, safe. But this vault cannot '
          'make any other spend, as a second signature would reveal more of its secrets. Only sending this one moves them.')
CSP = "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
with open(os.path.join(os.path.dirname(__file__), 'style.css'), encoding='utf-8') as _f:
    CSS = _f.read()


def e(x):
    return html.escape(str(x), quote=True)


def signed_amount(v):
    return ('+' if v > 0 else '−' if v < 0 else '') + amount_n(abs(v))


def status(s):
    name, why = STATUS.get(s, (s, ''))
    return f'<span class="st st-{e(s)}" title="{e(t(why))}">{e(t(name))}</span>'


def status_why(s):
    return t(STATUS.get(s, ('', s))[1])


def short(txid):
    return f'<span class="mono" title="{e(txid)}">{e(txid[:10])}…{e(txid[-6:])}</span>'


def short_addr(a):
    return f'{a[:10]}…{a[-6:]}'


def grouped(addr):
    return ' '.join(addr[k:k + 4] for k in range(0, len(addr), 4))


def qr_svg(addr):
    """The address as a QR code, an inline SVG (allowed by the CSP, unlike scripts). Upper case: a bech32 address is
    the same in upper case, and a QR code holds it in its smaller alphanumeric mode."""
    if not qrcode:
        return ''
    img = qrcode.make(addr.upper(), image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2,
                      error_correction=qrcode.constants.ERROR_CORRECT_M)
    b = io.BytesIO()
    img.save(b)
    svg = b.getvalue().decode()
    svg = svg[svg.index('<svg'):]
    label = e(t('QR code of the address')).replace('\\', '\\\\')
    return re.sub(r'<svg [^>]*?(viewBox="[^"]+")[^>]*>',
                  f'<svg \\1 xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{label}">', svg, count=1)


def bip39_error(x):
    m = re.fullmatch(r'word (\d+) is not in the BIP39 list', str(x))
    return t('Word {n} is not in the BIP39 word list', n=m.group(1)) if m else t(BIP39_ERRORS.get(str(x), str(x)))


def three():
    return sorted(secrets.SystemRandom().sample(range(12), 3))


class Dropped(Exception):
    """Three words typed wrong MISSES times in a row: the session dropped the wallet (Site.missed)."""


class App:
    """The wallet folder of one network and its chain source (pqsbw/chain.py). Its words are not here: each session
    opens the wallet with them (Site.keep). default: makes the source of the config, for Preferences to go back to;
    with none, the page cannot change the source."""
    def __init__(self, datadir, network, node, default=None, jobs=None):
        self.dir, self.network, self.node, self.default, self.jobs = datadir, network, node, default, jobs
        self.store = FileStore(datadir, jobs)
        self.lock = threading.Lock()
        self.wallets = weakref.WeakSet()    # the wallets open on this network now, in any session
        if self.exists():                   # a wallet of another network refused at once; job files a signing left
            self._mine(Wallet(self.dir, self.node, jobs=jobs))      # when the page died go (Wallet.clean_jobs)

    def _mine(self, w):
        if w.network != self.network:
            raise WalletError(f'{self.dir} holds a wallet of {w.network}, not {self.network}')
        return w

    def exists(self):
        """Whether the folder holds a wallet (made, imported, or not taken off yet)."""
        return self.store.exists()

    def open(self, phrase):
        """The wallet of the folder, open with its words: WalletError if they are another wallet's, ValueError if they
        are not 12 words of BIP39."""
        w = self._mine(Wallet(self.dir, self.node, phrase, self.jobs))
        self.wallets.add(w)
        return w

    def first_block(self):
        """The first block whose coins the source can still show: a pruned node has thrown the older ones away."""
        return self.node.first_block()

    def syncing(self):
        """(block, headers) while a node is still catching up with the network, else None. Not on regtest, whose
        node counts as catching up whenever its last block is a day old."""
        return None if self.network == 'regtest' else self.node.syncing()

    def use(self, node):
        """Read the chain from `node` from now on."""
        self.node = node
        for w in list(self.wallets):
            w.node, w.last = node, None


SESSION_IDLE = 12 * 3600                # seconds a session lasts unused
WORDS_IDLE = 30 * 60                    # seconds a wallet a session opened keeps its words unused
WORDS_MOST = 8 * 3600                   # seconds it keeps them at most, used or not, from when they were typed
MISSES = 5                              # three words typed wrong this many times in a row: the session drops the wallet
ASKS = ('close', 'sign', 'chain')       # the forms that ask three of the words back


class Session:
    """A browser that came in with the token: when it was last used, the wallets it opened with their words, the words
    of a new wallet being written down, and the three words a form asks back. All of it in this memory only. Python
    cannot overwrite what it frees: a wallet dropped is no longer used, but its words stay in the memory of the process,
    readable by root, until the server restarts."""
    def __init__(self, now):
        self.last = now
        self.wallets = {}                   # network: [the wallet, open with its words, last used, when they were typed]
        self.pending = {}                   # network: (a new phrase being written down, the three asked back, when)
        self.ask = {}                       # (what, network): the three words asked, what being one of ASKS
        self.misses = {}                    # network: the three words typed wrong so many times in a row


def _clock():
    """Seconds that count the time the machine sleeps too (a laptop's 12 hours unused are 12 hours)."""
    return time.clock_gettime(time.CLOCK_BOOTTIME) if hasattr(time, 'CLOCK_BOOTTIME') else time.monotonic()
KEY_URL = re.compile(r'http://([^/\s]+)/\?t=([A-Za-z0-9_-]{24,})')


def read_url(url_file):
    """(host, token) of the address in url_file, or None."""
    try:
        with open(url_file, encoding='utf-8') as f:
            m = KEY_URL.fullmatch(f.read().strip())
    except (FileNotFoundError, UnicodeDecodeError):
        return None
    return m.groups() if m else None


def write_url(url_file, host):
    """A new address with a new token, written to url_file (600): the token before stops working. Returns it."""
    url = f'http://{host}/?t={secrets.token_urlsafe(24)}'
    write_private(url_file, url + '\n')
    return url


class Site:
    """What the networks' pages share: the port, the hosts a browser may write, the token's file, the sessions and the
    language a visitor has until they pick one. apps: one App a network, the first being where the page opens."""
    def __init__(self, apps, port, hosts=None, lang='en', url_file=None):
        self.apps = {a.network: a for a in apps}
        self.default = apps[0].network
        self.port = port
        self._hosts = list(hosts) if hosts else None
        self.lang = lang if lang in LANGS else 'en'
        self.url_file = url_file
        self.csrf = secrets.token_hex(32)           # the form token, for this run of the page
        self.sessions = {}                          # session id: Session
        self._door = threading.Lock()

    @property
    def hosts(self):
        """The host:port a browser may write; by default only pqsbw.localhost and the page's port. Browsers send
        the cookies of 127.0.0.1 or localhost to every port of it, so to any other local service; those of
        pqsbw.localhost not to the services opened as 127.0.0.1 or localhost (cookies know no ports: one that listens on
        another port under this name gets them too)."""
        return self._hosts or [f'pqsbw.localhost:{self.port}']

    def cookie(self):
        """The session cookie's name, one a port, so that two pages on one host do not overwrite each other's."""
        return f'pqsbw_{self.port}'

    def new_url(self):
        return write_url(self.url_file, self.hosts[0])

    def enter(self, token):
        """The token of url_file opens a session, once: its id, the next token written in the file. None if it is not
        that token (used already, old, or made up)."""
        with self._door:
            now = read_url(self.url_file) if self.url_file else None
            if not now or not same(token, now[1]):
                return None
            self.new_url()
            sid = secrets.token_urlsafe(32)
            self.sessions[sid] = Session(_clock())
            return sid

    def _expire(self):
        """Sessions unused for SESSION_IDLE end; wallets unused for WORDS_IDLE, or open for WORDS_MOST, are dropped
        with their words; so is a new phrase not written down in NEW_WORDS_FOR."""
        now, wall = _clock(), time.time()
        for s, ses in list(self.sessions.items()):
            if now - ses.last > SESSION_IDLE:
                del self.sessions[s]
                continue
            for net, (w, used, typed) in list(ses.wallets.items()):
                if now - used > WORDS_IDLE or now - typed > WORDS_MOST:
                    self._drop(ses, net)
            for net, got in list(ses.pending.items()):
                if wall - got[2] > NEW_WORDS_FOR:
                    del ses.pending[net]
        return now

    def sweep(self):
        """What _expire does, with no request: the words leave on time even if nobody comes back (Server)."""
        with self._door:
            self._expire()

    def session(self, sid):
        """The Session of sid if it is still open, else None; using it keeps it open SESSION_IDLE more."""
        with self._door:
            now = self._expire()
            for s, ses in self.sessions.items():
                if same(s, sid):
                    ses.last = now
                    return ses
        return None

    def wallet(self, ses, network):
        """The wallet ses opened on network, if it still has its words; using it keeps them WORDS_IDLE more."""
        with self._door:
            got = ses.wallets.get(network)
            if not got:
                return None
            got[1] = _clock()
            return got[0]

    def keep(self, ses, network, w):
        """w, open with its words, for ses only: another browser types them too."""
        with self._door:
            now = _clock()
            ses.wallets[network] = [w, now, now]
            ses.misses.pop(network, None)

    @staticmethod
    def _drop(ses, network):
        """ses drops network's wallet, its words, and the three words its forms asked."""
        ses.wallets.pop(network, None)
        ses.misses.pop(network, None)
        for what in ASKS:
            ses.ask.pop((what, network), None)

    def forget(self, ses, network):
        """ses drops network's wallet and its words (Lock)."""
        with self._door:
            self._drop(ses, network)

    def missed(self, ses, network, wrong):
        """Count the three words typed in ses for network's wallet: wrong, one more in a row; right, none. True once
        MISSES wrong in a row have made ses drop the wallet: its 12 words are typed again."""
        with self._door:
            if not wrong:
                ses.misses.pop(network, None)
                return False
            ses.misses[network] = ses.misses.get(network, 0) + 1
            if ses.misses[network] < MISSES:
                return False
            self._drop(ses, network)
            return True

    def forget_everywhere(self, network):
        """Every session drops network's wallet, and a new one being written down: the wallet was closed, or another
        took its place."""
        with self._door:
            for ses in self.sessions.values():
                self._drop(ses, network)
                ses.pending.pop(network, None)

    def leave(self, sid):
        with self._door:
            for s in [s for s in self.sessions if same(s, sid)]:
                del self.sessions[s]

    def leave_all(self):
        with self._door:
            self.sessions.clear()

    def open_sessions(self):
        with self._door:
            self._expire()
            return len(self.sessions)


def same(a, b):
    """a == b in constant time, for strings from a request (which may hold anything)."""
    return hmac.compare_digest(a.encode(), b.encode())


class Handler(BaseHTTPRequestHandler):
    server_version = 'pqsbw'
    sys_version = ''
    timeout = 60                        # seconds a connection may stay silent (a signing runs outside this)
    site: Site = None
    app: App = None                     # the network of the request being answered (_pick)
    sess: Session = None                # the session of the request (_authed)
    w: Wallet = None                    # the wallet this session opened on that network, while it has its words

    def log_message(self, fmt, *args):            # no URLs (the token) in the log
        pass

    # ------------------------------------------------------------ plumbing
    def _host_ok(self):
        return self.headers.get('Host', '') in self.site.hosts

    def _cookies(self):
        return cookies.SimpleCookie(self.headers.get('Cookie', ''))

    def _sid(self):
        c, name = self._cookies(), self.site.cookie()
        return c[name].value if name in c else ''

    def _authed(self):
        self.sess = self.site.session(self._sid())
        return self.sess is not None

    def _scan(self, force=False):
        last = self.w.last
        if force or not last or time.time() - last['at'] > 30:
            return self.w.scan()
        return last

    def _pick(self):
        """The preferences of the request, from its cookies: language, unit and network."""
        c = self._cookies()
        pref = {k: c[k].value for k in (LANG_COOKIE, NET_COOKIE, UNIT_COOKIE) if k in c}
        set_lang(pref[LANG_COOKIE] if pref.get(LANG_COOKIE) in LANGS else self.site.lang)
        set_unit(pref.get(UNIT_COOKIE))
        self.app = self.site.apps.get(pref.get(NET_COOKIE)) or self.site.apps[self.site.default]

    def _send(self, code, body, ctype='text/html; charset=utf-8', extra=()):
        data = body.encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Content-Security-Policy', CSP)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'same-origin')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, where, extra=()):
        self.send_response(303)
        self.send_header('Location', where)
        self.send_header('Content-Length', '0')
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()

    def _html(self, code, title, inner):
        self._send(code, f'<!doctype html><html lang="{lang()}"><head><meta charset="utf-8"><title>{e(title)}</title>'
                         f'<meta name="viewport" content="width=device-width,initial-scale=1">'
                         f'<link rel="stylesheet" href="/style.css"></head><body><div class="wrap">{inner}</div></body></html>')

    def _page(self, title, body, code=200, back=True):
        real = self.app.network not in TEST_NETWORKS
        top = (f'<header><a class="brand" href="/">{e(t("PQSB wallet"))}</a>'
               f'<a class="net{" real" if real else ""}" href="/preferences" title="{e(t("Network"))}">{e(self.app.network)}</a>'
               f'<a class="prefs" href="/preferences">{e(t("Preferences"))}</a></header>'
               + (f'<p class="real">{e(t(RISK))}</p>' if real else '')        # on every page of mainnet
               + (f'<a class="back" href="/">{e(t("← Home"))}</a>' if back else ''))
        self._html(code, title, top + body)

    def _error(self, msg, code=400, more=''):
        self._page(t('Error'), f'<h1>{e(t("Could not do it"))}</h1><p class="note">{e(msg)}</p>{more}', code)

    def _chain_error(self, x):
        """The chain source failed: say so, and where it is changed."""
        self._error(str(x), more=f'<p class="mut"><a href="/preferences#chain">'
                                 f'{e(t("Where it reads the chain is changed in Preferences."))}</a></p>')

    def _form(self):
        n = int(self.headers.get('Content-Length', 0) or 0)
        if not 0 <= n <= 20_000:            # a negative length would read until the connection closes
            raise WalletError('form too large')
        f = urllib.parse.parse_qs(self.rfile.read(n).decode(), keep_blank_values=True)
        return {k: v[0] for k, v in f.items()}

    def _csrf(self):
        """What every form carries: the form token, and the network of the page it is on (the network cookie may have
        changed since, in another tab)."""
        return (f'<input type="hidden" name="csrf" value="{e(self.site.csrf)}">'
                f'<input type="hidden" name="page_net" value="{e(self.app.network)}">')

    @staticmethod
    def _empty(text):
        return f'<div class="item"><span></span><span class="mut">{e(text)}</span></div>'

    # ------------------------------------------------------------ requests
    def do_GET(self):
        if not self._host_ok():
            return self._send(421, 'wrong host', 'text/plain')
        u = urllib.parse.urlsplit(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        if u.path == '/style.css':
            return self._send(200, CSS, 'text/css; charset=utf-8')
        self._pick()
        if 't' in q:                        # the address with the token: a session, and the token is spent
            old = self._sid()
            sid = self.site.enter(q['t'])
            if sid:
                if old:                     # the session this browser had ends: nobody else has its id
                    self.site.leave(old)
                return self._redirect('/', [('Set-Cookie', f'{self.site.cookie()}={sid}; HttpOnly; SameSite=Strict; Path=/')])
            if not self._authed():
                return self.page_locked('used')
            return self._redirect('/')
        if not self._authed():
            return self.page_locked('out' if q.get('out') == '1' else None)
        self.w = self.site.wallet(self.sess, self.app.network)
        try:
            with self.app.lock:
                p = u.path.rstrip('/') or '/'
                if p == '/preferences':
                    return self.page_prefs(q.get('done'))
                if not self.app.exists():
                    if p == '/':
                        return self.page_welcome(q.get('done'))
                    if p == '/new':
                        return self.page_new(q.get('step') == '2')
                    if p == '/import':
                        return self.page_import()
                    return self._redirect('/')
                if p in ('/new', '/import'):
                    return self._redirect('/')
                if self.w is None:              # its words not typed in this browser: nothing of the wallet shows
                    if p == '/':
                        return self.page_open(q.get('done'))
                    return self._redirect('/')
                if p == '/close':
                    return self.page_close()
                if p == '/':
                    return self.page_home(q.get('done'))
                if p == '/receive':
                    return self.page_receive()
                if p == '/send':
                    if q.get('v', '').isdigit():
                        return self.page_send_form(int(q['v']), [('', '')], '')
                    return self.page_send_pick()
                if p == '/vaults':
                    return self.page_vaults(q.get('show', 'balance'), q.get('done'))
                if p == '/history':
                    return self.page_history(q.get('kind', 'all'), int(q['vault']) if q.get('vault', '').isdigit() else None)
                if p.startswith('/vault/') and p[7:].isdigit():
                    return self.page_vault(int(p[7:]), q.get('done'))
                if p.startswith('/lock/') and p[6:].isdigit():
                    return self.page_lock(int(p[6:]))
            self._send(404, 'not found', 'text/plain')
        except ChainError as x:
            self._chain_error(x)
        except (WalletError, ValueError) as x:
            self._error(str(x))
        except (TimeoutError, ConnectionError):        # the browser went silent or away: no one to answer
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self._error(t('internal error: see the service log'), 500)

    def do_POST(self):
        if not self._host_ok():
            return self._send(421, 'wrong host', 'text/plain')
        if not self._authed():
            return self._send(403, 'forbidden', 'text/plain')
        origin = self.headers.get('Origin')
        if origin and origin not in ['http://' + h for h in self.site.hosts]:
            return self._send(403, 'wrong origin', 'text/plain')
        self._pick()
        self.w = self.site.wallet(self.sess, self.app.network)
        try:
            f = self._form()
            if not same(f.get('csrf', ''), self.site.csrf):
                return self._send(403, 'bad form token', 'text/plain')
            p = self.path.split('?')[0].strip('/').split('/')
            if p not in (['preferences'], ['logout']) and f.get('page_net') != self.app.network:
                was = f.get('page_net') if f.get('page_net') in self.site.apps else t('another network')
                return self._error(t('That page was of {was}, and the wallet is now on {now}: nothing was done. Open the '
                                     'page again.', was=was, now=self.app.network))
            if p == ['preferences']:
                return self.post_prefs(f)
            if p == ['logout']:                 # this browser's session, or with all=1 every one
                if f.get('all') == '1':
                    self.site.leave_all()
                else:
                    self.site.leave(self._sid())
                return self._redirect('/?out=1', [('Set-Cookie', f'{self.site.cookie()}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')])
            if not self.app.lock.acquire(timeout=1):
                return self._error(t('the wallet is busy (signing?): try again in a while'))
            try:
                if p == ['preferences', 'chain']:
                    return self.post_chain(f)
                if not self.app.exists():
                    if p == ['new']:
                        return self.post_new(f)
                    if p == ['new', 'other']:
                        self.sess.pending.pop(self.app.network, None)
                        return self._redirect('/new')
                    if p == ['import']:
                        return self.post_import(f)
                    return self._redirect('/')
                w = self.w
                if w is None:
                    if p == ['open']:
                        return self.post_open(f)
                    if p == ['words'] and self.app.store.seed():      # up to 0.8.9 the words were kept here
                        return self.page_words()
                    return self._redirect('/')
                if p == ['lock']:
                    self.site.forget(self.sess, self.app.network)
                    return self._redirect('/?done=locked')
                if p == ['close']:
                    return self.post_close(f)
                if p == ['rescan']:
                    if f.get('deep') == '1':
                        w.scan(deep=True)
                        return self._redirect('/vaults?show=all&done=deep')
                    self._scan(force=True)
                    return self._redirect('/')
                if p == ['receive', 'new']:
                    try:
                        w.receive(new=True)
                    except Unpaid as x:
                        return self.page_receive(unpaid=x.n)
                    return self._redirect('/receive')
                if len(p) >= 2 and p[0] == 'send' and p[1].isdigit():
                    i = int(p[1])
                    if len(p) == 3 and p[2] == 'sign':          # only the plan the summary showed (its plan_id),
                        if not self._three_ok('sign', f):                         # and three of the words
                            return self.page_review(i, self._rows(f), f.get('rate', ''),
                                                    w.plan(i, self._pays(f), self._rate(f)),
                                                    t('A word is not the right one: nothing was signed.'))
                        w.spend(i, self._pays(f), self._rate(f), expect=f.get('plan', ''),
                                high_fee_ok=f.get('high_fee') == 'yes')
                        self.sess.ask.pop(('sign', self.app.network), None)
                        w.last = None
                        if f.get('then') != 'send':             # Only sign: sent later, or from a node of one's own
                            return self._redirect(f'/vault/{i}?done=signed')
                        try:                                    # Sign and send: the spend is saved already
                            w.broadcast(i)
                        except (ChainError, WalletError) as x:
                            return self.page_vault(i, 'unsent', why=str(x))
                        w.last = None
                        return self._redirect(f'/vault/{i}?done=broadcast')
                    return self.post_send(i, f)
                if len(p) == 3 and p[0] == 'vault' and p[1].isdigit() and p[2] == 'broadcast':
                    w.broadcast(int(p[1]))
                    w.last = None
                    return self._redirect(f'/vault/{p[1]}?done=broadcast')
            finally:
                self.app.lock.release()
            self._send(404, 'not found', 'text/plain')
        except Dropped:
            self._redirect('/?done=dropped')
        except ChainError as x:
            self._chain_error(x)
        except (WalletError, ValueError) as x:
            self._error(str(x))
        except (TimeoutError, ConnectionError):        # a form that never arrives whole, or a browser gone
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            self._error(t('internal error: see the service log'), 500)

    # ------------------------------------------------------------ preferences, and the page with no token
    def page_locked(self, why=None):
        """why: 'out' (logged out), 'used' (a token used already, or old), None (no session, or it ended)."""
        msg = {'out': t('You logged out of this browser.'),
               'used': t('That address was used already: each one opens the page once.')}.get(why) or t('This page needs its address with the token.')
        self._html(403, t('PQSB wallet'),
                   f'<header><span class="brand">{e(t("PQSB wallet"))}</span></header><h1>{e(msg)}</h1>'
                   f'<p class="mut">{e(t("To open the wallet, open the address in web-url.txt, in the data folder of the server. Each one works once, and the file then holds a new one. A session ends after 12 hours unused, on logging out or when the server restarts."))}</p>')

    def page_prefs(self, done=None, error=None, typed=None):
        def pick(name, current, items):     # items: (value, name shown, what it is)
            return ''.join(f'<label class="pick"><input type="radio" name="{name}" value="{e(v)}"'
                           f'{" checked" if v == current else ""}><span class="t">{e(shown)}</span>'
                           f'<span class="d">{e(about)}</span></label>' for v, shown, about in items)
        apps = self.site.apps.values()
        nets = pick('net', self.app.network, [(a.network, a.network, t(ABOUT_NET[a.network]) + ' · ' +
                                               (t('a wallet') if a.exists() else t('no wallet yet'))) for a in apps])
        only = ('' if len(self.site.apps) > 1 else
                f'<p class="hint">{e(t("This server offers only {net}: PQSBW_NETWORKS says which networks it offers.", net=self.app.network))}</p>')
        langs = pick('lang', lang(), [(k, v, '') for k, v in LANGS.items()])
        units = pick('unit', unit_code(), [('sats', 'sats', t('whole numbers: 100,000,000 make a bitcoin')),
                                           ('btc', 'BTC', t('bitcoins, with 8 decimals'))])
        note = {'saved': t('Preferences saved.'),
                'chain': t('Connected: it reads the chain from {where}.', where=self.app.node.describe())}.get(done)
        note = f'<p class="note ok">{e(note)}</p>' if note else ''
        if error:
            note += f'<p class="note">{e(error)}</p>'
        close = (f'<h2>{e(t("Wallet"))}</h2><p class="mut">{e(t("Lock it: this browser stops using the 12 words, and asks for them again. It also happens after 30 minutes unused, and 8 hours after you typed them."))}</p>'
                 f'<form method="post" action="/lock">{self._csrf()}<button class="btn sec wide">{e(t("Lock the wallet"))}</button></form>'
                 f'<p class="mut mt1">{e(t("Close the wallet: it erases it from this server (the records of its spends), once you show you have the words. The money stays on the chain."))}</p>'
                 f'<a class="btn sec wide" href="/close">{e(t("Close the wallet"))}</a>' if self.w else '')
        body = (f'<h1>{e(t("Preferences"))}</h1>{note}'
                f'<form method="post" action="/preferences">{self._csrf()}'
                f'<h2>{e(t("Network"))}</h2><p class="mut">{e(t("Each network has its own wallet and its own words."))}</p>{nets}{only}'
                f'<h2>{e(t("Language"))}</h2>{langs}'
                f'<h2>{e(t("Unit"))}</h2>{units}<p class="hint">{e(t("Fees are always in sat/vB."))}</p>'
                f'<button class="btn wide">{e(t("Save"))}</button></form>'
                f'{self._chain_form(typed or {})}'
                f'<h2>{e(t("Session"))}</h2><p class="mut">{e(t("Log out of this browser: the session ends on the server too. To come back, open the address in web-url.txt again."))}</p>'
                f'<form method="post" action="/logout">{self._csrf()}<button class="btn sec wide">{e(t("Log out"))}</button></form>'
                f'<p class="mut mt1">{e(t("Sessions open now, in any browser, this one included: {n}. Logging them all out ends this one too.", n=self.site.open_sessions()))}</p>'
                f'<form method="post" action="/logout">{self._csrf()}<input type="hidden" name="all" value="1">'
                f'<button class="btn sec wide">{e(t("Log out every session"))}</button></form>'
                f'{close}<p class="hint">pqsb-wallet {e(VERSION)}</p>')
        self._page(t('Preferences'), body)

    def _chain_form(self, typed):
        """Where this network's wallet reads the chain, and a form to change it (when the page may)."""
        a = self.app
        head = (f'<h2 id="chain">{e(t("Chain server"))}</h2><p class="mut">'
                f'{e(t("It reads the {net} chain from {where}.", net=a.network, where=a.node.describe()))}</p>')
        asked = [s for s in chain.witnesses(a.node, a.network) if s not in chain.sources(a.node)]
        if asked:
            head += (f'<p class="mut">{e(t("A server alone could make up a coin: before signing, the wallet also asks {who} about it.", who=t(" and ").join(chain.public_url(s.url) for s in asked)))}</p>')
        elif isinstance(a.node, chain.Esplora):
            head += f'<p class="mut">{e(t("Marked as your own server: the wallet believes it alone.") if a.node.mine else t("This network has no default server to ask too: the wallet believes this one alone."))}</p>'
        if not a.default:
            return head
        if a.exists() and not self.w:       # whom the wallet believes about its coins: changed with its words only
            return head + f'<p class="mut">{e(t("To change it, open the wallet with its 12 words first."))}</p>'
        words = (f'<p class="mut">{e(t("To change it, type these three of your 12 words."))}</p>'
                 f'{self._ask(self._three("chain", keep=bool(typed)))}' if a.exists() else '')
        own = chain.own_settings(a.dir)
        kind = typed.get('chain') or own.get('chain') or 'default'
        try:
            default = a.default().describe()
        except ChainError as x:
            default = str(x)

        def opt(v, shown, about):
            return (f'<label class="pick"><input type="radio" name="chain" value="{v}"{" checked" if v == kind else ""}>'
                    f'<span class="t">{e(shown)}</span><span class="d">{e(about)}</span></label>')

        def field(name, label, kind_='text', value='', more=''):
            return (f'<label class="f">{e(label)}</label><input type="{kind_}" name="{name}" value="{e(value)}" '
                    f'autocomplete="off" spellcheck="false"{more}>')
        pick = typed or own
        public = [u for u in (DEFAULT_ESPLORA.get(a.network), BACKUP_ESPLORA.get(a.network)) if u]
        servers = ('<datalist id="esplora-servers">' + ''.join(f'<option value="{e(u)}">' for u in public)
                   + '</datalist>' if public else '')    # the browser offers them in the field, no script needed
        return (head + f'<form method="post" action="/preferences/chain">{self._csrf()}'
                + opt('default', t('The default'), default)
                + opt('esplora', t('An Esplora server'), t('mempool.space, Blockstream or one of your own; nothing to download'))
                + opt('bitcoind', t('Your own Bitcoin Core node'), t('with -blockfilterindex=1, and a user and password (rpcauth)'))
                + '<div class="card">' + field('esplora', t('Esplora server'), 'url', pick.get('esplora') or (public[:1] or [''])[0],
                                               ' list="esplora-servers"' if public else '') + servers
                + (f'<label class="agree"><input type="checkbox" name="esplora_mine" value="yes"'
                   f'{" checked" if pick.get("esplora_mine") in (True, "yes") else ""}> '
                   f'{e(t("This Esplora server is my own: believe it alone. Otherwise, before signing, the wallet also asks the default servers about the coin."))}</label>'
                   if public else '')
                + field('rpc', t('Bitcoin Core: address'), 'url', pick.get('rpc', '')) + field('rpc_user', t('Bitcoin Core: user'), 'text', pick.get('rpc_user', ''))
                + field('rpc_password', t('Bitcoin Core: password'), 'password')
                + f'<p class="hint">{e(t("A public server sees the addresses of your vaults and your IP address, and you trust it for what it says is on the chain. Your own node shows nothing to anyone."))}</p></div>'
                + words + f'<button class="btn sec wide">{e(t("Connect"))}</button></form>')

    def post_chain(self, f):
        """Change where this network's wallet reads the chain: a source that answers is kept in its folder's
        config.json, which wins over the config; the default takes that file away."""
        a, kind = self.app, f.get('chain')
        if not a.default or kind not in ('default', 'esplora', 'bitcoind'):
            return self._redirect('/preferences')
        if a.exists():                      # a server marked as one's own is believed alone, as signing believes it:
            if self.w is None:              # only the browser that has the wallet open, with three of its words
                return self._redirect('/')
            if not self._three_ok('chain', f):
                return self.page_prefs(error=t('A word is not the right one: nothing changed.'),
                                       typed={k: v for k, v in f.items() if k != 'rpc_password'})
        url = re.compile(r'https?://[^\s<>"]+')
        if kind == 'esplora':
            own = {'chain': 'esplora', 'esplora': f.get('esplora', '').strip(), 'esplora_mine': f.get('esplora_mine') == 'yes'}
            if not url.fullmatch(own['esplora']):
                return self.page_prefs(error=t('The Esplora server is an address that starts with https:// (or http://).'), typed=f)
        elif kind == 'bitcoind':
            own = {'chain': 'bitcoind', 'rpc': f.get('rpc', '').strip(), 'rpc_user': f.get('rpc_user', '').strip(),
                   'rpc_password': f.get('rpc_password', '')}
            if not url.fullmatch(own['rpc']) or not own['rpc_user'] or not own['rpc_password']:
                return self.page_prefs(error=t('Your node needs its address (http://...), a user and a password.'), typed=f)
        else:
            own = None
        try:
            node = chain.source(a.network, **own) if own else a.default()
            node.tip()
            on = chain.network_of(node)
        except ChainError as x:
            return self.page_prefs(error=t('Could not connect, so nothing changed: {why}', why=str(x)),
                                   typed={k: v for k, v in f.items() if k != 'rpc_password'})
        if on != a.network:                 # a mainnet server named for signet, say: its answers would be of no use
            return self.page_prefs(error=t('That server is on {on}, not on {net}, so nothing changed.',
                                           on=on or t('another chain'), net=a.network),
                                   typed={k: v for k, v in f.items() if k != 'rpc_password'})
        path = os.path.join(a.dir, 'config.json')
        if own:
            os.makedirs(a.dir, mode=0o700, exist_ok=True)
            write_private(path, json.dumps(own) + '\n')
        elif os.path.exists(path):
            os.remove(path)
        a.use(node)
        self.sess.ask.pop(('chain', a.network), None)
        self._redirect('/preferences?done=chain')

    def post_prefs(self, f):
        keep = [(name, f.get(field)) for name, field, ok in ((LANG_COOKIE, 'lang', LANGS), (UNIT_COOKIE, 'unit', UNITS),
                                                             (NET_COOKIE, 'net', self.site.apps)) if f.get(field) in ok]
        moved = f.get('net') in self.site.apps and f['net'] != self.app.network
        self._redirect('/' if moved else '/preferences?done=saved', [('Set-Cookie', f'{k}={v}{KEEP}') for k, v in keep])

    # ------------------------------------------------------------ no wallet yet: new or imported
    def page_welcome(self, done=None):
        note = (f'<p class="note ok">{e(t("Wallet closed: it was erased from this server. The money stays on the chain and comes back if you import the words."))}</p>'
                if done == 'closed' else '')
        sync = self.app.syncing()
        if sync:
            note += (f'<p class="note">{e(t("The node is still syncing: block {h} of {all}. Wait for it before you make or import a wallet.", h=count(sync[0]), all=count(sync[1])))}</p>')
        body = (f'<h1>{e(t("No wallet"))}</h1>{note}<p class="mut">'
                f'{e(t("Every address of this wallet is a PQSB vault, and all of them come from 12 words. Make a new one or import the words of one you have."))}</p>'
                f'<div class="big">'
                f'<a class="main" href="/new"><span class="ico">+</span><span class="lbl">{e(t("New wallet"))}</span>'
                f'<span class="sub">{e(t("12 new words to write down"))}</span></a>'
                f'<a href="/import"><span class="ico">↺</span><span class="lbl">{e(t("Import words"))}</span>'
                f'<span class="sub">{e(t("restore a wallet: its vaults and balances come from the chain"))}</span></a></div>')
        self._page(t('PQSB wallet'), body, back=False)

    def _words(self, phrase):
        return '<ol class="words">' + ''.join(f'<li><span>{k + 1}</span>{e(wd)}</li>' for k, wd in enumerate(phrase.split())) + '</ol>'

    def _ask(self, which, error=None):
        err = f'<p class="note">{e(error)}</p>' if error else ''
        return err + '<div class="card ask">' + ''.join(
            f'<div><label class="f">{e(t("Word {n}", n=k + 1))}</label><input type="text" name="p{k}" autocomplete="off" '
            f'autocapitalize="none" spellcheck="false" required></div>' for k in which) + '</div>'

    def _risk(self):
        """On mainnet, a box to tick before a wallet is made or imported: the browser asks for it, and so does post_new."""
        if self.app.network in TEST_NETWORKS:
            return ''
        return (f'<label class="agree"><input type="checkbox" name="risk" value="yes" required><span>'
                f'{e(t("I understand: this wallet has not been audited, and I can lose what I put in it."))}'
                f'</span></label>')

    def _risk_ok(self, f):
        return self.app.network in TEST_NETWORKS or f.get('risk') == 'yes'

    @staticmethod
    def _typed_ok(f, phrase, which):
        words = phrase.split()
        return all(bip39.normalize(f.get(f'p{k}', '')) == words[k] for k in which)

    @staticmethod
    def _typed(f, which):
        """The words typed in the boxes of _ask, by position."""
        return {k: f.get(f'p{k}', '') for k in which}

    def _three(self, what, keep=False):
        """The three words a form of this session asks back (what: one of ASKS): new each time it is shown, the same
        after a word typed wrong (new ones would help whoever knows a few of the words)."""
        k = (what, self.app.network)
        if not keep or k not in self.sess.ask:
            self.sess.ask[k] = three()
        return self.sess.ask[k]

    def _three_ok(self, what, f):
        """Whether f has the three words this session's form asked (what: one of ASKS), at the places it chose. False
        if it asked none. Typed wrong, they count: Dropped once MISSES in a row made this browser drop the wallet."""
        which = self.sess.ask.get((what, self.app.network))
        if not which:
            return False
        ok = self.w.check_words(self._typed(f, which))
        if self.site.missed(self.sess, self.app.network, not ok):
            raise Dropped
        return ok

    def page_new(self, check=False, error=None):
        a, mine = self.app, self.sess.pending
        if a.network not in mine or time.time() - mine[a.network][2] > NEW_WORDS_FOR:
            mine[a.network], check = (bip39.new_phrase(), three(), time.time()), False
        phrase, which, _ = mine[a.network]
        if check:
            body = (f'<h1>{e(t("New wallet"))}</h1>'
                    f'<p class="mut">{t("<b>2. Check that you have them.</b> Type these three of the words you wrote down.")}</p>'
                    f'<form method="post" action="/new">{self._csrf()}{self._ask(which, error)}{self._risk()}'
                    f'<button class="btn wide">{e(t("Create the wallet"))}</button></form>'
                    f'<a class="btn sec wide" href="/new">{e(t("See the words again"))}</a>')
            return self._page(t('New wallet'), body)
        body = (f'<h1>{e(t("New wallet"))}</h1><p class="mut">'
                f'{t("<b>1. Write down the 12 words</b> by hand, in order, and keep them away from the computer. Whoever has them has the money, and without them it cannot be recovered.")} '
                f'{e(t("This server does not keep them: you will type them to open the wallet."))}</p>'
                f'{self._words(phrase)}<p class="note">'
                f'{e(t("It is a test network, but practise as if it were real.") if a.network in TEST_NETWORKS else t("This is real bitcoin: whoever has these words has the money."))}</p>'
                f'<a class="btn wide" href="/new?step=2">{e(t("I have written them down"))}</a>'
                f'<form method="post" action="/new/other">{self._csrf()}<button class="btn sec wide">{e(t("Other words"))}'
                f'</button></form>')
        self._page(t('New wallet'), body)

    def post_new(self, f):
        a = self.app
        got = self.sess.pending.get(a.network)
        if not got or time.time() - got[2] > NEW_WORDS_FOR:
            return self._redirect('/new')
        phrase, which, _ = got
        if not self._risk_ok(f):
            return self.page_new(True, t('Tick the box first: this wallet has not been audited.'))
        if not self._typed_ok(f, phrase, which):
            return self.page_new(True, t('A word is not the right one. Look at them again.'))
        Wallet.create(a.dir, a.network, phrase, birth=a.node.tip())
        self.site.forget_everywhere(a.network)
        self.site.keep(self.sess, a.network, a.open(phrase))
        self._redirect('/?done=new')

    def page_import(self, error=None, words='', birth=None):
        first, tip = self.app.first_block(), self.app.node.tip()
        hint = (t('This node is pruned: it only keeps the blocks from {first} on. A wallet with money received earlier '
                  'would need an unpruned node.', first=count(first)) if first else t('From block 0 it reads everything.'))
        err = f'<p class="note">{e(error)}</p>' if error else ''
        body = (f'<h1>{e(t("Import words"))}</h1><p class="mut">'
                f'{e(t("Type the 12 words of the wallet, in order. The vaults, the balances and the spends are read again from the chain."))}</p>{err}'
                f'<form method="post" action="/import">{self._csrf()}<div class="card">'
                f'<label class="f">{e(t("The 12 words"))}</label><textarea class="words-in" name="words" autocomplete="off" '
                f'autocapitalize="none" spellcheck="false" required>{e(words)}</textarea>'
                f'<label class="f">{e(t("First block to read"))}</label>'
                f'<input type="number" name="block" value="{e(first if birth is None else birth)}" min="{first}" max="{tip}" step="1">'
                f'<p class="hint">{e(hint)} {e(t("If you know the block of when you made it, put it in: reading will be faster."))}</p></div>'
                f'{self._risk()}<button class="btn wide">{e(t("Restore the wallet"))}</button></form>')
        self._page(t('Import words'), body)

    def post_import(self, f):
        a, words, birth = self.app, f.get('words', ''), f.get('block', '').strip()
        if not self._risk_ok(f):
            return self.page_import(t('Tick the box first: this wallet has not been audited.'), words, birth)
        try:
            phrase = bip39.check(words)
        except ValueError as x:
            return self.page_import(bip39_error(x), words, birth)
        first, tip = a.first_block(), a.node.tip()
        if not birth.isdigit() or not first <= int(birth) <= tip:
            return self.page_import(t('the first block must be a number between {a} and {b}', a=count(first), b=count(tip)),
                                    words, birth)
        Wallet.create(a.dir, a.network, phrase, birth=int(birth), restore=True)
        self.site.forget_everywhere(a.network)
        w = a.open(phrase)
        self.site.keep(self.sess, a.network, w)
        w.scan()
        self._redirect('/?done=restored')

    # ------------------------------------------------------------ taking the wallet off this machine
    def page_close(self, error=None):
        s = self._scan(force=True)
        signed, waiting = self.w.unsettled(s)
        if signed or waiting:
            links = ', '.join(f'<a href="/vault/{i}">{i}</a>' for i in signed or waiting)
            if signed:
                why = t('It cannot be closed now: vault {links} has a spend signed but not sent. Only this copy knows it. '
                        'If you close and then restore, the vault could be signed again, and each signature shows more of '
                        'its secrets. Send it first.', links=links)
            else:
                why = t('It cannot be closed yet: the spend of vault {links} is sent but does not have {conf} yet. If it '
                        'dropped out of the mempool after you close, a restore would see the vault unspent, and it could be '
                        'signed a second time. Come back once it is confirmed.', links=links,
                        conf=plural(SETTLED.get(self.app.network, 1), '{n} confirmation', '{n} confirmations'))
            body = f'<h1>{e(t("Close the wallet"))}</h1><p class="note">{why}</p>'
            return self._page(t('Close the wallet'), body)
        which = self._three('close', keep=error is not None)
        body = (f'<h1>{e(t("Close the wallet"))}</h1>'
                f'<p>{e(t("It erases this wallet from this server: the records of its spends. The money does not move: it is on the chain, and all of it comes back if you import the words."))} '
                f'{e(t("The chain server chosen in Preferences stays, for the next wallet of this network."))}</p>'
                f'<p class="note">{e(t("Without the words you can never get it back. To confirm you have them, type three."))}</p>'
                f'<form method="post" action="/close">{self._csrf()}{self._ask(which, error)}'
                f'<button class="btn wide danger">{e(t("Erase the wallet from this server"))}</button></form>')
        self._page(t('Close the wallet'), body)

    def post_close(self, f):
        if ('close', self.app.network) not in self.sess.ask:
            return self._redirect('/close')
        if not self._three_ok('close', f):
            return self.page_close(t('A word is not the right one: nothing was erased.'))
        self.w.forget()
        self.site.forget_everywhere(self.app.network)
        self._redirect('/?done=closed')

    # ------------------------------------------------------------ opening the wallet with its words
    def page_open(self, done=None, error=None, words=''):
        old = self.app.store.seed() is not None
        note = {'locked': f'<p class="note ok">{e(t("Wallet locked: this browser no longer uses its words."))}</p>',
                'dropped': f'<p class="note">{e(t("Words typed wrong {n} times in a row: this browser dropped the wallet. To open it again, type its 12 words.", n=MISSES))}</p>'
                }.get(done, '')
        if old:
            note += (f'<p class="note">{e(t("This wallet comes from an earlier version, which kept its 12 words on this server. Once you type them here, that copy is erased from this disk (not from backups of it): from then on only you have them. Type them from your paper, not from the screen: that also proves the paper is right."))}</p>'
                     f'<form method="post" action="/words">{self._csrf()}'
                     f'<button class="btn sec wide">{e(t("I have not written them down: show them"))}</button></form>')
        err = f'<p class="note">{e(error)}</p>' if error else ''
        body = (f'<h1>{e(t("Open the wallet"))}</h1>{note}<p class="mut">'
                f'{e(t("Type its 12 words, by hand: do not keep them in a file to paste. This server writes them nowhere. It holds them in memory while this browser uses the wallet, and stops using them after 30 minutes unused, 8 hours after you typed them, when you lock it and when you log out. They leave its memory for good when the server restarts."))}</p>{err}'
                f'<form method="post" action="/open">{self._csrf()}<div class="card">'
                f'<label class="f">{e(t("The 12 words"))}</label><textarea class="words-in" name="words" autocomplete="off" '
                f'autocapitalize="none" spellcheck="false" required>{e(words)}</textarea></div>'
                f'<button class="btn wide">{e(t("Open"))}</button></form>')
        self._page(t('Open the wallet'), body, back=False)

    def post_open(self, f):
        a, words = self.app, f.get('words', '')
        try:
            w = a.open(words)
        except ValueError as x:
            return self.page_open(error=bip39_error(x), words=words)
        except WalletError as x:
            return self.page_open(error=t(str(x)), words=words)
        self.site.keep(self.sess, a.network, w)
        self._redirect('/')

    def page_words(self):
        """Up to 0.8.9 the words were kept here: shown once more, before typing them makes this server forget them."""
        body = (f'<h1>{e(t("The 12 words"))}</h1><p class="mut">'
                f'{e(t("Write them down by hand, in order, and keep them away from the computer. Whoever has them has the money."))}</p>'
                f'{self._words(self.app.store.seed()["phrase"])}'
                f'<a class="btn wide" href="/">{e(t("I have written them down"))}</a>')
        self._page(t('The 12 words'), body)

    # ------------------------------------------------------------ home
    def page_home(self, done=None):
        s = self._scan()
        tot = s['total']
        msg = {'new': t('Wallet created. You can receive now.'),
               'restored': t('Wallet restored from the words: the vaults, the balances and the spends come from the chain.')
               }.get(done)
        notes = f'<p class="note ok">{e(msg)}</p>' if msg else ''
        notes += ''.join(f'<p class="note">Vault <a href="/vault/{v["index"]}">{v["index"]}</a>: {status(v["status"])} '
                         f'{e(status_why(v["status"]))}</p>' for v in s['vaults'] if v['status'] in WARN)
        if tot['signed']:
            what = e(plural(tot['signed'], '{n} signed spend', '{n} signed spends'))
            notes += '<p class="note">' + t('{what} not sent: see the <a href="/history">history</a>.', what=what) + '</p>'
        inc_sub = t('{x} of it is change', x=amount(tot['incoming_change'])) if tot['incoming_change'] else t('not confirmed')
        out_n = sum(1 for v in s['vaults'] if v['outgoing'])
        out_sub = plural(out_n, '{n} spend in the mempool', '{n} spends in the mempool') if out_n else t('nothing in the mempool')
        ready = sum(1 for v in s['vaults'] if v['status'] == 'protected')
        sync = self.app.syncing()
        if sync:
            notes += f'<p class="note">{e(t("The node is still syncing (block {h} of {all}): the balances may be behind.", h=count(sync[0]), all=count(sync[1])))}</p>'
        read_at = time.strftime('%H:%M:%S', time.localtime(s['at']))
        body = (f'<div class="hero"><div class="k">{e(t("Confirmed balance"))}</div><div class="v">{amount_n(tot["confirmed"])}<small>{unit()}</small></div></div>'
                f'<div class="stats">'
                f'<div class="stat"><div class="k">{e(t("Incoming now"))}</div><div class="v">{amount_n(tot["incoming"])}</div><div class="s">{e(inc_sub)}</div></div>'
                f'<div class="stat"><div class="k">{e(t("Outgoing now"))}</div><div class="v">{amount_n(tot["outgoing"])}</div><div class="s">{e(out_sub)}</div></div>'
                f'<div class="stat"><div class="k">{e(t("Vaults with a balance"))}</div><div class="v">{tot["with_balance"]}</div>'
                f'<div class="s">{e(t("{x} among them all", x=amount(tot["balance"])))}</div></div></div>'
                f'{notes}'
                f'<div class="big">'
                f'<a class="main" href="/receive"><span class="ico">↓</span><span class="lbl">{e(t("Receive"))}</span>'
                f'<span class="sub">{e(t("the address of an empty vault"))}</span></a>'
                f'<a class="main" href="/send"><span class="ico">↑</span><span class="lbl">{e(t("Send"))}</span>'
                f'<span class="sub">{e(plural(ready, "{n} vault ready", "{n} vaults ready"))}</span></a>'
                f'<a href="/vaults"><span class="ico">▦</span><span class="lbl">Vaults</span>'
                f'<span class="sub">{e(plural(len(s["vaults"]), "{n} vault given", "{n} vaults given"))}</span></a>'
                f'<a href="/history"><span class="ico">≡</span><span class="lbl">{e(t("History"))}</span>'
                f'<span class="sub">{e(plural(len(s["history"]), "{n} movement", "{n} movements"))}</span></a></div>'
                f'<div class="foot"><span>{e(t("Block {h}, read at {time}", h=count(s["tip"]), time=read_at))}</span>'
                f'<form method="post" action="/rescan">{self._csrf()}<button class="btn sec small">{e(t("Read the chain again"))}</button>'
                f'<button class="btn sec small" formaction="/lock">{e(t("Lock"))}</button></form></div>')
        self._page(t('PQSB wallet'), body, back=False)

    # ------------------------------------------------------------ receive
    def page_receive(self, unpaid=None):
        """unpaid: New address was refused, as that many addresses given last are not paid yet. A GET only shows: an
        address given and still free, or a button to give one (a browser that loads links ahead must hand out none)."""
        w = self.w
        got = w.receive(peek=True)
        if got is None and unpaid:          # no new one, and those given and empty are kept for spends not sent
            body = (f'<h1>{e(t("Receive"))}</h1><p class="note">{e(t("There is no new address yet: the last {n} given have not been paid, and the empty ones are kept for spends signed and not sent (their change, or a payment to them). Send those spends, or wait until one of the addresses is paid.", n=unpaid))}</p>')
            return self._page(t('Receive'), body)
        if got is None:
            text = (t('No address given yet. Ask for one.') if not w.issued else
                    t('Every address given so far has been paid or used. Ask for a new one.'))
            body = (f'<h1>{e(t("Receive"))}</h1><p class="mut">{e(text)}</p>'
                    f'<form method="post" action="/receive/new">{self._csrf()}<button class="btn wide">{e(t("New address"))}</button></form>')
            return self._page(t('Receive'), body)
        i, addr = got
        qr = f'<div class="qr">{qr_svg(addr)}</div>' if qrcode else ''
        cost = w.spend_cost(i) if w.network not in TEST_NETWORKS else None    # what a spend takes, in real money
        cost = (f'<p class="note">{e(t("Spending this vault will cost about {fee} at today’s {rate} sat/vB ({vb} vB): receive well above that, or the fee takes most of it.", fee=amount(cost[2]), rate=num(round(cost[1], 1)), vb=count(cost[0])))}</p>'
                if cost else '')
        body = (f'<h1>{e(t("Receive"))}</h1><p class="mut">'
                + t('Pay to this address from your wallet. It is <a href="/vault/{i}">vault {i}</a>: empty, with nothing on '
                    'the way and never signed.', i=i) + f'</p>{qr}'
                f'<p class="addr">{e(grouped(addr))}</p>'
                f'<input class="copy" type="text" readonly value="{e(addr)}" aria-label="{e(t("address to copy"))}">'
                f'<p class="note">{e(t("One address, one payment. A vault can be spent only once and only with one coin: if you expect another, ask for a new address."))}</p>{cost}')
        if unpaid:
            body += (f'<p class="note">{e(t("There is no new address yet: the last {n} given have not been paid. A wallet restored from its words looks only {gap} vaults past the last one used, and it would not find a payment further on. Give this one, or wait until one of them is paid.", n=unpaid, gap=GAP))}</p>')
        else:
            body += f'<form method="post" action="/receive/new">{self._csrf()}<button class="btn sec">{e(t("New address"))}</button></form>'
        self._page(t('Receive'), body)

    # ------------------------------------------------------------ send
    def page_send_pick(self):
        s = self._scan()
        ready = sorted((v for v in s['vaults'] if v['status'] == 'protected'), key=lambda v: -v['balance'])
        other = [v for v in s['vaults'] if v['balance'] and v['status'] != 'protected']
        picks = ''.join(f'<label class="pick"><input type="radio" name="v" value="{v["index"]}" required{" checked" if k == 0 else ""}>'
                        f'<span class="t">Vault {v["index"]}</span><span class="amt">{amount_n(v["balance"])}</span>'
                        f'<span class="d mono">{e(short_addr(v["address"]))}</span></label>' for k, v in enumerate(ready))
        offs = ''.join(f'<div class="pick off"><span></span><span class="t">Vault {v["index"]} {status(v["status"])}</span>'
                       f'<span class="amt">{amount_n(v["balance"])}</span><span class="d">{e(status_why(v["status"]))}</span></div>'
                       for v in other)
        offs = f'<h2>{e(t("Cannot be spent now"))}</h2>{offs}' if offs else ''
        if not ready:
            return self._page(t('Send'), f'<h1>{e(t("Send"))}</h1><p class="note">'
                                         f'{e(t("No vault ready: it takes a vault with a confirmed payment."))}</p>{offs}')
        body = (f'<h1>{e(t("Send"))}</h1><p class="mut">'
                f'{t("<b>1. Pick the vault.</b> It is spent whole: what you do not send comes back as change to a new vault.")}</p>'
                f'<form method="get" action="/send">{picks}<button class="btn wide">{e(t("Continue"))}</button></form>{offs}')
        self._page(t('Send'), body)

    @staticmethod
    def _rows(f):
        """The addresses and amounts of a send form, the amounts in the unit of this request: a form written in the
        other one (the unit was changed meanwhile) has them turned into it."""
        n = min(max(int(f.get('n', '1') or 1), 1), MAX_ROWS)
        was = f.get('unit') if f.get('unit') in UNITS else unit_code()
        rows = []
        for k in range(n):
            to, amt = f.get(f'to{k}', '').strip(), f.get(f'amt{k}', '').strip()
            v = parse_amount(amt, was) if amt and was != unit_code() else None
            rows.append((to, amount_input(v) if v is not None else amt))
        return rows

    def _pays(self, f):
        pays = []
        for to, amt in self._rows(f):
            if not to and not amt:
                continue
            v = parse_amount(amt, unit_code()) if amt else None
            if amt and not v:
                raise WalletError(t('the amount «{amt}» is not a whole number of sats', amt=amt) if unit_code() == 'sats'
                                  else t('the amount «{amt}» is not an amount in BTC (up to 8 decimals)', amt=amt))
            pays.append((to, v))
        return pays

    @staticmethod
    def _rate(f):
        r = f.get('rate', '').strip().replace(',', '.')
        if not r:
            return None
        try:
            v = float(r)
        except ValueError:
            v = float('nan')
        if not math.isfinite(v):
            raise WalletError(t('the fee rate «{r}» is not a number of sat/vB', r=f.get('rate', '').strip()))
        return v

    def post_send(self, i, f):
        rows, act, rate = self._rows(f), f.get('action', 'check'), f.get('rate', '')
        if act == 'add':
            return self.page_send_form(i, rows + [('', '')], rate)
        if act.startswith('remove'):
            k = int(act[6:]) if act[6:].isdigit() else -1
            return self.page_send_form(i, [r for j, r in enumerate(rows) if j != k] or [('', '')], rate)
        if act == 'edit':
            return self.page_send_form(i, rows, rate)
        try:
            p = self.w.plan(i, self._pays(f), self._rate(f))
        except (WalletError, ValueError) as x:
            return self.page_send_form(i, rows, rate, str(x))
        return self.page_review(i, rows, rate, p)

    def page_send_form(self, i, rows, rate, error=None):
        w = self.w
        v = w.vault(i)
        if v['status'] != 'protected':
            raise WalletError(t('vault {i} cannot be spent now: {why}', i=i, why=status_why(v['status'])))
        est = w.node.fee_rate()
        est = max(1.0, est) if est else None
        if rate in (None, ''):
            rate = round(est, 1) if est else {'regtest': 2.0, 'signet': 1.0}.get(w.network, '')
        hint = (t('The node recommends {r} sat/vB.', r=num(round(est, 1))) if est else
                t('The node has no estimate: on {net} 1 sat/vB is enough.', net=w.network) if w.network in TEST_NETWORKS else
                t('The server gives no estimate: write a fee rate (mempool.space shows today’s).'))
        lines = ''
        for k, (to, amt) in enumerate(rows):
            rm = (f'<button class="btn sec small" name="action" value="remove{k}" formnovalidate '
                  f'title="{e(t("remove this address"))}">✕</button>' if len(rows) > 1 else '<span></span>')
            lines += (f'<div class="pay"><div><label>{e(t("Address {n}", n=k + 1))}</label><input type="text" name="to{k}" '
                      f'value="{e(to)}" autocomplete="off" spellcheck="false"></div>'
                      f'<div><label>{e(t("Amount ({unit})", unit=unit()))}</label><input type="text" name="amt{k}" '
                      f'value="{e(amt)}" inputmode="{"numeric" if unit_code() == "sats" else "decimal"}" autocomplete="off" '
                      f'placeholder="{e(t("the rest"))}"></div>{rm}</div>')
        add = (f'<button class="btn sec small" name="action" value="add" formnovalidate>{e(t("+ Add another address"))}</button>'
               if len(rows) < MAX_ROWS else '')
        err = f'<p class="note">{e(error)}</p>' if error else ''
        body = (f'<h1>{e(t("Send from vault {i}", i=i))}</h1><p class="mut">'
                + t('<b>2. Addresses and amounts.</b> The vault holds <b>{x}</b>. Leave an amount blank for that address '
                    'to take everything left, with no change.', x=amount(v['coins'][0]['value'])) + f'</p>{err}'
                f'<form method="post" action="/send/{i}">{self._csrf()}<input type="hidden" name="n" value="{len(rows)}">'
                f'<input type="hidden" name="unit" value="{unit_code()}">'
                f'<div class="card">{lines}{add}</div>'
                f'<div class="card"><label class="f">{e(t("Fee (sat/vB)"))}</label>'
                f'<input type="number" name="rate" value="{e(rate)}" min="1" step="0.1">'
                f'<p class="hint">{e(hint)} {e(t("The spend of a vault is about {n} vB.", n=count(1220)))}</p></div>'
                f'<button class="btn wide" name="action" value="check">{e(t("Check"))}</button></form>')
        self._page(t('Send'), body)

    def page_review(self, i, rows, rate, p, error=None):
        def hidden(r):
            return (f'<input type="hidden" name="n" value="{len(rows)}"><input type="hidden" name="rate" value="{e(r)}">'
                    f'<input type="hidden" name="unit" value="{unit_code()}">' +
                    ''.join(f'<input type="hidden" name="to{k}" value="{e(to)}"><input type="hidden" name="amt{k}" value="{e(amt)}">'
                            for k, (to, amt) in enumerate(rows)))
        # Sign gets the exact rate of this plan and its fingerprint, so it signs what is shown here; Edit gets the form
        signs = hidden(repr(p['fee_rate'])) + f'<input type="hidden" name="plan" value="{plan_id(p)}">'
        why = {'share': lambda x: t('it is {pct} % of what leaves the wallet', pct=num(round(100 * x))),
               'rate': lambda x: t('it is more than {r} sat/vB', r=num(x)),
               'times': lambda x: t('it is more than {k} times the estimate of the chain source ({r} sat/vB)',
                                    k=HIGH_FEE_TIMES, r=num(round(x, 1)))}
        high = ''
        if p['high_fee']:
            high = (f'<p class="note">{e(t("This fee is high: {why}. A vault cannot be signed again with another fee.", why="; ".join(why[k](x) for k, x in p["high_fee"])))}</p>')
            box = (f'<label class="agree"><input type="checkbox" name="high_fee" value="yes" required><span>'
                   f'{e(t("Yes, I want to pay this fee: {fee}.", fee=amount(p["fee"])))}</span></label>')
        else:
            box = ''
        dropped = (f'<p class="note">{e(t("The change, {x}, could not pay for its own spend even at 1 sat/vB: it goes to the fee.", x=amount(p["change_to_fee"])))}</p>'
                   if p['change_to_fee'] else '')
        pays = ''.join(f'<div class="item"><span class="ic out">↑</span><span class="t mono">{e(o["to"])}</span>'
                       f'<span class="amt r">{amount_n(o["amount"])}</span><span class="d">{e(t("payment {n}", n=k + 1))}</span></div>'
                       for k, o in enumerate(p['payments']))
        change = (f'<div class="item"><span class="ic">↺</span><span class="t">{e(t("Change to a new vault"))}</span>'
                  f'<span class="amt r plus">{amount_n(p["change"])}</span><span class="d">{e(t("stays in the wallet, protected"))}</span></div>'
                  if p['change'] else '')
        body = (f'<h1>{e(t("Check the spend"))}</h1><p class="mut">'
                + t('<b>3. Review it.</b> Vault {i} holds {x}:', i=i, x=amount(p['coin']['value'])) + '</p>'
                f'<div class="list">{pays}{change}'
                f'<div class="item"><span class="ic out">%</span><span class="t">{e(t("Fee"))}</span><span class="amt r">{amount_n(p["fee"])}</span>'
                f'<span class="d">{e(t("{r} sat/vB, up to {n} vB", r=num(p["fee_rate"]), n=count(p["most_vsize"])) if not p["change_to_fee"] else t("{r} sat/vB with the change, {n} vB", r=num(round(p["paid_rate"], 1)), n=count(p["most_vsize"])))}</span></div></div>'
                f'<div class="hero"><div class="k">{e(t("Leaves the wallet"))}</div><div class="v">{amount_n(p["amount"] + p["fee"])}<small>{unit()}</small></div></div>'
                f'{dropped}{high}'
                f'<p class="note">{t("A vault is signed <b>only once</b>. Once signed, this spend is the only one it will have: if you do not send it, the money stays in the vault but you cannot make any other.")}</p>'
                f'<form method="post" action="/send/{i}/sign">{self._csrf()}{signs}'
                f'<p class="mut">{e(t("To sign, type these three of your 12 words."))}</p>{self._ask(self._three("sign", keep=error is not None), error)}{box}'
                f'<button class="btn wide" name="then" value="send">{e(t("Sign and send ({net})", net=self.app.network))}</button>'
                f'<button class="btn sec wide" name="then" value="keep">{e(t("Only sign: I will send it later, or from my own node"))}</button></form>'
                f'<form method="post" action="/send/{i}">{self._csrf()}{hidden(rate)}'
                f'<button class="btn sec wide" name="action" value="edit">{e(t("Edit again"))}</button></form>')
        self._page(t('Check'), body)

    # ------------------------------------------------------------ vaults
    def page_vaults(self, show, done=None):
        s = self._scan()
        vs = s['vaults']
        show = show if show in ('balance', 'all') else 'balance'
        pick = vs if show == 'all' else [v for v in vs if v['balance'] or v['status'] in ('signed', 'outgoing') + WARN]
        tabs = ''.join(f'<a href="/vaults?show={k}" class="{"on" if k == show else ""}">{e(t(n))}</a>'
                       for k, n in (('balance', 'With a balance'), ('all', 'All')))
        def row(v):
            # Only a vault ready to receive shows its whole address: it is the one to give. A spent one is struck out,
            # as it must never be paid again.
            icon, tone = STATUS_ICON.get(v['status'], ('free', 'dead'))
            a = v['address']
            shown = e(a) if v['status'] == 'waiting' else f'<span class="sh" title="{e(a)}">{e(short_addr(a))}</span>'
            return (f'<a class="item v-{e(v["status"])}" href="/vault/{v["index"]}">'
                    f'<span class="ic {tone}">{_SVG.format(ICON[icon])}</span>'
                    f'<span class="t">Vault {v["index"]}{status(v["status"])}</span>'
                    f'<span class="amt r{"" if v["balance"] else " zero"}">{amount_n(v["balance"]) if v["balance"] else "0"} <span class="u">{e(unit())}</span></span>'
                    f'<span class="d mono">{shown}</span></a>')
        items = ''.join(row(v) for v in reversed(pick))
        given = plural(len(vs), '{n} vault given', '{n} vaults given')
        body = (f'<h1>Vaults</h1><p class="mut">{e(t("{given}, {n} with a balance, {x} among them all.", given=given, n=s["total"]["with_balance"], x=amount(s["total"]["balance"])))}</p>'
                f'<div class="tabs">{tabs}</div>'
                f'<div class="list">{items or self._empty(t("No vault with a balance"))}</div>'
                f'<p class="foot-note">{e(t("A vault is used once. Give out only the addresses of vaults ready to receive: a spent vault never receives or pays again."))}</p>'
                f'<h2>{e(t("Missing coins?"))}</h2>'
                f'<p class="mut">{e(t("The wallet looks {gap} vaults past the last one used ({deep} after an import). A payment to an address given further on, by an older version that gave more in a row, shows up if it looks further.", gap=GAP, deep=RESTORE_GAP))}</p>'
                f'<form method="post" action="/rescan">{self._csrf()}<input type="hidden" name="deep" value="1">'
                f'<button class="btn sec">{e(t("Look {n} vaults further", n=RESTORE_GAP))}</button></form>')
        if done == 'deep':
            body = f'<p class="note ok">{e(t("Read {n} vaults from the chain.", n=count(s["scanned"])))}</p>' + body
        self._page('Vaults', body)

    def page_vault(self, i, done=None, why=None):
        """why: sending the spend just signed failed, and why. Then the page needs only the record: when the chain
        source is what failed, it shows the spend, its hex and the button to send it, with no movements."""
        w = self.w
        try:
            v = w.vault(i)
        except ChainError:
            if why is None or not w.record(i):
                raise
            v = dict(index=i, address=w.address(i), coins=[], record=w.record(i), status='signed', unread=True)
        rows = ''
        for c in v['coins']:
            where = (t('{n} conf., block {h}', n=c['confirmations'], h=count(c['height'])) if c['height'] is not None
                     else t('in the mempool'))
            rows += (f'<div class="item"><span class="ic">↓</span><span class="t">{e(t("Input"))} {short(c["txid"])}:{c["vout"]}</span>'
                     f'<span class="amt r plus">+{amount_n(c["value"])}</span><span class="d">{short_when(c.get("time"))} {e(where)}</span></div>')
            if c['spent_by']:
                mine = v['record'] and c['spent_by'] == v['record']['txid']
                where = t('block {h}', h=count(c['spent_height'])) if c['spent_height'] is not None else t('in the mempool')
                rows += (f'<div class="item"><span class="ic {"out" if mine else "bad"}">↑</span>'
                         f'<span class="t">{e(t("Output" if mine else "Unknown output"))} {short(c["spent_by"])}</span>'
                         f'<span class="amt r">−{amount_n(c["value"])}</span><span class="d">{short_when(c.get("spent_time"))} {e(where)}</span></div>')
        msg = {'signed': t('Spend signed and saved. You can send it now.'),
               'broadcast': t('Spend sent: it is in the mempool now.')}.get(done)
        moves = (self._empty(t('The chain could not be read now, so the movements are not shown.')) if v.get('unread')
                 else rows or self._empty(t('No movements')))
        body = (f'<h1>Vault {i}{status(v["status"])}</h1>' + (f'<p class="note ok">{e(msg)}</p>' if msg else '') +
                (f'<p class="note">{e(t("Spend signed and saved, but it could not be sent: {why}. Send it again below, or from your own node.", why=why))}</p>'
                 if why is not None else '') +
                f'<p class="mut">{e(status_why(v["status"]))}</p><p class="mono">{e(v["address"])}</p>'
                f'<h2>{e(t("Movements"))}</h2><div class="list">{moves}</div>')
        if v['status'] == 'protected':
            body += f'<a class="btn wide" href="/send?v={i}">{e(t("Send from this vault"))}</a>'
        r = v['record']
        if r:
            pays = ''.join(f'<dt>{e(t("Payments")) if k == 0 else ""}</dt><dd>'
                           + t('{x} to {addr}', x=amount(o['amount']), addr=f'<span class="mono">{e(o["to"])}</span>') + '</dd>'
                           for k, o in enumerate(payments_of(r)))
            chg = (t('{x} to <a href="/vault/{v}">vault {v}</a>', x=amount(r['change']), v=r['change_vault'])
                   if r['change_vault'] is not None else e(t('none')))
            body += (f'<h2>{e(t("Signed spend"))}</h2><div class="card"><dl><dt>{e(t("Transaction"))}</dt><dd class="mono">{e(r["txid"])}</dd>{pays}'
                     f'<dt>{e(t("Fee"))}</dt><dd>{amount(r["fee"])} ({count(r["vsize"])} vB)</dd><dt>{e(t("Change"))}</dt><dd>{chg}</dd>'
                     + (f'<dt>{e(t("Origin"))}</dt><dd>{e(t(ORIGIN.get(r.get("recovered_by"), ORIGIN["change"])))}</dd>' if r.get('recovered') else
                        f'<dt>{e(t("Search"))}</dt><dd>{e(t("{n} tries, {s} s", n=count(r["tries"]), s=num(r["seconds"])))}</dd>') + '</dl></div>')
            if v['status'] == 'signed':
                body += (f'<p class="note">{t(UNSENT)}</p>'
                         f'<form method="post" action="/vault/{i}/broadcast">{self._csrf()}'
                         f'<button class="btn wide">{e(t("Send it now ({net})", net=w.network))}</button></form>')
            body += (f'<label class="f mt1">{e(t("Transaction in hex (to send it from your own node)"))}</label>'
                     f'<textarea readonly>{e(r["hex"])}</textarea>')
        body += (f'<p class="mut mt2"><a href="/lock/{i}">'
                 f'{e(t("How to recover this vault with the PQSB tools"))}</a></p>')
        self._page(f'Vault {i}', body)

    def page_lock(self, i):
        body = (f'<h1>{e(t("Vault {i} in the PQSB tools", i=i))}</h1><p>'
                + t('The secrets of this vault come from the 12 words and are never shown here. To get its PQSB '
                    '<span class="mono">lock.json</span>, in a terminal where the wallet runs:') + '</p>'
                f'<p class="card mono">python3 -m pqsbw --network {e(self.w.network)} lock-json {i} vault-{i}.json</p>'
                f'<p class="mut">{e(t("It writes it with permissions 600 and does not print it. It includes the signed spend, if there is one, so that the PQSB tools do not sign it again either."))}</p>')
        self._page(f'Lock {i}', body)

    # ------------------------------------------------------------ history
    def page_history(self, kind='all', vault=None):
        """Every transaction of the wallet, newest first and grouped by day, each one a row that opens in place
        (<details>, no JavaScript). Filters: all, sent (spends, and spends this copy did not sign), received; and one
        vault."""
        s = self._scan()
        base = EXPLORER.get(self.app.network)
        kind = kind if kind in ('all', 'sent', 'received') else 'all'
        hist = s['history']
        shown = [h for h in hist if (kind == 'all' or (kind == 'received') == (h['kind'] == 'in'))
                 and (vault is None or h['vault'] == vault)]

        def url(k=kind, v=vault):
            q = [f'kind={k}'] if k != 'all' else []
            q += [f'vault={v}'] if v is not None else []
            return '/history' + ('?' + '&amp;'.join(q) if q else '')
        seg = ''.join(f'<a href="{url(k)}" class="{"on" if k == kind else ""}">{e(t(n))}</a>'
                      for k, n in (('all', 'All'), ('sent', 'Sent'), ('received', 'Received')))
        vs = sorted({h['vault'] for h in hist})
        menu = f'<a href="{url(v=None)}" class="{"on" if vault is None else ""}">{e(t("All vaults"))}</a>' + ''.join(
            f'<a href="{url(v=i)}" class="{"on" if i == vault else ""}">Vault {i}</a>' for i in vs)
        drop = (f'<details class="drop"><summary>{e(t("All vaults")) if vault is None else f"Vault {vault}"}</summary>'
                f'<div class="menu">{menu}</div></details>')
        addr = {v['index']: v['address'] for v in s['vaults']}
        bal, after = 0, {}                  # the wallet's balance after each movement, oldest first; a signed spend
        for h in reversed(hist):            # not yet sent takes nothing out
            if h['state'] != 'signed':
                bal += h['amount']
                after[id(h)] = bal
        rows, day = '', None
        for h in shown:
            d = day_label(h['time'])
            if d != day:
                rows += ('</div>' if day is not None else '') + f'<div class="day">{e(d)}</div><div class="list">'
                day = d
            rows += self._history_row(h, base, addr, after.get(id(h)))
        if day is not None:
            rows += '</div>'
        else:
            rows = f'<div class="list">{self._empty(t("No movements yet") if not hist else t("No movements with this filter"))}</div>'
        body = (f'<div class="hhead"><h1>{e(t("History"))}</h1><div class="seg">{seg}</div>{drop}</div>{rows}'
                f'<p class="foot-note">{e(t("The amount of a sending is what leaves the wallet: the payments and the fee. ↺ is the change, which stays in a new vault. Tap a row to see its details."))}'
                + (f' {e(t("This wallet reads the chain from a source of your own, which sees nothing; a link to mempool.space tells mempool.space which transaction you look at."))}'
                   if base and getattr(self.app.node, 'mine', False) else '') + '</p>')
        self._page(t('History'), body)

    def _history_row(self, h, base, addr, balance=None):
        n = h['confirmations']
        if h['state'] == 'signed':
            state, dot, long = t('signed, not sent'), 'signed', t('Signed, not sent')
        elif h['state'] == 'mempool':
            state, dot, long = t('in the mempool'), 'mempool', t('In the mempool, not confirmed')
        else:
            state, dot = (f'{n}/6 conf.', 'conf') if n < 6 else ('', '')
            long = t('{c}, block {h}', c=plural(n, '{n} confirmation', '{n} confirmations'), h=count(h['height']))
        sub = ' · '.join(x for x in (short_when(h['time'], day=True), state) if x)
        sub = e(sub) + (f'<i class="dot {dot}"></i>' if dot else '')
        v, chip, left = h['vault'], '<span class="nochip"></span>', ''
        if h['kind'] == 'in':
            ic, title = '<span class="ic">↓</span>', t('Received · Vault {v}', v=v)
            left = (f'<span><span class="k">{e(t("Amount:"))}</span> {amount(h["amount"])}</span>'
                    f'<span><span class="k">{e(t("To vault:"))}</span> <a href="/vault/{v}">Vault {v}</a>'
                    f'<span class="to">{e(addr.get(v, ""))}</span></span>')
        elif h['kind'] == 'out':
            ic, title = '<span class="ic out">↑</span>', t('Sent · Vault {v}', v=v)
            pays = h['payments']
            for k, p in enumerate(pays):
                left += (f'<span><span class="k">{e(t("Payment"))}{f" {k + 1}" if len(pays) > 1 else ""}:</span> {amount(p["amount"])}'
                         f'<span class="to">{e(p["to"])}</span></span>')
            rate = f' ({num(h["fee"] / h["vsize"], 1)} sat/vB)' if h.get('vsize') else ''
            left += f'<span><span class="k">{e(t("Fee:"))}</span> {amount(h["fee"])}{rate}</span>'
            if h['change_vault'] is not None:
                chip = f'<span class="chip">↺ {amount_n(h["change"])} → Vault {h["change_vault"]}</span>'
                left += (f'<span><span class="k">{e(t("Change:"))}</span> '
                         + t('{x} to <a href="/vault/{v}">Vault {v}</a>', x=amount(h['change']), v=h['change_vault']) + '</span>')
            else:
                left += f'<span><span class="k">{e(t("Change:"))}</span> {e(t("none, everything was sent"))}</span>'
        else:
            ic, title = '<span class="ic bad">!</span>', t('Unknown output · Vault {v}', v=v)
            left = (f'<span><span class="k">{e(t("Output:"))}</span> {amount(-h["amount"])}</span>'
                    f'<span class="why">{e(status_why("elsewhere"))}.</span>')
        if h['state'] == 'signed':
            link = f'<span><a href="/vault/{v}">{e(t("Send it or copy its hex at vault {v} →", v=v))}</a></span>'
        else:
            link = (f'<span><a href="{e(base + h["txid"])}" target="_blank" rel="noopener noreferrer">{e(t("See it on mempool ↗"))}</a></span>'
                    if base else '') + f'<span><a href="/vault/{v}">{e(t("See vault {v} →", v=v))}</a></span>'
        right = (f'<span><span class="k">TxID:</span> <span class="txid" title="{e(t("one click selects it whole"))}">{e(h["txid"])}</span>'
                 f'</span><span><span class="k">{e(t("State:"))}</span> {e(long)}</span>{link}')
        amt = f'{signed_amount(h["amount"])} {unit()}'
        bal = f'<span class="bal">{e(t("balance {x}", x=amount_n(balance)))}</span>' if balance is not None else ''
        return (f'<details class="hx"><summary>{ic}<span class="hd"><span class="t">{e(title)}</span><span class="sub">{sub}</span></span>'
                f'{chip}<span class="amtc"><span class="amt{" plus" if h["amount"] > 0 else ""}">{amt}</span>{bal}</span>'
                f'<span class="chev">›</span></summary>'
                f'<div class="det"><div>{left}</div><div>{right}</div></div></details>')


def stop_signing(site):
    """What a stop of the page (SIGTERM, SIGHUP) does before it exits: a signing runs in a thread of a request, where
    qsb2 cannot catch the signal itself, so stop its solver here and remove the job files, which hold a vault's
    secrets. Finding the solver needs Linux (/proc); elsewhere the files go at the next start (Wallet.clean_jobs)."""
    kids = set()
    for task in glob.glob('/proc/self/task/*/children'):
        try:
            kids |= {int(p) for p in open(task).read().split()}
        except (OSError, ValueError):
            pass
    for pid in kids:
        try:
            exe = open(f'/proc/{pid}/cmdline', 'rb').read().split(b'\0')[0]
        except OSError:
            continue
        if os.path.basename(exe).startswith(b'search'):        # search_cpu, search_shani_cpu, ...: PQSB's solver
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM)
    for a in site.apps.values():
        try:
            open_now = list(a.wallets)
        except RuntimeError:                # a request opened one at that very moment: the line below cleans
            open_now = []                   # what is not being signed, and the next start the rest
        for w in open_now:
            w.clean_jobs(force=True)
        a.store.clean_jobs()


LOOPBACK = ('127.0.0.1', 'localhost')


class Server(ThreadingHTTPServer):
    site = None

    def service_actions(self):
        """Between requests (serve_forever, every half second): a wallet unused for WORDS_IDLE forgets its words even
        if no request comes."""
        if self.site:
            self.site.sweep()

    def handle_error(self, request, client_address):
        """A browser that went silent or away is no error: no traceback in the log for it."""
        if isinstance(sys.exc_info()[1], (TimeoutError, ConnectionError)):
            return
        super().handle_error(request, client_address)


def start(wallets, port, url_file, listen='127.0.0.1', hosts=None, lang='en', allow_remote=False, jobs=None):
    """All serve does before it answers: the folders, the socket, and a new token in url_file, at every start (the
    sessions are in memory, and end with the run). Returns (site, server).
    wallets: [(network, folder, chain source, the config's source)], the first being the network the page opens on. hosts: the host:port the
    browser writes in its address bar (all others are refused); the first goes in the URL, written to url_file.
    listen: an address other than this machine's own only with allow_remote: the page is plain HTTP, and its cookie
    and the 12 words typed in it would cross the network in clear. jobs: a folder in memory for the solver's job files
    (FileStore)."""
    if ':' in listen:
        raise SystemExit(f'listen = {listen}: the page listens on IPv4 only (127.0.0.1 by default)')
    if listen not in LOOPBACK and not allow_remote:
        raise SystemExit(f'listen = {listen} would open the page to the network, in plain HTTP: its cookie, and the 12 '
                         f'words typed in it, would cross it in clear. Set PQSBW_ALLOW_REMOTE=1 (allow_remote = true) only '
                         f'if something else keeps it private: a container that publishes the port on 127.0.0.1 only, '
                         f'an SSH tunnel, or a proxy with TLS.')
    for _, d, *_ in wallets:
        os.makedirs(d, mode=0o700, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(url_file)), mode=0o700, exist_ok=True)
    old = [os.path.join(d, 'web-url.txt') for _, d, *_ in wallets]      # up to 0.4 each network had its own page
    site = Site([App(d, n, node, default, jobs) for n, d, node, default in wallets], port, hosts=hosts, lang=lang,
                url_file=url_file)
    httpd = Server((listen, port), type('Handler', (Handler,), {'site': site}))
    httpd.site = site
    site.port = httpd.server_address[1]
    site.new_url()                          # a new token at every start: sessions are in memory, and end with it
    for path in old:
        if os.path.abspath(path) != os.path.abspath(url_file) and os.path.exists(path):
            os.remove(path)
    return site, httpd


def serve(wallets, port, url_file, listen='127.0.0.1', hosts=None, lang='en', allow_remote=False, jobs=None):
    """The page, until it is stopped (start says what each argument is)."""
    site, httpd = start(wallets, port, url_file, listen, hosts, lang, allow_remote, jobs)
    nets = ', '.join(f'{a.network} ({"a wallet" if a.exists() else "no wallet yet"})' for a in site.apps.values())
    print(f'listening on {listen}:{port} for {nets}; the address with its token is in {url_file} (each one works once)',
          flush=True)

    def stop(*_):
        stop_signing(site)
        raise SystemExit(0)                 # a clean stop, for systemd too
    if os.name == 'posix':
        for name in ('SIGTERM', 'SIGHUP'):
            signal.signal(getattr(signal, name), stop)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        stop_signing(site)
