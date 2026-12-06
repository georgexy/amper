"""Ce vede un Pi real după o lansare: Updater.check() pe GitHub, de pe o instalare falsă 1.0.0.

Rulează din rădăcina repo-ului: python3 .claude/skills/lansare/scripts/verifica_update.py
Nu instalează nimic; totul într-un dosar temporar.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.getcwd())
from amper.update import Updater  # noqa: E402

CASES = (("beta", None), ("stable", None), ("stable", "georgexy/amper"))
for channel, repo in CASES:
    d = tempfile.mkdtemp(prefix="updchk-")
    os.makedirs(d + "/opt/amper-1.0.0/amper")
    with open(d + "/opt/amper-1.0.0/amper/__init__.py", "w", newline="\n") as f:
        f.write('__version__ = "1.0.0"\n')
    os.symlink(d + "/opt/amper-1.0.0", d + "/opt/amper")
    u = Updater({"update": {"repo": repo, "channel": channel}}, opt_dir=d + "/opt", link=d + "/opt/amper",
                etc_dir=d + "/etc", data_dir=d + "/data", state_dir=d + "/state", notify=lambda *a, **k: None)
    try:
        s = u.check()
        latest = s.get("latest") or {}
        print(f"{channel:7} config={repo or '-':16} → {u.repo}: {latest.get('version')} "
              f"disponibilă={s.get('available')} urgentă={latest.get('urgent', False)}")
    except Exception as e:  # noqa: BLE001
        print(f"{channel:7} config={repo or '-':16} → {u.repo}: EROARE {e}")
