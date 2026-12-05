# Integrations

Mandata sits between the agent and the rail. These adapters put the gate at
the boundaries where agentic payment traffic already flows.

## LangChain — `mandata.adapters.langchain.guard`

Wrap any tool or callable so the gate decides before it runs:

```python
from mandata.adapters.langchain import guard

safe_pay = guard(mandate, pay_merchant, evidence_log=log)
agent = create_react_agent(llm, tools=[safe_pay])   # or call safe_pay(...)
```

On denial the tool is never invoked; the agent observes a
`{"denied": ..., "check": ...}` dict as tool output. `settle_on_success=True`
completes the DECISION → CLAIM → SETTLE lifecycle around each call —
a raised tool call stays CLAIMED (fail-safe) for operator reconciliation.
Runnable demo: `examples/langchain_guard.py`.

## x402 — `mandata.adapters.x402`

Map x402 `PaymentRequirements` onto mandates and bind settlement to what the
gate approved:

```python
from mandata.adapters import x402

mandate = x402.from_payment_requirements(req, principal, agent)
decision = x402.enforce_requirements(mandate, req, tx_id=req["nonce"])
x402.bind_payment(decision, signed_payload)   # raises PayeeBindingError on mismatch
```

Payee binding (MMF §5.5): the gate evaluates payee and amount from the
server's requirements, never from agent-supplied text, and `bind_payment`
refuses to release a signed payload whose `to`/`value` differ.

## AP2 — `mandata.adapters.ap2`

Gate AP2 `CartMandate`/`PaymentMandate` objects:

```python
from mandata.adapters import ap2

decision = ap2.enforce_cart(mandate, cart)              # tx_id from contents.id
ap2.bind_payment_mandate(decision, payment_mandate)     # binds rail to approval
```

## MCP — `integrations/mcp/server.py`

The gate as an MCP server: `issue_mandate`, `enforce_payment`,
`claim_payment`, `settle_payment`, `void_payment`, `revoke_mandate`,
`verify_evidence`. Any MCP-capable agent gets bounded authority with a
hash-chained audit trail — see `integrations/mcp/README.md`.

## Deployment boundary (MMF §5.3)

Adapters inside the agent's process defend against model error and prompt
injection. For complete mediation against a compromised runtime, run the
gate where the rail credentials live — the secret that produces a valid
rail call should never cross the boundary into the agent.
