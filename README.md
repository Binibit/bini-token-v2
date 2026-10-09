# BINI Token V2

Ethereum-canonical implementation of Binibit (`BINI`).

## Product Contract

`BINI` is freely transferable between users and system contracts from genesis.
During `PRE_MARKET`, only transfers into recognized DEX/AMM destinations are
blocked. A Timelock can call `openMarket()` once:

```text
PRE_MARKET  -- Timelock: openMarket() -->  OPEN_MARKET
```

After opening, all market checks are permanently bypassed. The token remains
subject only to the independent emergency pause and the explicitly required
Timelock-controlled UUPS upgrade authority.

There is no participant allowlist, KYC, tax, max-wallet rule, runtime mint,
burn, confiscation, forced transfer or post-opening blacklist.

## Fixed Properties

| Property | Value |
| --- | --- |
| Name / symbol / decimals | `Binibit` / `BINI` / `18` |
| Supply | `1,000,000,000 BINI`, minted once |
| Canonical chain | Ethereum |
| Upgrade model | ERC-1967 UUPS, Timelock-authorized |
| Emergency pause | Security Safe pauses, Timelock unpauses |
| Storage | ERC-7201 namespace |

## Security Boundary

Registered V2/V3 factories confirm deployed pools. V4 `PoolManager`, routers,
liquidity managers and gateways are explicit infrastructure entries. Unknown
AMMs and undeployed CREATE2 destinations cannot be universally identified by an
ERC-20 without restricting ordinary transfers. The absolute universal claim is
therefore `BLOCKED`; the implemented minimal compromise is documented in
[PRE_MARKET_DEX_POLICY.md](docs/architecture/PRE_MARKET_DEX_POLICY.md).

## Current Status

Observed on Ethereum mainnet through 2026-10-09:

- BINI V2 proxy `0x5a76a2830859c321a50937a22fde571fbf4810f3`,
  implementation `0x1e3f32578c2c2f1b180d9d419e0996a642a49b69` and Timelock
  `0xa3A7bBf07D49F66F00E298bac81A1d791E389E53` are deployed;
- total supply is `1,000,000,000 BINI`, `marketOpen=false`, `paused=false`, and
  the Timelock delay is 48 hours;
- all 12 Safe v1.4.1 proxies and the Genesis distribution are verified;
- the Rewards Y1 holder distribution is receipt-reconciled against the actual
  Safe `MultiSendCallOnly` executions, while its earlier package set is marked
  `SUPERSEDED`;
- the later nonce-2 direct transfer of `100,000 BINI` is receipted as a
  separate Rewards Y1 source outflow, not as part of the 28-recipient manifest.

The committed holder-distribution evidence includes the public Safe service
records, exact Safe envelopes and signers, raw Ethereum transactions,
receipts/logs, block headers and canonical digests for both manifest batches
and the separate nonce-2 outflow. CI validates those inputs offline, their
frozen lifecycle bindings and the final reconciliation schema. See
[Rewards Y1 holder-distribution provenance](docs/evidence/HOLDER_DISTRIBUTION_PROVENANCE.md).

This does not authorize a new Safe proposal, role/owner change, token upgrade,
market opening or transfer. The live Timelock canceller model and the shared
2-of-3 owner concentration remain explicit owner/security decisions.

Historical RC/Sepolia material remains evidence for how the release was
prepared; it is not the current deployment status. Cross-repository runtime,
wallet, AA Liquidity and BaiDEX state is maintained in the sibling
`bini-v2-market-making-service/docs/unified/` documentation. This repository
remains the source of truth for Ethereum token, Safe, Timelock and distribution
code/evidence.

## Verify

Prerequisites: Foundry `1.5.1`, Solidity `0.8.24`, Node.js `22`, `jq`, and
Slither `0.11.4`.

```sh
git submodule update --init --recursive
npm ci --ignore-scripts
make release-check
```

## Release CLI

The root CLI covers deployment, fixed-supply distribution, controlled V1
migration, verification and status. Every command defaults to non-transacting
`PLAN` mode:

```sh
./bin/bini-v2 preflight --network sepolia
./bin/bini-v2 deploy --network sepolia --config config/sepolia.phase1.json
./bin/bini-v2 distribute --network sepolia --ledger data/bini-v2-supply-ledger.json
./bin/bini-v2 verify --network sepolia
./bin/bini-v2 status --network sepolia

# Phase 2, only after separate owner ratification
./bin/bini-v2 migration-plan --network sepolia --migration-config config/sepolia.migration.json --holders data/v1-v2-known-holders.csv
./bin/bini-v2 migrate --network sepolia --migration-config config/sepolia.migration.json --holders data/v1-v2-known-holders.csv --batch batch-01
./bin/bini-v2 verify-migration --network sepolia --migration-config config/sepolia.migration.json

# Phase 3, only after separate market-launch authorization
./bin/bini-v2 configure-market --network sepolia --policy config/sepolia.dex-policy.json
./bin/bini-v2 open-market --network sepolia --policy config/sepolia.dex-policy.json
```

Committed network and holder data are illustrative and intentionally fail all
executing preflights until ratified values replace them. See the deployment,
distribution and migration runbooks before changing that gate.

Useful narrower commands:

```sh
make test-local
make test-anvil
make test-fork
make coverage
make audit
make artifacts
```

The fork suite is pinned to Ethereum block `25,603,294` and verifies the code
hashes in the rehearsal governance manifest. Set `MAINNET_RPC_URL` to a
controlled archive endpoint. Public archive endpoints are retry fallbacks, not
deployment evidence.

## Project Map

- `src/`: canonical token implementation
- `bin/bini-v2`: stable release operator entrypoint
- `data/`: versioned supply, vesting and migration inputs
- `test/`: unit, E2E, invariant, governance, upgrade and pinned fork suites
- `script/`: environment-driven ERC-1967/UUPS deployment
- `config/`: phase-separated deployment, migration, DEX-policy and storage schemas
- `policy/`: allowed and prohibited public function policy
- `artifacts/release/`: reproducibly generated ABI, selectors and build hashes
- `tools/`: release, coverage and artifact consistency gates
- `.env.example`: non-secret Sepolia/mainnet deployment configuration template
- `docs/`: requirements, architecture, security evidence and operator runbooks

Start with [docs/INDEX.md](docs/INDEX.md). Security reports follow
[SECURITY.md](SECURITY.md).
