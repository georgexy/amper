"""Dispozitivele pe cablu legate de mufa USB fizică (cerut 2026-12-05): /dev/serial/by-path în loc de by-id.
Adaptoarele CH340 fără număr de serie (RS485-ul Seplos, un Arduino Uno clonă) au același nume by-id; by-path e mufa.
Teste cu un Pi „fals”: /dev și /sys construite într-un director temporar."""
import os
import time

import pytest
import yaml

from amper import links, usbports
from amper.drivers.base import DriverError

ROOT = "platform-fd500000.pcie-pci-0000:01:00.0"
CH340 = ("1a86", "7523", None, "USB Serial")
EXAR = ("04e2", "1410", None, "XR21V1410 USB-UART IC")


class FakePi:
    """Mufe USB cu adaptoare: by-path (și „usbv2”), by-id (ca udev: la același nume câștigă ultimul), /sys."""

    def __init__(self, tmp):
        self.dev, self.sys = tmp / "dev", tmp / "sys"
        (self.dev / "serial" / "by-path").mkdir(parents=True)
        (self.dev / "serial" / "by-id").mkdir()
        (self.sys / "class" / "tty").mkdir(parents=True)
        self.n = 0

    def path(self, loc):
        return str(self.dev / "serial" / "by-path" / f"{ROOT}-usb-0:{loc}:1.0-port0")

    def by_id(self, adapter):
        vid, pid, serial, product = adapter
        return str(self.dev / "serial" / "by-id" /
                   f"usb-{vid}_{product.replace(' ', '_')}{'_' + serial if serial else ''}-if00-port0")

    def plug(self, loc, adapter):
        vid, pid, serial, product = adapter
        tty = f"ttyUSB{self.n}"
        self.n += 1
        (self.dev / tty).write_text("")
        usb = self.sys / "devices" / "platform" / "usb1" / "1-1" / f"1-{loc}"
        tdir = usb / f"1-{loc}:1.0" / tty
        tdir.mkdir(parents=True)
        (usb / "idVendor").write_text(vid + "\n")
        (usb / "idProduct").write_text(pid + "\n")
        (usb / "product").write_text(product + "\n")
        if serial:
            (usb / "serial").write_text(serial + "\n")
        (usb / f"1-{loc}:1.0" / "bInterfaceNumber").write_text("00\n")
        # /sys/class/tty/ttyUSBx/device → directorul de sub interfață; urcarea găsește idVendor
        (self.sys / "class" / "tty" / tty).mkdir()
        os.symlink(tdir, self.sys / "class" / "tty" / tty / "device")
        p = self.path(loc)
        os.symlink(f"../../{tty}", p)
        os.symlink(f"../../{tty}", p.replace("-usb-0:", "-usbv2-0:"))
        bid = self.by_id(adapter)
        if os.path.lexists(bid):
            os.unlink(bid)
        os.symlink(f"../../{tty}", bid)
        return p

    def unplug(self, loc):
        p = self.path(loc)
        tty = os.path.basename(os.readlink(p))
        for link in [p, p.replace("-usb-0:", "-usbv2-0:")] + [
                str(x) for x in (self.dev / "serial" / "by-id").iterdir() if os.readlink(x).endswith("/" + tty)]:
            os.unlink(link)
        (self.dev / tty).unlink()


@pytest.fixture
def pi(tmp_path, monkeypatch):
    fp = FakePi(tmp_path)
    monkeypatch.setattr(usbports, "DEV", str(fp.dev))
    monkeypatch.setattr(usbports, "SYS", str(fp.sys))
    links.set_state_dir(str(tmp_path))
    return fp


@pytest.fixture
def opened(monkeypatch):
    """Orice port serial deschis (deschiderea eșuează: nu e un port adevărat)."""
    import serial
    seen = []

    def fake_serial(port, *a, **k):
        seen.append(port)
        raise serial.SerialException(f"{port}: test")
    monkeypatch.setattr(serial, "Serial", fake_serial)
    return seen


def engine_for(tmp_path, devices, **extra):
    from amper.config import DEFAULTS, _merge, validate
    from amper.db import Database
    from amper.drivers.simulator import SimWorld
    from amper.engine import Engine
    from amper.notify import Notifier
    SimWorld._instance = None
    cfg = _merge(DEFAULTS, {"database": str(tmp_path / "amper.db"), "devices": devices, **extra})
    validate(cfg)
    return Engine(cfg, Database(cfg["database"]), Notifier({}))


def seplos(i, port, addr=None):
    return {"id": f"seplos{i}", "name": f"Seplos {i}", "type": "seplos", "port": port, "address": addr or i,
            "baudrate": 19200, "capacity_ah": 100}


# ---------------------------------------------------------------- portul pe înțeles
def test_ports_by_path_label_and_identity(pi):
    a = pi.plug("1.4", CH340)
    b = pi.plug("1.1", EXAR)
    assert usbports.list_ports() == sorted([a, b])                     # fără variantele „usbv2”
    assert usbports.location(a) == "1.4"
    assert usbports.label(a) == "portul USB 1.4 · CH340"
    assert usbports.label(b) == "portul USB 1.1 · Exar XR21V1410"
    assert usbports.identity(a) == {"usb_id": "1a86:7523"}
    pi.unplug("1.4")
    assert usbports.label(a, {"usb_id": "1a86:7523"}) == "portul USB 1.4 · CH340"   # scos: adaptorul știut


# ---------------------------------------------------------------- migrarea by-id → by-path
def test_migration_by_id_to_by_path(tmp_path, pi, opened):
    sep = pi.plug("1.4", CH340)
    inv = pi.plug("1.1", EXAR)
    devs = [seplos(1, pi.by_id(CH340)), seplos(2, pi.by_id(CH340)), seplos(3, pi.by_id(CH340)),
            {"id": "inverter", "name": "Growatt", "type": "growatt_spf", "port": pi.by_id(EXAR)},
            {"id": "pace1", "name": "PACE 1", "type": "pace", "port": str(pi.dev / "serial" / "by-id" / "usb-nelegat"),
             "address": 0, "capacity_ah": 100}]
    (tmp_path / "settings.yaml").write_text(yaml.safe_dump({"devices": devs}))
    eng = engine_for(tmp_path, devs)
    by = {d["id"]: d for d in eng.cfg["devices"]}
    assert all(by[f"seplos{i}"]["port"] == sep and by[f"seplos{i}"]["usb_id"] == "1a86:7523" for i in (1, 2, 3))
    assert by["inverter"]["port"] == inv and by["inverter"]["usb_id"] == "04e2:1410"
    assert by["pace1"]["port"].endswith("/by-id/usb-nelegat")          # nelegat acum: rămâne by-id
    over = yaml.safe_load((tmp_path / "settings.yaml").read_text())
    assert {d["id"]: d["port"] for d in over["devices"]}["seplos1"] == sep
    backups = list((tmp_path / "config-backup").iterdir())
    assert len(backups) == 1 and "by-id" in (backups[0] / "settings.yaml").read_text()   # copia config-ului vechi
    # adaptorul PACE apare mai târziu: se mută în mufa lui fără repornire
    pace = pi.plug("1.3", ("0403", "6001", "A10K1", "FT232R USB UART"))
    eng.cfg["devices"][4]["port"] = eng.devices["pace1"].cfg["port"] = pi.by_id(("0403", "6001", "A10K1", "FT232R USB UART"))
    assert eng.migrate_ports(force=True) == ["pace1"]
    assert eng.devices["pace1"].cfg["port"] == pace and eng.devices["pace1"].driver.port == pace
    assert eng.devices["pace1"].cfg["usb_serial"] == "A10K1"


def test_two_adapters_with_the_same_by_id_are_not_guessed(tmp_path, pi, opened):
    pi.plug("1.4", CH340)                       # RS485-ul Seplos
    pi.plug("1.2", CH340)                       # Arduino Uno clonă: același nume by-id
    by_id = pi.by_id(CH340)
    assert usbports.resolve_by_id(by_id)[0] == "ambiguous"
    eng = engine_for(tmp_path, [seplos(1, by_id)])
    assert eng.cfg["devices"][0]["port"] == by_id                   # nu se ghicește
    with pytest.raises(DriverError, match="Caută din nou"):
        eng.devices["seplos1"].driver.read()
    assert opened == []                                              # niciunul nu e deschis (Arduino-ul nu se resetează)


def test_other_adapter_in_the_socket_is_not_opened(tmp_path, pi, opened):
    port = pi.plug("1.4", CH340)
    eng = engine_for(tmp_path, [seplos(1, port)])
    assert eng.cfg["devices"][0]["usb_id"] == "1a86:7523"
    pi.unplug("1.4")
    pi.plug("1.4", ("2341", "0043", "95735", "Arduino Uno"))       # alt adaptor în aceeași mufă
    with pytest.raises(DriverError, match="alt adaptor"):
        eng.devices["seplos1"].driver.read()
    assert opened == []


# ---------------------------------------------------------------- mutat în altă mufă → alertă → „Caută din nou”
def test_moved_adapter_alert_then_research_moves_group_and_keeps_history(tmp_path, pi, opened, monkeypatch):
    from amper import setup_scan
    from amper.models import PackReading
    old = pi.plug("1.4", CH340)
    inv = pi.plug("1.1", EXAR)
    eng = engine_for(tmp_path, [seplos(1, old), seplos(2, old), seplos(3, old),
                                {"id": "inverter", "name": "Growatt", "type": "growatt_spf", "port": inv}],
                     alerts={"comm_lost_seconds": 60})
    for i in (1, 2, 3):
        eng.db.insert_pack(PackReading(device_id=f"seplos{i}", ts=time.time() - 300, voltage=53.1, soc=80), ts=int(time.time()) - 300)
        st = eng.devices[f"seplos{i}"]
        st.connected, st.last_ok, st.last_ok_mono = True, time.time() - 600, time.monotonic() - 600
    # adaptorul mutat din 1.4 în 1.2
    pi.unplug("1.4")
    new = pi.plug("1.2", CH340)
    pi.plug("1.3", ("2341", "0043", "95735", "Arduino Uno"))        # „nu atinge”: nu se deschide la căutare
    links.exclude({"type": "uart", "port": usbports.list_ports()[2]}, "Arduino", "nu atinge", links.UNTOUCH)
    from amper.alerts import evaluate
    conds = [c for c in evaluate(eng.snapshot(), eng.cfg["alerts"], time.time()) if c.rule == "comm_lost"]
    assert len(conds) == 1 and conds[0].key == f"comm:port:{old}"
    assert "portul USB 1.4 · CH340" in conds[0].message and "mutat în alt port USB" in conds[0].message
    assert conds[0].url == "/?v=device&id=seplos1" and set(conds[0].members) == {"seplos1", "seplos2", "seplos3"}

    probed = []

    def probe(port, only=None, addresses=None):
        probed.append((port, only, addresses))
        return [f'seplos {{"baudrate": 19200, "address": {a}}}' for a in (1, 2, 3)] if port == new else []
    import amper.__main__ as main
    monkeypatch.setattr(main, "probe", probe)
    res = setup_scan.research(eng.cfg, "seplos2")
    assert res["found"] and res["port"] == new and res["label"] == "portul USB 1.2 · CH340"
    assert res["ids"] == ["seplos1", "seplos2", "seplos3"]
    assert [p for p, *_ in probed] == [new]                    # nu invertorul (folosit), nu Arduino-ul („nu atinge”)
    assert probed[0][1] == {"seplos"} and probed[0][2] == [1, 2, 3]    # același tip, adresele lui
    eng.relink({i: {"port": new, **usbports.identity(new)} for i in res["ids"]})
    for i in (1, 2, 3):
        st = eng.devices[f"seplos{i}"]
        assert st.cfg["port"] == new and st.driver.port == new and st.cfg["name"] == f"Seplos {i}"
    assert set(eng.db.last_seen(0)) >= {"seplos1", "seplos2", "seplos3"}       # istoricul rămâne pe aceleași id-uri
    over = yaml.safe_load((tmp_path / "settings.yaml").read_text())
    assert {d["port"] for d in over["devices"] if d["type"] == "seplos"} == {new}
    assert not opened                                           # căutarea a folosit doar probe (simulat)


def test_api_research_and_move_need_password(tmp_path, pi, opened, monkeypatch):
    from tests.test_security_setup import run
    old = pi.plug("1.4", CH340)
    new_holder = {}

    def probe(port, only=None, addresses=None):
        return ['seplos {"baudrate": 19200, "address": 1}'] if port == new_holder.get("p") else []
    import amper.__main__ as main
    monkeypatch.setattr(main, "probe", probe)

    async def steps(c, eng, n):
        import asyncio
        pi.unplug("1.4")
        new_holder["p"] = pi.plug("1.2", CH340)
        await c.post("/api/login", json={"password": "pw-corecta"})
        j = await (await c.post("/api/devices/seplos1/research", json={})).json()
        while j.get("state") == "running":
            await asyncio.sleep(0.05)
            j = await (await c.get("/api/devices/seplos1/research")).json()
        info = await (await c.get("/api/info")).json()
        bad = await c.post("/api/devices/seplos1/move", json={"port": j["port"], "app_password": "gresit"})
        other = await c.post("/api/devices/seplos1/move", json={"port": old, "app_password": "pw-corecta"})
        ok = await c.post("/api/devices/seplos1/move", json={"port": j["port"], "app_password": "pw-corecta"})
        info2 = await (await c.get("/api/info")).json()
        return j, info, bad.status, other.status, ok.status, await ok.json(), info2, n.sent
    j, info, bad, other, ok, okj, info2, sent = run(
        {"web": {"password": "pw-corecta"}, "devices": [{"id": "inv", "name": "Growatt", "type": "sim_growatt"},
                                                        seplos(1, old)]}, steps, tmp_path)
    assert j["found"] and j["label"] == "portul USB 1.2 · CH340"
    assert {d["id"]: d for d in info["devices"]}["seplos1"]["port_label"] == "portul USB 1.4 · CH340"
    assert bad == 403 and other == 409 and ok == 200 and okj["ids"] == ["seplos1"]
    assert {d["id"]: d for d in info2["devices"]}["seplos1"]["port_label"] == "portul USB 1.2 · CH340"
    assert any("Seplos 1: mutat pe portul USB 1.2 · CH340" in m for m in sent)
    assert not opened
