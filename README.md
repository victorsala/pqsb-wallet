# pqsb-wallet

**A 100% post-quantum Bitcoin wallet, as an experiment.** Every address it gives is a SegWit vault from
[PQSB](https://github.com/EspressoSystems/PQSB) by Espresso Systems, and every coin comes in and goes out through
those vaults: not one ordinary address, not even for change. Regtest and signet only.

[Català](README.ca.md)

> **Experimental.** Nobody has reviewed this code. It refuses mainnet, keeps the 12 words in clear in a file, and is
> meant for learning and for feedback. Do not put coins of value behind it.

## What it does

- **Vaults from 12 words.** Thousands of PQSB locks (`p2wsh-tags`, level 80) come from one BIP39 phrase, by a
  derivation of its own (`pqsb-wallet/v1`, frozen with test vectors: [docs/DERIVATION.md](docs/DERIVATION.md)).
- **Read from the chain.** Balances, history and the wallet's own spends are rebuilt from a Bitcoin Core node with
  block filters. The words are all a restore needs.
- **One spend per vault.** A PQSB vault can be signed once: a spend pays one or more addresses, and the change goes to
  a new vault. The wallet records a spend before it shows it, and refuses to sign a vault twice.
- **Checked before it is kept.** Each spend goes through PQSB's script model, Bitcoin Core's consensus library and the
  relay rules before the wallet saves it.
- **A web page with no JavaScript**: totals, receive (with a QR code), send, every vault, a history grouped by day
  with filters and the running balance. Preferences picks the network (regtest, signet), the language (English,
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

The compose file runs two containers from one image: a pruned signet node (about 7 GB once synced, which takes some
hours; the page says so meanwhile) and the wallet. Signet coins are free: ask a signet faucet for some and pay them to
the address the page gives you.

Other commands: `docker compose -f docker/compose.yaml run --rm wallet test` runs the tests against a regtest node of
their own; `... exec wallet pqsbw-entrypoint scan` (or `receive`, `show N`, ...) runs the command line.

The image builds Espresso's PQSB at a fixed commit, with its CPU solver and verifier, and Bitcoin Core 32.1 checked
against its published hashes. It does not carry the PQSB files whose licence excludes them (see [NOTICE](NOTICE)).

## Run it without Docker

You need Python 3.11 or later, Bitcoin Core with `blockfilterindex=1`, and a copy of
[PQSB](https://github.com/EspressoSystems/PQSB) at commit `3580b12` with its solver (`solver/build.sh`) and its
verifier (`cargo build --release` in `verifier/`) built. `qrcode` (`pip install qrcode` or `python3-qrcode`) is
optional and draws the QR codes.

```bash
export PQSB_APP=/path/to/PQSB/pqai-btc-everything/implementation-app
tools/signet.sh start                      # a pruned signet node in ~/signet, or use your own (see below)
python3 -m pqsbw --network signet serve    # prints where the URL with its token is written
```

### Configuration

Each setting comes from an environment variable, else from `~/.config/pqsbw/config.toml` (or the file `PQSBW_CONFIG`
names), else a default. The full list is at the top of [pqsbw/config.py](pqsbw/config.py).

| variable | default | |
|---|---|---|
| `PQSBW_NETWORK` | `regtest` | `regtest` or `signet`: the network of the commands, and the one the page opens on |
| `PQSBW_NETWORKS` | the one of `PQSBW_NETWORK` | the networks the page offers, comma separated, each with its own node |
| `PQSBW_DATA` | `~/.local/share/pqsbw` | each network's wallet in a folder of its name |
| `PQSBW_RPC`, `PQSBW_COOKIE` | `127.0.0.1` on the network's port; `~/<network>/<network>/.cookie`, else `~/.bitcoin/<network>/.cookie` | the node; or `PQSBW_RPC_USER` and `PQSBW_RPC_PASSWORD` |
| `PQSBW_PORT` | 8770 regtest, 8771 signet (the network the page opens on) | the page's port |
| `PQSBW_LISTEN` | `127.0.0.1` | the address the page listens on |
| `PQSBW_HOSTS` | `127.0.0.1:<port>,localhost:<port>` | the host:port the browser writes; others are refused |
| `PQSBW_LANG` | `en` | `en` or `ca`, until the visitor picks one in Preferences |
| `PQSB_APP` | `~/src/PQSB/pqai-btc-everything/implementation-app` | Espresso's code |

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

- Regtest and signet only. Before coins of value: the words out of plain files, a review of the derivation and of
  the wallet, and spending vaults that were paid twice.
- One coin per vault, and one spend per vault: PQSB's design, not a shortcut.
- A fee of at least 1 sat/vB: a vault cannot be signed again with a higher fee.
- The derivation is this project's own. Other wallets do not see these vaults.

## Development

[AGENTS.md](AGENTS.md) is the guide for anyone changing the code, people or AI agents: the layout, the conventions,
the invariants and how to run the tests. Feedback and issues are welcome.

## Credits and license

Built on [PQSB](https://github.com/EspressoSystems/PQSB) by Espresso Systems (MIT); Espresso Systems has not reviewed
or endorsed this wallet. See [NOTICE](NOTICE). This code is under the MIT license ([LICENSE](LICENSE)).
