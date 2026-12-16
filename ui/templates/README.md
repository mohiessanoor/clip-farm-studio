# templates

One page, `index.html`. Pico CSS and HTMX (including the SSE extension) load from their CDNs. `door/page.py` renders this file. The window in `ui/window.py` only frames the till.

Search, confirm, and the job stream are HTMX swaps against the till. This file does not cook.
