"""Mandata as an MCP server — bounded spending authority for any MCP-capable agent.

Exposes the MMF lifecycle as tools: issue a mandate, enforce a proposed
payment, claim for dispatch, settle or void, and verify the evidence chain.
An agent wired to this server can request bounded authority and propose
payments; the gate decides.

    pip install mandata mcp
    python integrations/mcp/server.py          # stdio transport

Client config (Claude Desktop / any MCP client):

    {"mcpServers": {"mandata": {"command": "python",
      "args": ["integrations/mcp/server.py"]}}}

Deployment note (MMF §5.3): this server holds the mandate and the evidence
log — run it where the authority should live, not inside the agent's process.
The rail credential still belongs behind whatever dispatch path claims
transactions; the gate proves nothing reached a rail it should not have.
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from mandata import Bounds, EvidenceLog, InMemoryRegistry, Mandate, enforce
from mandata.enforce import LifecycleError, claim, settle, void

mcp = MCPServer("mandata")

log = EvidenceLog()
registry = InMemoryRegistry()
mandates: dict[str, Mandate] = {}


def _mandate(mandate_id: str) -> Mandate:
    if mandate_id not in mandates:
        raise ValueError(f"unknown mandate {mandate_id!r} — issue one first")
    return mandates[mandate_id]


@mcp.tool()
def issue_mandate(
    principal: str,
    agent: str,
    max_amount: int,
    currency: str,
    allowed_payees: list[str] | None = None,
    expires_in_days: int = 30,
    velocity_limit: int = 0,
    total_budget: int | None = None,
) -> dict:
    """Issue a signed-bounds mandate delegating bounded spending authority.

    Amounts are integers in minor units (pence for GBP, cents for USD,
    smallest atomic unit of the currency). Returns the mandate_id the other
    tools take.
    """
    m = Mandate(
        principal=principal,
        agent=agent,
        bounds=Bounds(
            max_amount=max_amount,
            currency=currency,
            allowed_payees=allowed_payees or [],
            expires_in_days=expires_in_days,
            velocity_limit=velocity_limit,
            total_budget=total_budget,
        ),
    )
    mandates[m.mandate_id] = m
    return {"mandate_id": m.mandate_id, "agent": agent, "max_amount": max_amount}


@mcp.tool()
def enforce_payment(mandate_id: str, payee: str, amount: int, currency: str, tx_id: str) -> dict:
    """Evaluate a proposed payment against the mandate — BEFORE any rail call.

    Deterministic: same state + same input = same decision. Every outcome,
    including denials, is appended to the hash-chained evidence log. tx_id is
    the rail's idempotency key so retries are recognized, not re-charged.
    """
    d = enforce(
        _mandate(mandate_id),
        payee=payee,
        amount=amount,
        currency=currency,
        tx_id=tx_id,
        evidence_log=log,
        registry=registry,
    )
    return {
        "allowed": d.allowed,
        "check": d.check,
        "reason": d.reason,
        "status": d.status,
        "tx_id": d.tx_id,
        "replayed": d.replayed,
    }


@mcp.tool()
def claim_payment(mandate_id: str, tx_id: str, payee: str, amount: int, currency: str) -> dict:
    """Bind an AUTHORIZED decision to the exact rail instruction that will run.

    The rail instruction must equal what the gate approved — same payee,
    amount, currency — or the claim is rejected and evidence records it.
    """
    try:
        tx = claim(
            _mandate(mandate_id),
            tx_id,
            payee,
            amount,
            currency,
            evidence_log=log,
            registry=registry,
        )
    except LifecycleError as e:
        return {"claimed": False, "error": str(e)}
    return {"claimed": True, "tx_id": tx.tx_id, "status": tx.status}


@mcp.tool()
def settle_payment(mandate_id: str, tx_id: str) -> dict:
    """Confirm a CLAIMED payment settled on the rail — completes the lifecycle."""
    try:
        tx = settle(_mandate(mandate_id), tx_id, evidence_log=log)
    except LifecycleError as e:
        return {"settled": False, "error": str(e)}
    return {"settled": True, "tx_id": tx.tx_id, "status": tx.status}


@mcp.tool()
def void_payment(mandate_id: str, tx_id: str, confirmed_rail_cancelled: bool = False) -> dict:
    """Release a reservation when the payment will not run.

    Voiding a CLAIMED transaction requires proof the rail did not execute:
    pass confirmed_rail_cancelled=true with a cancellation reference.
    """
    try:
        tx = void(
            _mandate(mandate_id),
            tx_id,
            evidence_log=log,
            confirmed_rail_cancelled=confirmed_rail_cancelled,
        )
    except LifecycleError as e:
        return {"voided": False, "error": str(e)}
    return {"voided": True, "tx_id": tx.tx_id, "status": tx.status}


@mcp.tool()
def revoke_mandate(mandate_id: str) -> dict:
    """Withdraw the mandate — every subsequent enforce denies with REVOKED."""
    _mandate(mandate_id).revoke()
    registry.revoke(mandate_id)
    return {"revoked": True, "mandate_id": mandate_id}


@mcp.tool()
def verify_evidence() -> dict:
    """Recompute the hash chain over every recorded decision and return its head."""
    return {
        "records": len(log.records),
        "chain_valid": log.verify_chain(),
        "head": log.records[-1].hash if log.records else None,
    }


if __name__ == "__main__":
    mcp.run()
