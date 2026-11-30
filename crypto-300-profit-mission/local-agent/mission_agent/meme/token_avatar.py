"""Select an image already described by a source bound to the target Solana Mint."""
import re
from urllib.parse import urlsplit

from .holder_ranks import valid_pubkey

DEX_IMAGE_HOST = "cdn.dexscreener.com"
IPFS_IMAGE_HOSTS = {"gateway.pinata.cloud", "ipfs.filebase.io"}
IPFS_SUBDOMAIN = "ipfs.4everland.io"
TOKEN_AVATAR_IMAGE_POLICY = "img-src 'self' " + " ".join(
    f"https://{host}" for host in (DEX_IMAGE_HOST, *sorted(IPFS_IMAGE_HOSTS), f"*.{IPFS_SUBDOMAIN}")
)


def token_image_url(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 2048
            or any(ord(char) < 33 or ord(char) == 127 or char in '"<>\\' for char in value)):
        return None
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        if (parsed.scheme != "https" or not host or parsed.netloc != host
                or parsed.fragment or parsed.path.startswith("//")):
            return None
    except ValueError:
        return None
    if host == DEX_IMAGE_HOST and parsed.path.startswith(("/cms/images/", "/token-images/")):
        return value
    if host in IPFS_IMAGE_HOSTS and not parsed.query and re.match(r"^/ipfs/[A-Za-z0-9]{46,100}(?:/|$)", parsed.path):
        return value
    if not parsed.query and re.fullmatch(r"[a-z0-9]{46,100}\.ipfs\.4everland\.io", host):
        return value
    return None


def report_token_avatar(mint, profile, market, narrative=None):
    if (not valid_pubkey(mint) or profile.get("status") != "OK"
            or profile.get("is_initialized") is not True):
        return None
    market_image = None
    if market.get("mint") == mint and market.get("chain") == "solana" and market.get("source") == "DEXSCREENER_API":
        market_image = market.get("token_avatar")
    origin = (narrative or {}).get("origin") or {}
    for item, source in ((market_image, "DEXSCREENER_API"), (origin.get("token_avatar"), "CHAIN_METADATA_URI")):
        if isinstance(item, dict) and item.get("mint") == mint and item.get("source") == source:
            url = token_image_url(item.get("url"))
            if url:
                return {"mint": mint, "url": url, "source": source}
    return None
