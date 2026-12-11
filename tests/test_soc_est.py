"""SOC-ul calculat de Amper (soc_est.py) și testul de capacitate (capacity.test_*), cu cazul real din 22.11.2026:
un Daly a coborât de la 99 % la 0 % în câteva ore cu curentul 0 A, deși celulele rămăseseră la 3,30 V."""
import json

import pytest

from amper import capacity
from amper.config import DEFAULTS, _merge
from amper.db import Database
from amper.engine import Engine
from amper.models import PackReading
from amper.notify import Notifier
from amper.soc_est import SocEstimator

T0 = 1_795_300_000
CAP = 105.0


def rd(t, soc, cur, cell, n=16, spread=0.004):
    cells = [round(cell + spread * ((i % 3) - 1), 3) for i in range(n)]
    return PackReading(device_id="d", ts=t, voltage=round(sum(cells), 2), current=cur, soc=soc, cells=cells)


def fill(est, dev, t, soc=99.8, cur=0.5, step=20, minutes=13):
    """Sfârșitul încărcării: `minutes` minute cu curent mic și celulele la 3,43 V (fără bulk cunoscut) → plin."""
    for _ in range(int(minutes * 60 / step) + 1):
        est.observe(dev, rd(t, soc, cur, 3.43), CAP, now=t)
        t += step
    return t - step


def test_full_anchor_and_counting():
    est = SocEstimator()
    t = T0
    t = fill(est, "d", t)                                                      # coada încărcării → plin
    assert est.soc("d", CAP) == 100 and est.st["d"]["anchored"]
    for _ in range(360):                                                       # 2 h la −10,5 A = 21 Ah
        t += 20
        est.observe("d", rd(t, 80, -10.5, 3.32), CAP, now=t)
    assert est.soc("d", CAP) == pytest.approx(80, abs=0.5)
    assert est.info("d", CAP, 80)["ah_out"] == pytest.approx(21, abs=0.2)


def test_bms_soc_falling_without_current_is_flagged_and_ignored():
    """Ca daly3 pe 22.11: SOC-ul BMS-ului scade 99 → 0 cu 0 A; al lui Amper rămâne pe loc."""
    est = SocEstimator()
    t = T0
    t = fill(est, "d", t, cur=0.5)
    soc_bms = 99.8
    for i in range(int(3 * 3600 / 20)):
        t += 20
        soc_bms = max(0.0, soc_bms - 0.12)                                   # ~22 %/h, fără curent
        est.observe("d", rd(t, soc_bms, 0.0, 3.34), CAP, now=t)
    info = est.info("d", CAP, soc_bms)
    assert info["soc"] == 100.0 and info["differs"]
    assert info["mismatch"] and "curentul măsurat" in info["mismatch"]


def test_zero_percent_at_3_30_volts_is_impossible():
    est = SocEstimator()
    t = T0
    est.observe("d", rd(t, 55, -2.0, 3.30), CAP, now=t)              # pornește de la BMS (55 %)
    est.st["d"]["ah_out"] = CAP * 0.45
    for _ in range(5):
        t += 20
        est.observe("d", rd(t, 0.0, -1.0, 3.30), CAP, now=t)
    info = est.info("d", CAP, 0.0)
    assert info["mismatch"] and "nu e gol" in info["mismatch"] and info["soc"] > 50


def test_data_gap_is_not_counted_and_low_voltage_corrects():
    est = SocEstimator()
    t = T0
    t = fill(est, "d", t)
    t += 3600                                                                  # o oră fără date
    est.observe("d", rd(t, 90, -20.0, 3.33), CAP, now=t)
    assert est.soc("d", CAP) == 100 and est.info("d", CAP, 90)["gap"]
    t += 20
    est.observe("d", rd(t, 40, -2.0, 3.15), CAP, now=t)                      # 3,15 V: fără ghicit din tensiune
    assert est.soc("d", CAP) > 90
    t += 20
    est.observe("d", rd(t, 40, -40.0, 2.95), CAP, now=t)                     # o sarcină mare de o clipă: nu e gol
    t += 20
    est.observe("d", rd(t, 40, -5.0, 3.15), CAP, now=t)
    assert est.soc("d", CAP) > 90
    for _ in range(3):                                                         # gol: celula la 2,95 V, citiri la rând
        t += 20
        est.observe("d", rd(t, 5, -10.0, 2.95), CAP, now=t)
    assert est.soc("d", CAP) == 0


def test_state_survives_restart(tmp_path):
    db = Database(str(tmp_path / "a.db"))
    est = SocEstimator(db)
    fill(est, "d", T0)
    est.st["d"]["ah_out"] = 30.0
    est.save(force=True)
    again = SocEstimator(db)
    assert again.soc("d", CAP) == pytest.approx(100 - 30 / CAP * 100, abs=0.1) and again.st["d"]["anchored"]


def test_learned_capacity_is_used():
    est = SocEstimator()
    est.set_caps({"d": {"cap": 84.0, "kind": "measured"}})
    fill(est, "d", T0)
    est.st["d"]["ah_out"] = 42.0
    assert est.soc("d", CAP) == 50.0 and est.info("d", CAP, 60)["cap_kind"] == "measured"


def make_engine():
    from amper.drivers.simulator import SimWorld
    SimWorld._instance = None
    devs = [{"id": f"daly{i}", "name": f"Daly {i}", "type": "sim_daly", "capacity_ah": 100, "start_soc": 60}
            for i in (1, 2, 3)]
    cfg = _merge(DEFAULTS, {"database": ":memory:", "devices": devs})
    return Engine(cfg, Database(":memory:"), Notifier({}))


def test_snapshot_switches_between_amper_and_bms_soc():
    eng = make_engine()
    for k, st in eng.devices.items():
        st.reading = PackReading(device_id=k, ts=T0, voltage=53.0, current=-2.0, soc=0.0 if k == "daly3" else 55.0,
                                 remaining_ah=0, capacity_ah=100, cells=[3.31] * 16)
        st.last_ok = st.seen_at = T0
        st.connected = True
        eng.soc.st[k] = dict(ah_out=45.0, anchored=True, full_ts=T0 - 3600, last_ts=T0, hist=[], mismatch=None)
    snap = eng.snapshot(now=T0 + 1)
    d3 = snap["devices"]["daly3"]
    assert snap["soc_source"] == "amper" and d3["reading"]["soc"] == 55.0 and d3["soc_bms"] == 0.0
    assert snap["bank"]["soc"] == pytest.approx(55, abs=0.1)
    eng.set_soc_source("bms")
    snap = eng.snapshot(now=T0 + 1)
    assert snap["devices"]["daly3"]["reading"]["soc"] == 0.0 and snap["bank"]["soc"] < 40
    assert eng.db.get_meta("soc_source") == "bms"


def test_capacity_test_runs_to_the_threshold(tmp_path):
    db = Database(str(tmp_path / "a.db"))
    est = SocEstimator(db)
    packs = {"a": dict(name="A", rated=CAP, cells=16), "b": dict(name="B", rated=CAP, cells=16)}
    t = T0
    for d in packs:
        end = fill(est, d, t, soc=100)
    t = end
    with pytest.raises(ValueError, match="Prag"):
        capacity.test_start(db, est, packs, 3.0, now=t)                       # testul merge doar până la gol
    st = capacity.test_start(db, est, packs, capacity.KNEE_CELL, now=t)
    assert st["state"] == "running"
    with pytest.raises(ValueError, match="deja"):
        capacity.test_start(db, est, packs, capacity.KNEE_CELL, now=t)
    sent = []

    class N:
        def send(self, msg, **k):
            sent.append(msg)
    # A dă 95 Ah, B 80 Ah până la prag (curenți diferiți, aceeași tensiune: sunt în paralel); A ajunge la gol
    # (celula 2,95 V), celula lui B e încă la 3,05 V → la B doar „cel puțin”
    for i in range(int(10 * 3600 / 30)):
        t += 30
        low = i >= 1150
        reads = {"a": rd(t, 50, -9.5, 2.95 if low else 3.30), "b": rd(t, 50, -8.0, 3.05 if low else 3.30)}
        for d, r in reads.items():
            est.observe(d, r, CAP, now=t)
        st = capacity.test_tick(db, est, packs, reads, N(), now=t)
        if st["state"] != "running":
            break
    assert st["state"] == "done" and sent and "Testul de capacitate s-a terminat" in sent[0]
    res = st["result"]
    assert 85 <= res["a"]["cap"] <= 105 and not res["a"]["lower"] and res["a"]["soc_low"] == 0
    assert res["b"]["lower"] and res["b"]["cap"] < res["a"]["cap"] and "cel puțin" in sent[0]
    assert [(e["device"], e["method"]) for e in db.capacity_events()] == [("a", "test")]
    assert json.loads(db.get_meta(capacity.TEST_META))["state"] == "done"


def test_capacity_test_needs_a_full_bank_and_cancels_on_recharge(tmp_path):
    db = Database(str(tmp_path / "a.db"))
    est = SocEstimator(db)
    packs = {"a": dict(name="A", rated=CAP, cells=16)}
    est.observe("a", rd(T0, 60, -2.0, 3.30), CAP, now=T0)
    with pytest.raises(ValueError, match="plină"):
        capacity.test_start(db, est, packs, capacity.KNEE_CELL, now=T0)
    t = fill(est, "a", T0 + 10, soc=100)
    capacity.test_start(db, est, packs, capacity.KNEE_CELL, now=t + 10)
    t = fill(est, "a", T0 + 7200, soc=100)                                     # s-a încărcat din nou
    st = capacity.test_tick(db, est, packs, {"a": rd(t, 100, 1.0, 3.43)}, None, now=t)
    assert st["state"] == "cancelled" and "încărcat complet" in st["reason"]


def test_learned_capacity_is_only_a_measured_one(tmp_path):
    """Ca BMS-urile: capacitatea învățată vine doar dintr-un ciclu curat plin → gol; fără el, cea din BMS (fără
    comparația dintre module, scoasă 2026-12-11)."""
    db = Database(str(tmp_path / "a.db"))
    packs = {"a": dict(name="A", rated=CAP), "b": dict(name="B", rated=CAP)}
    db.save_capacity(dict(device="a", t_full=T0, ts=T0 + 100, ah=95.0, soc_low=0.0, cap=95.0, method="test"))
    learned = capacity.learned(db, packs, now=T0 + 6 * 86400)
    assert learned["a"] == dict(cap=95.0, kind="measured") and learned["b"] == dict(cap=None, kind=None)
    assert not hasattr(capacity, "relative")


# ---------------- punctul de plecare fără ancoră (cerut 2026-12-06) ----------------
# Banca din exportul 05–06.12: 3 × Daly 105 Ah în paralel, toate neancorate, aceeași tensiune.
def bank_rd(dev, t, soc, cur, cell):
    r = rd(t, soc, cur, cell)
    r.device_id = dev
    return r


def run_bank(est, t, socs: dict, cur, cell, minutes, step=20):
    """Toate modulele citite la rând, la aceeași tensiune, `minutes` minute."""
    for _ in range(int(minutes * 60 / step)):
        t += step
        for dev, soc in socs.items():
            est.observe(dev, bank_rd(dev, t, soc, cur, cell), CAP, now=t)
    return t


def test_start_ignores_a_bms_far_from_the_other_modules():
    """Daly 1 cu BMS 14 %, celelalte 54 / 65 %, toate la 3,275 V: nu mai pornește de la 14 %."""
    est = SocEstimator()
    t = T0
    for dev, soc in (("d2", 54.0), ("d3", 65.0)):
        est.observe(dev, bank_rd(dev, t, soc, -0.5, 3.275), CAP, now=t)
    est.observe("d1", bank_rd("d1", t + 2, 14.0, -0.5, 3.275), CAP, now=t + 2)
    i1 = est.info("d1", CAP, 14.0)
    assert i1["soc"] == pytest.approx(59.5, abs=0.1) and i1["start_from"] == "module" and not i1["anchored"]
    assert est.info("d2", CAP, 54.0)["start_from"] == "bms"                    # 54 e la 11 puncte de 65: plauzibil


def test_start_waits_for_modules_that_appear_at_startup():
    """La pornirea serviciului Daly 1 răspunde primul: punctul de plecare se reface când apar celelalte."""
    est = SocEstimator()
    t = T0
    est.observe("d1", bank_rd("d1", t, 14.0, -0.5, 3.275), CAP, now=t)
    assert est.info("d1", CAP, 14.0)["start_from"] == "bms"                    # singur: BMS-ul lui
    t = run_bank(est, t, {"d1": 14.0, "d2": 54.0, "d3": 65.0}, 0.0, 3.275, minutes=3)
    assert est.soc("d1", CAP) == pytest.approx(59.5, abs=0.3) and est.info("d1", CAP, 14)["start_from"] == "module"
    t = run_bank(est, t, {"d1": 14.0, "d4": 20.0}, 0.0, 3.275, minutes=3)     # după START_WAIT nu se mai schimbă
    assert est.soc("d1", CAP) == pytest.approx(59.5, abs=0.5)


def test_start_from_anchored_modules_and_from_voltage():
    est = SocEstimator()
    t = fill(est, "d2", T0, cur=0.5)                                           # d2 ancorat (plin)
    est.st["d2"]["ah_out"] = CAP * 0.6                                         # acum la 40 %
    t += 20
    est.observe("d2", bank_rd("d2", t, 70.0, -0.5, 3.29), CAP, now=t)
    est.observe("d1", bank_rd("d1", t, 0.0, -0.5, 3.29), CAP, now=t)          # nou, banca aproape în repaus
    assert est.info("d1", CAP, 0)["start_from"] == "module" and est.soc("d1", CAP) == pytest.approx(40, abs=0.5)
    solo = SocEstimator()                                                      # singur, BMS 0 % la 3,30 V: tensiunea
    solo.observe("x", rd(T0, 0.0, -1.0, 3.30), CAP, now=T0)
    assert solo.info("x", CAP, 0)["start_from"] == "tensiune" and solo.soc("x", CAP) == 50.0
    from amper.soc_est import volt_soc
    assert volt_soc(3.15) == pytest.approx(capacity.ocv_soc(3.15), abs=0.1) and volt_soc(3.26) == 25.0
