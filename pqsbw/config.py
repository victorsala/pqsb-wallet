"""Where the wallet keeps its files, which node it reads and how its page is served.

Each setting comes from the first of: an environment variable; the file named by PQSBW_CONFIG, or else
~/.config/pqsbw/config.toml if there is one; a default for a machine that runs its own node with tools/regtest.sh or
tools/signet.sh (regtest) or reads signet from mempool.space's Esplora server (signet). In the file, the settings of one network go in a table of its name:

    data = "/srv/pqsbw"                       # PQSBW_DATA: each network's wallet in a folder of its name
    networks = ["signet", "regtest"]          # PQSBW_NETWORKS, comma separated: the networks the page offers
    lang = "en"                               # PQSBW_LANG: en or ca, until the visitor picks one on the page
    listen = "127.0.0.1"                      # PQSBW_LISTEN: the address the page listens on
    pqsb = "/opt/PQSB/pqai-btc-everything/implementation-app"     # PQSB_APP: Espresso's PQSB code

    [signet]
    chain = "esplora"                         # PQSBW_CHAIN: where it reads the chain, esplora or bitcoind (pqsbw/chain.py)
    esplora = "https://mempool.space/signet/api"    # PQSBW_ESPLORA: the Esplora server (the default on signet)
    rpc = "http://127.0.0.1:38332"            # PQSBW_RPC, for chain = "bitcoind": your own node
    cookie = "/srv/signet/signet/.cookie"     # PQSBW_COOKIE; or rpc_user and rpc_password (PQSBW_RPC_USER, ..._PASSWORD)
    port = 8771                               # PQSBW_PORT
    hosts = ["127.0.0.1:8771", "localhost:8771"]    # PQSBW_HOSTS, comma separated: host:port as the browser writes it

The page offers the networks of `networks` (by default only the one of --network, or PQSBW_NETWORK), on one port, and
opens on the one of --network; port and hosts may also go at the top of the file. The environment applies to the
network the command runs on. A wallet's own folder can hold a config.json with its chain
settings (written by Preferences on the page, or by init --esplora / --rpc), which win over all of these for it.
"""
import os
import tomllib

NETWORKS = ('regtest', 'signet')             # this version runs on no network with coins of value
LANGS = ('en', 'ca')
RPC_PORT = {'regtest': 18443, 'signet': 38332}
PAGE_PORT = {'regtest': 8770, 'signet': 8771}
CHAINS = ('esplora', 'bitcoind')
DEFAULT_CHAIN = {'regtest': 'bitcoind', 'signet': 'esplora'}                 # regtest is a chain of this machine only
DEFAULT_ESPLORA = {'signet': 'https://mempool.space/signet/api'}
BACKUP_ESPLORA = {'signet': 'https://blockstream.info/signet/api'}     # asked when the default does not answer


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
            raise ConfigError(f'this version runs on {" and ".join(NETWORKS)} only, not {network}')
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
                raise ConfigError(f'networks names {n}: this version runs on {" and ".join(NETWORKS)} only')
        self.networks = [network] + [n for n in nets if n != network]     # where the page opens comes first
        self.lang = top('PQSBW_LANG', 'lang', 'en')
        if self.lang not in LANGS:
            raise ConfigError(f'lang is {self.lang}: it can be {" or ".join(LANGS)}')
        self.listen = top('PQSBW_LISTEN', 'listen', '127.0.0.1')
        self.chain = own('PQSBW_CHAIN', 'chain', DEFAULT_CHAIN[network])
        if self.chain not in CHAINS:
            raise ConfigError(f'chain is {self.chain}: it can be {" or ".join(CHAINS)}')
        self.esplora = own('PQSBW_ESPLORA', 'esplora', DEFAULT_ESPLORA.get(network))
        self.rpc = own('PQSBW_RPC', 'rpc', f'http://127.0.0.1:{RPC_PORT[network]}')
        self.rpc_user = own('PQSBW_RPC_USER', 'rpc_user', None)
        self.rpc_password = own('PQSBW_RPC_PASSWORD', 'rpc_password', None)
        cookie = own('PQSBW_COOKIE', 'cookie', None)
        if cookie is None and not self.rpc_user:     # the node of tools/<network>.sh, or else bitcoind's own folder
            mine = os.path.expanduser(f'~/{network}/{network}/.cookie')
            cookie = mine if os.path.exists(mine) else os.path.expanduser(f'~/.bitcoin/{network}/.cookie')
        self.cookie = os.path.expanduser(cookie) if cookie else None
        self.port = int(own('PQSBW_PORT', 'port', f.get('port') or PAGE_PORT[network]))
        hosts = env('PQSBW_HOSTS')
        hosts = (hosts.split(',') if hosts else net.get('hosts') or f.get('hosts') or
                 [f'127.0.0.1:{self.port}', f'localhost:{self.port}'])
        self.hosts = [h.strip() for h in hosts if h.strip()]
