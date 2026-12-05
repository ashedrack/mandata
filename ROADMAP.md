# Roadmap

Where Mandata is going after v0.3.24, and what is deliberately out of scope.

## Status: v0.3.24 (frozen)

- Spec frozen; 110 JSON decision vectors + 5 credential-gate verdicts
- Two byte-identical implementations (Python `mandata`, TypeScript `@ashedrack/mandata`)
- Two independent conformance audits published
- DOI-archived software (Zenodo concept DOI `10.5281/zenodo.24247673`)
- Clamp semantics merged to main (K/KD/KE vectors), part of the v0.4 line

## Phase 1 — verification surface (weeks)

Work that makes the existing corpus and evidence easier to check without
trust in us.

- **Self-contained evidence receipts.** A single JSON artifact carrying the
  mandate hash, the decision chain and the anchor head, verifiable offline
  with no repo access. `tools/verify_independent.py` already does most of
  the work; the receipt makes it portable.
- **Hosted public verifier.** Upload a receipt or evidence log at
  mandataformat.dev and get an independent replay verdict. Same function as
  the CLI tool, zero install.
- **Standards mapping.** Public crosswalk between MMF controls and the
  frameworks integrators actually get asked about: PCI DSS, PSD2/SCA, DORA,
  FFIEC guidance, EU AI Act. States control relationships, not compliance
  claims — same discipline as the corpus.

## Phase 2 — research track (months)

Work that extends what the format can claim, published as drafts before any
commitment to implement.

- **Formal authority-amplification model.** A bounded state-space model of
  delegation and succession semantics, designed to be falsifiable: can
  individually-valid delegations compose into authority that was never
  granted? The moxclaw mutation work found five escapes the corpus missed;
  a formal model generalizes that methodology from testing to discovery.
- **Non-payment consequence drafts.** MMF's mandate semantics generalized
  to other consequential actions — information release, non-financial API
  calls with side effects, recurring/subscription authority. Drafts first;
  no implementation commitment implied.
- **Transparency anchoring.** `anchoring` already exists in the reference
  implementation. Specify a witness/anchor format so evidence-chain heads
  can be notarized in a public transparency log — independent reconstruction
  without trusting the operator's storage.

## Phase 3 — interop (positioning)

- **Verifiable-credential binding.** The KC credential layer exists; bind
  mandate issuance and delegation to W3C Verifiable Credentials so authority
  can be presented to parties that never met the issuer.
- **Registry federation.** Today a registry is a single operator's
  revocation list. Specify how independent registries cross-post revocation
  state so a mandate killed anywhere is dead everywhere.

## Non-goals

- **Being a payment rail.** Mandata decides whether money may move; it never
  moves it. Rails are adapters.
- **Model-side safety.** MMF assumes the agent can be fully compromised —
  prompt injection, jailbreaks, model alignment are someone else's problem.
  The gate holds regardless.
- **Universal consequence coverage.** MMF covers spending authority. Other
  consequence classes are drafts until they prove the same corpus
  discipline.
- **Replacing existing controls.** Mandata sits alongside identity, IAM,
  fraud scoring and risk engines — it is the artifact that carries the
  decision, not the system that makes every decision.
