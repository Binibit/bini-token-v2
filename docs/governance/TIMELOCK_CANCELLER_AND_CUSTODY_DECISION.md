# Timelock Canceller and Safe Custody Decision

Status: `OWNER_DECISION_REQUIRED`
Evidence date: 2026-10-08
Applies to: deployed Ethereum BINI V2 Timelock and Safe topology

This document is a decision package, not a transaction proposal. It authorizes
no owner rotation, role grant/revoke, threshold change, token operation or
broadcast.

## Verified current state

- Timelock: `0xa3A7bBf07D49F66F00E298bac81A1d791E389E53`, minimum delay 48 hours.
- Governance Safe: proposer, executor and canceller.
- Security Safe: token emergency pauser; not a Timelock canceller.
- All 12 Ethereum Safes currently use the same three owners and threshold
  2-of-3.

The deployed role model therefore differs from the previously documented
target. More importantly, merely moving `CANCELLER_ROLE` from Governance Safe
to Security Safe would not create independent emergency authority while both
Safes share the same quorum.

## Decision options

| Option | Effect | Security/liveness tradeoff |
|---|---|---|
| A — retain current Governance canceller | no on-chain change | simplest and most live, but proposal/execution/cancellation remain concentrated in one quorum |
| B — Security Safe becomes sole canceller | grant Security, verify, then revoke Governance | matches separation intent only after Security has an independently controlled quorum; loss of that quorum can delay incident cancellation |
| C — both Safes are cancellers | grant Security and retain Governance | improves cancellation availability but does not provide strict separation and broadens emergency authority |

## Recommended target

Option B is the clean target only if independent Security custody is established
first. Until then, Option A should be recorded as the explicit temporary model;
an address-only role shuffle would add operational work without reducing the
shared-key risk.

Independent custody means more than different Safe addresses. At minimum:

1. Security Safe quorum cannot be produced by the same uncontrolled people,
   devices, seed material or password store as Governance quorum.
2. Each owner has a named custody owner, hardware/keystore reference, recovery
   procedure and tested availability; secret values remain outside Git/docs.
3. Threshold/loss scenarios and emergency response time are accepted.
4. Owner changes are simulated against the exact current Safe nonce/topology
   and independently reviewed before any signatures are collected.

## Safe transition sequence for Option B

1. Ratify the target owner set, threshold, custody assignments and recovery
   policy off-chain.
2. Produce a read-only fresh topology/nonce/code-hash attestation for
   Governance Safe, Security Safe and Timelock.
3. Build and simulate the Security Safe owner/threshold change, if any. Bind
   chain, Safe, nonce, calldata and expected post-state to an immutable plan.
4. After separate explicit authorization, execute and receipt-reconcile that
   Safe change. Re-run independent custody/access drills.
5. Build a Timelock role-change package that first grants `CANCELLER_ROLE` to
   the now-independent Security Safe. Simulate queue/execute/cancel behavior.
6. Execute the grant only after its Timelock delay and explicit authorization;
   verify the role on-chain.
7. In a separate operation, revoke Governance Safe's `CANCELLER_ROLE`. Never
   revoke the existing canceller before the replacement is live and tested.
8. Seal receipts, SafeTxHash/operation IDs, blocks and post-state in release
   evidence; update role/topology docs.

No combined shortcut may rotate custody, grant and revoke roles without an
observable recovery point between them.

## Acceptance criteria

- owner signs one option and records rationale;
- Security/Governance custody boundaries and recovery owners are named in the
  private custody register;
- current nonces/topology/code hashes are refreshed;
- exact calldata and simulations are independently reviewed;
- replacement canceller is proven before any revoke;
- every on-chain action has explicit per-action authorization and reconciled
  receipts;
- the canonical role matrix and emergency runbook match final state.

## Decision record

```text
Selected option: ____________________
Temporary state accepted until: _____
Governance custody owner: ___________
Security custody owner: _____________
Recovery approver: __________________
Decision rationale/evidence link: ___
Approved by/date: ___________________
```
