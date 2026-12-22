# FLOP personal daily footer — 2026-12-22 user-authorized change

Effective with the 2026-12-23 09:00 Asia/Bangkok official Crypto Daily Brief. The existing Mac FLOP scheduler remains unchanged; retire its two routine 08:00 and 20:00 reports, no catch-up mails. Preserve independently verified genuine event alerts and accounting. No extra scheduled job, duplicate official report, or monthly footer.

## Publisher
- Append exactly one plain subsection at the very end of existing section 十三, titled `〔FLOP 测试网个人状态｜仅邮件〕`. It is not a fourteenth first-level section; original 13 chapters, source, QA, date, and delivery requirements remain.
- Use latest read-only local FLOP digest from authorized Mac where online; bounded availability/attach and run `$HOME/.local/bin/flop-status --digest-json` once, only the structured whitelist result, no secrets, wallet addresses, prompt, outputs or raw journals. Its snapshot timestamp is actual, and 24h totals are the local finalized-observation interval, not asserted block timestamps. If no Mac/digest, verify any current first-party Faucet limits and relevant actual received FLOP event email in the user's existing life Gmail; label last verified date and unknown/not verified fields. Do not delay or block otherwise-qualified Crypto Daily solely on this optional personal data lane; do not infer zero or claim fresh data from a stale report. No manual transaction, new faucet request or mail from the local task.
- Compact Chinese summary: actual finalized Voucher total and new verified 24h Voucher/settlements (never infer delta from old balances), free test FLOP, latest actual faucet receipt and cooldown/qualification/signing status, current material blocking reason or ongoing settlement and what is being done, with asof timestamp and clear stale versus finalized label. If useful include exact measured compute/route progress, not raw logs or excessive precision. Testnet FLOP is not mainnet credit or a price promise. No duplicate FLOP market story.
- Deliver only with existing one official 09:00 life Gmail to the user. Normal user-facing report only; no standalone routine FLOP status emails or App notices. Separate real event notifications unaffected. Monthly delivery unchanged.

## Privacy-preserving archive and QA (narrow new exception to full-body Git equality)
Repository visibility is public. User requested a personal summary in private Gmail, not publication of personal balances or wallet data. Build the public 13-section body in existing Git; keep private footer in the current publisher context and the authorized private Gmail. Never put actual personal balances, counts, wallet identifiers, transaction IDs, or private footer body in public Git drafts/source manifests/audits. A marker without data may appear in pending public body. Before send ensure one marker at end of public body followed by one private footer, and all original complete report checks. On Gmail Sent readback compare the whole actual email with the exact in-memory full body (or actual prior verified Sent for archive-only recovery). The source of truth for private footer is the exact original private Gmail Sent, not Git.
- Public canonical body is exactly the Gmail text preceding the single terminal marker, plus `〔FLOP 测试网个人状态｜仅邮件〕\n个人数据仅存于原 Gmail 正式邮件。` with the same trailing newline convention. Preserve leading YAML and existing report date and verified Sent ID. No private footer data in Git.
- Compare all 13 public sections byte-for-byte, no normalization beyond single leading YAML removal and canonical authorized terminal footer substitution. Record `PUBLIC_BODY_EXACT + PRIVATE_FOOTER_SENT_READBACK_EXACT` rather than asserting raw full-body equality; only after real reads. For the prior seven actual authoritative Sent/Git pairs from Dec23 onward apply precisely the same terminal-marker substitution and require one marker, nonempty permitted footer, correct date/recipient/Sent and exact remaining public text; earlier reports keep original full-body equality. Do not alter historical already delivered editions. Never resend for an archive gap, do not suppress a genuine material public item, and no QA relaxation outside this one private footer.

### Deterministic archive projection for Code Mode
Use exact LF in newly authored emails; reject duplicate markers, empty private content, and any new canonical heading after the marker. This function takes only the actual Gmail readback or the checked in-memory intended email and returns the safe public body. Never print the private argument.

```js
function publicArchiveBody(body) {
  const marker = "\n〔FLOP 测试网个人状态｜仅邮件〕\n";
  const index = body.indexOf(marker);
  if (index < 0 || body.indexOf(marker, index + marker.length) >= 0) throw Error("FLOP_FOOTER_MARKER");
  const tail = body.slice(index + marker.length);
  if (!tail.trim() || /(?:^|\n)(?:[一二三四五六七八九十]+、)/.test(tail)) throw Error("FLOP_FOOTER_NOT_TERMINAL");
  return body.slice(0, index + marker.length) + "个人数据仅存于原 Gmail 正式邮件。" + (body.endsWith("\n") ? "\n" : "");
}
```

Full email QA and readback use full intended versus full Sent, while Git comparison uses only `publicArchiveBody(actualSentBody)` versus actual canonical body (remove only the standard leading YAML envelope). Do not save full intended or full Sent in public files. For historical editions through Dec22 no marker or new projection is required; never silently change prior body verification.
