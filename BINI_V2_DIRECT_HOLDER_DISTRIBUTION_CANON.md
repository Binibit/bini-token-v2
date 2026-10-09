# BINI V2 direct holder distribution canon

## Binding model

One explicitly owner-approved existing Phase 1 allocation Safe sends BINI V2 directly to final holders. Every distribution is economically deducted from that allocation. The source is never auto-selected.

The immutable JSON manifest follows `config/direct-holder-distribution.schema.json`. Its `manifestHash` is SHA-256 of sorted, compact canonical JSON with the `manifestHash` field removed. The example uses disposable Sepolia recipients and is marked non-executable; it is not a production holder list.

Default destination equals the legacy V1 address. An override is accepted only before freeze with a verifiable signed instruction whose hash is stored in `addressOverrideProofHash`. Duplicate legacy or destination addresses must be explicitly reviewed and pre-aggregated into unique final records; the CLI rejects duplicates.

## Batch and Safe rules

Maximum batch size is 20. About 50 holders therefore form 20/20/10. Each inner call must be exactly `BINI.transfer(destinationAddress, v2RawAmount)`, value zero, operation CALL. Multi-call packages plan against the pinned canonical Safe MultiSend wrapper. Reconciliation separately freezes and verifies the actual outer executor; the executed Rewards Y1 batches used the official Safe v1.4.1 `MultiSendCallOnly` delegatecall wrapper while preserving the exact frozen inner calls. Both helper address and runtime hash are pinned. Approvals, arbitrary calls, roles, upgrades, DEX actions, lifecycle calls, and Migration Vault dependencies are forbidden.

Commands:

```sh
./bin/bini-v2 holder-distribution validate --manifest data/bini-v2-direct-holder-distribution.json
./bin/bini-v2 holder-distribution plan --network sepolia --manifest data/bini-v2-direct-holder-distribution.json --mode PLAN
./bin/bini-v2 holder-distribution simulate --network sepolia --manifest data/bini-v2-direct-holder-distribution.json
./bin/bini-v2 holder-distribution safe-proposals --network sepolia --manifest data/bini-v2-direct-holder-distribution.json
./bin/bini-v2 holder-distribution verify --network sepolia --manifest data/bini-v2-direct-holder-distribution.json --receipts artifacts/sepolia/holder-distribution/<manifest>/receipts
```

There is deliberately no bulk broadcast command. Each package is inspected,
signed, executed, and reconciled separately. The recorded Rewards Y1 mainnet
distribution is complete; that historical completion grants no authorization
for a new manifest or transfer.

## Preflight and reconciliation

Before every batch bind network/chain, protected commit and clean tracked tree,
token proxy, source allocation/Safe, starting and expected Safe nonce, source
balance, manifest/economic payload hash, raw and canonical preflight/package
digests, record range, cumulative amount, decoded calls, pinned planned outer
executor, lifecycle state, and absence of earlier execution. Stop on drift.
The lifecycle state also stores a versioned, order- and batch-independent
economic replay fingerprint over normalized destination/amount transfers, so
format-only refreezes or re-batching cannot evade an existing lifecycle entry.
Whole-payload hashes are not the only replay boundary: once a source scope
(network, chain, source Safe and token) exists in execution state, any
divergent or partial payload is rejected unless that exact manifest has first
been explicitly registered in the immutable lifecycle document. The mutable
allocation label cannot be used to escape this barrier.

Receipts additionally bind the actual outer executor and its runtime hash,
the full Safe transaction envelope, execution-time owners and threshold,
confirming signer addresses, SafeTxHash, raw chain transaction, raw receipt and
logs, block header/hash, gas and canonical component digests. A `SUPERSEDED`
manifest cannot be regenerated or receipt-verified. Final reconciliation
proves count/total, one execution per record, no extra manifest recipient,
exact source and recipient deltas, unchanged supply, market state, role hashes
and accounts, and implementation. The allocation identity is:

`original allocation = current source balance + direct holder distributions + all other receipted source outflows`.

The committed mainnet evidence includes the two public batch receipt inputs and
a separately declared and receipted nonce-2 transfer of `100,000 BINI` to
`0x2EE853b1cFdFb79C8Cb2502A404dDDA8b733c401`. That transfer is outside the
28-recipient manifest: it is included only in source-allocation accounting and
must not be relabelled as a manifest record. CI verifies all three public
evidence wrappers offline and validates the execution-state and reconciliation
schemas. Full historical balance and invariant replay remains a read-only
archive-RPC check. Exact hashes and commands are recorded in
`docs/evidence/HOLDER_DISTRIBUTION_PROVENANCE.md`.
