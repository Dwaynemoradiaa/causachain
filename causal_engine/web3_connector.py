"""
Web3 Connector — logs incidents on Ethereum Sepolia testnet.
If no wallet key is configured, silently skips on-chain logging.
"""
import asyncio, os, logging
log = logging.getLogger("web3-connector")

INFURA_URL    = os.getenv("INFURA_URL", "")
PRIVATE_KEY   = os.getenv("WALLET_PRIVATE_KEY", "")
CONTRACT_ADDR = os.getenv("REGISTRY_CONTRACT_ADDR", "0x0000000000000000000000000000000000000000")

REGISTRY_ABI = [
    {
        "inputs": [
            {"internalType": "string",  "name": "rootCause",     "type": "string"},
            {"internalType": "uint8",   "name": "confidence",    "type": "uint8"},
            {"internalType": "uint32",  "name": "affectedCount", "type": "uint32"},
            {"internalType": "bool",    "name": "slaBreached",   "type": "bool"}
        ],
        "name": "logIncident",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function"
    },
    {
        "anonymous": False,
        "inputs": [
            {"indexed": True,  "name": "id",         "type": "uint256"},
            {"indexed": False, "name": "rootCause",  "type": "string"},
            {"indexed": False, "name": "confidence", "type": "uint8"}
        ],
        "name": "IncidentLogged",
        "type": "event"
    }
]


def ledger_enabled():
    return bool(INFURA_URL and PRIVATE_KEY and PRIVATE_KEY != "YOUR_PRIVATE_KEY" and
                CONTRACT_ADDR and CONTRACT_ADDR.lower() != "0x" + "0"*40)

def _submit(incident):
    from web3 import Web3
    w3=Web3(Web3.HTTPProvider(INFURA_URL,request_kwargs={"timeout":8}))
    if w3.eth.chain_id!=11155111:
        raise ValueError("The registry connector expects Sepolia.")
    address=Web3.to_checksum_address(CONTRACT_ADDR)
    if not w3.eth.get_code(address):
        raise ValueError("No registry contract at configured address.")
    contract=w3.eth.contract(address=address,abi=REGISTRY_ABI)
    account=w3.eth.account.from_key(PRIVATE_KEY)
    tx=contract.functions.logIncident(incident["root_cause"],round(100*incident["confidence"]),
               len(incident["affected_services"]),False).build_transaction({
                   "from":account.address,"nonce":w3.eth.get_transaction_count(account.address,"pending"),
                   "chainId":11155111})
    signed=account.sign_transaction(tx)
    raw=getattr(signed,"raw_transaction",None) or signed.rawTransaction
    tx_hash=w3.eth.send_raw_transaction(raw)
    receipt=w3.eth.wait_for_transaction_receipt(tx_hash,timeout=60)
    return Web3.to_hex(tx_hash) if receipt.status==1 else None

async def log_incident_onchain(incident):
    if not ledger_enabled(): return None
    try: return await asyncio.to_thread(_submit,incident)
    except Exception:
        log.warning("Incident has no confirmed receipt. Inspect the registry separately.")
        return None
