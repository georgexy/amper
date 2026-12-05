"""Daly: e un BMS pe legătura asta? Folosit DOAR de căutarea la cerere (ghidul și „Adaugă dispozitiv”) și de
`amper scan` / `amper autoconfig`.

Un modul e BMS dacă răspunde cu tensiune plauzibilă și capacitatea din 0x50, sau SOC și Ah rămași nenuli
(`check_bms`). Egalizatoarele active au tot module Bluetooth „DL-…” și răspund la 0x90 cu SOC 0 — nu sunt BMS.
"""
from __future__ import annotations

import logging

from .base import DriverError

log = logging.getLogger(__name__)


def make(cfg: dict, b: dict):
    from .daly import DalyBleDriver, DalyDriver
    c = {**cfg, "address": b.get("address", cfg.get("address"))}
    if c["address"] is None:
        c.pop("address")
    if b["type"] == "uart":
        return DalyDriver({**c, "port": b["port"]})
    return DalyBleDriver({**c, "ble": b["ble"], "ble_name": b.get("name")})


def check_bms(drv) -> tuple[bool, dict]:
    """Răspunde ca un BMS (nu ca un egalizator activ)? Întoarce (da/nu, valorile citite: tensiune, SOC, capacitate,
    Ah rămași, celule). Ridică DriverError dacă nu răspunde deloc la 0x90."""
    from .daly import u16
    d = drv._query(0x90)[0]
    info = {"voltage": u16(d, 0) / 10, "soc": u16(d, 6) / 10}
    for cmd, fn in ((0x50, lambda x: {"capacity_ah": int.from_bytes(x[0:4], "big") / 1000}),
                    (0x93, lambda x: {"remaining_ah": int.from_bytes(x[4:8], "big") / 1000}),
                    (0x94, lambda x: {"cells": x[0], "cycles": u16(x, 5)})):
        try:
            info.update(fn(drv._query(cmd)[0]))
        except (DriverError, OSError):
            pass
    v, soc, cap = info["voltage"], info["soc"], info.get("capacity_ah") or 0
    ok = (5 <= v <= 100 and 0 <= soc <= 100
          and (1 <= cap <= 2000 or (soc > 0 and (info.get("remaining_ah") or 0) > 0)))
    return ok, info


def probe(cfg: dict, b: dict) -> bool:
    """E un BMS Daly pe legătura `b` ({type: uart, port} sau {type: ble, ble, name})? Încearcă ambele adrese de gazdă
    (0x40 și 0x80); adresa bună rămâne în b["address"], valorile citite în b["check"] (le arată aplicația)."""
    for addr in ((0x40, 0x80) if b["type"] == "uart" else (0x80, 0x40)):
        drv = make(cfg, {**b, "address": addr})
        try:
            ok, info = check_bms(drv)
        except (DriverError, OSError):
            continue
        finally:
            drv.close()
        b["check"] = info
        if not ok:
            log.info("%s nu pare BMS (SOC %.0f%%, capacitate %s Ah)", b.get("name") or b.get("port"),
                     info["soc"], info.get("capacity_ah"))
            return False
        b["address"] = addr
        return True
    return False
