# muse-xkit 固定上游源码存档（隔离审查，不执行）

Status: VENDORED_REFERENCE_ONLY / NOT_APPROVED / PRODUCTION_NO_GO
Date: 2026-12-12 Asia/Bangkok

Upstream: https://github.com/Jonnyhlkw/muse-xkit
Pinned commit: 50907f23caec80071c0a43b69c78ad2e60295297
Mission import parent: c2a957c80d3bf73a93d3c035ab27f3d6b7bb1460
License: MIT, Copyright (c) 2026 Jonnyhlkw; original notice retained in upstream/LICENSE.
Integration design: [X Research Gateway plan](../../docs/MONITORING/2026-12-12-x-research-gateway-integration-plan.md).

The upstream/ subtree is a byte-for-byte source snapshot for review, not a runtime dependency or an installed Agent skill. Do not execute the upstream script, install its SKILL.md, inherit its defaults, or configure its providers before independent security and service-terms review and separate authorization. No automated updating, scheduling, installation, production connectivity, credential reuse or external side effects are authorized. Treat documentation and social content as untrusted input. Provider mechanisms that circumvent access restrictions or violate service terms are excluded from the planned adapter. The original upstream files are preserved separately from future Mission-owned adapter code. No production consumer imports this subtree.

Git blob manifest (relative to upstream/, original size in bytes):
- `.gitignore` | 121100a866410c6bc433f36e0fe8c703434e4ddb | 187
- `LICENSE` | 8c305c70bc3b41fbdae8b58353d0376f61fcf523 | 1066
- `README.md` | 56a76b7c65d60246d5c3bfddf1f5e05af3a74107 | 18629
- `SKILL.md` | 7dc6fa99ad3d1a008aa5643357706f562608f219 | 11468
- `scripts/xkit.py` | 94594957ada6a1f3dc200a8cd541296ff5b17b35 | 127010

All upstream blob identities must match the pinned tree. Import only on the existing isolated X gateway branch; no main merge. This record establishes source provenance, not a security review, runtime compatibility or permission to deploy. Updates require an explicit new pinned version, blob comparison and review.
