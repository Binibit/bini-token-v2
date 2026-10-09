# Rewards Y1 holder-distribution provenance

## Scope

This record covers the executed Ethereum mainnet Rewards Y1 holder manifest
`sha256:bbe11886c86dc0f35231dc75aa41369302cf129f8c5c021c18249f13e0bd5c90`
and one later, separately classified source-Safe outflow. It is evidence of
historical execution only. It does not authorize a proposal, signature,
transfer, owner or role change.

The manifest contains exactly 28 recipients and
`115408299645034712919000000` raw BINI. Safe nonce 2 is not part of that
manifest and must never be counted as a 29th manifest recipient.

## Safe envelope and execution evidence

The source is Rewards Y1 Safe
`0x8Ce8072a64607cd867EF560df4bdDb94385b1720`. At each execution block its
threshold was 2-of-3. The recorded owners were:

- `0xa6943955b5c13990dF9481722E71B5ed1EAe1679`
- `0x54a9330f259377BcaC73b720a893603105D1B722`
- `0x7c5cd5E2Be72DFEfCd36f33Fb132851667316624`

The two recorded confirming signers for all three transactions were
`0x54a9330f259377BcaC73b720a893603105D1B722` and
`0xa6943955b5c13990dF9481722E71B5ed1EAe1679`.

| Classification | Safe nonce | Manifest recipients | Amount raw | SafeTxHash | Ethereum transaction | Block |
| --- | ---: | ---: | ---: | --- | --- | ---: |
| Manifest batch 1 | 0 | 20 | `115384826933180321478000000` | `0x92143716582729a64751dd269a2dfd440b9fb8e190eb13132794131c50e2517f` | `0xa06f2c6e85f3b406c64fbb3f39cff2b707f0d3a1cf982a9dbeb90202c0d0c0bd` | 25690297 |
| Manifest batch 2 | 1 | 8 | `23472711854391441000000` | `0xdb9b5059936853099dd5ccb23a49e168e57559d08a78ca36e58d80846eaf19bc` | `0xf462d0a9dfc42d62a31d735d3a96a5e37ff8f073b3c468f9866a103902f6d389` | 25690308 |
| Separate source outflow | 2 | 0 | `100000000000000000000000` | `0xfdaecc9e82539aaac0732e2be409a46ee53fc79b346a4defbcd8dd531062a416` | `0xd8ce48fc4a29aae47c5bb0e23d7a8b4ea4850bb66dc93b49b205ff1ff924c924` | 25696283 |

The nonce-2 transfer recipient is
`0x2EE853b1cFdFb79C8Cb2502A404dDDA8b733c401`. Its exact transfer envelope,
event, source/recipient deltas and receipt are bound as
`OUTSIDE_CURRENT_HOLDER_MANIFEST` in `execution-state.json` and the final
reconciliation.

## Immutable inputs

The public evidence wrappers preserve the complete normalized Safe
Transaction Service record, exact Safe transaction envelope, confirmations,
combined signatures, execution-time owners and threshold, raw Ethereum
transaction, raw receipt and logs, block header, gas, and canonical SHA-256
digests. Each wrapper records agreement between two credential-free public
Ethereum RPC sources.

| File | File SHA-256 |
| --- | --- |
| `artifacts/mainnet/holder-distribution/bbe11886c86d/receipts/batch-001-public-evidence.json` | `545a7178ab5bcba885c665c8246073fa7c6c50ed742227b2351cd80f168d045f` |
| `artifacts/mainnet/holder-distribution/bbe11886c86d/receipts/batch-002-public-evidence.json` | `529b71288cee5a2858ebaef44da2cef70dd96535edb2d0df80347eaea7f99a08` |
| `artifacts/mainnet/holder-distribution/source-outflows/rewards-y1-safe-nonce-002-direct-100000-bini-public-evidence.json` | `a8319a68ee75f989742fb7cf8801bcfc8754341013b62b83c1808f3441ca614c` |
| `artifacts/mainnet/holder-distribution/execution-state.json` | `ea2debb9328a0350509c5a02d1c5d1cb7ea8abb5fbdbd0ed9a6ccaec9a17c25d` |
| `artifacts/mainnet/holder-distribution/bbe11886c86d/reconciliation.json` | `5e7dd18bf34947877fb3e45dabe4445f5488f2e4cb3e7369455cc9d14ea5ca0d` |

The wrappers were captured on 2026-10-09 from the official public Safe
Transaction Service and two allowlisted public Ethereum RPCs. The source URLs
and their matching canonical chain-evidence digests are stored inside each
wrapper; offline verification does not call either service.

## Source accounting

The archive-RPC reconciliation proves:

```text
210000000000000000000000000
- 115408299645034712919000000  (28-recipient manifest)
-    100000000000000000000000  (separate nonce-2 outflow)
=  94491700354965287081000000   (closing source balance)
```

All three source movements form the continuous Safe nonce range 0..2 and the
source balance after each movement equals the source balance before the next.
The reconciliation therefore reports no unexplained source movement between
the receipted checkpoints.

## Verification

The capture command is deterministic for pinned transaction identities,
`observedAt` and the two normalized public data sources. In a disposable clean
checkout where the output paths do not yet exist, reproduce the inputs with:

```sh
RPC_A=https://eth-mainnet.public.blastapi.io
RPC_B=https://eth.drpc.org

./bin/bini-v2 holder-distribution capture-public-evidence --network mainnet \
  --safe-tx-hash 0x92143716582729a64751dd269a2dfd440b9fb8e190eb13132794131c50e2517f \
  --transaction-hash 0xa06f2c6e85f3b406c64fbb3f39cff2b707f0d3a1cf982a9dbeb90202c0d0c0bd \
  --block 25690297 --observed-at 2026-10-09T11:03:26Z \
  --rpc-url "$RPC_A" --rpc-url "$RPC_B" \
  --output artifacts/mainnet/holder-distribution/bbe11886c86d/receipts/batch-001-public-evidence.json

./bin/bini-v2 holder-distribution capture-public-evidence --network mainnet \
  --safe-tx-hash 0xdb9b5059936853099dd5ccb23a49e168e57559d08a78ca36e58d80846eaf19bc \
  --transaction-hash 0xf462d0a9dfc42d62a31d735d3a96a5e37ff8f073b3c468f9866a103902f6d389 \
  --block 25690308 --observed-at 2026-10-09T11:03:26Z \
  --rpc-url "$RPC_A" --rpc-url "$RPC_B" \
  --output artifacts/mainnet/holder-distribution/bbe11886c86d/receipts/batch-002-public-evidence.json

./bin/bini-v2 holder-distribution capture-public-evidence --network mainnet \
  --safe-tx-hash 0xfdaecc9e82539aaac0732e2be409a46ee53fc79b346a4defbcd8dd531062a416 \
  --transaction-hash 0xd8ce48fc4a29aae47c5bb0e23d7a8b4ea4850bb66dc93b49b205ff1ff924c924 \
  --block 25696283 --observed-at 2026-10-09T11:03:26Z \
  --rpc-url "$RPC_A" --rpc-url "$RPC_B" \
  --output artifacts/mainnet/holder-distribution/source-outflows/rewards-y1-safe-nonce-002-direct-100000-bini-public-evidence.json
```

`immutable_write` refuses to replace an existing evidence file. Compare the
reproduced file hashes with the table above before accepting them.

Offline, deterministic verification of each committed public input:

```sh
./bin/bini-v2 holder-distribution verify-public-evidence \
  --evidence artifacts/mainnet/holder-distribution/bbe11886c86d/receipts/batch-001-public-evidence.json
./bin/bini-v2 holder-distribution verify-public-evidence \
  --evidence artifacts/mainnet/holder-distribution/bbe11886c86d/receipts/batch-002-public-evidence.json
./bin/bini-v2 holder-distribution verify-public-evidence \
  --evidence artifacts/mainnet/holder-distribution/source-outflows/rewards-y1-safe-nonce-002-direct-100000-bini-public-evidence.json
python3 tools/validate-rc3-schemas.py artifacts/mainnet/holder-distribution
```

Full balance and invariant replay requires a read-only Ethereum archive RPC:

```sh
MAINNET_RPC_URL=<read-only-archive-rpc> \
  ./bin/bini-v2 holder-distribution verify \
  --network mainnet \
  --manifest artifacts/mainnet/holder-distribution/rewards-y1-direct-holder-distribution-25690239.json \
  --receipts artifacts/mainnet/holder-distribution/bbe11886c86d/receipts
```

The CLI reconstructs the expected calldata from the frozen manifest and
separate outflow declaration; validates SafeTxHash, nonce, executor, exact
transfer logs, block identity and gas; and reconciles source and recipient
balance deltas without broadcasting a transaction.
