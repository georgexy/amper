"""SOC-ul ales („Calculat de Amper” / „Citit din BMS”) decide alertele, prognoza și rapoartele (cerut 2026-12-07:
„alertele, prognozele și toate datele care țin de SOC se calculează cu valoarea bifată”)."""
import asyncio

from amper import alerts as al
from amper import battery_report, night_report, soc_est
from amper.config import DEFAULTS, _merge
from amper.db import Database
from amper.notify import Notifier

from test_battery_report import report
from test_night_report import DAY0, NAMES, fill, morning_now

A = DEFAULTS["alerts"]


def _engine():
    from amper.drivers.simulator import SimWorld
    from amper.engine import Engine
    SimWorld._instance = None
    cfg = _merge(DEFAULTS, {"database": ":memory:",
                            "devices": [{"id": "inverter", "type": "sim_growatt"}, {"id": "p1", "type": "sim_daly"}]})
    eng = Engine(cfg, Database(":memory:"), Notifier({}))

    async def go():
        tasks = [asyncio.create_task(eng.poll_device(st)) for st in eng.devices.values()]
        for _ in range(50):
            if all(st.last_ok for st in eng.devices.values()):
                break
            await asyncio.sleep(0.1)
        for t in tasks:
            t.cancel()
    asyncio.run(go())
    return eng


def _bms_says_low(eng):
    r = eng.devices["p1"].reading
    r.protections = ["SOC mic (nivel 2)", "Supracurent la descărcare (nivel 2)"]
    r.alarms = ["SOC mic (nivel 1)", "Temperatură mare (nivel 1)"]


def test_soc_flags_are_recognised():
    for t in ("SOC mic (nivel 2)", "SOC mare (nivel 1)", "Capacitate rămasă mică",
              "Protecție: capacitate rămasă prea mică", "capacitate scăzută"):
        assert soc_est.is_soc_flag(t), t
    for t in ("Tensiune celulă mică (nivel 2)", "Supracurent la descărcare (nivel 2)", "Temperatură mare (nivel 1)"):
        assert not soc_est.is_soc_flag(t), t


def test_with_amper_soc_the_bms_soc_signals_are_ignored():
    eng = _engine()
    assert eng.soc_source == "amper"
    _bms_says_low(eng)
    r = eng.snapshot()["devices"]["p1"]["reading"]
    assert r["protections"] == ["Supracurent la descărcare (nivel 2)"]
    assert r["alarms"] == ["Temperatură mare (nivel 1)"]
    assert r["bms_soc_flags"] == ["SOC mic (nivel 2)", "SOC mic (nivel 1)"]
    prot = [c for c in al.evaluate(eng.snapshot(), A, 1000.0) if c.rule == "bms_protection"]
    assert prot and "SOC" not in prot[0].message and "Supracurent" in prot[0].message
    # doar SOC mic → nicio alertă de protecție
    eng.devices["p1"].reading.protections = ["SOC mic (nivel 2)"]
    assert "bms_protection" not in {c.rule for c in al.evaluate(eng.snapshot(), A, 1000.0)}


def test_with_bms_soc_the_bms_signals_count_and_amper_is_ignored():
    eng = _engine()
    eng.set_soc_source("bms")
    _bms_says_low(eng)
    snap = eng.snapshot()
    r = snap["devices"]["p1"]["reading"]
    assert "SOC mic (nivel 2)" in r["protections"] and "bms_soc_flags" not in r
    prot = [c for c in al.evaluate(snap, A, 1000.0) if c.rule == "bms_protection"]
    assert prot and "SOC mic (nivel 2)" in prot[0].message
    # nepotrivirea BMS ↔ Amper e un calcul Amper: nu dă alertă cu sursa „bms”, nici nota „după Amper are…”
    snap["devices"]["p1"]["soc_info"] = dict(soc=60.0, soc_bms=5.0, mismatch="BMS-ul arată 5 %, dar celulele…")
    conds = al.evaluate(snap, A, 1000.0)
    assert "soc_mismatch" not in {c.rule for c in conds}
    assert "după Amper" not in next(c for c in conds if c.rule == "bms_protection").message
    # nepotrivirea nu e alertă nici cu sursa „amper” (cerut 2026-12-08): rămâne doar în soc_info, pe card
    snap["soc_source"] = "amper"
    assert "soc_mismatch" not in {c.rule for c in al.evaluate(snap, A, 1000.0)}
    assert snap["devices"]["p1"]["soc_info"]["mismatch"]


def test_forecast_uses_the_chosen_soc():
    eng = _engine()
    snap = eng.snapshot()
    info = snap["devices"]["p1"]["soc_info"]
    assert eng.forecast_bank()["basis"] == "amper"
    assert abs(eng.forecast_bank()["soc"] - info["soc"]) < 0.2
    eng.set_soc_source("bms")
    assert eng.forecast_bank()["basis"] == "bms"
    assert abs(eng.forecast_bank()["soc"] - snap["devices"]["p1"]["soc_bms"]) < 0.2


def test_night_report_follows_the_chosen_soc():
    db = Database(":memory:")
    fill(db, source="amper", amper_bias=-10.0, d2_soc_bias=-30.0)
    rep = night_report.build(db, NAMES, morning_now())
    bms = Database(":memory:")
    fill(bms, source="bms", amper_bias=-10.0, d2_soc_bias=-30.0)
    rep_bms = night_report.build(bms, NAMES, morning_now())
    for a, b in zip(rep["rows"], rep_bms["rows"]):
        assert abs(a["soc"][0] - (b["soc"][0] - 10)) < 0.2 and abs(a["soc"][1] - (b["soc"][1] - 10)) < 0.2
    # „numără corect” verifică BMS-ul: doar cu SOC-ul din BMS ales
    assert any("numără corect" in p for p in rep_bms["points"])
    assert not any("numără" in p or "nu urmărește curentul" in p for p in rep["points"])


def test_period_report_follows_the_chosen_soc():
    db = Database(":memory:")
    fill(db, d1_amps=1.4, nights=3, source="amper", amper_bias=-10.0)
    rep = report(db)
    bms = Database(":memory:")
    fill(bms, d1_amps=1.4, nights=3, source="bms", amper_bias=-10.0)
    rep_bms = report(bms)
    for a, b in zip(rep["rows"], rep_bms["rows"]):
        assert abs(a["soc_min"] - (b["soc_min"] - 10)) < 0.5
        assert a["cycles"] == b["cycles"]     # ciclurile = Ah / capacitatea din BMS (rămas / SOC din BMS)
    assert any("numărat corect" in p for p in rep_bms["points"])
    assert not any("numărat" in p for p in rep["points"])


def _pack_snap(source, soc, protections=(), t=1000.0):
    r = dict(soc=soc, current=-3.0, cells=[3.27] * 16, cell_min=3.27, cell_max=3.27, charge_mos=True,
             discharge_mos=True, protections=list(protections), alarms=[])
    dev = dict(kind="pack", name="Daly 1", reading=r, stale=False, connected=True, last_ok=t)
    return dict(started=0, devices={"daly1": dev}, bank={"current": -3.0}, soc_source=source)


def test_low_soc_alert_follows_the_chosen_soc():
    # cerut 2026-12-08: cu „Calculat de Amper”, alerta de SOC mic vine din valoarea Amper (nu de la BMS);
    # cu „Citit din BMS”, de la BMS (semnalul lui „SOC mic”)
    cfg = _merge(DEFAULTS, {"database": ":memory:", "devices": []})["alerts"]
    sent = []
    notifier = type("N", (), {"send": lambda s, m, **k: sent.append(m)})()

    def run(source, soc, protections=()):
        sent.clear()
        mgr = al.AlertManager(cfg, Database(":memory:"), notifier)
        for t in (1000.0, 1200.0):
            mgr.process(_pack_snap(source, soc, protections, t), now=t)
        return {a.cond.rule: a.cond for a in mgr.active.values() if a.fired}

    got = run("amper", 20)
    assert got["low_soc"].level == "warning" and "SOC scăzut 20%" in got["low_soc"].message and sent
    assert run("amper", 10)["low_soc"].level == "critical"
    assert run("amper", 60) == {}
    # cu „Citit din BMS”: SOC-ul mic al lui Amper nu dă alertă, „SOC mic” de la BMS da
    assert "low_soc" not in run("bms", 20)
    assert "bms_protection" in run("bms", 8, ["SOC mic (nivel 2)"])
