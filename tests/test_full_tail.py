"""„Plin” = coada încărcării, pe fiecare modul (cerut 2026-12-02, după ce 3 Seplos au primit SOC Amper 100 % la
11:06–11:09 cu 21–24 A încă intrând, la bulk-ul de 55,0 V: celula maximă trecuse de 3,44 V)."""
import pytest

from amper import capacity
from amper.db import Database
from amper.models import PackReading
from amper.soc_est import SocEstimator

T0 = 1_796_200_000
CAP = 100.0
BULK = 55.0


def rd(t, cur, volt, cell_max=None, soc=80.0):
    """16 celule cu media = volt / 16; celula maximă dată (dezechilibrul de la final de încărcare)."""
    avg = volt / 16
    cells = [round(avg, 3)] * 15 + [round(cell_max or avg, 3)]
    return PackReading(device_id="d", ts=t, voltage=volt, current=cur, soc=soc, cells=cells)


def feed(est, dev, t, seconds, cur, volt, cell_max=None, step=2, bulk=BULK):
    for _ in range(int(seconds / step)):
        t += step
        est.observe(dev, rd(t, cur, volt, cell_max), CAP, now=t, bulk=bulk)
    return t


def start(est, dev="d"):
    """Un modul pe la jumătate (fără plin văzut încă)."""
    est.observe(dev, rd(T0, -5.0, 52.8, soc=60), CAP, now=T0, bulk=BULK)
    return T0


def test_bulk_charging_with_a_high_cell_is_not_full():
    est = SocEstimator()
    t = feed(est, "d", start(est), 1800, 20.0, 55.0, cell_max=3.45)          # 20 A, celula maximă 3,45 V
    assert not est.st["d"]["anchored"] and est.soc("d", CAP) < 100


def test_small_current_in_the_morning_is_not_full():
    est = SocEstimator()
    feed(est, "d", start(est), 1800, 1.0, 52.6)                              # 1 A la 52,6 V (dimineața)
    assert not est.st["d"]["anchored"]
    est2 = SocEstimator()                                                    # și fără bulk cunoscut
    feed(est2, "d", start(est2), 1800, 1.0, 52.6, bulk=None)
    assert not est2.st["d"]["anchored"]


def test_tail_for_ten_minutes_is_full():
    est = SocEstimator()
    t = feed(est, "d", start(est), 598, 3.0, 54.9)                          # încă sub 10 minute
    assert not est.st["d"]["anchored"]
    t = feed(est, "d", t, 10, 3.0, 54.9)                                     # 10 minute la 3 A, 54,9 V
    s = est.st["d"]
    assert s["anchored"] and s["ah_out"] == 0 and s["full_ts"] == t and est.soc("d", CAP) == 100


def test_tail_broken_by_a_cloud_is_not_full():
    est = SocEstimator()
    t = feed(est, "d", start(est), 300, 3.0, 54.9)                          # 5 minute în coadă
    t = feed(est, "d", t, 60, -8.0, 53.4)                                    # nor: tensiunea scade, bateria dă
    t = feed(est, "d", t, 300, 3.0, 54.9)                                    # încă 5 minute: o iau de la capăt
    assert not est.st["d"]["anchored"]


def test_each_module_on_its_own():
    est = SocEstimator()
    for d in ("s1", "s2", "s3"):
        start(est, d)
    t = T0
    for _ in range(400):                                                     # 13 min: doar s1 e în coadă
        t += 2
        est.observe("s1", rd(t, 2.5, 54.95), CAP, now=t, bulk=BULK)
        est.observe("s2", rd(t, 9.0, 55.05), CAP, now=t, bulk=BULK)          # încă primește 9 A
        est.observe("s3", rd(t, 16.0, 55.09), CAP, now=t, bulk=BULK)
    assert est.st["s1"]["anchored"] and not est.st["s2"]["anchored"] and not est.st["s3"]["anchored"]


def test_tail_limit_is_five_percent_of_small_modules():
    fc = capacity.full_cfg()
    assert capacity.tail_ok(3.9, 54.9, None, 100, BULK, fc) and not capacity.tail_ok(4.1, 54.9, None, 100, BULK, fc)
    assert not capacity.tail_ok(3.0, 54.9, None, 50, BULK, fc)               # 50 Ah: cel mult 2,5 A
    assert not capacity.tail_ok(-0.5, 54.9, None, 100, BULK, fc)             # se descarcă
    assert capacity.tail_ok(1.0, 52.0, 3.41, 100, None, fc)                  # fără bulk: media celulelor ≥ 3,40 V


def test_thresholds_from_config():
    fc = capacity.full_cfg({"soc_est": {"full_tail_a": 2, "full_hold_s": 120, "full_v_margin": 0.2}})
    assert fc == dict(tail_a=2.0, hold_s=120.0, v_margin=0.2)
    est = SocEstimator(fc=fc)
    t = feed(est, "d", start(est), 130, 1.5, 54.85)
    assert est.st["d"]["anchored"]


def series(rows):
    out, t = [], T0
    for cur, volt, cmax, n in rows:
        for _ in range(n):
            out.append(dict(ts=t, dt=300, current=cur, soc=80, voltage=volt, cell_min=volt / 16 - 0.01, cell_max=cmax))
            t += 300
    return out


def test_capacity_does_not_start_from_a_false_full():
    """Ca pe 02.12: 20 A cu celula maximă 3,45 V nu mai e „plin”; plinul adevărat vine după coada încărcării."""
    false_full = series([(20.0, 55.0, 3.45, 6), (-10.0, 52.5, 3.30, 70), (-1.0, 50.9, 3.19, 4)])
    assert capacity.scan_device(false_full, 105, 16, BULK) == []
    true_full = series([(20.0, 55.0, 3.45, 6), (3.0, 54.9, 3.44, 3), (-10.0, 52.5, 3.30, 70), (-1.0, 50.9, 3.19, 4)])
    ev = capacity.scan_device(true_full, 105, 16, BULK)
    assert ev and ev[0]["method"] == "rest" and ev[0]["t_full"] == T0 + 8 * 300


def test_old_measurements_are_redone_with_the_new_rule(tmp_path):
    db = Database(str(tmp_path / "a.db"))
    db.save_capacity(dict(device="s1", t_full=T0, ts=T0 + 9000, ah=55.0, soc_low=5.0, cap=72.5, method="rest"))
    db.set_meta(capacity.META, str(T0 + 99999))
    capacity.scan(db, {"s1": dict(name="Seplos 1", rated=100.0, cells=16, bulk_v=BULK)}, now=T0 + 100000)
    assert db.capacity_events() == [] and db.get_meta(capacity.RULE_META) == capacity.RULE
    db.save_capacity(dict(device="s1", t_full=T0, ts=T0 + 9000, ah=80.0, soc_low=5.0, cap=84.2, method="rest"))
    capacity.scan(db, {"s1": dict(name="Seplos 1", rated=100.0, cells=16, bulk_v=BULK)}, now=T0 + 200000)
    assert len(db.capacity_events()) == 1                                    # o singură dată


def test_bulk_is_read_from_the_growatt(monkeypatch):
    from amper.config import DEFAULTS, _merge
    from amper.drivers import growatt_spf
    from amper.drivers.simulator import SimWorld
    from amper.engine import BULK_META, Engine
    from amper.notify import Notifier
    SimWorld._instance = None
    eng = Engine(_merge(DEFAULTS, {"database": ":memory:", "devices": [{"id": "inv", "type": "sim_growatt"}]}),
                 Database(":memory:"), Notifier({}))
    assert eng.charge_voltage() is None
    drv = growatt_spf.GrowattSPFDriver.__new__(growatt_spf.GrowattSPFDriver)
    drv.read_holding = lambda regs: {35: 550}
    eng.devices["inv"].driver = drv
    assert eng.read_bulk() == 55.0 and eng.charge_voltage() == 55.0 and eng.db.get_meta(BULK_META) == "55.0"
    eng.cfg["soc_est"] = {"bulk_v": 54.4}                                    # din config, are întâietate
    assert eng.charge_voltage() == 54.4


def test_old_anchor_is_not_trusted_after_the_update(tmp_path):
    import json
    from amper.soc_est import META
    db = Database(str(tmp_path / "a.db"))
    db.set_meta(META, json.dumps({"s1": dict(ah_out=5.0, anchored=True, full_ts=T0, gap=False)}))   # regula veche
    est = SocEstimator(db)
    assert est.st["s1"]["anchored"] is False and est.st["s1"]["full_ts"] is None
    est.save(force=True)
    assert SocEstimator(db).st["s1"]["anchored"] is False                     # rămâne neancorat până la plin
    est.st["s1"].update(anchored=True, full_ts=T0 + 1)                        # plin cu regula nouă
    est.save(force=True)
    assert SocEstimator(db).st["s1"]["anchored"] is True


def test_forecast_uses_the_amper_soc_only_after_a_real_full():
    from amper.config import DEFAULTS, _merge
    from amper.drivers.simulator import SimWorld
    from amper.engine import Engine
    from amper.notify import Notifier
    SimWorld._instance = None
    eng = Engine(_merge(DEFAULTS, {"database": ":memory:", "devices": [
        {"id": "s3", "name": "Seplos 3", "type": "sim_daly", "capacity_ah": 100, "nominal_voltage": 51.2}]}),
        Database(":memory:"), Notifier({}))
    st = eng.devices["s3"]
    st.mark_ok(st.driver.read())
    st.reading.soc = 40.0                                                     # BMS
    eng.soc.st["s3"] = dict(ah_out=10.0, anchored=False)                      # Amper 90 %, dar fără plin adevărat
    assert eng.forecast_bank()["soc"] == pytest.approx(40, abs=0.5)
    eng.soc.st["s3"]["anchored"] = True
    assert eng.forecast_bank()["soc"] == pytest.approx(90, abs=0.5)
