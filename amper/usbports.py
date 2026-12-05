"""Porturile seriale USB, legate de mufa fizică (cerut 2026-12-05).

De ce nu /dev/serial/by-id: numele de acolo vine din adaptor (producător, model, număr de serie). Adaptoarele fără număr
de serie (CH340: RS485-ul Seplos, dar și un Arduino Uno clonă) primesc ACELAȘI nume, deci Amper ar putea deschide
Arduino-ul în locul Seplos-ului (iar Arduino-ul se resetează când i se deschide portul). /dev/serial/by-path numește
mufa USB în care e băgat adaptorul, deci rămâne același cât timp adaptorul nu e mutat.

Legătura unui dispozitiv pe cablu = portul by-path (varianta „usb-…”, nu „usbv2-…”; udev le face pe amândouă).
În config se păstrează și identitatea adaptorului (`usb_id` vendor:product, `usb_serial` dacă are), pentru afișare și ca
să nu se deschidă un alt adaptor băgat în aceeași mufă. Un dispozitiv mutat în altă mufă nu mai comunică; se leagă din
nou din Setări → Dispozitive → „Caută din nou” (căutare la cerere, doar pentru el).
"""
from __future__ import annotations

import glob
import logging
import os
import re

log = logging.getLogger(__name__)

DEV = "/dev"            # se schimbă în teste
SYS = "/sys"

_LOC = re.compile(r"-usb(?:v2)?-\d+:([\d.]+):\d+\.(\d+)")

# Adaptoarele USB-serial obișnuite (vendor:product → nume scurt)
ADAPTERS = {
    "1a86:7523": "CH340", "1a86:5523": "CH341", "1a86:55d4": "CH9102", "1a86:55d3": "CH343",
    "0403:6001": "FTDI FT232R", "0403:6015": "FTDI FT230X", "0403:6010": "FTDI FT2232", "0403:6011": "FTDI FT4232",
    "10c4:ea60": "CP210x", "067b:2303": "PL2303", "067b:23a3": "PL2303", "04e2:1410": "Exar XR21V1410",
    "2341:0043": "Arduino Uno", "2341:0001": "Arduino Uno",
}

# Ce mufă e fiecare port: NEVERIFICAT pe un Pi real, deci gol (utilizatorul a cerut să nu fie ghicit, 2026-12-05).
# Se completează după confirmarea lui, ex. {"1.1": "albastră, sus"}; până atunci se afișează doar „portul USB 1.4”.
SOCKETS: dict[str, str] = {}


def by_path_dir() -> str:
    return os.path.join(DEV, "serial", "by-path")


def by_id_dir() -> str:
    return os.path.join(DEV, "serial", "by-id")


def is_port(port) -> bool:
    """Legătură pe cablu (port serial), nu Bluetooth / simulare / „auto”."""
    p = str(port or "")
    return p.startswith("/dev/") or p.startswith(DEV.rstrip("/") + "/")


def is_by_id(port: str) -> bool:
    return str(port or "").startswith(by_id_dir() + "/")


def is_by_path(port: str) -> bool:
    return str(port or "").startswith(by_path_dir() + "/")


def list_ports() -> list[str]:
    """Porturile USB-serial de acum, după mufă (by-path, varianta „usb-”). Doar lista: niciun port nu se deschide.
    Fără by-path (alt sistem): /dev/ttyUSB*, /dev/ttyACM*."""
    ports = sorted(p for p in glob.glob(os.path.join(by_path_dir(), "*")) if "-usbv2-" not in os.path.basename(p))
    if not ports:
        ports = sorted(glob.glob(os.path.join(DEV, "ttyUSB*")) + glob.glob(os.path.join(DEV, "ttyACM*")))
    return ports


def location(port: str) -> str | None:
    """„1.4” din …-usb-0:1.4:1.0-port0 (calea mufei pe hub-urile USB); interfața, dacă nu e 0: „1.4 (2)”."""
    m = _LOC.search(os.path.basename(str(port or "")))
    if not m:
        return None
    return m.group(1) + (f" ({int(m.group(2)) + 1})" if m.group(2) != "0" else "")


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip() or None
    except OSError:
        return None


def info(port: str) -> dict | None:
    """Ce adaptor e acum pe port (din /sys): {tty, usb_id, serial, product, iface}; None dacă portul nu există."""
    if not port or not os.path.exists(port):
        return None
    tty = os.path.basename(os.path.realpath(port))
    node = os.path.realpath(os.path.join(SYS, "class", "tty", tty, "device"))
    out = {"tty": tty, "usb_id": None, "serial": None, "product": None, "iface": None}
    root = os.path.realpath(SYS)
    while node.startswith(root) and node != root:
        if out["iface"] is None and os.path.exists(os.path.join(node, "bInterfaceNumber")):
            out["iface"] = _read(os.path.join(node, "bInterfaceNumber"))
        vid = _read(os.path.join(node, "idVendor"))
        if vid:
            pid = _read(os.path.join(node, "idProduct")) or "0000"
            out.update(usb_id=f"{vid}:{pid}".lower(), serial=_read(os.path.join(node, "serial")),
                       product=_read(os.path.join(node, "product")))
            break
        node = os.path.dirname(node)
    return out


def identity(port: str) -> dict:
    """Câmpurile pentru config: `usb_id` și, dacă adaptorul are, `usb_serial`."""
    i = info(port) or {}
    out = {}
    if i.get("usb_id"):
        out["usb_id"] = i["usb_id"]
    if i.get("serial"):
        out["usb_serial"] = i["serial"]
    return out


def adapter_name(usb_id: str | None, product: str | None = None) -> str:
    return ADAPTERS.get(str(usb_id or "").lower()) or (product or "") or (usb_id or "")


def place(port: str) -> str:
    """Doar mufa: „portul USB 1.4” (cu mufa, dacă e confirmată); altfel numele portului."""
    loc = location(port)
    if not loc:
        return os.path.basename(str(port or ""))
    base = loc.split(" ")[0]
    return f"portul USB {loc}" + (f" ({SOCKETS[base]})" if base in SOCKETS else "")


def label(port: str, cfg: dict | None = None) -> str:
    """Portul pe înțeles: „portul USB 1.4 · CH340” (cu mufa, dacă e confirmată). `cfg` dă adaptorul știut când acum
    nu e băgat."""
    cfg = cfg or {}
    i = info(port) or {}
    name = adapter_name(i.get("usb_id") or cfg.get("usb_id"), i.get("product"))
    return " · ".join(x for x in (place(port), name) if x)


def _key(i: dict) -> tuple:
    return (i.get("usb_id"), i.get("serial") or "", i.get("iface") or "0")


def same_name(port: str) -> list[str]:
    """Porturile (by-path) cu un adaptor identic cu cel de pe `port` (același vendor:product, aceeași serie sau fără
    serie, aceeași interfață): udev le dă același nume în by-id, deci by-id nu le poate deosebi."""
    me = info(port)
    if not me or not me.get("usb_id"):
        return []
    return [p for p in list_ports() if is_by_path(p) and _key(info(p) or {}) == _key(me)]


def resolve_by_id(port: str) -> tuple[str, str | None]:
    """Portul by-id → mufa (by-path) unde e acum adaptorul: („ok”, by-path), („missing”, None) dacă nu e legat,
    („ambiguous”, None) dacă sunt mai multe adaptoare cu același nume (nu se ghicește)."""
    if not os.path.exists(port):
        return "missing", None
    if len(same_name(port)) > 1:
        return "ambiguous", None
    real = os.path.realpath(port)
    for p in list_ports():
        if is_by_path(p) and os.path.realpath(p) == real:
            return "ok", p
    return "missing", None


def check(port: str, cfg: dict) -> str | None:
    """Înainte de deschiderea portului: motivul pentru care NU se deschide (alt adaptor în mufă, by-id ambiguu)."""
    if is_by_id(port) and os.path.exists(port) and len(same_name(port)) > 1:
        return (f"mai multe adaptoare cu același nume ({os.path.basename(port)}); "
                "apasă „Caută din nou” la dispozitiv")
    want = str(cfg.get("usb_id") or "").lower()
    if not want or not is_by_path(port):
        return None
    i = info(port)
    if not i or not i.get("usb_id"):
        return None
    if i["usb_id"] != want or (cfg.get("usb_serial") and i.get("serial") and i["serial"] != cfg["usb_serial"]):
        return (f"în {place(port)} e alt adaptor ({adapter_name(i['usb_id'], i.get('product'))}); "
                "adaptorul a fost mutat în alt port USB?")
    return None


def migrate(devices: list[dict]) -> tuple[list[dict] | None, list[str]]:
    """Porturile by-id din config → mufa (by-path) unde e acum adaptorul, cu identitatea lui. Adaptorul nelegat rămâne
    by-id (se mută la prima pornire în care apare); by-id cu mai multe adaptoare identice NU se mută (nu se ghicește:
    dispozitivul cere „Caută din nou”). Întoarce (lista nouă sau None dacă nimic nu s-a schimbat, notele)."""
    out, notes, changed = [], [], False
    for d in devices:
        port = str(d.get("port") or "")
        if is_by_id(port) and "REPLACE-" not in port:
            status, new = resolve_by_id(port)
            if status == "ok":
                d = {**d, "port": new, **identity(new)}
                notes.append(f"{d['id']}: {os.path.basename(port)} → {os.path.basename(new)}")
                changed = True
            elif status == "ambiguous":
                notes.append(f"{d['id']}: {os.path.basename(port)} e pe mai multe adaptoare; rămâne neschimbat")
        elif is_by_path(port) and not d.get("usb_id") and os.path.exists(port):
            ident = identity(port)
            if ident:
                d = {**d, **ident}
                changed = True
        out.append(d)
    return (out if changed else None), notes


def _real(p: str) -> str:
    return os.path.realpath(p) if p and os.path.exists(p) else p


def lookup(port: str, table: dict | set):
    """`port` în `table` (dict sau set de porturi), și când unul e scris by-id iar celălalt by-path: aceeași mufă dacă
    duc la același /dev/tty… . Dict → valoarea găsită sau None; set → True/False."""
    keys = table.keys() if isinstance(table, dict) else table
    hit = port if port in keys else next((k for k in keys if k and _real(k) == _real(port) and os.path.exists(port)), None)
    if isinstance(table, dict):
        return table.get(hit) if hit is not None else None
    return hit is not None
