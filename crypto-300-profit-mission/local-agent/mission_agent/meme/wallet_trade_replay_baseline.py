"""Pinned coverage of the ten independently annotated groups in saved manifest v4."""

from typing import NamedTuple


class ExpectedGroup(NamedTuple):
    transactions: int
    annotations_sha256: str
    originals_sha256: str


# Fingerprints exclude local paths, job IDs and row order. Only annotated originals are included.
REPLAY_BASELINE = {
    "RSI one Pump buy and 17 native SellV3 trades": ExpectedGroup(
        18,
        "32a047aed07222417e21aa2a729892fad4e49a99cc0ba8ad881e81e56df1aacc",
        "f0db99443fb2895e93e1df76786b3e998175a13cda846bc48c68455b92ce95ab",
    ),
    "CRAWLNET sale through transient wrapped SOL and unwrap": ExpectedGroup(
        1,
        "5496b6c273f4180cd4d1516078b3d6fccebe2fa14d3070eb3ece28fa40bf8ef3",
        "e40278c7f54f1331012f7c88453990892b8b1480b786b71a5f2fc4a3e8e94778",
    ),
    "RIGBY direct Meteora DBC wrapped SOL buy": ExpectedGroup(
        1,
        "5cac3d21346056d15224562ae25dea0be2a661c1a9f8df0ca40651ed563e9488",
        "f311741cd61e70765c0b1d7a7edd4b186a9895dd6965c4c56e2f2b5040b6667c",
    ),
    "RIGBY plain passive token receipt with no purchase": ExpectedGroup(
        1,
        "e8ae0a973e688d2c0849d33352db5079cd564b3a148c0d226815d4b424a67ac6",
        "ca42c35ceb2c645d7fd6a4e4cafd4e47260ce148a191e33a67258c68ae5b435e",
    ),
    "MONDAY direct Pump native buy": ExpectedGroup(
        1,
        "72670c4ce281f00ab8ea2e7c13c76cd45a771de49872076da48f51079f80c75f",
        "768521a6e44d71c782e73a184f4ff37dc5881ac31cef329cd4ef52c2b2dc2c95",
    ),
    "song Mayhem nested Pump buys and sells": ExpectedGroup(
        46,
        "5d826246d3a68684ca1030180a793ed1641dd9623455d568ac35efd555b31b33",
        "97415738048511e7b3a8a5f644f2e1853f422866f7c2fd9a01290139169feba3",
    ),
    "XBULL proved native Mayhem/Pump swaps": ExpectedGroup(
        80,
        "9286c81b7db334b9240f673bb0b9692cbabd260084e38d4f9673f9f334648a61",
        "b904894e75bafc40e187f1e113f5c95cad985bf7598f47fe3f0323c72127a94f",
    ),
    "SA proved native Mayhem/Pump swaps": ExpectedGroup(
        12,
        "acf9917173eba03bb9c8e41cfbd6fcbef41b22fb2916759144e8f93ba66ef04c",
        "21cb217ee61ae0b4dfc06c9c2a83a10df7e2e76a86474835999a710753dd5f62",
    ),
    "TITTER unsupported parent remains unresolved": ExpectedGroup(
        2,
        "e4ea16cc08f9d0b6b81f9b2638702856be0a38c1ef55b192f816a04ddb722545",
        "7036a18d72726ab9f0a28f7627b18d08c62c0dd85a664911f6c5f03a6219307f",
    ),
    "BIBBLOOP four direct Pump buys and two net sells": ExpectedGroup(
        6,
        "50379118ec1c308bafa703d00f9f9fe453e1784324fb009bc41eed840a158ceb",
        "ab69a2d4d990ae940fa1dd2578d29cfce631dc725fbca9c7c6a1376084307138",
    ),
}
