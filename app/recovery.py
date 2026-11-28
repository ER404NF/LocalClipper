"""Safety net for coding crew changes. The crew can read this file but never change it.

How a bad change gets undone, even when it breaks the app:
1. apply() writes data/pending_change.json (which change, and the version before it).
2. The screens confirm they loaded (POST /api/recovery/ok) and the marker is cleared.
3. If the engine dies right after an apply, the desktop app (ClipperLocal.exe, which the crew can't touch) reverts
   the change with git and starts the engine again.
4. If the engine runs but the screens never confirm, the desktop app opens the recovery page (/recover).
5. "ClipperLocal (safe mode)" in the Start menu always opens the recovery page, and running the installer again
   restores the original app files."""
import json
import subprocess
import time

from . import config

MARKER = config.DATA / "pending_change.json"
ROLLBACK_NOTE = config.DATA / "rollback.json"
GIT = ["git", "-c", "user.name=ClipperLocal safety", "-c", "user.email=safety@clipperlocal.local"]


def mark_pending(cid: int, before: str, after: str):
    MARKER.write_text(json.dumps({"cid": cid, "before": before, "after": after, "at": time.time()}), encoding="utf-8")


def confirm_ok() -> dict:
    """The screens loaded fine after a change: the change is accepted."""
    note = None
    if ROLLBACK_NOTE.exists():
        try:
            note = json.loads(ROLLBACK_NOTE.read_text(encoding="utf-8"))
        except Exception:
            note = None
        ROLLBACK_NOTE.unlink(missing_ok=True)
    MARKER.unlink(missing_ok=True)
    return {"ok": True, "rolled_back": note}


def _git(*args) -> subprocess.CompletedProcess:
    return subprocess.run(GIT + list(args), cwd=config.ROOT, capture_output=True, text=True)


def history(limit: int = 15) -> list[dict]:
    out = _git("log", f"-{limit}", "--first-parent", "--format=%h|%cr|%s").stdout
    return [dict(zip(("sha", "when", "what"), line.split("|", 2))) for line in out.splitlines() if line.count("|") >= 2]


def undo_last_change() -> dict:
    """Revert the newest applied coding crew change (works without the crew or the normal screens)."""
    from . import db
    ch = db.one("SELECT * FROM changes WHERE status='applied' ORDER BY id DESC LIMIT 1")
    if not ch:
        return {"error": "No applied coding crew change to undo."}
    p = _git("revert", "--no-edit", "-m", "1", ch["commit_sha"])
    if p.returncode != 0:
        _git("revert", "--abort")
        return {"error": f"git couldn't undo it: {(p.stderr or p.stdout)[-300:]}"}
    db.q("UPDATE changes SET status='undone' WHERE id=?", (ch["id"],))
    MARKER.unlink(missing_ok=True)
    return {"ok": True, "undone": ch["id"], "request": ch.get("request", "")}


def page() -> str:
    rows = "".join(f"<tr><td><code>{h['sha']}</code></td><td>{h['when']}</td><td>{h['what']}</td></tr>" for h in history())
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>ClipperLocal · Recovery</title>
<style>body{{background:#0A0A0A;color:#F2EEE3;font:15px/1.5 Inter,Segoe UI,sans-serif;max-width:760px;margin:40px auto;padding:0 20px}}
h1{{font-size:22px}} .card{{border:1px solid #333;border-radius:12px;padding:18px;margin:16px 0}}
button{{background:#2F7BFF;color:#fff;border:0;border-radius:8px;padding:10px 16px;font-size:15px;cursor:pointer}}
button.alt{{background:#222;border:1px solid #444}} td{{padding:4px 10px;border-bottom:1px solid #222;font-size:13px}}
#msg{{margin-top:10px;color:#9fd}} code{{color:#B5B0A4}}</style></head><body>
<h1>ClipperLocal · Recovery</h1>
<p>If the app broke after a coding crew change, undo it here. Your clips, accounts and settings are not affected.</p>
<div class="card"><b>Undo the last coding crew change</b><p>Puts the app back to how it was before the newest applied change.</p>
<button onclick="undo()">Undo last change</button> <button class="alt" onclick="location.href='/'">Back to the app</button>
<div id="msg"></div></div>
<div class="card"><b>Still broken?</b><p>Run <b>ClipperLocal-Setup.exe</b> again (Start menu → <i>Repair or update ClipperLocal</i>).
It puts back the original app files and keeps your data.</p></div>
<div class="card"><b>Recent versions of the app</b><table>{rows}</table></div>
<script>
async function undo(){{
  const m=document.getElementById('msg'); m.textContent='Undoing…';
  const r=await (await fetch('/api/recovery/undo-last',{{method:'POST'}})).json();
  if(r.error){{m.textContent=r.error;return}}
  m.textContent='Undone. Restarting the engine…';
  try{{ if(window.__TAURI__) await window.__TAURI__.core.invoke('restart_engine'); else await fetch('/api/restart',{{method:'POST'}}); }}catch(e){{}}
  setTimeout(()=>location.href='/',6000);
}}
</script></body></html>"""
