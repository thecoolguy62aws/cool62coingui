# SPDX-FileCopyrightText: © 2026 thecoolguy62aws
# SPDX-License-Identifier: AGPL-3.0-or-later

import webview
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
import uvicorn
import threading
import sys
import os
import json
import requests
import time
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
import subprocess
import psutil

from . import core


def _patch_pywebview_qt_feature_permission():
    """Work around a pywebview/PyQt6 incompatibility where feature permission
    policies are passed as ints instead of QWebEnginePage.PermissionPolicy enums."""
    try:
        from webview.platforms import qt as qt_platform
    except Exception:
        return

    browser_view = getattr(qt_platform, "BrowserView", None)
    web_page_cls = getattr(browser_view, "WebPage", None) if browser_view else None
    qweb_page = getattr(qt_platform, "QWebPage", None)
    if not web_page_cls or not qweb_page:
        return

    def _on_feature_permission_requested(self, url, feature):
        policy_enum = getattr(qweb_page, "PermissionPolicy", None)
        if policy_enum is not None:
            granted = getattr(policy_enum, "PermissionGrantedByUser", 1)
            denied = getattr(policy_enum, "PermissionDeniedByUser", 2)
        else:
            granted = getattr(qweb_page, "PermissionGrantedByUser", 1)
            denied = getattr(qweb_page, "PermissionDeniedByUser", 2)

        # Grant requested features (clipboard, notifications, etc.) to avoid
        # breaking app functionality like Copy buttons. This is a local app UI.
        self.setFeaturePermission(url, feature, granted)

    if getattr(qt_platform, "is_webengine", False):
        web_page_cls.onFeaturePermissionRequested = _on_feature_permission_requested

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"
ICON_DIR = BASE_DIR / "icon.ico"
CONFIG_DIR = BASE_DIR / "wallet.json"
KEYS_DIR = BASE_DIR / "keys"
PEERS_DIR = BASE_DIR / "peers.txt"

node_process = None
config = {}

app = FastAPI()
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

def _node(base, path, method="GET", body=None, timeout=30):
    try:
        resp = requests.request(method, base.rstrip("/") + path, json=body, timeout=timeout)
    except requests.RequestException as e:
        sys.stderr.write(f"error: cannot reach node ({e})\n")
        raise RuntimeError(f"cannot reach node ({e})") from e
    if resp.status_code >= 400:
        data = resp.json() if resp.headers.get("content-type") == "application/json" else {}
        error = data.get("error", resp.text)
        sys.stderr.write(f"error: {resp.status_code} {error}\n")
        raise RuntimeError(f"{resp.status_code} {error}")
    return resp.json()


_balance_cache = {
    "key": None,
    "values": {},
    "lock": threading.Lock(),
}


_info_cache = {"at": 0.0, "info": None}


def _node_info():
    now = time.time()
    if now - _info_cache["at"] < 5:
        return _info_cache["info"]
    info = None
    try:
        base = config.get("node", "https://coinnode.cool62.net").rstrip("/")
        resp = requests.get(base + "/info", timeout=3)
        if resp.ok:
            info = resp.json()
    except Exception:
        info = None
    _info_cache["at"] = now
    _info_cache["info"] = info
    return info


def _node_height():
    info = _node_info() or {}
    raw = info.get("height")
    try:
        return int(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def _balance_atoms(node_data):
    atoms = node_data.get("balance_atoms")
    if atoms is not None:
        return int(atoms)
    return core.coins_to_atoms(node_data["balance"])


def _format_atoms(atoms):
    try:
        return core.format_atoms(int(atoms))
    except (TypeError, ValueError):
        return str(atoms)


def _history_amount(tx):
    amount = tx.get("amount")
    if tx.get("version") == core.TX_VERSION_ATOMS:
        return _format_atoms(amount)
    try:
        return _format_atoms(core.coins_to_atoms(amount))
    except (TypeError, ValueError):
        return str(amount)


def _canonical(address):
    try:
        return core.canonical_address(address)
    except Exception:
        return address


def _accounts_context():
    height = _node_height()
    addresses = []
    accounts = []
    for account in config.get("accounts", []):
        pub_key = serialization.load_pem_public_key(account[1].encode("utf-8"))
        addresses.append(core.display_address_from_public_key(pub_key, height))
        accounts.append(account[2])
    return accounts, addresses


def _account_index_by_address(address):
    try:
        target = core.canonical_address(address)
    except Exception:
        return None
    for i, account in enumerate(config.get("accounts", [])):
        try:
            pub_key = serialization.load_pem_public_key(account[1].encode("utf-8"))
            derived = core.address_from_public_key(pub_key, core.ADDRESS_SCHEME_HEX)
            if core.canonical_address(derived) == target:
                return i, account
        except Exception:
            continue
    return None

def _kill_process_by_port(port):
    for proc in psutil.process_iter(['pid', 'name']):
        try:
            connections = proc.net_connections()
            for conn in connections:
                if conn.laddr.port == port:
                    proc.kill()
                    return True
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            pass
            
    return False

@app.get("/", response_class=HTMLResponse)
async def read_root(request: Request):
    accounts, addresses = _accounts_context()
    return templates.TemplateResponse(
        request,
        name="index.html",
        context={"accounts": accounts, "addresses": addresses}
    )

@app.get("/receive", response_class=HTMLResponse)
async def read_receive_page(request: Request):
    accounts, addresses = _accounts_context()
    return templates.TemplateResponse(
        request,
        name="receive.html",
        context={"accounts": accounts, "addresses": addresses}
    )

@app.get("/send", response_class=HTMLResponse)
async def read_send_page(request: Request):
    accounts, addresses = _accounts_context()
    return templates.TemplateResponse(
        request,
        name="send.html",
        context={"accounts": accounts, "addresses": addresses}
    )

@app.get("/transfer", response_class=HTMLResponse)
async def read_transfer_page(request: Request):
    accounts, addresses = _accounts_context()
    return templates.TemplateResponse(
        request,
        name="transfer.html",
        context={"accounts": accounts, "addresses": addresses}
    )

@app.get("/history", response_class=HTMLResponse)
async def read_history_page(request: Request):
    accounts, addresses = _accounts_context()
    return templates.TemplateResponse(
        request,
        name="history.html",
        context={"accounts": accounts, "addresses": addresses}
    )

@app.get("/node", response_class=HTMLResponse)
async def read_node_settings_page(request: Request):
    current_node = config.get("node", "https://coinnode.cool62.net")
    return templates.TemplateResponse(
        request,
        name="node.html",
        context={"current_node": current_node}
    )

class Api:
    def create_account(self, name):
        try:
            from mnemonic import Mnemonic
            mnemo = Mnemonic("english")
            
            seed_phrase = mnemo.generate(strength=256)
            
            entropy_bytes = mnemo.to_entropy(seed_phrase)
            priv_key = ed25519.Ed25519PrivateKey.from_private_bytes(bytes(entropy_bytes))
            pub_key = priv_key.public_key()

            priv_pem = priv_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption()
            ).decode("utf-8")

            pub_pem = pub_key.public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo
            ).decode("utf-8")

            config["accounts"].append([priv_pem, pub_pem, name or "Unnamed Account"])
            with open(str(CONFIG_DIR), "w") as f:
                json.dump(config, f, indent=4)
                
            return {"success": True, "seed_phrase": seed_phrase}
        except Exception as e:
            sys.stderr.write(f"Failed creating account: {e}\n")
            raise Exception(str(e))

    def import_account(self, name, seed_phrase):
        try:
            from mnemonic import Mnemonic
            mnemo = Mnemonic("english")
            
            clean_phrase = " ".join(seed_phrase.strip().split())
            
            if not mnemo.check(clean_phrase):
                raise Exception("The provided seed phrase is invalid or has a typo.")

            entropy_bytes = mnemo.to_entropy(clean_phrase)
            
            priv_key = ed25519.Ed25519PrivateKey.from_private_bytes(bytes(entropy_bytes))
            pub_key = priv_key.public_key()
            
            pub_pem = pub_key.public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo
            ).decode("utf-8")
            
            matching_accounts = next((account for account in config["accounts"] if account[1] == pub_pem), None)
            if matching_accounts:
                raise Exception(f"This account is already saved in your wallet.")

            priv_pem = priv_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption()
            ).decode("utf-8")

            config["accounts"].append([priv_pem, pub_pem, name or "Imported Account"])
            with open(str(CONFIG_DIR), "w") as f:
                json.dump(config, f, indent=4)
            return True
        except Exception as e:
            sys.stderr.write(f"Seed import failed: {e}\n")
            raise Exception(str(e))


    def rename_account(self, address, new_name):
        try:
            match = _account_index_by_address(address)
            if not match:
                raise Exception("Target account not found.")
            idx, _ = match

            config["accounts"][idx][2] = new_name or "Unnamed Account"

            with open(str(CONFIG_DIR), "w") as f:
                json.dump(config, f, indent=4)
            return True
        except Exception as e:
            sys.stderr.write(f"Account rename failed: {e}\n")
            raise Exception(str(e))

    def delete_account(self, address):
        try:
            match = _account_index_by_address(address)
            if not match:
                raise Exception("Target account not found.")
            idx, target_account = match

            pub_key = serialization.load_pem_public_key(target_account[1].encode("utf-8"))
            canonical_hex = core.address_from_public_key(pub_key, core.ADDRESS_SCHEME_HEX)

            node_data = _node(config["node"], f"/balance?address={canonical_hex}")
            current_atoms = _balance_atoms(node_data)

            if current_atoms > 0:
                raise Exception(f"Cannot delete account. Contains a remaining balance of {_format_atoms(current_atoms)} C62.")

            config["accounts"].pop(idx)

            with open(str(CONFIG_DIR), "w") as f:
                json.dump(config, f, indent=4)
            return True
        except Exception as e:
            sys.stderr.write(f"Account deletion pipeline rejected: {e}\n")
            raise Exception(str(e))

    def save_account_order(self, order_list):
        try:
            accounts = config.get("accounts", [])
            by_addr = {}
            for acc in accounts:
                pub_key = serialization.load_pem_public_key(acc[1].encode("utf-8"))
                addr = core.canonical_address(core.address_from_public_key(pub_key, core.ADDRESS_SCHEME_HEX))
                by_addr[addr] = acc

            canonical_order = [core.canonical_address(a) for a in order_list]
            if len(canonical_order) != len(accounts):
                raise Exception("Account order list length mismatch.")
            if len(set(canonical_order)) != len(canonical_order):
                raise Exception("Duplicate accounts in order list.")

            reordered_accounts = []
            for addr in canonical_order:
                if addr not in by_addr:
                    raise Exception("Unknown account in order list.")
                reordered_accounts.append(by_addr[addr])

            config["accounts"] = reordered_accounts

            with open(str(CONFIG_DIR), "w") as f:
                json.dump(config, f, indent=4)
            return True
        except Exception as e:
            sys.stderr.write(f"Failed saving account order: {e}\n")
            raise Exception(str(e))
    
    def balances(self, addresses):
        if not isinstance(addresses, (list, tuple)):
            return {}

        requested = {}
        for raw in addresses:
            if not isinstance(raw, str) or not raw:
                continue
            try:
                requested[raw] = core.canonical_address(raw)
            except Exception:
                requested[raw] = None

        if not requested:
            return {}

        unique = []
        seen = set()
        for canonical in requested.values():
            if canonical is not None and canonical not in seen:
                seen.add(canonical)
                unique.append(canonical)

        values = {}
        with _balance_cache["lock"]:
            info = _node_info() or {}
            raw_key = (info.get("height"), info.get("tip"))
            cache_key = raw_key if raw_key[0] is not None else None
            if cache_key is not None and cache_key == _balance_cache["key"]:
                values = dict(_balance_cache["values"])

            fetched = {}
            for canonical in unique:
                if canonical in values:
                    continue
                try:
                    node_data = _node(
                        config["node"], f"/balance?address={canonical}",
                        timeout=10)
                    fetched[canonical] = _format_atoms(
                        _balance_atoms(node_data))
                except Exception as e:
                    sys.stderr.write(
                        f"Error fetching balance for {canonical}: {e}\n")
                    break

            if fetched:
                values.update(fetched)
                if cache_key is not None:
                    _balance_cache["key"] = cache_key
                    _balance_cache["values"] = dict(values)

        return {
            raw: (values.get(canonical, "Error")
                  if canonical is not None else "Error")
            for raw, canonical in requested.items()
        }

    def balance(self, address):
        try:
            return self.balances([address]).get(address, "Error")
        except Exception as e:
            sys.stderr.write(f"Error fetching balance for {address}: {e}\n")
            return "Error"

    def get_fork_info(self):
        info = _node_info() or {}
        height = _node_height()
        activation = int(info.get("atomic_activation", core.ATOMIC_ACTIVATION))
        tx_version = info.get("tx_version")
        if tx_version is None:
            tx_version = (core.TX_VERSION_ATOMS if height is not None
                          and height >= activation else core.TX_VERSION_LEGACY)
        fee_atoms = info.get("transaction_fee_atoms")
        if fee_atoms is None:
            fee_atoms = core.transaction_fee_atoms(height)
        reward_atoms = info.get("reward_atoms")
        if reward_atoms is None:
            reward_atoms = core.coins_to_atoms(info.get("reward", 100))
        return {
            "height": height,
            "atomic_activation": activation,
            "tx_version": int(tx_version),
            "coin_decimals": int(info.get("coin_decimals", core.COIN_DECIMALS)),
            "fee_atoms": int(fee_atoms),
            "fee": _format_atoms(fee_atoms),
            "reward_atoms": int(reward_atoms),
            "reward": _format_atoms(reward_atoms),
        }

    def send_transaction(self, from_address, to_address, amount, memo=None):
        try:
            info = _node_info() or {}
            height = _node_height()
            activation = int(info.get("atomic_activation", core.ATOMIC_ACTIVATION))
            tx_version = info.get("tx_version")
            if tx_version is None:
                tx_version = (core.TX_VERSION_ATOMS if height is not None
                              and height >= activation else core.TX_VERSION_LEGACY)
            tx_version = int(tx_version)

            try:
                amount_atoms = core.parse_amount_to_atoms(amount)
            except ValueError as e:
                raise Exception(f"Invalid amount: {e}")
            amount_value = (amount_atoms if tx_version == core.TX_VERSION_ATOMS
                            else float(core.atoms_to_coins(amount_atoms)))

            if not core.is_valid_address(from_address, height):
                raise Exception("Sender address is not a valid cool62coin address structure.")

            if not core.is_valid_address(to_address, height):
                if (core.is_valid_address(to_address)
                        and height is not None
                        and height < core.BECH32_ACTIVATION):
                    raise Exception(
                        f"Bech32 addresses activate at block {core.BECH32_ACTIVATION} "
                        f"(current height {height}).")
                raise Exception("Recipient address is not a valid cool62coin address structure.")

            canonical_from = core.canonical_address(from_address)

            node_data = _node(config["node"], f"/balance?address={canonical_from}")
            current_atoms = _balance_atoms(node_data)
            fee_atoms = info.get("transaction_fee_atoms")
            if fee_atoms is None:
                fee_atoms = core.transaction_fee_atoms(height)
            fee_atoms = int(fee_atoms)
            required_atoms = amount_atoms + fee_atoms
            if current_atoms < required_atoms:
                raise Exception(
                    f"Insufficient funds. You need at least {_format_atoms(required_atoms)} C62 "
                    f"(includes {_format_atoms(fee_atoms)} C62 network fee) but only have "
                    f"{_format_atoms(current_atoms)} C62.")

            target_account = None
            sender_address = None
            for account in config["accounts"]:
                pub_key = serialization.load_pem_public_key(account[1].encode("utf-8"))
                derived_addr = core.address_from_public_key(pub_key, core.ADDRESS_SCHEME_HEX)
                if core.canonical_address(derived_addr) == canonical_from:
                    target_account = account
                    sender_address = derived_addr
                    break

            if not target_account:
                raise Exception("The key context for selected account address was not found in wallet.json.")

            priv_key_pem_string = target_account[0]
            private_key = serialization.load_pem_private_key(
                priv_key_pem_string.encode("utf-8"),
                password=None
            )
            
            memo_str = memo.strip() if memo and memo.strip() else None

            nonce = int(time.time())
            signature = core.sign_transaction(
                private_key, sender_address, to_address, amount_value, nonce,
                memo_str, version=tx_version)

            tx_payload = {
                "sender": sender_address,
                "receiver": to_address,
                "amount": amount_value,
                "nonce": nonce,
                "signature": signature
            }
            if tx_version == core.TX_VERSION_ATOMS:
                tx_payload["version"] = tx_version
            
            if memo_str:
                tx_payload["memo"] = memo_str

            node_response = _node(config["node"], "/transaction", method="POST", body=tx_payload)
            return node_response

        except Exception as e:
            sys.stderr.write(f"Wallet transaction payload pipeline error: {e}\n")
            raise Exception(str(e))

    def validate_address(self, address):
        try:
            return core.is_valid_address(address, _node_height())
        except Exception:
            return False
    
    def get_history(self, address):
        try:
            entries = []
            seen_transactions = set()
            target = _canonical(address)
            info = _node_info() or {}
            activation = int(info.get("atomic_activation", core.ATOMIC_ACTIVATION))
            reward_atoms = info.get("reward_atoms")
            if reward_atoms is None:
                reward_atoms = core.coins_to_atoms(info.get("reward", 100))
            reward_atoms = int(reward_atoms)
            legacy_reward_atoms = core.coins_to_atoms(100)

            # Each history entry is stored with a (block, position) sort key.
            # Block index is the only reliable chronological ordering; the
            # transaction nonce is an arbitrary replay-protection value and
            # must not be used for sorting.
            try:
                chain_data = _node(config["node"], "/chain")
                blocks = chain_data.get("blocks", chain_data.get("chain", []))

                for block in blocks:
                    block_height = block.get("height")
                    if block_height is None:
                        block_height = block.get("index")
                    sort_height = block_height if isinstance(block_height, int) else 0
                    if block_height is None:
                        block_height = "?"

                    transactions = block.get("transactions", [])
                    for position, tx in enumerate(transactions):
                        if _canonical(tx.get("sender")) == target or _canonical(tx.get("receiver")) == target:
                            tx_key = (_canonical(tx.get("sender")), _canonical(tx.get("receiver")),
                                      tx.get("nonce"), tx.get("version", core.TX_VERSION_LEGACY),
                                      tx.get("amount"))

                            if tx_key in seen_transactions:
                                continue

                            seen_transactions.add(tx_key)
                            sender = tx.get("sender")
                            receiver = tx.get("receiver")
                            if _canonical(sender) == target:
                                sender = address
                            if _canonical(receiver) == target:
                                receiver = address
                            entries.append((
                                sort_height,
                                position,
                                {
                                    "sender": sender,
                                    "receiver": receiver,
                                    "amount": _history_amount(tx),
                                    "nonce": tx.get("nonce"),
                                    "memo": tx.get("memo", ""),
                                    "signature": tx.get("signature"),
                                    "status": f"Mined (Block {block_height})"
                                }
                            ))

                    if _canonical(block.get("miner")) == target:
                        if isinstance(block_height, int) and block_height < activation:
                            mined_atoms = legacy_reward_atoms
                        else:
                            mined_atoms = reward_atoms
                        entries.append((
                            sort_height,
                            len(transactions),
                            {
                                "sender": "Mined",
                                "receiver": address,
                                "amount": _format_atoms(mined_atoms),
                                "nonce": block.get("timestamp"),
                                "memo": "",
                                "signature": "N/A",
                                "status": f"Mined (Block {block_height})"
                            }
                        ))
            except Exception as chain_err:
                sys.stderr.write(f"Could not read chain history: {chain_err}\n")

            # Unconfirmed transactions are newer than anything on-chain, so they
            # sort above every block. The pool list is append-only (oldest
            # first), so a higher pool index means a newer transaction.
            try:
                pool_data = _node(config["node"], "/txpool")
                pool_txs = pool_data.get("transactions", pool_data.get("txpool", []))
                for pool_index, tx in enumerate(pool_txs):
                    if _canonical(tx.get("sender")) == target or _canonical(tx.get("receiver")) == target:
                        tx_key = (_canonical(tx.get("sender")), _canonical(tx.get("receiver")),
                                  tx.get("nonce"), tx.get("version", core.TX_VERSION_LEGACY),
                                  tx.get("amount"))

                        if tx_key in seen_transactions:
                            continue

                        seen_transactions.add(tx_key)
                        sender = tx.get("sender")
                        receiver = tx.get("receiver")
                        if _canonical(sender) == target:
                            sender = address
                        if _canonical(receiver) == target:
                            receiver = address
                        entries.append((
                            float("inf"),
                            pool_index,
                            {
                                "sender": sender,
                                "receiver": receiver,
                                "amount": _history_amount(tx),
                                "nonce": tx.get("nonce"),
                                "memo": tx.get("memo", ""),
                                "signature": tx.get("signature"),
                                "status": "Unconfirmed"
                            }
                        ))
            except Exception as pool_err:
                sys.stderr.write(f"Could not read txpool: {pool_err}\n")

            entries.sort(key=lambda item: (item[0], item[1]), reverse=True)
            return [entry for _, _, entry in entries]

        except Exception as e:
            sys.stderr.write(f"Error compiling transaction history: {e}\n")
            return []
        
    def get_current_node(self):
        return config.get("node", "https://coinnode.cool62.net")

    def kill_local_node(self):
        global node_process
        if node_process and node_process.poll() is None:
            try:
                node_process.terminate()
                node_process.wait(timeout=1.0)
            except Exception:
                pass
            node_process = None
        
        _kill_process_by_port(9050)

        if sys.platform == "win32":
            try:
                import subprocess
                cmd = 'for /f "tokens=5" %a in (\'netstat -aon ^| findstr :8090 ^| findstr LISTENING\') do taskkill /f /pid %a'
                subprocess.run(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception as e:
                sys.stderr.write(f"Taskkill port cleanup notice: {e}\n")
        else:
            try:
                import subprocess
                subprocess.run(["pkill", "-f", "node.py"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                pass

    def switch_node(self, node_type, custom_url=None):
        global node_process
        try:
            target_url = "https://coinnode.cool62.net"
            
            if node_type == "local":
                target_url = "http://127.0.0.1:8090"
                
                if node_process is None or node_process.poll() is not None:
                    python_exe = sys.executable
                    node_script_path = BASE_DIR / "node.py"
                    
                    if not node_script_path.is_file():
                        raise Exception(f"Node not found")

                    log_file_path = BASE_DIR / "node.log"
                    log_file = open(log_file_path, "w", encoding="utf-8")
                    
                    _kill_process_by_port(9050)
                    
                    node_process = subprocess.Popen(
                        [python_exe, "node.py", "--port", "8090"], 
                        cwd=str(BASE_DIR),
                        env=os.environ.copy(),
                        stdout=log_file,  
                        stderr=log_file,  
                        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
                    )
                    time.sleep(3.0)
                    
            elif node_type == "remote":
                self.kill_local_node()
                target_url = "https://coinnode.cool62.net"
                
            elif node_type == "custom" and custom_url:
                self.kill_local_node()
                target_url = custom_url.strip()

            config["node"] = target_url
            _info_cache["at"] = 0.0
            _info_cache["info"] = None
            with _balance_cache["lock"]:
                _balance_cache["key"] = None
                _balance_cache["values"].clear()
            with open(str(CONFIG_DIR), "w") as f:
                json.dump(config, f, indent=4)
                
            return {"success": True, "active_node": target_url}
        except Exception as e:
            sys.stderr.write(f"Failed switching node configuration: {e}\n")
            raise Exception(str(e))

    def close_window(self):
        self.kill_local_node()
        webview.windows[0].destroy()
        sys.exit(0)
        
    def node_status(self):
        if config.get("node", "https://coinnode.cool62.net") == "https://coinnode.cool62.net":
            try:
                height = requests.get("https://coinnode.cool62.net/info").json()["height"]
                return f"official remote node at height {height}"
            except Exception as e:
                return "Failing to communicate with official remote node. If this message stays present, check your node configuration."
        elif config.get("node", "https://coinnode.cool62.net") == "http://127.0.0.1:8090":
            try:
                official_height = requests.get("https://coinnode.cool62.net/info").json()["height"]
            except:
                official_height = 0
            
            try:
                height = requests.get("http://127.0.0.1:8090/info").json()["height"]
                
                if official_height > height:
                    return f"local node synchronizing at height {height}/{official_height}"
                else:
                    return f"local node at height {height}"
            except Exception as e:
                return f"Failing to communicate with local node. Try checking if another process is using port 8090."
        else:
            try:
                official_height = requests.get("https://coinnode.cool62.net/info").json()["height"]
            except:
                official_height = 0
            
            try:
                height = requests.get(config.get("node", "https://coinnode.cool62.net/info")).json()["height"]
                
                if official_height > height:
                    return f"unofficial remote node synchronizing at height {height}/{official_height}"
                else:
                    return f"unofficial remote node at height {height}"
            except Exception as e:
                return "Failing to communicate with unoffical remote node. If this message stays present, check your node configuration." 

local_node_started = False

def start_fastapi():
    uvicorn.run(app, host="127.0.0.1", port=8081, log_level="info")

def main():
    global config
    if sys.platform == 'win32':
        import ctypes
        appid = 'thecoolguy62aws.cool62coin.cool62coingui.0.0.0'
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(appid)
    
    if not PEERS_DIR.is_file():
        with open(str(PEERS_DIR), 'w') as f:
            f.write("""rh2jbsr5mad76pfh5dhoxy7hxfpvjf55zpcstmfxhctcciwzhj2uc2yd.onion
7gmhrcj6agxizusdua6pceus3izrbcqb2dkloow2c3vzo5adqqruxcad.onion
dkaabl6kn2talyhrri4vcppwavir4vwt6w2thytnwdcxz42p2p6ng3ad.onion
ojcbuwipqqthu5tr6vvk7ms2zhih22ykxia2galv7d3fh7m6lvq7j7ad.onion
pqhkg7fxgv7wkllx23ni7dpjqtct4sis67t5wjezav4pirqbm5u4yvqd.onion
m7riwrjpt4jw5uqjsf2tb36fvilous6f43enthnjh2w4dnq3wb2xcjqd.onion""")
    
    if not CONFIG_DIR.is_file():
        config = {"node": "https://coinnode.cool62.net", "accounts": []}
        with open(str(CONFIG_DIR), 'w') as f:
            json.dump(config, f, indent=4)
    else:
        with open(str(CONFIG_DIR), 'r') as f:
            try:
                config = json.load(f)
            except Exception:
                config = {"node": "https://coinnode.cool62.net", "accounts": []}

    if config.get("node") == "http://127.0.0.1:8090":
        global node_process
        python_exe = sys.executable
        node_script_path = BASE_DIR / "node.py"
        
        if node_script_path.is_file():
            log_file_path = BASE_DIR / "node.log"
            log_file = open(log_file_path, "w", encoding="utf-8")
            
            _kill_process_by_port(9050)
            
            node_process = subprocess.Popen(
                [python_exe, "node.py", "--port", "8090"],
                cwd=str(BASE_DIR),
                env=os.environ.copy(),
                stdout=log_file,
                stderr=log_file,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            )
            time.sleep(3.0)
    
    server_thread = threading.Thread(target=start_fastapi, daemon=True)
    server_thread.start()

    api = Api()
    
    _patch_pywebview_qt_feature_permission()

    active_window = webview.create_window(
        "cool62coin Wallet", 
        text_select=True, 
        url="http://127.0.0.1:8081", 
        js_api=api, 
        width=1100, 
        height=790, 
        min_size=(900, 650)
    )

    active_window.events.closing += api.kill_local_node

    webview.start(icon=str(ICON_DIR))

if __name__ == '__main__':
    main()
