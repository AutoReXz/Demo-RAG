# Architecture and request lifecycle

[Back to the project README](../README.md)

## Startup and data boundary

Streamlit caches an assistant service per application process. The service loads settings, reads the workbook with OpenPyXL, joins catalog and stock rows by part ID, and builds the part and document indexes in memory. Missing required sheets, duplicate catalog IDs, unsupported equipment labels, and malformed price, stock, or date fields stop loading. Extra price rows and unknown customer model labels can produce warnings. The abbreviated workbook digest identifies the snapshot in the UI, audit records, and evaluation reports. Restart the app after replacing a workbook or changing provider configuration.

## Processing a turn

1. **Validate and screen.** Normalize and length-check the input, enforce a per-session message limit, then apply pattern-based redaction and checks for injection-like instructions, privacy requests, and safety incidents. The kill switch routes eligible messages to staff. Safety incidents can create a high-priority local record before retrieval.
2. **Resolve direct signals.** Apply conversation continuation logic for pending choices, missing equipment, and order quantities. Try explicit part-code matching before optional intent routing. For a name lookup, the unit can come from the current message, session memory, or the selected demo profile.
3. **Choose a route.** With the structured router enabled, the prompt includes a known part/topic vocabulary, recent history, selected slots, and candidate labels. Pydantic validates the result’s structure. Application checks ground equipment against the message or remembered model, part words against message or part context, topic against shared document terms, quantities against text, and choices against the presented list. The rules can override risk-sensitive intents. A failed or unusable router decision leads to rules. Disabling the router permits the older structured classifier, which also has a rule-based fallback.
4. **Retrieve and act.** Part lookups use code keys or name terms with equipment constraints. Document lookups use title-weighted BM25, unit filtering, and clarification for ambiguous matches. The assistant formats workbook-backed facts and makes workflow decisions in Python. Missing or stale evidence can lead to clarification or handoff. Ticket creation stays in the application.
5. **Compose and record.** Eligible part and document answers may be rewritten by a model. The guard checks the normalized set of number and part-code tokens, possible added links, and selected promises against the draft. The draft is used whenever the rewrite is unavailable or rejected. The assistant appends an audit event and returns the reply and trace to Streamlit.

## Session and order state

Equipment, the focused part, pending queries, candidate lists, order state, and recent history live in the Streamlit session. The router consumes up to six recent turns. Part/topic slots and candidate references have a four-turn reuse window. Equipment and other session fields have their own lifetimes. Resetting the chat starts a new conversation, while the app’s shared service and local logs persist.

The application records a `pesanan` request when the user gives a supported quantity for a resolved part with fresh positive demo stock. The same flow checks for recent duplicate requests in that session. Out-of-stock or oversized requests can go to staff, and stale inventory is flagged for confirmation. The ticket stores the requested quantity and uses the status `Menunggu staf` (waiting for staff). The prototype’s workflow ends at recording the ticket. Payment, stock reservation, fulfilment, and staff communication happen outside the app.

## Privacy and storage boundaries

- Request audits and ticket summaries redact common email, phone, identity-number, and account-number patterns. Names, locations, unexpected formats, and other identifiers may remain. Streamlit also displays the original typed messages in the active chat and can show model details in traces. Use synthetic data only.
- Audit events include a keyed HMAC session reference, route, part or ticket references, workbook version, a truncated redacted message, and elapsed time. The default key is generated for the running app and changes on restart. `AUDIT_SALT` supplies a stable key for local correlation when configured.
- The default `LOG_DIR` is `logs/`. The app writes `audit.jsonl` and `tiket.jsonl`, each rolling to a single `.1` file once its size crosses the threshold. The ticket tab shows tickets collected in the current session. File writes are local, and locking is scoped to the writer instance.
- The Streamlit resource is shared across sessions. The router toggle updates settings on that cached assistant, so concurrent sessions can affect the effective routing mode. Demo profile selection is a simulation rather than authentication.
- Gemini receives relevant prompt context and, when rewriting is enabled, the draft. The app applies pattern checks as heuristics. Shared deployment would need access control, an explicit data retention policy, verified data sources, and stronger isolation.
