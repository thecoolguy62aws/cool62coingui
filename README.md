# cool62coin Wallet

## About

The cool62coin Wallet (cool62coingui) is the official wallet for [cool62coin](https://github.com/thecoolguy62aws/cool62coin), a decentralized proof-of-work cryptocurrency.

## Features

The cool62coin Wallet is much more user friendly and feature rich than the lightweight wallet included with [cool62coin](https://github.com/thecoolguy62aws/cool62coin). The biggest addition from the legacy CLI wallet is the ability to manage multiple accounts.

## Setup

### Windows/NT

1. Clone the repo onto your machine. The directory you put it in will be the installation directory.
2. Run `install.bat`.
3. Search for `cool62coin Wallet` in your operating system search menu. You will find it, and from there you can pin it to your taskbar, start menu, or make a desktop shortcut.

### Linux

1. Clone the repo onto your machine. The directory you put it in will be the installation directory.
2. Run `source install.sh`.
3. Search for `cool62coin Wallet` in your operating system search menu.

## Usage

When you open the app for the first time, you will see a banner greeting you and prompting to to create an account. Once you do this, you will be able to see your balance and make transactions and transfers.

## Addresses

cool62coin supports two encodings for the same Ed25519 account:

- **Hex** (legacy): the original address format.
- **Bech32m**: a `c62...` address using the BIP350 checksum.

Both encodings share the same balance, and accounts do not need to be migrated. Bech32 addresses become valid on the network at block 1500. Until the connected node reports that height, the wallet shows the legacy hex form so your addresses remain usable; after activation it displays Bech32 by default.

## Block 8000 hard fork

At block 8000 the network moves to integer atom amounts with 8 decimal places (`1 C62 = 100,000,000 atoms`). The wallet reads the fork state from the connected node's `/info` endpoint and automatically signs version 1 transactions before activation and version 2 transactions after it. Balances and history amounts are displayed with up to 8 decimal places. The wallet cannot send a legacy transaction after activation, so make sure it is connected to an upgraded node once the network reaches block 8000.

**Highly Recommended**: For increased privacy, you should go to the `Node` page and switch it to `Background Local Node`. When you close the app, the node will automatically stop, and when you open it, it will automatically start again. Note that while the node is syncing with the network your balances may appear incorrect for a while (about 5 minutes). Balances update automatically, so they will correct themselves as the node syncs. Transaction history is not refreshed automatically; use the `Reload` button on the History page to update it.

## Local node storage

The background local node stores its chain in `data/chain.jsonl` with atomic `data/chain.meta.json` and `data/chain.mempool.json` sidecars. An existing `blockchain.pkl` is imported automatically on first start and renamed to `blockchain.pkl.bak.<UTC timestamp>` after it validates. Normal saves append only new blocks; reorgs, adopted chains, and trims rewrite the store atomically.