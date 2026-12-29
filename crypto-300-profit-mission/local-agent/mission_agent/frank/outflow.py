"""Recognize a signed one-way payment, without assigning a market or a beneficiary."""
from collections import Counter

SYSTEM = "11111111111111111111111111111111"
ATA = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
TOKENS = {"TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"}
COMPUTE = "ComputeBudget111111111111111111111111111111"
MEMOS = {"MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr", "Memo4c2pN8afCj432Lb7RMVKi9PbQnnW7ewFFaV3oAH"}


def _units(value):
    if not (isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 20
            and int(value) < 2**64):
        raise ValueError("transfer amount")
    return int(value)


def _balances(rows, names):
    parsed = {}
    for row in rows:
        i = row["accountIndex"]
        amount = row["uiTokenAmount"]
        if type(i) is not int or not 0 <= i < len(names) or names[i] in parsed:
            raise ValueError("balance identity")
        scale = amount["decimals"]
        if (type(scale) is not int or not 0 <= scale <= 255 or row["programId"] not in TOKENS
                or not all(isinstance(row[k], str) and row[k] for k in ("owner", "mint"))):
            raise ValueError("balance context")
        parsed[names[i]] = (row["owner"], row["mint"], row["programId"], scale, _units(amount["amount"]))
    return parsed


def _signed_by(info, wallet):
    if "authority" in info:
        return info["authority"] == wallet and "multisigAuthority" not in info
    signers = info.get("signers")
    return info.get("multisigAuthority") == wallet and isinstance(signers, list) and wallet in signers


def _prove(tx, wallet, signature, flows):
    meta, message = tx["meta"], tx["transaction"]["message"]
    if meta["err"] is not None or tx["transaction"]["signatures"][0] != signature:
        return None
    keys = message["accountKeys"]
    names = [k["pubkey"] for k in keys]
    signatures = tx["transaction"]["signatures"]
    if (not isinstance(signatures, list) or not 0 < len(signatures) <= len(keys)
            or any(not isinstance(s, str) or not s for s in signatures)
            or len(set(signatures)) != len(signatures)
            or any(k["signer"] is not (i < len(signatures)) for i, k in enumerate(keys))):
        return None
    if (len(set(names)) != len(names) or keys[names.index(wallet)]["signer"] is not True
            or keys[0]["signer"] is not True or type(meta["fee"]) is not int or meta["fee"] < 0):
        return None
    outer, groups = message["instructions"], {}
    for group in meta["innerInstructions"]:
        i = group["index"]
        if type(i) is not int or not 0 <= i < len(outer) or i in groups:
            return None
        groups[i] = group["instructions"]
    before = _balances(meta["preTokenBalances"], names)
    after = _balances(meta["postTokenBalances"], names)
    if not before.keys() <= after.keys() or any(b[:4] != after[a][:4] for a, b in before.items()):
        return None
    # Match every lamport, including a third party fee payer or recipient ATA rent.
    native = Counter({names[0]: -meta["fee"]})
    token = Counter()
    proven = []
    initialized, funded = set(), set()
    sol = 0
    for i, parent in enumerate(outer):
        for j, ix in enumerate([parent, *groups.get(i, [])]):
            program = ix["programId"]
            if not isinstance(program, str) or not program or program not in names:
                return None
            if not j and program in MEMOS | {COMPUTE}:
                if groups.get(i):
                    return None
                continue
            parsed = ix.get("parsed") or {}
            kind, info = parsed.get("type"), parsed.get("info", {})
            if program in TOKENS and kind in ("transfer", "transferChecked"):
                src, dst = info["source"], info["destination"]
                debit, credit = before[src], after[dst]
                if (debit[0] != wallet or credit[0] == wallet or debit[1:4] != credit[1:4]
                        or program != debit[2] or not _signed_by(info, wallet)
                        or (dst not in before and dst not in initialized)):
                    return None
                if j and not {wallet, src, dst, program} <= set(parent.get("accounts", [])):
                    return None
                if kind == "transferChecked":
                    amount = info["tokenAmount"]
                    if ("amount" in info or info["mint"] != debit[1] or info["mint"] not in names
                            or (j and info["mint"] not in parent["accounts"])
                            or type(amount["decimals"]) is not int
                            or amount["decimals"] != debit[3]):
                        return None
                    n = _units(amount["amount"])
                else:
                    if "tokenAmount" in info or "mint" in info:
                        return None
                    n = _units(info["amount"])
                if not n:
                    return None
                proven.append((i, j - 1, src, dst, debit[1], debit[3], str(n), "OUT"))
                token[src] -= n
                token[dst] += n
            elif program in TOKENS and kind == "setAuthority":
                identity = before[info["account"]]
                new = info["newAuthority"]
                if (info["authorityType"] != "closeAccount" or identity[0] != wallet or identity[2] != program
                        or (new is not None and (not isinstance(new, str) or not new))
                        or not _signed_by(info, wallet)):
                    return None
            elif program == SYSTEM and kind == "transfer" and not j:
                n = info["lamports"]
                if (info["source"] != wallet or info["destination"] == wallet or info["destination"] not in names
                        or (info["destination"] in after and after[info["destination"]][0] == wallet)
                        or type(n) is not int or n <= 0):
                    return None
                sol += n
                native[wallet] -= n
                native[info["destination"]] += n
            elif program == ATA and not j and kind in ("create", "createIdempotent"):
                if after[info["account"]][:3] != (info["wallet"], info["mint"], info["tokenProgram"]):
                    return None
            elif j and parent["programId"] == ATA:
                context = parent["parsed"]["info"]
                address = context["account"]
                if program == SYSTEM and kind == "createAccount":
                    payer, rent = info["source"], info["lamports"]
                    if (payer != context["source"] or payer not in names or type(rent) is not int or rent <= 0
                            or info["newAccount"] != address or info["owner"] != context["tokenProgram"]
                            or address in before or address in funded):
                        return None
                    native[payer] -= rent
                    native[address] += rent
                    funded.add(address)
                elif program in TOKENS and kind in ("initializeAccount", "initializeAccount2", "initializeAccount3"):
                    if (info["account"] != address or address not in funded or address in initialized
                            or (info["owner"], info["mint"], program) != after[address][:3]):
                        return None
                    initialized.add(address)
                elif program not in TOKENS or kind not in ("getAccountDataSize", "initializeImmutableOwner"):
                    return None
            elif not j and program not in TOKENS | {ATA, SYSTEM} and not parsed and "parsed" not in ix:
                # An unparsed invocation is never proof. Only its actual SPL
                # movements, reconciled to every endpoint, can establish direction.
                continue
            else:
                return None
    # Match the exact legs consumed downstream as well as the net account deltas.
    if proven != [(f["outer_index"], f["inner_index"], f["source"], f["destination"],
                   f["mint"], f["decimals"], f["raw_amount"], f["direction"]) for f in flows]:
        return None
    if funded != initialized or initialized != after.keys() - before.keys():
        return None
    for address, end in after.items():
        if end[-1] - (before[address][-1] if address in before else 0) != token[address]:
            return None
    for a, start, end in zip(names, meta["preBalances"], meta["postBalances"], strict=True):
        if type(start) is not int or type(end) is not int or min(start, end) < 0 or end - start != native[a]:
            return None
    if token and not sol and all(token[a] > 0 for a in funded):
        return "SPL"
    if sol and not token and not funded and all(x["programId"] in MEMOS | {SYSTEM, COMPUTE} for x in outer):
        return "SOL"
    return None


def prove_outflow(tx, wallet, signature, evidence):
    if (evidence["wallet_is_signer"] is not True or evidence["tx_err"] is not None
            or evidence["decoded_transient_token_flows"] or evidence["native_incoming_transfer_evidence"]
            or any(evidence["classification_evidence"][k] for k in (
                "dex_program_interaction", "swap_instruction_evidence", "opposing_economic_flows"))):
        return None
    for line in tx["meta"].get("logMessages") or ():
        if isinstance(line, str) and line.startswith("Program log: Instruction: "):
            if line.split(": ", 2)[-1].lower().startswith((
                    "swap", "buy", "sell", "route", "sharedaccountsroute", "stake", "addliquidity",
                    "increaseliquidity", "depositforburn")):
                return None
    try:
        return _prove(tx, wallet, signature, evidence["wallet_token_transfer_flows"])
    except (AttributeError, IndexError, KeyError, ValueError, TypeError):
        return None
