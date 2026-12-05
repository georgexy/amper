"""Legăturile dispozitivelor: lista de excluse de la căutare și mutarea legăturilor vechi găsite automat.

Amper caută dispozitive DOAR la cerere (cerut 2026-12-05): în ghidul de configurare și din „Adaugă dispozitiv”.
În rest nu deschide niciun port serial și nu scanează Bluetooth. Un dispozitiv adăugat rămâne legat fix de legătura
lui (portul /dev/serial/by-id/… sau adresa Bluetooth); dacă nu răspunde, e citit tot acolo, nu căutat în altă parte.

Lista de excluse (<director>/excluded.json): porturi și module pe care căutarea nu le încearcă — respinse („nu e BMS”,
ex. un egalizator activ cu modul „DL-…”) sau marcate „nu atinge” (ex. un Arduino pe USB, care se resetează când i se
deschide portul). Fiecare intrare: {keys: ["uart:/dev/…"] | ["ble:MAC", "name:DL-…"], label, reason, kind, at}.
Fișierul vechi daly-excluded.json (doar module Daly) e preluat la prima citire.
"""
from __future__ import annotations

import json
import logging
import os
import time

log = logging.getLogger(__name__)

STATE_DIR = "/var/lib/amper"
UNTOUCH = "untouch"          # port marcat „nu atinge” în „Adaugă dispozitiv”
REJECTED = "rejected"        # respins la căutare (nu e dispozitivul căutat)


def set_state_dir(path: str) -> None:
    global STATE_DIR
    STATE_DIR = path


def _file() -> str:
    return os.path.join(STATE_DIR, "excluded.json")


def _old_file() -> str:
    return os.path.join(STATE_DIR, "daly-excluded.json")


def is_unlinked(cfg: dict) -> bool:
    """Poziție fără legătură în config (`port: auto`, `REPLACE-…` sau nimic): dispozitiv neconfigurat — nu se citește,
    nu se afișează, nu dă alerte și nu pornește nicio căutare."""
    if str(cfg.get("type", "")).startswith("sim_") or cfg.get("ble"):
        return False
    port = str(cfg.get("port") or "").strip()
    return not port or port == "auto" or "REPLACE-" in port


def link_keys(b: dict) -> set[str]:
    """Cheile după care se recunoaște o legătură: portul serial, adresa și numele Bluetooth."""
    if b.get("ble"):
        out = {f"ble:{str(b['ble']).upper()}"}
        if b.get("name"):
            out.add(f"name:{str(b['name']).upper()}")
        return out
    return {f"uart:{b['port']}"} if b.get("port") else set()


def load_excluded() -> list[dict]:
    try:
        with open(_file(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        return []
    try:                                        # prima citire după actualizare: lista veche (doar Daly)
        with open(_old_file(), encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        return []
    items = [{**x, "kind": x.get("kind") or REJECTED} for x in old if isinstance(x, dict) and x.get("keys")]
    if _save(items):
        try:
            os.replace(_old_file(), _old_file() + ".migrated")
        except OSError:
            pass
    return items


def _save(items: list[dict]) -> bool:
    try:
        tmp = _file() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f, indent=2, ensure_ascii=False)
        os.replace(tmp, _file())
        return True
    except OSError as e:
        log.warning("nu pot salva %s: %s", _file(), e)
        return False


def is_excluded(b: dict) -> bool:
    keys = link_keys(b)
    return any(k in keys for x in load_excluded() for k in x.get("keys", []))


def exclude(b: dict, label: str, reason: str, kind: str = REJECTED) -> list[dict]:
    keys = link_keys(b)
    items = [x for x in load_excluded() if not set(x.get("keys", [])) & keys]
    items.append({"keys": sorted(keys), "label": label, "reason": reason, "kind": kind, "at": int(time.time())})
    _save(items)
    return items


def unexclude(b: dict) -> list[dict]:
    keys = link_keys(b)
    items = [x for x in load_excluded() if not set(x.get("keys", [])) & keys]
    _save(items)
    return items


def allow_again(index: int | None = None) -> list[dict]:
    """„Permite din nou”: scoate o intrare (după poziția din listă) sau pe toate; căutările următoare le încearcă iar."""
    items = load_excluded()
    items = [] if index is None else [x for i, x in enumerate(items) if i != index]
    _save(items)
    return items


def untouched_ports() -> set[str]:
    return {k[5:] for x in load_excluded() for k in x.get("keys", []) if k.startswith("uart:")}


# ---------------------------------------------------------------- legăturile vechi (căutarea automată Daly)
def migrate_auto_links(devices: list[dict], state_dir: str) -> list[dict] | None:
    """Actualizarea de la versiunile cu căutare automată: legăturile din <state_dir>/daly-auto.json devin legături fixe
    în config (Bluetooth: adresa, numele și adresa gazdei; cablu: portul). Pozițiile fără legătură rămân
    neconfigurate. Întoarce lista nouă de dispozitive (de salvat în settings.yaml) sau None dacă nu e nimic de mutat.
    Fișierul vechi devine daly-auto.json.migrated."""
    path = os.path.join(state_dir, "daly-auto.json")
    try:
        with open(path, encoding="utf-8") as f:
            bindings = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        log.warning("%s: nu-l pot citi (%s)", path, e)
        bindings = {}
    out, moved = [], []
    for d in devices:
        b = bindings.get(d.get("id")) if isinstance(bindings, dict) else None
        if d.get("type") == "daly" and is_unlinked(d) and isinstance(b, dict) and (b.get("ble") or b.get("port")):
            d = {k: v for k, v in d.items() if k not in ("port", "ble", "ble_name", "address")}
            if b.get("ble"):
                d["ble"] = str(b["ble"])
                if b.get("name"):
                    d["ble_name"] = str(b["name"])
            else:
                d["port"] = str(b["port"])
            if b.get("address") is not None:
                d["address"] = int(b["address"])
            moved.append(f"{d['id']} → {d.get('ble_name') or d.get('ble') or d.get('port')}")
        out.append(d)
    try:
        os.replace(path, path + ".migrated")
    except OSError as e:
        log.warning("%s: nu-l pot redenumi (%s)", path, e)
    if not moved:
        return None
    log.warning("legăturile găsite automat devin fixe: %s", ", ".join(moved))
    return out
