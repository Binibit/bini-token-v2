# Repository Execution Contract

This repository is authoritative for Ethereum BINI V2 contracts, Timelock/Safe
governance, deployment/distribution tooling, and immutable public evidence.
BiniChain MM and AA liquidity execution remain owned by
`bini-v2-market-making-service`.

Rules:

- Preserve the deployed proxy, implementation, Timelock, 12 Safes, and completed
  distributions unless an explicitly authorized governance action requires a
  change.
- Treat `artifacts/mainnet/market-making-wallets-1000/` as excluded private
  provenance. Do not enumerate, read, hash, modify, or publish it.
- Never print, commit, or copy private keys, mnemonics, keystores, passwords, or
  secret values.
- Mainnet inspect/reconciliation may be read-only. No broadcast, Safe proposal,
  signature, fund movement, owner/threshold change, Timelock role change,
  upgrade, pause/unpause, or market opening without explicit authorization.
- Actual runtime/on-chain evidence takes precedence over stale status documents.
- Preserve historical packages; mark supersession explicitly rather than
  rewriting executed evidence.
- Bind Safe receipts to chain, Safe, nonce, target, operation, calldata,
  manifest/package digest, confirmations, chain receipt, and reconciled state.
- Governance canceller policy and independent signer custody are owner decisions,
  not automatic code migrations.
- Run focused tests and repository release checks before handoff.
