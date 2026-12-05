"""Legăturile dispozitivelor (cerut 2026-12-05): Amper caută DOAR la cerere (ghidul și „Adaugă dispozitiv”).
În rest niciun port serial nou deschis și nicio scanare Bluetooth; un dispozitiv adăugat rămâne legat fix de legătura lui.
Cu legături și porturi false."""
import asyncio
import json
import time

import pytest
import yaml

from amper import links
from amper.config import DEFAULTS, _merge, validate
from amper.drivers import daly, make_driver
from amper.drivers.base import DriverError
from tests.test_drivers import daly_responder


class FakeBleLink:
    """Imită modulul Bluetooth Daly: primește cererea, răspunde cu aceleași cadre ca pe cablu."""

    def __init__(self, target, alive=True):
        self.target, self.alive, self.sent = target, alive, []

    def exchange(self, request, expected, timeout=1.5, done=None):
        self.sent.append(request)
        if not self.alive:
            raise DriverError(f"{self.target}: nu răspunde")
        return daly_responder(request)

    def close(self):
        pass


@pytest.fixture
def fake_ble(monkeypatch):
    links_ = {}

    def make(target):
        links_.setdefault(target, FakeBleLink(target))
        return links_[target]
    import amper.drivers.ble as ble
    monkeypatch.setattr(ble, "BleLink", make)
    return links_


@pytest.fixture
def watch(monkeypatch, tmp_path):
    """Înregistrează orice scanare Bluetooth și orice port serial deschis; porturile „din Pi” se pot schimba din test."""
    seen = {"ble_scans": 0, "opened": [], "ports": []}
    import serial

    import amper.drivers.ble as ble

    def scan(seconds=8):
        seen["ble_scans"] += 1
        return []

    def fake_serial(port, *a, **k):
        seen["opened"].append(port)
        raise serial.SerialException(f"{port}: lipsește (test)")
    monkeypatch.setattr(ble, "scan", scan)
    monkeypatch.setattr(serial, "Serial", fake_serial)
    import glob as glob_mod
    real_glob = glob_mod.glob
    monkeypatch.setattr(glob_mod, "glob", lambda pat: list(seen["ports"]) if pat.startswith("/dev/serial/by-path")
                        else real_glob(pat))
    links.set_state_dir(str(tmp_path))
    return seen


def engine_for(tmp_path, devices, **extra):
    from amper.db import Database
    from amper.drivers.simulator import SimWorld
    from amper.engine import Engine
    from amper.notify import Notifier
    SimWorld._instance = None
    cfg = _merge(DEFAULTS, {"database": str(tmp_path / "amper.db"), "devices": devices, **extra})
    validate(cfg)
    return Engine(cfg, Database(cfg["database"]), Notifier({}))


# ---------------------------------------------------------------- legături fixe
def test_daly_over_bluetooth(fake_ble):
    drv = make_driver({"id": "daly1", "type": "daly", "ble": "AA:BB:CC:DD:EE:01"})
    assert isinstance(drv, daly.DalyBleDriver)
    r = drv.read()
    assert r.voltage == 52.8 and r.current == 12.5 and r.soc == 64.3 and len(r.cells) == 16
    assert r.raw["link"] == "Bluetooth AA:BB:CC:DD:EE:01"
    assert fake_ble["AA:BB:CC:DD:EE:01"].sent[0][1] == 0x80        # adresa gazdei implicită pe Bluetooth


def test_position_without_link_is_unconfigured():
    cfg = {"devices": [{"id": "daly1", "type": "daly"}, {"id": "daly2", "type": "daly", "ble": "DL-A1B2C3"}]}
    validate(cfg)
    assert cfg["devices"][0]["port"] == "auto"
    assert links.is_unlinked(cfg["devices"][0]) and not links.is_unlinked(cfg["devices"][1])
    assert links.is_unlinked({"type": "daly", "port": "/dev/serial/by-id/REPLACE-daly1"})
    assert links.is_unlinked({"type": "seplos", "port": "/dev/serial/by-id/REPLACE-seplos"})
    assert not links.is_unlinked({"type": "sim_daly"})
    with pytest.raises(DriverError, match="neconfigurat"):
        make_driver({"id": "daly1", "type": "daly", "port": "auto"})


def test_engine_never_searches_or_opens_new_ports(tmp_path, watch, fake_ble):
    """Poziții fără legătură + un Daly fix pe cablu + un BMS Bluetooth: în funcționare normală nicio scanare și niciun
    port deschis în afara celui configurat — nici când apare un adaptor USB nou."""
    watch["ports"][:] = ["/dev/serial/by-id/usb-daly-fix"]
    eng = engine_for(tmp_path, [
        {"id": "inv", "name": "Growatt", "type": "sim_growatt"},
        {"id": "daly1", "name": "Daly 1", "type": "daly", "port": "auto", "capacity_ah": 105},
        {"id": "daly2", "name": "Daly 2", "type": "daly", "port": "/dev/serial/by-id/REPLACE-daly2", "capacity_ah": 105},
        {"id": "seplos", "name": "Seplos", "type": "seplos", "port": "/dev/serial/by-id/REPLACE-seplos", "capacity_ah": 100},
        {"id": "daly3", "name": "Daly 3", "type": "daly", "port": "/dev/serial/by-id/usb-daly-fix", "capacity_ah": 105},
        {"id": "daly4", "name": "Daly 4", "type": "daly", "ble": "AA:00:00:00:00:04", "capacity_ah": 105}],
        poll_interval=0.05)
    assert set(eng.devices) == {"inv", "daly3", "daly4"}
    assert eng.unconfigured == ["daly1", "daly2", "seplos"]
    snap = eng.snapshot()
    assert not {"daly1", "daly2", "seplos"} & set(snap["devices"])

    async def go():
        task = asyncio.create_task(eng.run())
        await asyncio.sleep(0.4)
        watch["ports"].append("/dev/serial/by-id/usb-arduino-nou")       # adaptor USB nou: nu se atinge
        await asyncio.sleep(0.6)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    asyncio.run(go())
    assert watch["ble_scans"] == 0
    assert set(watch["opened"]) == {"/dev/serial/by-id/usb-daly-fix"}   # doar portul lui, reîncercat
    assert eng.devices["daly4"].connected                                # Bluetooth fix: citit pe adresa lui
    assert not any(a.cond.device in ("daly1", "daly2", "seplos") for a in eng.alerts.active.values())
    eng.close()


def test_silent_device_is_retried_on_its_link_less_often(tmp_path, watch):
    from amper.engine import DeviceState
    st = DeviceState({"id": "d", "type": "daly"}, None)
    st.error = "nu răspunde"
    assert st.retry_delay(2, mono=1000, started_mono=0) == 2                    # primele 2 ore: ca de obicei
    assert st.retry_delay(2, mono=3 * 3600, started_mono=0) == 30
    assert st.retry_delay(2, mono=7 * 3600, started_mono=0) == 120
    st.last_ok_mono = 7 * 3600 - 60                                              # a răspuns acum un minut
    assert st.retry_delay(2, mono=7 * 3600, started_mono=0) == 2
    st.error = None
    assert st.retry_delay(2, mono=99 * 3600, started_mono=0) == 2

    eng = engine_for(tmp_path, [{"id": "daly1", "name": "Daly 1", "type": "daly",
                                 "port": "/dev/serial/by-id/usb-daly", "capacity_ah": 105}], poll_interval=0.05)
    eng.started_mono = time.monotonic() - 7 * 3600                              # tăcut de 7 ore

    async def go():
        task = asyncio.create_task(eng.poll_device(eng.devices["daly1"]))
        await asyncio.sleep(0.5)
        task.cancel()
    asyncio.run(go())
    assert watch["opened"] == ["/dev/serial/by-id/usb-daly"]                    # o încercare, apoi pauză de 2 minute
    assert watch["ble_scans"] == 0


# ---------------------------------------------------------------- deconectare
def test_disconnect_removes_device_without_search(tmp_path, watch, fake_ble):
    eng = engine_for(tmp_path, [
        {"id": "daly1", "name": "Daly 1", "type": "daly", "ble": "AA:00:00:00:00:01", "ble_name": "DL-A1",
         "capacity_ah": 105},
        {"id": "seplos1", "name": "Seplos 1", "type": "seplos", "port": "/dev/ttyX", "address": 1, "capacity_ah": 100}])
    st = eng.devices["daly1"]
    st.mark_ok(st.driver.read())
    st.connected = True
    from amper.alerts import ActiveAlert, Condition
    c = Condition("comm_lost:daly1", "comm_lost", "daly1", "warning", "Daly 1 nu mai comunică")
    eng.alerts.active[c.key] = ActiveAlert(c, first_seen=0, fired=True,
                                           db_id=eng.db.open_alert(0, "daly1", "comm_lost", "warning", c.message, key=c.key))
    res = eng.disconnect_device("daly1")
    assert res["action"] == "removed" and "daly1" not in eng.devices
    assert [d["id"] for d in res["devices"]] == ["seplos1"]
    assert not eng.alerts.active and not eng.db.open_alerts()
    assert not any("Rezolvat" in m["message"] for m in eng.notifier.sent)
    assert any("Daly 1 a fost deconectat" in m["message"] for m in eng.notifier.sent)
    assert eng.db.settings_log("daly1")[0]["setting"] == "conexiune"
    assert links.load_excluded() == []                  # nu e exclus: se poate adăuga din nou din „Adaugă dispozitiv”
    assert watch["ble_scans"] == 0
    res = eng.disconnect_device("seplos1")
    assert res["action"] == "removed" and not eng.devices


# ---------------------------------------------------------------- migrarea de la căutarea automată
def test_migration_from_daly_auto_json(tmp_path, watch, fake_ble):
    (tmp_path / "daly-auto.json").write_text(json.dumps({
        "daly1": {"type": "ble", "ble": "AA:00:00:00:00:01", "name": "DL-TEST000001", "address": 128},
        "daly2": {"type": "ble", "ble": "AA:00:00:00:00:02", "name": "DL-TEST000002", "address": 64},
        "daly3": {"type": "uart", "port": "/dev/serial/by-id/usb-daly3", "address": 64}}))
    (tmp_path / "daly-excluded.json").write_text(json.dumps([
        {"keys": ["ble:EE:00:00:00:00:01", "name:DL-EGALIZATOR"], "label": "egalizator", "reason": "respins", "at": 1}]))
    eng = engine_for(tmp_path, [
        {"id": "daly1", "name": "Daly 1", "type": "daly", "port": "auto", "capacity_ah": 105},
        {"id": "daly2", "name": "Daly 2", "type": "daly", "port": "/dev/serial/by-id/REPLACE-daly2", "capacity_ah": 105},
        {"id": "daly3", "name": "Daly 3", "type": "daly", "port": "auto", "capacity_ah": 105},
        {"id": "daly4", "name": "Daly 4", "type": "daly", "port": "auto", "capacity_ah": 105},
        {"id": "inv", "name": "Growatt", "type": "sim_growatt"}])
    devs = {d["id"]: d for d in eng.cfg["devices"]}
    assert devs["daly1"]["ble"] == "AA:00:00:00:00:01" and devs["daly1"]["ble_name"] == "DL-TEST000001"
    assert devs["daly1"]["address"] == 0x80 and "port" not in devs["daly1"]
    assert devs["daly2"]["address"] == 0x40 and devs["daly2"]["ble"] == "AA:00:00:00:00:02"
    assert devs["daly3"]["port"] == "/dev/serial/by-id/usb-daly3" and devs["daly3"]["address"] == 0x40
    assert links.is_unlinked(devs["daly4"]) and eng.unconfigured == ["daly4"]
    assert set(eng.devices) == {"daly1", "daly2", "daly3", "inv"}
    assert eng.devices["daly2"].driver.address == 0x40 and eng.devices["daly1"].driver.address == 0x80
    over = yaml.safe_load((tmp_path / "settings.yaml").read_text())
    assert [d["id"] for d in over["devices"]] == ["daly1", "daly2", "daly3", "daly4"]       # fără simulatorul
    assert not (tmp_path / "daly-auto.json").exists() and (tmp_path / "daly-auto.json.migrated").exists()
    # modulele care nu răspund (Pi-ul mutat): nicio căutare
    assert watch["ble_scans"] == 0
    # lista veche de excluse e preluată
    ex = links.load_excluded()
    assert ex[0]["label"] == "egalizator" and ex[0]["kind"] == links.REJECTED
    assert (tmp_path / "excluded.json").exists() and not (tmp_path / "daly-excluded.json").exists()
    # a doua pornire: nimic de mutat
    eng.close()
    assert links.migrate_auto_links(eng.cfg["devices"], str(tmp_path)) is None


# ---------------------------------------------------------------- căutarea la cerere respectă excluse
def test_search_skips_excluded_ports_and_modules(tmp_path, watch, monkeypatch):
    from amper import __main__ as cli
    from amper import setup_scan
    watch["ports"][:] = ["/dev/serial/by-path/usb-arduino", "/dev/serial/by-path/usb-growatt", "/dev/serial/by-path/usb-folosit"]
    links.exclude({"type": "uart", "port": "/dev/serial/by-path/usb-arduino"}, "usb-arduino", "nu atinge", links.UNTOUCH)
    links.exclude({"type": "ble", "ble": "EE:01", "name": "DL-E0E1"}, "egalizator", "respins")
    probed = []

    def probe(port, only=None, addresses=None):
        probed.append(port)
        return ['growatt_spf {"baudrate": 9600}'] if port.endswith("growatt") else []
    monkeypatch.setattr(cli, "probe", probe)
    monkeypatch.setattr(setup_scan, "live_check", lambda item: {})
    cfg = {"devices": [{"id": "x", "name": "X", "type": "seplos", "port": "/dev/serial/by-path/usb-folosit"}]}
    res = setup_scan.scan(cfg, ble_seconds=0)
    assert probed == ["/dev/serial/by-path/usb-growatt"]
    results = {p["short"]: p["result"] for p in res["ports"]}
    assert results["usb-arduino"] == "exclus (nu se atinge)" and results["usb-folosit"] == "folosit de X"
    assert [f["type"] for f in res["found"]] == ["growatt_spf"]

    import amper.drivers.ble as ble
    monkeypatch.setattr(ble, "scan", lambda s=8: [{"address": "EE:01", "name": "DL-E0E1", "rssi": -40},
                                                  {"address": "CC:00", "name": "JK_B2A8S20P", "rssi": -60}])
    assert [f["ble"] for f in setup_scan.scan_ble({"devices": []})["found"]] == ["CC:00"]


def test_build_devices_daly_needs_a_link():
    from amper.setup_scan import build_devices
    with pytest.raises(ValueError, match="alege modulul Bluetooth sau portul"):
        build_devices([{"type": "daly", "capacity_ah": 105}])
    d = build_devices([{"type": "daly", "ble": "AA:00", "address": 64, "capacity_ah": 105}])[0]
    assert d["ble"] == "AA:00" and d["address"] == 64 and "port" not in d


def test_api_ports_untouch_and_no_background_search(tmp_path, watch):
    from tests.test_security_setup import run
    watch["ports"][:] = ["/dev/serial/by-path/usb-arduino", "/dev/serial/by-path/usb-seplos"]

    async def steps(c, eng, n):
        p0 = await (await c.get("/api/devices/ports")).json()
        on = await (await c.post("/api/devices/untouch", json={"port": "/dev/serial/by-path/usb-arduino"})).json()
        ex = await (await c.get("/api/devices/excluded")).json()
        off = await (await c.post("/api/devices/untouch", json={"port": "/dev/serial/by-path/usb-arduino", "on": False})).json()
        bad = await c.post("/api/devices/untouch", json={"port": "/dev/ttyNU"})
        gone = [(await c.post("/api/daly/search")).status, (await c.get("/api/daly/found")).status]
        info = await (await c.get("/api/info")).json()
        return p0, on, ex, off, bad.status, gone, info
    p0, on, ex, off, bad, gone, info = run({"devices": [
        {"id": "inv", "name": "Growatt", "type": "sim_growatt"},
        {"id": "seplos1", "name": "Seplos 1", "type": "seplos", "port": "/dev/serial/by-path/usb-seplos", "capacity_ah": 100},
        {"id": "daly1", "name": "Daly 1", "type": "daly", "port": "auto", "capacity_ah": 105}]}, steps, tmp_path)
    by = {p["short"]: p for p in p0["ports"]}
    assert by["usb-seplos"]["used_by"] == "Seplos 1" and not by["usb-arduino"]["untouch"]
    assert {p["short"]: p["untouch"] for p in on["ports"]}["usb-arduino"] is True
    assert ex["items"][0]["kind"] == "untouch" and ex["items"][0]["keys"] == ["uart:/dev/serial/by-path/usb-arduino"]
    assert not {p["short"]: p["untouch"] for p in off["ports"]}["usb-arduino"]
    assert bad == 404 and all(s in (404, 405) for s in gone)
    assert [d["id"] for d in info["devices"]] == ["inv", "seplos1"]          # daly1 fără legătură: nu se afișează
    assert watch["ble_scans"] == 0 and "/dev/serial/by-path/usb-arduino" not in watch["opened"]
