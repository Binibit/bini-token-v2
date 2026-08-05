# BINI V1 holder distribution key table

Status: `OWNER_REVIEW_DRAFT_NOT_EXECUTABLE`

This document freezes the current owner-reviewed BINI V1 -> V2 direct-holder distribution canon. It is not a Safe proposal and does not authorize mainnet broadcast.

## Canonical snapshot

| Field | Value |
|---|---|
| Network | `mainnet` |
| V1 token | `0x445d03f499f1c150615957bb87588fb465fc91cc` |
| V1 decimals | `12` |
| Snapshot block | `25680981` |
| Block hash | `0x962176abacf23d24fbbaacfb7d1e28570685ccbfd7f90a061af97b2fde77af78` |
| Snapshot time | `2026-08-04T10:34:11Z` |
| Holders | `497` |
| Raw totalSupply | `1000000000000000000000` |
| Snapshot SHA-256 | `sha256:f5ea5f0b44c38f7e9d154804f32f3c9182aa9db80b65caa73652dc55b8689c98` |

## Canonical classification

| Class | Count | V1 BINI | Action |
|---|---:|---:|---|
| `CUSTODIAL_EXCHANGE_DEPOSIT` | 3 | 554.873050000000 | Hold pending alternate destination/custody proof |
| `DEX_INFRASTRUCTURE` | 1 | 796919.500028702821 | Exclude: Uniswap V4 PoolManager / scam-pool infrastructure |
| `EIP7702_DELEGATED_ACCOUNT` | 6 | 99.238052314059 | Hold pending account-control/destination review |
| `EOA_CANDIDATE` | 478 | 10707848.398894435025 | Send only if >= 1,000 BINI and not otherwise excluded |
| `OWNER_APPROVED_DIRECT_PAYOUT` | 4 | 104705611.106830875100 | Send: owner-approved ranks 2-5 |
| `POOL_MANAGER_LINKED_EOA_EXCLUDED` | 1 | 66402.948578945192 | Exclude: material PoolManager transfer-flow link |
| `POOL_MANAGER_LINKED_EOA_HELD` | 1 | 3818.957837226085 | Exclude/hold: PoolManager dust-link caution |
| `SMART_CONTRACT` | 2 | 104.073564052836 | Hold pending ownership/recovery/compatibility review |
| `TOP5_OWNER_CLASSIFICATION_REQUIRED` | 1 | 883718640.903163448882 | Exclude/hold: rank 1 unresolved |

## Canonical payout scenario

| Metric | Value |
|---|---:|
| Payout recipients | 28 |
| Payout V1/V2 human total | 115405713.014034712919 BINI |
| Exact V2 raw total | 115405713014034712919000000 |
| Batch size limit | 20 |
| Batch count | 2 |
| Eligibility rule | `OWNER_APPROVED_DIRECT_PAYOUT_OR_EOA_CANDIDATE` with minimum `1000.000000000000` for ordinary EOAs |

Conversion is exact: `v2RawAmount = v1RawAmount × 1,000,000` for the 12-to-18 decimal change. Human BINI amount is unchanged.

## Payout recipients

| Batch | Index | V1 rank | Destination | V1/V2 human amount | Decision reference |
|---:|---:|---:|---|---:|---|
| 1 | 1 | 2 | `0x6be007b1befd60624a55b901095dc2f4218a6211` | 56753033.525215692135 | `OWNER_CHAT_2026-08-04_RANKS_2_5_APPROVED` |
| 1 | 2 | 3 | `0x37c441d73308f0778f73664a6ee1be96c43745ab` | 19948969.216406505657 | `OWNER_CHAT_2026-08-04_RANKS_2_5_APPROVED` |
| 1 | 3 | 4 | `0xe32cfba7afd85c04d7c608c98e429cc6a000858a` | 18003608.365208677308 | `OWNER_CHAT_2026-08-04_RANKS_2_5_APPROVED` |
| 1 | 4 | 5 | `0x706df7f43f2d552928c72c04f6bd7b056d76b336` | 10000000.000000000000 | `OWNER_CHAT_2026-08-04_RANKS_2_5_APPROVED` |
| 1 | 5 | 6 | `0xd15749a7ae26cbab8f56831e029471d4cc756082` | 5020982.682245025491 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 6 | 7 | `0x83ff1cd3ae8e7a2d55a43815985b11d41540ac65` | 1524956.194156863776 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 7 | 8 | `0xad711454019916c9c170426c7c8f38bde739de57` | 948059.794773655813 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 8 | 9 | `0xa22d7cb335dfbdd6338be3dafa46284e71effdc2` | 865000.044816488073 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 9 | 10 | `0xfd00644213cc50dab420298ac4a103a11d79d4f1` | 852437.731810681454 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 10 | 11 | `0x0a80a5921ff574795a9c4e01aed176d6276d3820` | 840605.974156609188 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 11 | 13 | `0x5a57ee9a7439f665639c25520d20c06b6a4cb20a` | 215335.945204563372 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 12 | 14 | `0xbefa5f098ab2804e7e409b8d683994e1b0e45849` | 111450.000000000000 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 13 | 15 | `0x873816603bd7eb400ef89364e2d8ea4ac5c490e2` | 105753.848404187421 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 14 | 16 | `0xcf89b519825876c7ac6dfe56a1caa35abfce565f` | 71243.791691435985 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 15 | 18 | `0x219d05ac1ccff122495cfea25a8fc059e19fae94` | 43116.827566299812 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 16 | 19 | `0x5eeed48afb574271d5150aaaa254dc791a5d981a` | 25620.000000000000 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 17 | 20 | `0x7637b9b75f7036683dd92664bfd693401be04b67` | 23000.000000000000 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 18 | 21 | `0x2eed6597e3f4762b907e194a62ac678de1186120` | 17725.299374436916 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 19 | 22 | `0xaa41d96d5ca0a9e4a1537988469e918c620ae445` | 7341.061149199077 | `ORDINARY_EOA_GE_1000_POLICY` |
| 1 | 20 | 23 | `0xda4368a900a6010493f30639c5f71ccb79ad53da` | 4000.000000000000 | `ORDINARY_EOA_GE_1000_POLICY` |
| 2 | 1 | 25 | `0xcb17ea8c4b0f869d1a5837e6764b355f1dbb90cb` | 3655.622955813256 | `ORDINARY_EOA_GE_1000_POLICY` |
| 2 | 2 | 26 | `0xf20fee5b0233c67c1377013937c893188f85e412` | 3655.622955813256 | `ORDINARY_EOA_GE_1000_POLICY` |
| 2 | 3 | 27 | `0x7e77b27607f6736beb767078ca27c5249a1e37df` | 3641.569697193433 | `ORDINARY_EOA_GE_1000_POLICY` |
| 2 | 4 | 28 | `0xb2c23eed316e7ee29a758dcc194616a03b5cbe57` | 3619.896252215723 | `ORDINARY_EOA_GE_1000_POLICY` |
| 2 | 5 | 29 | `0x92070978459b129f2a3c0206a7ce8ce1420dc241` | 3499.999993355773 | `ORDINARY_EOA_GE_1000_POLICY` |
| 2 | 6 | 30 | `0x1699520ace8741c9359126f3cecf5b800abe689f` | 3000.000000000000 | `ORDINARY_EOA_GE_1000_POLICY` |
| 2 | 7 | 31 | `0x2bd0dc9b2e0463b2bfd1dfd558b32e8a467967fa` | 1400.000000000000 | `ORDINARY_EOA_GE_1000_POLICY` |
| 2 | 8 | 32 | `0x0f99f38ddc828216b9d7ab3ecfe2509cd88507fd` | 1000.000000000000 | `ORDINARY_EOA_GE_1000_POLICY` |

## Explicit exclusions / holds visible in top table

| Rank | Address | V1 BINI | Canonical decision | Reason |
|---:|---|---:|---|---|
| 1 | `0x876146f9e8863ba09a7eff0d8209e708a3fee802` | 883718640.903163448882 | `HOLD_OWNER_DECISION_REQUIRED` | Top-five balances represent 98.84% of V1 supply and cannot be treated as ordinary holder payouts without wallet ownership/tokenomics mapping. |
| 12 | `0x000000000004444c5dc75cb358380d2e3de08a90` | 796919.500028702821 | `EXCLUDE_DEX_INFRASTRUCTURE` | Uniswap V4 PoolManager balance is protocol liquidity/infrastructure, not a direct holder recipient. |
| 17 | `0x7c83a7e99f039ee9a699c3d8f04906d373f5fc36` | 66402.948578945192 | `EXCLUDE_POOL_MANAGER_TRANSFER_LINK` | Direct material BINI transfer-flow link with Uniswap V4 PoolManager: Pool -> wallet 1,786,428.932535856167 BINI; wallet -> Pool 1,712,069.744124623576 BINI; net flow to wallet 74,359.188411232591 BINI; snapshot balance 66,402.948578945192 BINI. Excluded to avoid scam-pool-linked payout. |
| 24 | `0x5192f343e7d494d65d50c5c75ec185bf8ae26f85` | 3818.957837226085 | `HOLD_POOL_MANAGER_DUST_LINK` | Direct dust BINI transfer-flow link with Uniswap V4 PoolManager: wallet -> Pool 0.042892448914 BINI; Pool -> wallet 0.040257357296 BINI. Held out to avoid scam-pool-linked payout. |

## PoolManager link audit summary

- PoolManager address: `0x000000000004444c5dc75cb358380d2e3de08a90`.
- Transfer scan window: token code block `24228309` through snapshot block `25680981`.
- PoolManager log reconciliation: in `2,712,438.701296072490 BINI`, out `1,915,519.201267369669 BINI`, net `796,919.500028702821 BINI`, matching rank 12 snapshot balance.
- Rank 17 is excluded because it has material two-way PoolManager transfer-flow, not because its snapshot balance is 1.7M.
- Rank 24 is excluded/held because it has direct dust PoolManager interaction and the policy is conservative before mainnet.

## Owner gates before executable mainnet distribution

1. Select final SOURCE_ALLOCATION_ID and matching existing V2 source Safe.
2. Bind every payout row to sourceAllocationId/sourceSafe and set records to PLANNED only after owner approval.
3. Freeze the V1 deprecation / no-double-exposure policy.
4. Run direct distribution manifest validation and Safe proposal simulation on mainnet PLAN mode.
5. Do not broadcast any distribution transaction until Safe package hashes and signer set are explicitly approved.
