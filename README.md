# pqsb-wallet

**A 100% post-quantum Bitcoin wallet, as an experiment.** Every address it gives is a SegWit vault from
[PQSB](https://github.com/EspressoSystems/PQSB) by Espresso Systems, and every coin comes in and goes out through
those vaults: not one ordinary address, not even for change. On regtest, signet and mainnet.

[Català](README.ca.md)

> **Not audited. Put in only what you can afford to lose.** Nobody has reviewed this code, nor PQSB's design and code
> it builds on, and the 12 words are kept in clear in a file on the machine that runs it. It runs on mainnet so that
> you can play with real bitcoin: small amounts only. Learn it on signet first, where the coins are free.

## What it does

- **Vaults from 12 words.** Thousands of PQSB locks (`p2wsh-tags`, level 80) come from one BIP39 phrase, by a
  derivation of its own (`pqsb-wallet/v1`, frozen with test vectors: [docs/DERIVATION.md](docs/DERIVATION.md)).
- **Read from the chain, with nothing to download.** Balances, history and the wallet's own spends are rebuilt from
  an Esplora server (mempool.space by default on signet) or from your own Bitcoin Core node. The words are all a
  restore needs.
- **One spend per vault.** A PQSB vault can be signed once: a spend pays one or more addresses, and the change goes to
  a new vault. The wallet records a spend before it shows it, and refuses to sign a vault twice.
- **Checked before it is kept.** Each spend goes through PQSB's script model, Bitcoin Core's consensus library and the
  relay rules before the wallet saves it.
- **A web page with no JavaScript**: totals, receive (with a QR code), send, every vault, a history grouped by day
  with filters and the running balance. Preferences picks the network (regtest, signet, mainnet), the language (English,
  Catalan) and the unit (sats, BTC), and logs out. And a command line.
- **PQSB's own tools** can take over any vault: `lock-json` writes it in their format.

Under the hood a vault is an ordinary P2WSH script of 2,686 bytes: no soft fork, and Bitcoin nodes relay and validate
its spends as they are today. PQSB's paper and code explain the construction and its security; at level 80 their
bound puts forging a spend at about 2^80 work. Signing one takes a search of tens to hundreds of millions of hashes:
from a fraction of a second to a few seconds on a recent 8-core CPU with the SHA extensions.

## Try it with Docker

```bash
git clone https://github.com/victorsala/pqsb-wallet.git && cd pqsb-wallet
docker compose -f docker/compose.yaml up -d --build
docker compose -f docker/compose.yaml exec wallet pqsbw-entrypoint url
```

The last command prints the page's address with its token: open it in a browser on the same machine. The token is
the key to the page, so keep it to yourself. The page listens on `127.0.0.1:8771` only.

It reads the chain from mempool.space's Esplora server, so it works at once, with nothing to download (see [Where it
reads the chain](#where-it-reads-the-chain)). Signet coins are free: ask a signet faucet for some and pay them to the
address the page gives you. To read from a signet node of your own in a container instead, add
`-f docker/compose.node.yaml` to each command (the node takes some hours and about 7 GB to sync).

Other commands: `docker compose -f docker/compose.yaml run --rm wallet test` runs the tests against a regtest node of
their own; `... exec wallet pqsbw-entrypoint scan` (or `receive`, `show N`, ...) runs the command line.

The image builds Espresso's PQSB at a fixed commit, with its CPU solver and verifier, and Bitcoin Core 32.1 checked
against its published hashes. It does not carry the PQSB files whose licence excludes them (see [NOTICE](NOTICE)).

## Mainnet

Mainnet is real bitcoin. Add it to the networks the page offers (`PQSBW_NETWORKS=signet,mainnet`); its pages carry a
band that says the wallet is not audited, and a mainnet wallet is made or imported only after ticking a box that says
so. The same 12 words give other vaults on each network.

- It reads the chain from Blockstream's Esplora server (`https://blockstream.info/api`), and from mempool.space's
  (`https://mempool.space/api`) when that one does not answer; or from your own node, which shows nothing to anyone.
- Receive says what spending that vault will cost at today's fee rate. A spend is about 1,200 vB (more than an ordinary
  one: the PQSB signature is long), so receive well above its fee, or it takes most of the coin.
- Send signs, then shows the transaction: send it from the page, through the chain server, or copy its hex to your own
  node. A vault is signed once, so pick the fee rate with care: it cannot be raised later.
- PQSB spends are ordinary standard transactions: nodes relay them and miners mine them as they are, with no special
  path to a miner.

## Where it reads the chain

Each network reads the chain from one source, picked in Preferences on the page (or in the configuration):

- **An Esplora server**, the default on signet and mainnet. On signet `https://mempool.space/signet/api`, and
  Blockstream's (`https://blockstream.info/signet/api`) when that one does not answer; on mainnet the other way
  round (see [Mainnet](#mainnet)). Or any other Esplora server, one you run
  yourself included (a self-hosted mempool or esplora). Nothing to download, but the server sees the addresses of your
  vaults and your IP address, and you trust it for what it says is on the chain. It cannot move your coins: the wallet
  signs on your machine.
- **Your own Bitcoin Core node**, with `blockfilterindex=1` (it can be pruned): nobody sees anything. Regtest has only
  this one, since its chain exists on your machine alone.

## Run it without Docker

You need Python 3.11 or later and a copy of [PQSB](https://github.com/EspressoSystems/PQSB) at commit `3580b12` with
its solver (`solver/build.sh`) and its verifier (`cargo build --release` in `verifier/`) built. Bitcoin Core only for
regtest, or to read from your own node. `qrcode` (`pip install qrcode` or `python3-qrcode`) is optional and draws the
QR codes.

```bash
export PQSB_APP=/path/to/PQSB/pqai-btc-everything/implementation-app
python3 -m pqsbw --network signet serve    # reads mempool.space; prints where the URL with its token is written
```

`tools/signet.sh start` runs a pruned signet node of your own in `~/signet`, and `tools/regtest.sh start` a regtest
one (with a faucet: `python3 -m pqsbw dev fund ADDRESS SATS`).

### Configuration

Each setting comes from an environment variable, else from `~/.config/pqsbw/config.toml` (or the file `PQSBW_CONFIG`
names), else a default. The full list is at the top of [pqsbw/config.py](pqsbw/config.py).

| variable | default | |
|---|---|---|
| `PQSBW_NETWORK` | `regtest` | `regtest`, `signet` or `mainnet`: the network of the commands, and the one the page opens on |
| `PQSBW_NETWORKS` | the one of `PQSBW_NETWORK` | the networks the page offers, comma separated, each with its own wallet |
| `PQSBW_CHAIN` | `esplora` on signet and mainnet, `bitcoind` on regtest | where it reads the chain |
| `PQSBW_ESPLORA` | `https://mempool.space/signet/api` on signet, `https://blockstream.info/api` on mainnet | the Esplora server |
| `PQSBW_DATA` | `~/.local/share/pqsbw` | each network's wallet in a folder of its name |
| `PQSBW_RPC`, `PQSBW_COOKIE` | `127.0.0.1` on the network's port; `~/<network>/<network>/.cookie`, else `~/.bitcoin/<network>/.cookie` | your node, for `bitcoind`; or `PQSBW_RPC_USER` and `PQSBW_RPC_PASSWORD` |
| `PQSBW_PORT` | 8770 regtest, 8771 signet, 8772 mainnet (the network the page opens on) | the page's port |
| `PQSBW_LISTEN` | `127.0.0.1` | the address the page listens on |
| `PQSBW_HOSTS` | `127.0.0.1:<port>,localhost:<port>` | the host:port the browser writes; others are refused |
| `PQSBW_LANG` | `en` | `en` or `ca`, until the visitor picks one in Preferences |
| `PQSB_APP` | `~/src/PQSB/pqai-btc-everything/implementation-app` | Espresso's code |

The environment applies to every network the page offers; settings for one network go in its table of the file.
What Preferences picks for a network is kept in its wallet folder (`config.json`) and wins over all of these.

The page has no TLS: keep it on localhost or behind a tunnel, never open on a network.

### Command line

`python3 -m pqsbw [--network signet] COMMAND`:

| command | what it does |
|---|---|
| `init` / `init --restore` | new words, or yours, read without echo |
| `scan` | every vault, its status and the totals |
| `receive [--new]` | an address to be paid at |
| `show N` | the movements of vault N |
| `send N ADDRESS SATS [ADDRESS SATS ...]` | sign the one spend of vault N (it asks first); `all` for SATS takes what is left |
| `hex N` | the signed spend as hex, to send from your own node |
| `broadcast N` | send it |
| `lock-json N FILE` | the vault as PQSB's `lock.json` (mode 600, never printed) |
| `serve` | the web page |
| `dev fund\|mine\|address` | regtest helpers |

## The statuses of a vault

| status | meaning |
|---|---|
| Waiting | address given, no payment yet |
| Incoming | a payment in the mempool |
| Protected | one confirmed payment: it can be spent, once |
| Signed | its spend is signed and not sent |
| Outgoing | its spend is in the mempool |
| Spent | its spend is confirmed |
| Paid twice | more than one payment: this version does not spend it |
| Exposed | paid after its spend was signed: its openings are already public |
| Spent elsewhere | spent, after the words were imported, by a transaction this copy did not sign: another copy of the wallet, or someone else who has the words |
| ALERT | spent by a transaction other than the one this wallet signed |

## What it keeps on disk

In `$PQSBW_DATA/<network>/` (mode 700, every file 600): `seed.json` (the words, **in clear**), `state.json` (how many
addresses were given) and `vaults/N.json` (the signed spend of vault N, written before it is shown). In `$PQSBW_DATA/`
itself, `web-url.txt`: the page's address with its token. With the words alone the coins and the history come back; `vaults/*.json` only
matters for a spend signed and not yet sent.

## Limits

- Not audited, on mainnet too. Before more than small amounts: the words out of plain files, a review of the
  derivation and of the wallet, and spending vaults that were paid twice.
- One coin per vault, and one spend per vault: PQSB's design, not a shortcut.
- A fee of at least 1 sat/vB: a vault cannot be signed again with a higher fee.
- The derivation is this project's own. Other wallets do not see these vaults.

## Development

[AGENTS.md](AGENTS.md) is the guide for anyone changing the code, people or AI agents: the layout, the conventions,
the invariants and how to run the tests. Feedback and issues are welcome.

## Credits and license

Built on [PQSB](https://github.com/EspressoSystems/PQSB) by Espresso Systems (MIT); Espresso Systems has not reviewed
or endorsed this wallet. See [NOTICE](NOTICE). This code is under the MIT license ([LICENSE](LICENSE)).
