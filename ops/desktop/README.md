# desktop

Windows launcher for the pywebview frame (soft require).

Install once: `pip install -r requirements-desktop.txt`. Without that package, use a browser on `http://127.0.0.1:<port>` — OpenClaw still runs in the till.

| File | Owns |
| --- | --- |
| `launch.ps1` | Start the desktop shell against the local till. |
| `install_shortcut.ps1` | Put a shortcut where the operator can find it. |

The till has to be listening on `127.0.0.1` before the window opens. The cook is a different process (`python -m rail`).
