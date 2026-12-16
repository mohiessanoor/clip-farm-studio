# ui

Stage 6 desktop shell. pywebview loads the till at `http://127.0.0.1` and nowhere else. The window does not cook and does not write the ledger.

**Soft require.** OpenClaw, the HTMX page, and `door/search.py` are core. The native frame (`python -m ui`) needs `pip install -r requirements-desktop.txt`. Without pywebview, open the same page in a browser at the till URL.

The search bar resolves here (`resolve_operator_intent`). The HTTP route that receives the bar is `door/search.py`. The page template is `templates/index.html` (Pico CSS, HTMX, HTMX SSE).

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: [`../tests/ui/`](../tests/ui/README.md). Launcher: [`../ops/desktop/`](../ops/desktop/README.md).

| File | Owns |
| --- | --- |
| `__init__.py` | Package marker. |
| `window.py` | pywebview config. Loopback HTTP only. |
| `__main__.py` | `python -m ui`. The till must already be listening. |
| `openclaw.py` | Closed intents: LINK, FILE, WATCH, QUERY. Confirm gates. Ledger questions. File-sync grant. Optional consult of operator MCP on QUERY. |
| `templates/index.html` | The one page the till renders. |

A link or a file waits for confirmation. WATCH fills the result surface with that job's SSE. QUERY reads. Bare `clear` empties the result surface (`clear_results` in OpenClaw — not a fifth intent, not MCP). There is no fifth intent. MCP is not used to publish, upload, delete, sync, approve, confirm, admit, or execute.

Screenshots of the live bar: [`../docs/ui/`](../docs/ui/). LINK confirm and admission, WATCH, and QUERY inspect lists are also shown in the top-level [`README.md`](../README.md).
