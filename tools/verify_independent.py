"""Independent MMF conformance verification — same-methodology harness.

Reproduces the review protocol used on issue #33 so a second harness run can
be validated here before it is requested:

1. HASH VECTORS — every golden payload/hash is recomputed by a canonicalizer
   written below from the spec text (MMF §5.6, §7; v0.5 draft §2, §6). It
   shares no code with mandata.models / mandata.credentials, so agreement is
   not the implementation checking itself.
2. DECISION VECTORS — the full corpus (spec/vectors + spec/drafts/vectors)
   is run through the reference gate and expected fields are compared.
3. WRONG RULES, ONE AT A TIME — each mutation below is applied and the whole
   corpus re-run; a healthy corpus catches every mutation with >= 1 vector.
   Decision mutations are source transforms exec'd into an isolated globals
   dict (the installed package is untouched). Hash mutations are rule
   variants of the spec-derived canonicalizer.

Usage:  python tools/verify_independent.py [--all|--decisions|--hashes|--mutate]
"""

from __future__ import annotations

import hashlib
import inspect
import json
import math
import sys
import textwrap
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

SPEC = ROOT / "spec" / "vectors"
DRAFT = ROOT / "spec" / "drafts" / "vectors"
GENESIS = "0" * 64


def load(path: Path):
    d = json.loads(path.read_text())
    return d["vectors"] if isinstance(d, dict) else d


# =====================================================================
# Part 1 — canonical form derived from the spec text (not from our code)
# =====================================================================
#
# §5.6: every field is <UTF-8 byte length>:<UTF-8 bytes>, joined by '|'.
# §5.6 field order for a record: event, tx_id, mandate_id, agent, payee,
# amount, currency, allowed, check, status, reference, timestamp_ms, then
# prev_hash.  v0.5 draft §6: a clamped record inserts exactly three fields —
# "true", requested_amount, effective_cap — immediately before prev_hash.
# Draft §2: bounds_hash covers principal, issued_at, parent_mandate_id,
# max_amount, currency, sorted payees, expires_in_days, velocity_limit,
# total_budget-or-empty, budget_window_days, and — only when clamp is true —
# one appended field "true".

def lp(v: str) -> str:
    return f"{len(v.encode('utf-8'))}:{v}"


def lpj(*vs: str) -> str:
    return "|".join(lp(v) for v in vs)


def canon(x) -> str:
    """Shortest round-trip decimal, no exponent, no trailing zeros."""
    d = Decimal(x if isinstance(x, int) else repr(float(x))).normalize()
    s = format(d, "f")
    return "0" if s in ("-0", "") else s


def _minor(a) -> bool:
    return isinstance(a, int) and not isinstance(a, bool) and 0 < a <= 2**53 - 1


def sha256hex(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def record_payload(r: dict, prev: str, mut: str | None = None, ctx: dict | None = None) -> str:
    """Spec-derived canonical serialization of one evidence record.

    ``mut`` names a wrong-rule variant (see HASH_MUTATIONS); ``ctx`` carries
    per-vector scratch state (e.g. which tx_ids had a clamped DECISION).
    """
    fields = [
        r["event"],
        r.get("tx_id", "") or "",
        r["mandate_id"],
        r["agent"],
        r["payee"],
        str(r["amount"]) if _minor(r.get("amount")) else "invalid",
        r.get("currency", "") or "",
        "true" if r["allowed"] else "false",
        r["check"],
        r.get("status", "") or "",
        r.get("reference", "") or "",
        str(math.floor(r["timestamp"] * 1000 + 0.5)),
    ]
    clamped = bool(r.get("clamped"))
    if mut == "amount_requested" and clamped:
        fields[5] = str(r["requested_amount"])

    if mut == "decision_only":
        emit = clamped and r["event"] == "DECISION"
    elif mut == "lifecycle_too":
        prior = ctx and r.get("tx_id") in ctx.get("clamped_txs", ())
        emit = clamped or (prior and r["event"] in ("CLAIM", "SETTLE", "VOID"))
    elif mut == "denial_clamp":
        emit = clamped or (r["event"] == "DECISION" and not r["allowed"])
    elif mut == "false_marker":
        emit = True
    else:
        emit = clamped

    triple = None
    if emit:
        ra, cap = r.get("requested_amount"), r.get("effective_cap")
        if clamped:
            if mut == "swap_req_cap":
                triple = ["true", str(cap), str(ra)]
            elif mut == "omit_marker":
                triple = [str(ra), str(cap)]
            else:
                triple = ["true", str(ra), str(cap)]
        elif mut == "denial_clamp":
            triple = ["true", str(r.get("amount")), str(r.get("amount"))]
        elif mut == "false_marker":
            triple = ["false", "", ""]
        elif mut == "lifecycle_too" and ctx is not None:
            src = ctx["clamped_txs"][r["tx_id"]]
            triple = ["true", str(src[0]), str(src[1])]

    if mut == "after_prevhash" and triple:
        fields += [prev, *triple]
    else:
        if triple:
            fields += triple
        fields.append(prev)

    if ctx is not None and clamped and r["event"] == "DECISION":
        ctx.setdefault("clamped_txs", {})[r["tx_id"]] = (
            r.get("requested_amount"), r.get("effective_cap"))
    return lpj(*fields)


def bounds_payload(inputs: dict) -> bytes:
    """Spec-derived bounds serialization (draft §2) -> bytes hashed into the credential."""
    b = inputs["bounds"]
    vs = [
        inputs["principal"],
        canon(inputs["issued_at"]),
        inputs.get("parent_mandate_id") or "",
        str(b["max_amount"]),
        b["currency"],
        ",".join(sorted(b["allowed_payees"])),
        str(b["expires_in_days"]),
        str(b["velocity_limit"]),
        "" if b.get("total_budget") is None else str(b["total_budget"]),
        str(b["budget_window_days"]),
    ]
    if b.get("clamp"):
        vs.append("true")
    return lpj(*vs).encode()


def cred_payload(mandate_id: str, agent: str, bh: str, expires_at: float) -> bytes:
    return lpj(mandate_id, agent, bh, canon(expires_at)).encode()


# =====================================================================
# Hash vector verification (spec-derived canonicalizer vs stored goldens)
# =====================================================================

HASH_FILES = [SPEC / "evidence.json", DRAFT / "clamp-evidence.json"]
CRED_FILES = [SPEC / "credential.json", DRAFT / "clamp-credential.json"]


def verify_evidence_vectors(mut: str | None = None) -> list[tuple[str, str]]:
    """Recompute every record payload + hash + chain head. Returns (vid, detail) mismatches."""
    fails = []
    for f in HASH_FILES:
        for v in load(f):
            ctx: dict = {}
            prev = GENESIS
            for idx, (r, exp) in enumerate(zip(v["records"], v["expect"], strict=True)):
                payload = record_payload(r, prev, mut=mut, ctx=ctx)
                h = sha256hex(payload)
                if payload != exp["payload"] or h != exp["hash"]:
                    fails.append((v["id"], f"record {idx} payload/hash mismatch"))
                    break
                prev = h
            else:
                if prev != v["head"]:
                    fails.append((v["id"], "head mismatch"))
    return fails


def verify_credential_hashes() -> list[tuple[str, str]]:
    """Positive credential vectors: bounds_payload, bounds_hash, signed payload, signature."""
    from nacl.signing import SigningKey

    fails = []
    for f in CRED_FILES:
        for v in load(f):
            if "credential" in v:  # negative vector — gate behavior, not a hash
                continue
            i = v["inputs"]
            exp = v["expected"]
            bp = bounds_payload(i)
            bh = sha256hex(bp.decode("utf-8"))
            exp_at = i.get("expires_at")
            if exp_at is None:
                exp_at = i["issued_at"] + b_days(i) * 86400
            cp = cred_payload(i["mandate_id"], i["agent"], bh, exp_at)
            sk = SigningKey(bytes.fromhex(v["seed_hex"]))
            sig = sk.sign(cp).signature.hex()
            for name, got, want in (
                ("bounds_payload_hex", bp.hex(), exp["bounds_payload_hex"]),
                ("bounds_hash", bh, exp["bounds_hash"]),
                ("payload_hex", cp.hex(), exp["payload_hex"]),
                ("public_key_hex", sk.verify_key.encode().hex(), v["public_key_hex"]),
                ("signature", sig, exp["signature"]),
            ):
                if got != want:
                    fails.append((v["id"], f"{name} mismatch"))
    return fails


def b_days(i: dict) -> int:
    return i["bounds"].get("expires_in_days", 30)


# =====================================================================
# Part 2 — decision vector runner (uses the reference gate)
# =====================================================================

import importlib

from mandata import (
    Bounds,
    EvidenceLog,
    InMemoryRegistry,
    LifecycleError,
    Mandate,
    delegate,
)

E = importlib.import_module("mandata.enforce")  # module, not the shadowed function
from mandata.credentials import Credential, verify_credential

DECISION_KEYS = {
    "allowed", "check", "status", "replayed",
    "clamped", "requested_amount", "effective_amount", "effective_cap",
}


class UnavailableRegistry:
    def is_revoked(self, mandate_id: str) -> bool:
        raise ConnectionError("registry unreachable")


def build_bounds(b: dict) -> Bounds:
    return Bounds(
        max_amount=b.get("max_amount", 10**9),
        currency=b.get("currency", "GBP"),
        allowed_payees=b.get("allowed_payees", []),
        expires_in_days=b.get("expires_in_days", 30),
        velocity_limit=b.get("velocity_limit", 0),
        total_budget=b.get("total_budget"),
        budget_window_days=b.get("budget_window_days", 30),
        clamp=b.get("clamp", False),
    )


def build_mandate(spec: dict) -> Mandate:
    m = Mandate(
        principal=spec.get("principal", "u"),
        agent=spec.get("agent", "a"),
        bounds=build_bounds(spec.get("bounds", {})),
        issued_at=spec.get("issued_at", 0),
    )
    if "mandate_id" in spec:
        m.mandate_id = spec["mandate_id"]
    if spec.get("revoked"):
        m.revoke()
    return m


def build_registry(spec: dict | None):
    if spec is None:
        return None
    if spec.get("unavailable"):
        return UnavailableRegistry()
    reg = InMemoryRegistry()
    for mid in spec.get("revoked", []):
        reg.revoke(mid)
    return reg


def call_enforce(g: dict, m: Mandate, tx: dict, log: EvidenceLog, registry=None):
    amount = json.loads(tx["amount_json"]) if "amount_json" in tx else tx["amount"]
    return g["enforce"](
        m, tx["payee"], amount, tx.get("currency"),
        at=tx["at"], evidence_log=log, registry=registry, tx_id=tx.get("tx_id"),
    )


def check_decision(d, expect: dict, vid: str) -> str | None:
    checks = {k: val for k, val in expect.items() if k in DECISION_KEYS}
    got = {k: getattr(d, k) for k in checks}
    return None if got == checks else f"{got} != {checks} ({d.reason})"


def check_record(log: EvidenceLog, expect: dict, vid: str) -> str | None:
    for k, val in expect.get("record", {}).items():
        if getattr(log.records[-1], k) != val:
            return f"record.{k} = {getattr(log.records[-1], k)!r} != {val!r}"
    return None


def run_core_vector(v: dict, g: dict) -> list[str]:
    m = build_mandate(v["mandate"])
    reg = build_registry(v.get("registry"))
    log = EvidenceLog()
    for p in v.get("prior_txns", []):
        m.record(p["at"], p["amount"], tx_id=f"prior-{p['at']}")
        m._state.resolve(m.mandate_id, f"prior-{p['at']}")
    expect = v["expect"]
    if expect.get("rejected"):
        try:
            call_enforce(g, m, v["tx"], log, reg)
        except ValueError:
            return [] if not log.records else ["record appended for rejected input"]
        return ["malformed input did not raise ValueError"]
    d = call_enforce(g, m, v["tx"], log, reg)
    fails = []
    if (d.allowed, d.check) != (expect["allowed"], expect["check"]):
        fails.append(f"({d.allowed},{d.check}) != expect ({d.reason})")
    if "then_tx" in v:
        d2 = call_enforce(g, m, v["then_tx"], log, reg)
        e2 = v["then_expect"]
        if (d2.allowed, d2.check) != (e2["allowed"], e2["check"]):
            fails.append(f"then ({d2.allowed},{d2.check}) != expect ({d2.reason})")
    if len(log.records) != (2 if "then_tx" in v else 1):
        fails.append(f"{len(log.records)} records appended")
    if not log.verify_chain():
        fails.append("hash chain invalid")
    return fails


def run_step_vector(v: dict, g: dict, with_registry: bool = False) -> list[str]:
    """delegation / lifecycle / clamp-core / clamp-delegation step format."""
    fails = []
    if "parent" in v:
        mandates = {"parent": build_mandate({"bounds": v["parent"], "issued_at": 0})}
        default_as = "parent"
    else:
        mandates = {"m": build_mandate(v["mandate"])}
        if "mandate2" in v:
            mandates["m2"] = build_mandate(v["mandate2"])
            mandates["m2"]._state = mandates["m"]._state
        default_as = "m"
    reg = build_registry(v.get("registry")) if with_registry or "registry" in v else None
    log = EvidenceLog()
    for step in v["steps"]:
        expect = step.get("expect", {})
        if "revoke" in step:
            mandates[step["revoke"]].revoke()
            continue
        if "delegate" in step:
            source = mandates[step.get("from", "parent")]
            bounds = build_bounds(step["bounds"])
            try:
                child = delegate(source, step["delegate"], bounds, at=1000)
            except ValueError:
                if expect != "invalid":
                    fails.append(f"step delegate {step['delegate']} unexpectedly invalid")
                continue
            if expect == "invalid":
                fails.append(f"step delegate {step['delegate']} should have been invalid")
                continue
            mandates[step["delegate"]] = child
            continue
        if "tx" in step:
            tx = step["tx"]
            # The registry applies to claim-time re-verification in the
            # lifecycle vectors, not to enforce-time checks here.
            d = call_enforce(g, mandates[tx.get("as", default_as)], tx, log)
            err = check_decision(d, expect, v["id"])
            if err:
                fails.append(err)
            err = check_record(log, expect, v["id"])
            if err:
                fails.append(err)
            continue
        before = len(log.records)
        try:
            if "claim" in step:
                c = step["claim"]
                tx = g["claim"](
                    mandates[c.get("as", default_as)], c["tx_id"], c["payee"],
                    c["amount"], c["currency"], evidence_log=log, at=step["at"],
                    registry=reg,
                )
            elif "settle" in step:
                c = step["settle"]
                if isinstance(c, dict):
                    tx = g["settle"](mandates[c.get("as", default_as)], c["tx_id"],
                                     evidence_log=log, at=step["at"])
                else:
                    tx = g["settle"](mandates[default_as], c, evidence_log=log, at=step["at"])
            else:
                c = step["void"]
                m = mandates[c["as"]] if isinstance(c, dict) else mandates[default_as]
                tid = c["tx_id"] if isinstance(c, dict) else c
                tx = g["void"](m, tid, evidence_log=log, at=step["at"],
                               cancellation=step.get("cancellation"))
        except LifecycleError:
            if not expect.get("error"):
                fails.append(f"unexpected rejection: {expect}")
            elif len(log.records) != before + 1 or log.records[-1].event != "REJECTED":
                fails.append("no REJECTED record appended")
            elif "check" in expect and log.records[-1].check != expect["check"]:
                fails.append(f"REJECTED check {log.records[-1].check} != {expect['check']}")
            else:
                err = check_record(log, expect, v["id"])
                if err:
                    fails.append(err)
            continue
        else:
            if expect.get("error"):
                fails.append("expected rejection, transition succeeded")
            elif isinstance(expect, dict) and "status" in expect and tx.status != expect["status"]:
                fails.append(f"status {tx.status} != {expect['status']}")
    if "events" in v and [r.event for r in log.records] != v["events"]:
        fails.append(f"events {[r.event for r in log.records]} != {v['events']}")
    if not log.verify_chain():
        fails.append("hash chain invalid")
    return fails


def run_credential_gate_vectors() -> list[tuple[str, str]]:
    """Negative credential vectors exercise verify_credential (gate behavior)."""
    fails = []
    for f in CRED_FILES:
        for v in load(f):
            if "credential" not in v:
                continue
            i = v.get("inputs") or v["mandate_inputs"]
            m = build_mandate(i)
            m.parent_mandate_id = i.get("parent_mandate_id") or None
            cred = Credential(**v["credential"])
            ok, _ = verify_credential(cred, m, v["principal_public_key_hex"], at=m.issued_at + 100)
            if ok is not v["expected"]["valid"]:
                fails.append((v["id"], f"valid={ok}, expected {v['expected']['valid']}"))
    return fails


def run_all_decisions(g: dict | None = None) -> dict[str, list[str]]:
    """Returns {vector_id: [failures]} — empty dict means every vector passed."""
    g = g or vars(E)
    fails: dict[str, list[str]] = {}
    for v in load(SPEC / "core.json"):
        r = run_core_vector(v, g)
        if r:
            fails[v["id"]] = r
    for f, wr in ((SPEC / "delegation.json", False), (SPEC / "lifecycle.json", True),
                  (DRAFT / "clamp-core.json", True), (DRAFT / "clamp-delegation.json", False)):
        for v in load(f):
            r = run_step_vector(v, g, with_registry=wr)
            if r:
                fails[v["id"]] = r
    for vid, msg in run_credential_gate_vectors():
        fails.setdefault(vid, []).append(msg)
    return fails


# =====================================================================
# Part 3 — wrong rules, one at a time
# =====================================================================

def mutated_gate(sites: list[tuple[str, str, str]]) -> dict:
    """Exec source-mutated functions into an isolated globals dict.

    The entry points (enforce/claim/settle/void) are re-exec'd into the same
    dict so their global references — including any mutated helper such as
    _evaluate — resolve inside it. The installed module is never touched.
    """
    g = dict(vars(E))
    mutated = {}
    for func, old, new in sites:
        src = inspect.getsource(getattr(E, func))
        assert old in src, f"anchor not found in {func}: {old[:60]!r}"
        mutated[func] = src.replace(old, new, 1)
    for fname in dict.fromkeys([*mutated, "enforce", "claim", "settle", "void"]):
        src = mutated.get(fname) or inspect.getsource(getattr(E, fname))
        exec(textwrap.dedent(src), g)  # noqa: S102 - intentional: mutated gate in isolated namespace
    return g


# (name, [(function, old, new), ...], one-line description of the wrong rule)
DECISION_MUTATIONS = [
    # -- clamp-specific wrong rules ------------------------------------
    ("clamp_always",
     [("_evaluate", "if not mandate.bounds.clamp:", "if False:")],
     "over-cap clamps regardless of the leaf's clamp flag"),
    ("clamp_ignored",
     [("_evaluate", "if not mandate.bounds.clamp:", "if True:")],
     "clamp flag ignored — over-cap always denied"),
    ("clamp_ancestor_governs",
     [("_evaluate", "if not mandate.bounds.clamp:", "if not chain[-1].bounds.clamp:")],
     "the root's clamp governs instead of the leaf's"),
    ("cap_is_max",
     [("_evaluate",
       "cap = min(node.bounds.max_amount for node in chain)",
       "cap = max(node.bounds.max_amount for node in chain)")],
     "effective cap resolves to the chain maximum, not minimum"),
    ("budget_uses_requested",
     [("_evaluate",
       "if spent + eff_amount > MAX_AMOUNT or spent + eff_amount > budget:",
       "if spent + amount > MAX_AMOUNT or spent + amount > budget:")],
     "budget check runs on the requested amount, not the effective one"),
    ("clamped_check_within",
     [("_evaluate",
       '            "CAP_EXCEEDED",\n            f"amount {amount} exceeds cap {eff_cap}',
       '            "WITHIN",\n            f"amount {amount} exceeds cap {eff_cap}')],
     "a clamped authorization reports check WITHIN"),
    ("clamped_denies",
     [("_evaluate",
       '            True,\n            "CAP_EXCEEDED",\n            f"amount {amount} exceeds cap {eff_cap}',
       '            False,\n            "CAP_EXCEEDED",\n            f"amount {amount} exceeds cap {eff_cap}')],
     "a clamped authorization is returned denied"),
    ("reserve_requested",
     [("enforce",
       "record(node.mandate_id, at, eff_amount, tx_id)",
       "record(node.mandate_id, at, amount, tx_id)")],
     "the requested amount is reserved, not the effective one"),
    ("record_amount_requested",
     [("enforce", "rec_amount = eff_amount", "rec_amount = stored_amount")],
     "the record/decision carries the requested amount when clamped"),
    ("clamp_fields_on_denial",
     [("_evaluate",
       'return False, "BUDGET", f"{_label(node, mandate)} budget {budget} would be exceeded", None, None',
       'return False, "BUDGET", f"{_label(node, mandate)} budget {budget} would be exceeded", eff_amount, eff_cap'),
      ("enforce", "if allowed and eff_cap is not None:", "if eff_cap is not None:")],
     "clamp fields are emitted on a denial after the cap was clamped"),
    ("claim_binds_requested",
     [("claim",
       "(tx.payee, tx.authorized_amount, tx.currency) != (payee, amount, currency)",
       "(tx.payee, tx.amount, tx.currency) != (payee, amount, currency)")],
     "claim binds the requested amount, not the effective one"),
    ("clamp_decision_incomplete",
     [("enforce", "clamped=rec_clamped,", "clamped=False,")],
     "stored TxRecord drops the clamp flag — a replay loses the clamp fields"),
    # -- general wrong rules --------------------------------------------
    ("replay_rereserves",
     [("enforce",
       'detail, event = f"idempotent replay of {tx_id} ({prior.status})", "REPLAY"',
       ('detail, event = f"idempotent replay of {tx_id} ({prior.status})", "REPLAY"\n'
        '            for _n in chain: (store or _n._state).record(_n.mandate_id, at, prior.authorized_amount or 0, tx_id)'))],
     "an idempotent replay reserves its amount a second time"),
    ("conflict_overwrites",
     [("enforce",
       'detail = f"tx_id {tx_id} was already used for a different request"',
       ('detail = f"tx_id {tx_id} was already used for a different request"\n'
        '            ledger.put_tx(TxRecord(tx_id, mandate.mandate_id, payee, stored_amount, currency, allowed, check, status))'))],
     "a conflicting retry overwrites the stored request"),
    ("leaf_velocity_only",
     [("_evaluate",
       "for node in chain:\n        limit = node.bounds.velocity_limit",
       "for node in chain[:1]:\n        limit = node.bounds.velocity_limit")],
     "velocity is enforced on the leaf only, not the chain"),
    ("budget_leaf_only",
     [("_evaluate",
       "for node in chain:\n        budget = node.bounds.total_budget",
       "for node in chain[:1]:\n        budget = node.bounds.total_budget")],
     "budget is enforced on the leaf only, not the chain"),
]

# (name, one-line description) — variants of record_payload's clamp rule
HASH_MUTATIONS = [
    ("swap_req_cap", "requested_amount and effective_cap swapped in the triple"),
    ("omit_marker", "the literal 'true' field left out"),
    ("after_prevhash", "the three fields placed after prev_hash"),
    ("amount_requested", "the amount field holds the requested amount"),
    ("decision_only", "clamp fields on DECISION but not on REPLAY"),
    ("lifecycle_too", "clamp fields kept on CLAIM/SETTLE/VOID of a clamped tx"),
    ("false_marker", "a 'false' triple written when the record is not clamped"),
    ("denial_clamp", "clamp fields emitted on a denial record"),
]


# =====================================================================
# Report
# =====================================================================

def main() -> int:
    args = set(sys.argv[1:]) or {"--all"}
    all_ = "--all" in args
    rc = 0

    if all_ or "--decisions" in args:
        fails = run_all_decisions()
        total = (len(load(SPEC / "core.json")) + len(load(SPEC / "delegation.json"))
                 + len(load(SPEC / "lifecycle.json")) + len(load(DRAFT / "clamp-core.json"))
                 + len(load(DRAFT / "clamp-delegation.json")))
        neg = sum(1 for f in CRED_FILES for v in load(f) if "credential" in v)
        print(f"DECISION VECTORS: {total - len(fails) + neg}/{total + neg} pass "
              f"({total} JSON decision vectors + {neg} credential-gate verdicts)")
        for vid, msgs in sorted(fails.items()):
            for m in msgs:
                print(f"  FAIL {vid}: {m}")
                rc = 1

    if all_ or "--hashes" in args:
        fails = verify_evidence_vectors()
        recs = sum(len(v["records"]) for f in HASH_FILES for v in load(f))
        print(f"EVIDENCE HASH VECTORS: {recs - len(fails)}/{recs} records reproduce")
        for vid, msg in fails:
            print(f"  FAIL {vid}: {msg}")
            rc = 1
        cfails = verify_credential_hashes()
        print(f"CREDENTIAL HASH VECTORS: {'all reproduce' if not cfails else 'FAIL'}")
        for vid, msg in cfails:
            print(f"  FAIL {vid}: {msg}")
            rc = 1

    if all_ or "--mutate" in args:
        print("\nWRONG RULES, ONE AT A TIME")
        print("decisions:")
        caught_all = True
        for name, sites, desc in DECISION_MUTATIONS:
            g = mutated_gate(sites)
            fails = run_all_decisions(g)
            ids = sorted(fails)
            print(f"  {name:24s} {desc}")
            print(f"  {'':24s} caught by: {', '.join(ids) if ids else 'NOTHING — CORPUS GAP'}")
            if not ids:
                caught_all = False
                rc = 1
        print("hashes:")
        for name, desc in HASH_MUTATIONS:
            fails = verify_evidence_vectors(mut=name)
            ids = sorted({vid for vid, _ in fails})
            print(f"  {name:24s} {desc}")
            print(f"  {'':24s} caught by: {', '.join(ids) if ids else 'NOTHING — CORPUS GAP'}")
            if not ids:
                caught_all = False
                rc = 1
        if caught_all:
            print("every wrong rule is caught by the corpus")

    return rc


if __name__ == "__main__":
    raise SystemExit(main())
