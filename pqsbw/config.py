"""Where the wallet keeps the few files it has (no wallet among them), which node it reads and how its page is served.

Each setting comes from the first of: an environment variable; the file named by PQSBW_CONFIG, or else
~/.config/pqsbw/config.toml if there is one; a default for a machine that runs its own node with tools/regtest.sh
(regtest), or reads the chain from a public Esplora server (Blockstream's, and mempool.space's when it does not answer). In the
file, the settings of one network go in a table of its name:

    data = "/srv/pqsbw"                       # PQSBW_DATA: a folder for each network, of its name (no wallet in it)
    networks = ["signet", "mainnet"]          # PQSBW_NETWORKS, comma separated: the networks the page offers
    lang = "en"                               # PQSBW_LANG: en or ca, until the visitor picks one on the page
    listen = "127.0.0.1"                      # PQSBW_LISTEN: the address the page listens on
    allow_remote = false                      # PQSBW_ALLOW_REMOTE: true to listen elsewhere (see web.serve)
    pqsb = "/opt/PQSB/pqai-btc-everything/implementation-app"     # PQSB_APP: Espresso's PQSB code
    jobs = "/run/pqsbw-jobs"                  # PQSBW_JOBS: a folder in memory (a tmpfs), of this user only, for the
                                              # solver's job files, which hold a vault's secrets while it signs; by
                                              # default jobs/ in the network's folder. Each signing gets its own in it

    [signet]
    chain = "esplora"                         # PQSBW_CHAIN: where it reads the chain, esplora or bitcoind (pqsbw/chain.py)
    esplora = "https://blockstream.info/signet/api" # PQSBW_ESPLORA: the Esplora server (the default on signet)
    esplora_mine = false                      # PQSBW_ESPLORA_MINE: true for a server of your own, which the wallet
                                              # believes alone; else the default servers are asked too before it signs
    rpc = "http://127.0.0.1:38332"            # PQSBW_RPC, for chain = "bitcoind": your own node
    cookie = "/srv/signet/signet/.cookie"     # PQSBW_COOKIE; or rpc_user and rpc_password (PQSBW_RPC_USER, ..._PASSWORD)
    port = 8771                               # PQSBW_PORT
    hosts = ["pqsbw.localhost:8771"]          # PQSBW_HOSTS, comma separated: host:port as the browser writes it

The page offers the networks of `networks` (by default only the one of --network, or PQSBW_NETWORK), on one port, and
opens on the one of --network; port and hosts may also go at the top of the file. The environment applies to the
network the command runs on. A network's folder can hold a config.json with its chain settings (written by
Preferences on the page), which win over all of these for that network.
"""
import os
import tomllib

NETWORKS = ('regtest', 'signet', 'mainnet')  # mainnet: real bitcoin, with a wallet nobody has audited (see the README)
TEST_NETWORKS = ('regtest', 'signet')       # coins of no value
QSB2_NETWORK = {'mainnet': 'main'}           # what PQSB's code (and Bitcoin Core) call it
LANGS = ('en', 'ca')
RPC_PORT = {'regtest': 18443, 'signet': 38332, 'mainnet': 8332}
PAGE_PORT = {'regtest': 8770, 'signet': 8771, 'mainnet': 8772}
CHAINS = ('esplora', 'bitcoind')
DEFAULT_CHAIN = {'regtest': 'bitcoind', 'signet': 'esplora', 'mainnet': 'esplora'}   # regtest is of this machine only
# Blockstream's first, as Felt does: mempool.space turns away a wallet that asks about many addresses at once
DEFAULT_ESPLORA = {'signet': 'https://blockstream.info/signet/api', 'mainnet': 'https://blockstream.info/api'}
BACKUP_ESPLORA = {    # asked, in this order, when the default does not answer; and all of them before signing
    'signet': ('https://mempool.space/signet/api', 'https://mempool.emzy.de/signet/api'),
    'mainnet': ('https://mempool.space/api', 'https://mempool.emzy.de/api')}


def qsb2_network(network):
    """The network's name for PQSB's code: main for mainnet, the same name for the others."""
    return QSB2_NETWORK.get(network, network)


class ConfigError(Exception):
    pass


def config_file():
    named = os.environ.get('PQSBW_CONFIG')
    path = named or os.path.join(os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'), 'pqsbw',
                                 'config.toml')
    try:
        with open(path, 'rb') as f:
            return tomllib.load(f)
    except FileNotFoundError:
        if named:
            raise ConfigError(f'PQSBW_CONFIG names {path}, which is not there') from None
        return {}
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f'{path}: {e}') from None


def pqsb_app():
    """Espresso's implementation-app folder, the one with qsb2/, solver/ and verifier/."""
    return os.path.expanduser(os.environ.get('PQSB_APP') or config_file().get('pqsb') or
                              '~/src/PQSB/pqai-btc-everything/implementation-app')


class Config:
    def __init__(self, network):
        if network not in NETWORKS:
            raise ConfigError(f'this version runs on {", ".join(NETWORKS)} only, not {network}')
        self.network = network
        f = config_file()
        net = f.get(network, {})
        env = os.environ.get

        def top(var, key, default):
            return env(var) or f.get(key) or default

        def own(var, key, default):
            return env(var) or net.get(key) or default

        data = top('PQSBW_DATA', 'data', os.path.join(env('XDG_DATA_HOME') or os.path.expanduser('~/.local/share'),
                                                      'pqsbw'))
        self.data = os.path.expanduser(data)
        self.datadir = os.path.join(self.data, network)
        nets = env('PQSBW_NETWORKS')
        nets = [n.strip() for n in nets.split(',') if n.strip()] if nets else f.get('networks') or [network]
        for n in nets:
            if n not in NETWORKS:
                raise ConfigError(f'networks names {n}: this version runs on {", ".join(NETWORKS)} only')
        self.networks = [network] + [n for n in nets if n != network]     # where the page opens comes first
        self.lang = top('PQSBW_LANG', 'lang', 'en')
        if self.lang not in LANGS:
            raise ConfigError(f'lang is {self.lang}: it can be {" or ".join(LANGS)}')
        self.listen = top('PQSBW_LISTEN', 'listen', '127.0.0.1')
        self.allow_remote = str(top('PQSBW_ALLOW_REMOTE', 'allow_remote', False)).lower() in ('true', '1', 'yes')
        jobs = top('PQSBW_JOBS', 'jobs', None)
        self.jobs = os.path.expanduser(jobs) if jobs else None
        self.chain = own('PQSBW_CHAIN', 'chain', DEFAULT_CHAIN[network])
        if self.chain not in CHAINS:
            raise ConfigError(f'chain is {self.chain}: it can be {" or ".join(CHAINS)}')
        self.esplora = own('PQSBW_ESPLORA', 'esplora', DEFAULT_ESPLORA.get(network))
        self.esplora_mine = str(own('PQSBW_ESPLORA_MINE', 'esplora_mine', False)).lower() in ('true', '1', 'yes')
        self.rpc = own('PQSBW_RPC', 'rpc', f'http://127.0.0.1:{RPC_PORT[network]}')
        self.rpc_user = own('PQSBW_RPC_USER', 'rpc_user', None)
        self.rpc_password = own('PQSBW_RPC_PASSWORD', 'rpc_password', None)
        cookie = own('PQSBW_COOKIE', 'cookie', None)
        if cookie is None and not self.rpc_user:     # the node of tools/<network>.sh, or else bitcoind's own folder
            mine = os.path.expanduser(f'~/{network}/{network}/.cookie')
            sub = '' if network == 'mainnet' else f'{network}/'      # mainnet's cookie is at the top of the folder
            cookie = mine if os.path.exists(mine) else os.path.expanduser(f'~/.bitcoin/{sub}.cookie')
        self.cookie = os.path.expanduser(cookie) if cookie else None
        self.port = int(own('PQSBW_PORT', 'port', f.get('port') or PAGE_PORT[network]))
        hosts = env('PQSBW_HOSTS')
        hosts = (hosts.split(',') if hosts else net.get('hosts') or f.get('hosts') or [f'pqsbw.localhost:{self.port}'])
        self.hosts = [h.strip() for h in hosts if h.strip()]
