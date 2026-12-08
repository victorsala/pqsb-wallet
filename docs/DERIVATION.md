# Derivation `pqsb-wallet/v1`

How the 12 words become vaults. Every vault of this wallet is a SegWit PQSB lock with tags (`p2wsh-tags`, level 80,
from [Espresso Systems' PQSB](https://github.com/EspressoSystems/PQSB), `qsb2/p2wsh_tags.py`). It does not use BIP32:
importing the words into an ordinary wallet gives an empty BIP84 wallet, and that is expected.

## The recipe

A lock is fixed by its secret numbers: the scalars `s_j` and an ordinary key. PQSB's `p2wsh.Lock.generate` draws them
from the operating system. This wallet draws them, with the same recipe, from a stream that belongs to one vault:

| step | definition |
|---|---|
| seed | the BIP39 seed of the 12 words and the passphrase (64 bytes) |
| vault key | HMAC-SHA512(key = seed, message = `pqsb-wallet/v1/p2wsh-tags/80/<network>/<n>`) |
| stream | HMAC-SHA256(key = vault key, message = counter as 8 bytes big endian), counter 0, 1, 2, … concatenated |
| below(m) | the fewest whole bytes that hold m − 1, masked to its bit length, read big endian; a value ≥ m is thrown away and the next bytes are read (no bias) |
| order | Fisher–Yates over the cells 0 … N − 1, from the last place down (as Python's `random.shuffle`) |
| scalars | `lo + cell × width + below(spread)`, in the order of the cells |
| key | `1 + below(q − 1)` |

`lo`, `width` and `spread` are those of `p2wsh.Lock.generate`; N, the limits, the schedule and the sizes are
`p2wsh_tags.LEVELS[80]`. The network (`regtest`, `signet`, `mainnet`) is part of the message, so the same words give
other vaults on each network. Mainnet is written `mainnet` here, though PQSB's code (and Bitcoin Core) call it `main`. `n` goes from 0 to 2³¹ − 1. The code is `pqsbw/derive.py`.

The script of a vault also depends on how `qsb2` writes it. This version uses PQSB at commit `3580b12`.

## Frozen

What version 1 derives must never change: the vaults of a wallet are found again only from its words. The vectors
below are in `tests/vectors.json`, and `tests/test_derive.py` checks them on every run. A change that breaks them is
a new scheme (`pqsb-wallet/v2`), not a fix.

## Test vectors

Phrase: `abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about` (BIP39's
first test phrase: never use it for coins). Every script is 2,686 bytes. The full vault keys are in `tests/vectors.json`.

| passphrase | network | n | vault key | address | sha256 of the script |
|---|---|---|---|---|---|
| (none) | regtest | 0 | `0a201c9d704fdb4c…` | `bcrt1q8x9g6m5kx70ajgl6jpfsdspvu90gf66kq5uv406qxlfktw3yneysh96x5d` | `398a8d6e96379fd923fa905306c02ce15e84eb560538cabf4037d365ba249e49` |
| (none) | regtest | 1 | `bc1c1039d3d13f7e…` | `bcrt1q2p6udt67dwxq6m6jpspm3lx4743lurynh5h9psa5wq6vcnman74s80fzq2` | `5075c6af5e6b8c0d6f520c03b8fcd5f563fe0c93bd2e50c3b47034cc4f7d9fab` |
| (none) | signet | 0 | `f53726588d6654df…` | `tb1qywxlhucupmpn87fhuwmfznemh49en0pj3h9h96cyf5ayh00se64qvckw0n` | `238dfbf31c0ec333f937e3b6914f3bbd4b99bc328dcb72eb044d3a4bbdf0ceaa` |
| (none) | signet | 1 | `e3b46ccf2e9938b8…` | `tb1qkqa69p8cdnl3lps0nmlasykmt7z8tt9z5flv0sczf32zjtr3qvfqgfedm9` | `b03ba284f86cff1f860f9effd812db5f8475aca2a27ec7c3024c54292c710312` |
| (none) | mainnet | 0 | `ca883b4a23b0a8c2…` | `bc1q7eq35qmps3w7agqgwt0kqge2tqap02yj6gqlk6jalxu705d9f3zsqy2yqz` | `f6411a0361845deea00872df60232a583a17a892d201fb6a5df9b9e7d1a54c45` |
| (none) | mainnet | 1 | `ec24f89a89c4ed88…` | `bc1qzvxtca2saxjp5umzehu4h07ak6cph6qchxnhjd2vg37r866damnqvegxhz` | `130cbc7550e9a41a7362cdf95bbfddb6b01be818b9a779354c447c33eb4deee6` |
| TREZOR | regtest | 0 | `92cff8f0dddaa2a6…` | `bcrt1qxkal6t6f5kcdq9jm7lw63e80lc9hcngdr32gugsx9kyq98ny3kuq9frjpp` | `35bbfd2f49a5b0d0165bf7dda8e4effe0b7c4d0d1c548e22062d88029e648db8` |
| TREZOR | regtest | 1 | `d77239c98e0f5555…` | `bcrt1qqjxw690k3emx6ww7e0w37tg8427z6q27xsq723ef56c2n6r8jles8xtpfk` | `048ced15f68e766d39decbdd1f2d07aabc2d015e3401e54729a6b0a9e86797f3` |
| TREZOR | signet | 0 | `f6f5625727bab99b…` | `tb1q9lqamau383nqu39eje55agzckfw4pxput5f4qzvpyqksktmywetsxldaqw` | `2fc1ddf7913c660e44b996694ea058b25d50983c5d13500981202d0b2f647657` |
| TREZOR | signet | 1 | `5a12cd03e87d0e16…` | `tb1qpqnrzm9km952hxlc8jd6fq58j775xnjes0w30y4npxay2rl5ckkqypqh6v` | `0826316cb6d968ab9bf83c9ba4828797bd434e5983dd1792b309ba450ff4c5ac` |
| TREZOR | mainnet | 0 | `31cdad4733e00d3c…` | `bc1qhvw84welp67sn9u76g3fsl38j6wh7mre55j8aauthg0ss9lrrxjsyvxcxe` | `bb1c7abb3f0ebd09979ed222987e27969d7f6c79a5247ef78bba1f0817e319a5` |
| TREZOR | mainnet | 1 | `8b11f6beae79ac58…` | `bc1qcs7up9kmg0swpwf6782u683jcm6lkkfdffjhuujgxuvmshkrdj2swjzm82` | `c43dc096db43e0e0b93af1d5cd1e32c6f5fb592d4a657e72483719b85ec36c95` |
