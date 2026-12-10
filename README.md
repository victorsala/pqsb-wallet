# pqsb-wallet

**A simple, post-quantum protected Bitcoin wallet—usable today.** 

[![mempool.space showing a mainnet SegWit PQSB spend with the Post-Quantum label](docs/img/mempool-post-quantum.png)](https://mempool.space/tx/0dd1440905edbc2ad4feadb31aba6fef6d4d218124bcbded6f284192efff8c25)

*A SegWit PQSB spend with two outputs on mainnet, labelled Post-Quantum by mempool.space.*

Every sat comes into a SegWit vault from [PQSB](https://github.com/EspressoSystems/PQSB) (Practical Quantum Safe Bitcoin) by Espresso Systems, rests there and leaves from it, and the change goes to a new vault. Not a single ordinary address.

Because it uses SegWit PQSB (`p2wsh-tags`, level 80), its spends fit the standard P2WSH relay limits: no soft fork is needed, and Bitcoin nodes relay and validate them today, on regtest, signet and mainnet.

[Català](README.ca.md)

> **Experimental & not audited. Put in only what you can afford to lose.** Nobody has reviewed this code—nor the PQSB design and implementation it builds on. The 12 words are not stored: you type them to open the wallet, and the page holds them in memory while it is open, so the machine running it and the browser you type them in must be ones you trust. Mainnet is enabled so you can test with real bitcoin (small amounts only). Try it on signet first, where coins are free.

## Screenshots

A wallet on signet.

![The home page, Receive and Send of a wallet on signet](docs/img/screens-1-en.png)

*The home page with the balance, Receive with the address of an empty vault, and Send, which starts by picking the vault to spend.*

![The vaults, the history and a vault whose spend is in the mempool](docs/img/screens-2-en.png)

*The vaults and their status, the history with the change of each spend, and a vault whose spend is in the mempool.*

## What it does

- **Familiar 12-word backup.** One standard BIP39 phrase deterministically generates thousands of post-quantum vaults through a frozen, test-vectored derivation (`pqsb-wallet/v1`, see [docs/DERIVATION.md](docs/DERIVATION.md)). The derivation is this project's own: other wallets will not find these vaults.
- **No wallet on the server.** Nothing of a wallet is stored anywhere. You type the 12 words to open it, any 12 words, and three of them to sign a spend. One wallet a browser: it lives in memory while your browser uses it, and is forgotten when you close it (or pick another network), after 30 minutes unused, and after five wrong tries of the three words. Nobody can lock you out: there is no place to take.
- **Rebuilt from the words, nothing to download.** Balances, history and past spends are read from the chain each time it opens, through an Esplora server (by default mempool.space on signet, Blockstream on mainnet) or your own Bitcoin Core node. Your 12 words are all you need.
- **One spend per vault, enforced.** A PQSB vault can be signed only once: a second signature would reveal more of its secrets. A spend pays your recipients and sends the change to a fresh vault. While the wallet is open it keeps every spend before showing it, and refuses to sign any vault twice; a vault spent on the chain is never signed again. A spend signed and never sent is forgotten with the wallet: if it never reaches the chain, the vault is signed again.
- **Verified before broadcast.** Every transaction is checked against PQSB's script model, Bitcoin Core's consensus library and the P2WSH relay rules before the wallet even keeps it. Before signing, every chain server it uses must agree that the coin is there, confirmed and unspent.
- **Zero-JavaScript web UI & CLI.** Balances, receive with a QR code, send, every vault in detail, and a daily history with filters and the running balance. Switch networks (`regtest`, `signet`, `mainnet`), languages (English, Catalan), units (`sats`, `BTC`) and the chain server—or run everything from the command line.
- **No lock-in.** Export any vault with `lock-json` and take it over with PQSB's own tools.

## How it works today

Most post-quantum proposals for Bitcoin need protocol changes that are years away. `pqsb-wallet` uses **SegWit PQSB**, which builds each vault as a standard 2,686-byte P2WSH script that fits today's relay limits: no consensus change needed. PQSB's paper and code explain the construction and why it is quantum safe.

At level 80, PQSB's analysis puts forging a spend at about 2^80 classical work, while signing takes about 2^27.5 expected tries (some 185 million): a few seconds on a recent laptop or on four x86 cores with the SHA extensions, by Espresso's figures. Spends of earlier SegWit PQSB locks have been mined on mainnet; spends of this wallet's lock, the one with tags, have been mined on signet, whose relay rules are the same.

## Try it with Docker

Five steps, about five minutes. You end up with the wallet's page on your own machine, on signet, where coins are
free.

### What you need

- A machine with **Docker** and its Compose plugin (Linux, macOS or Windows with Docker Desktop; x86-64 or ARM).
  `docker compose version` must answer.
- **git**, and a browser **on that same machine**.
- About 2 GB of disk for the build (the image itself is some 260 MB), and the internet.

### 1. Get the code

```bash
git clone https://github.com/victorsala/pqsb-wallet.git
cd pqsb-wallet
```

Every command below is run from this folder.

### 2. Build it and start it

```bash
docker compose -f docker/compose.yaml up -d --build
```

The first time it takes a few minutes: it compiles Espresso's PQSB and downloads Bitcoin Core. It ends with
`Container pqsb-wallet-wallet-1 Started`.

### 3. Check the install

```bash
docker compose -f docker/compose.yaml exec wallet pqsbw-entrypoint doctor
```

Five lines must start with `ok`: `qsb2`, `solver`, `verifier`, `job files` and `chain`. A line that starts with
`BAD` says what is missing (see [If something goes wrong](#if-something-goes-wrong)).

### 4. Open the page

Open **<http://pqsbw.localhost:8771>** in a browser on the same machine. There is no key to come in: the first page
asks for 12 words or makes new ones.

> [!IMPORTANT]
> **Use a private window with no extensions.** An extension that can read pages (a translator, a password manager,
> an AI assistant) could read the 12 words you type. A private window usually runs without them, and keeps no
> cookie or history once closed. Best of all, a browser you use for nothing else.

### 5. Make a wallet and receive

1. **Create a new wallet.** Write the 12 words down by hand, and the fingerprint next to them. Nothing is stored:
   lose the words and the coins are gone.
2. **Receive** shows an address. Ask a signet faucet for coins and pay them to it.
3. After one confirmation (about ten minutes) the coins can be spent with **Send**.

Opening a wallet takes some ten seconds: it is read from the chain each time.

### Day to day

| To | Run |
|---|---|
| stop it | `docker compose -f docker/compose.yaml down` |
| start it again | `docker compose -f docker/compose.yaml up -d` |
| update it | `git pull`, then `docker compose -f docker/compose.yaml up -d --build` |
| see its log | `docker compose -f docker/compose.yaml logs wallet` |
| remove everything | `docker compose -f docker/compose.yaml down -v --rmi local` |

Stopping or removing it loses no coins: no wallet is kept in the container, only your 12 words open it.

### If something goes wrong

- **`port is already allocated` when it starts.** Something else uses port 8771. Start it on another one, and open
  the page there (`http://pqsbw.localhost:8781`):

  ```bash
  PQSBW_PORT=8781 docker compose -f docker/compose.yaml up -d
  ```

- **`permission denied` on the Docker socket (Linux).** Your user is not in the `docker` group:
  `sudo usermod -aG docker $USER`, then log out and in again.
- **`docker: 'compose' is not a docker command`.** The Compose plugin is missing: install `docker-compose-plugin`
  (or Docker Desktop).
- **The build stops while downloading.** It needs the internet (Debian, GitHub, bitcoincore.org). Run step 2 again:
  it goes on from where it stopped.
- **`doctor` says `BAD  chain`.** The container cannot reach any chain server. Wait a few seconds after starting it
  and run `doctor` again; if it stays, the container has no internet or no DNS.
- **The browser cannot find `pqsbw.localhost`.** Firefox, Chrome and Brave know the name; Safari only from macOS 26.
  Elsewhere, add the line `127.0.0.1 pqsbw.localhost` to `/etc/hosts`.
- **The page says `wrong host`.** It only answers under its own name, `pqsbw.localhost`, so that its cookie does
  not go to the other services you open as `127.0.0.1` or `localhost`. Use the address of step 4.
- **The page does not load at all.** `docker compose -f docker/compose.yaml ps` must show the container `running`;
  if it does not, its log says why.
- **You want it from another machine.** The page listens on `127.0.0.1` only, on purpose: it is plain HTTP, and the
  12 words typed in it would cross the network in clear. From another machine, open an SSH tunnel and use the same
  address there: `ssh -L 8771:127.0.0.1:8771 you@that-machine`.
- **A chain server is down.** Nothing to do: there are three, each gets 2 seconds, and the next one is asked.
- **You want the page in Catalan.** Pick it in Preferences, at the top of the page; or start it with
  `PQSBW_LANG=ca docker compose -f docker/compose.yaml up -d`.

### More

- **Mainnet** is offered in Preferences, with real bitcoin: read [Mainnet](#mainnet) first.
- **A signet node of your own**, in a container too, so that no server sees your addresses: add
  `-f docker/compose.node.yaml` after `-f docker/compose.yaml` in each command. The node takes some hours and about
  7 GB to catch up.
- **The command line:** `docker compose -f docker/compose.yaml exec wallet pqsbw-entrypoint scan` (or `receive`,
  `show N`, `send ...`).
- **The tests**, against a regtest node of their own: `docker compose -f docker/compose.yaml run --rm wallet test`.
- **What the image holds:** Espresso's PQSB at a fixed commit, with its CPU solver and verifier, and Bitcoin Core
  32.1 checked against its published hashes. It does not carry the PQSB files whose licence excludes them (see
  [NOTICE](NOTICE)). Where the chain is read from: [Where it reads the chain](#where-it-reads-the-chain).

## Mainnet

Mainnet is real bitcoin. Add it to the networks the page offers (`PQSBW_NETWORKS=signet,mainnet`); its pages carry a
band that says the wallet is not audited, and a mainnet wallet is made or opened only after ticking a box that says
so. The same 12 words give other vaults on each network.

- It reads the chain from Blockstream's Esplora server (`https://blockstream.info/api`), and from mempool.space's
  (`https://mempool.space/api`) when that one does not answer; or from your own node, which shows nothing to anyone.
- Receive says what spending that vault will cost at today's fee rate. A spend is about 1,220 vB (more than an ordinary
  one: the PQSB signature is long), so receive well above its fee, or it takes most of the coin.
- "Sign and send" signs the summary you checked and sends it at once, through the chain server. "Only sign" keeps it
  while the wallet is open, to send later from the page or by copying its hex to your own node. A vault is signed once, so pick the fee rate with care: it cannot be raised later. A fee above a quarter of
  what leaves the wallet, ten times the server's estimate or 100 sat/vB takes a tick in a box first. Change goes to
  the fee only when it could never pay for its own spend, not even at 1 sat/vB (about 1,200 sats); more goes to a
  new vault, which can wait for lower fees.
- PQSB spends are ordinary standard transactions: nodes relay them and miners mine them as they are, with no special
  path to a miner.

## Where it reads the chain

Each network reads the chain from one source, picked in Preferences on the page (or in the configuration):

- **An Esplora server**, the default on signet and mainnet. Blockstream's (`https://blockstream.info/signet/api` on
  signet), then mempool.space's and mempool.emzy.de's when that one does not answer (see [Mainnet](#mainnet)). Or any other Esplora server, one you run
  yourself included (a self-hosted mempool or esplora). Nothing to download, but the server sees the addresses of your
  vaults and your IP address, and you trust it for what it says is on the chain. It cannot move your coins: the wallet
  signs on your machine. Nor can it make a vault spend its one signature on a coin that is not there: before signing,
  every server that answers must show the coin confirmed, unspent and the only one paid to the vault (one that is
  down is left out, as long as one answers). With the default source those are its three servers; with a server you chose, the network's default servers are asked about the coin
  too, unless you mark the server as your own in Preferences. A past spend is taken in only if its signature passes
  the vault's script.
- **Your own Bitcoin Core node**, with `blockfilterindex=1` (it can be pruned): nobody sees anything. Regtest has only
  this one, since its chain exists on your machine alone.

## Run it without Docker

You need Python 3.11 or later and a copy of [PQSB](https://github.com/EspressoSystems/PQSB) at commit `3580b12` with
its solver (`solver/build.sh`) and its verifier (`cargo build --release` in `verifier/`) built. Bitcoin Core only for
regtest, or to read from your own node. `qrcode` (`pip install qrcode` or `python3-qrcode`) is optional and draws the
QR codes.

```bash
export PQSB_APP=/path/to/PQSB/pqai-btc-everything/implementation-app
python3 -m pqsbw --network signet serve    # reads Blockstream's server; then open http://pqsbw.localhost:8771
```

`python3 -m pqsbw --network signet doctor` says whether the machine has what the wallet needs: PQSB at that commit
(the wallet refuses to run on changed `qsb2` files, listed in `pqsbw/qsb2.sha256`; `PQSBW_QSB2_ANY=1` to try another
commit), its solver and verifier, a folder in memory, and a chain server that answers.

`tools/signet.sh start` runs a pruned signet node of your own in `~/signet`, and `tools/regtest.sh start` a regtest
one (with a faucet: `python3 -m pqsbw dev fund ADDRESS SATS`).

### Configuration

Each setting comes from an environment variable, else from `~/.config/pqsbw/config.toml` (or the file `PQSBW_CONFIG`
names), else a default. The full list is at the top of [pqsbw/config.py](pqsbw/config.py).

| variable | default | |
|---|---|---|
| `PQSBW_NETWORK` | `regtest` | `regtest`, `signet` or `mainnet`: the network of the commands, and the one the page opens on |
| `PQSBW_NETWORKS` | the one of `PQSBW_NETWORK` | the networks the page offers, comma separated |
| `PQSBW_CHAIN` | `esplora` on signet and mainnet, `bitcoind` on regtest | where it reads the chain |
| `PQSBW_ESPLORA` | `https://blockstream.info/signet/api` on signet, `https://blockstream.info/api` on mainnet | the Esplora server |
| `PQSBW_ESPLORA_MINE` | `false` | `true` for an Esplora server of your own, believed alone; otherwise the default servers are asked too before signing |
| `PQSBW_DATA` | `~/.local/share/pqsbw` | a folder for each network, of its name: no wallet in it (see [What it keeps on disk](#what-it-keeps-on-disk)) |
| `PQSBW_JOBS` | a folder in memory it finds itself (`$XDG_RUNTIME_DIR` or `/dev/shm`); only if there is none, `jobs/` in the network's folder, with a warning | a folder in memory (a tmpfs, such as one under `/run`) for the solver's job files, which hold a vault's secrets while it signs, so that they never touch a disk |
| `PQSBW_RPC`, `PQSBW_COOKIE` | `127.0.0.1` on the network's port; `~/<network>/<network>/.cookie`, else `~/.bitcoin/<network>/.cookie` | your node, for `bitcoind`; or `PQSBW_RPC_USER` and `PQSBW_RPC_PASSWORD` |
| `PQSBW_PORT` | 8770 regtest, 8771 signet, 8772 mainnet (the network the page opens on) | the page's port |
| `PQSBW_LISTEN` | `127.0.0.1` | the address the page listens on |
| `PQSBW_ALLOW_REMOTE` | `false` | `true` to let `PQSBW_LISTEN` be other than this machine: the page is plain HTTP, so only with something else keeping it private (the Docker image sets it, and its compose file publishes the port on 127.0.0.1 only) |
| `PQSBW_HOSTS` | `pqsbw.localhost:<port>` | the host:port the browser writes; others are refused. The first goes in the address. `127.0.0.1:<port>` works in every browser, but the page's cookie then also goes to every other service on 127.0.0.1 |
| `PQSBW_LANG` | `en` | `en` or `ca`, until the visitor picks one in Preferences |
| `PQSB_APP` | `~/src/PQSB/pqai-btc-everything/implementation-app` | Espresso's code |

The environment applies to every network the page offers; settings for one network go in its table of the file.
The chain server Preferences picks for a network is kept in its folder (`config.json`) and wins over all of these.
It is the server's, for every wallet of that network: whoever can open the page can change it.

The page has no TLS: keep it on localhost or behind a tunnel, never open on a network.

### Command line

`python3 -m pqsbw [--network signet] COMMAND`:

| command | what it does |
|---|---|
| `new` | new 12 words, and the block their wallet starts at; nothing is kept |
| (every command that needs a vault) | asks for the 12 words, without echo, or reads them as a line from a pipe, and reads the wallet from the chain; `--birth BLOCK` (the one `new` gave) reads it faster |
| `scan [--deep]` | every vault, its status and the totals; `--deep` looks 100 vaults past the last one used |
| `receive [--count N]` | an address to be paid at: the first vault that never got anything; N of them, each a new one |
| `show N` | the movements of vault N |
| `send N ADDRESS SATS [ADDRESS SATS ...]` | sign the one spend of vault N and send it (it asks first, twice for a high fee, or `--high-fee-ok`); `all` for SATS takes what is left; `--no-send` prints its hex instead, to send from your own node |
| `lock-json N FILE` | the vault as PQSB's `lock.json` (mode 600, never printed) |
| `serve` | the web page |
| `dev fund\|mine\|address` | regtest helpers |

From a script, read the words once without echo and pass them through a pipe, so that they stay out of the shell's
history: `read -rs W; printf '%s\n' "$W" | python3 -m pqsbw receive; unset W`.

## The statuses of a vault

| status | meaning |
|---|---|
| Ready to receive | address given, no payment yet: the only kind of vault to give out |
| Incoming | a payment in the mempool |
| Protected | one confirmed payment: it can be spent, once |
| Signed | its spend is signed and not sent |
| Outgoing | its spend is in the mempool |
| Spent | its spend is confirmed |
| Paid twice | more than one payment: its one spend takes one of them, the one you pick; the others stay there |
| Exposed | it holds a payment its one spend does not take: this wallet cannot spend it |
| Spent elsewhere | spent, after the wallet opened, by a transaction this copy did not sign: another copy of the wallet, or someone else who has the words |
| ALERT | spent by a transaction other than the one this wallet signed |

## What it keeps on disk

No wallet: not the words, not a check of them, not its addresses or its spends. In `$PQSBW_DATA/` (mode 700, every
file 600), nothing. In `$PQSBW_DATA/<network>/`,
`config.json` if Preferences picked a chain server for that network. While a vault signs, the solver's job files,
which hold its secrets, are in a folder in memory (`PQSBW_JOBS` if set, else `pqsbw-jobs-<uid>` in `$XDG_RUNTIME_DIR`
or `/dev/shm`), and go after. Only a machine with no such folder gets them in `jobs/sign-*/` there, on the disk, and
the wallet says so when it starts.

Up to 0.9.2 each network's folder held its wallet: `wallet.json`, `state.json`, `vaults/`, and up to 0.8.9
`seed.json` with the words in clear. This version reads none of them, and the page says so when it starts. Once every
spend of that wallet is confirmed they can go; erase `seed.json` in any case (a backup or snapshot of the folder still
holds it).

## Limits

- Not audited, on mainnet too. Before more than small amounts: a review of the derivation and of the wallet.
- One coin per vault, and one spend per vault: PQSB's design, not a shortcut. A vault paid twice spends one of its
  coins; the others stay there, and this wallet cannot spend them.
- A fee of at least 1 sat/vB: a vault cannot be signed again with a higher fee.
- No new address while the last 19 given are unpaid: an open wallet looks 20 vaults past the last one used (100 when
  it opens, and on Vaults with "Look 100 vaults further").
- A spend signed and not confirmed is known only to the wallet open now. Close it before the spend reaches the chain,
  or let it drop out of the mempool, and the vault looks unspent: signing it again shows a second signature.
- Signing needs every server it asks to answer: with an Esplora source, two at least, unless you mark it as your own
  in Preferences. When one is down, wait, or read the chain from your own node.
- The derivation is this project's own. Other wallets do not see these vaults.
- The words stay in the memory of the page's process until it restarts, even after Close: Python cannot overwrite what
  it frees. Whoever is root on the server, or can read that process, can find them. Restart the page after using the
  wallet if that matters to you.

## Development

[AGENTS.md](AGENTS.md) is the guide for anyone changing the code, people or AI agents: the layout, the conventions,
the invariants and how to run the tests. Feedback and issues are welcome.

## Credits and license

Built on [PQSB](https://github.com/EspressoSystems/PQSB) by Espresso Systems (MIT); Espresso Systems has not reviewed
or endorsed this wallet. See [NOTICE](NOTICE). This code is under the MIT license ([LICENSE](LICENSE)).
