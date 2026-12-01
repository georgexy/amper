"""Pi-ul n-are ceas cu baterie: la pornire ora e cea salvată, apoi vine de pe internet și sare (pana din
29→30.11.2026: +2795 s → alerte false „nu mai comunică de 46 min”, deschise 50 de minute, și „pană de 1 min”)."""
import time

from amper.config import DEFAULTS, _merge
from amper.db import Database
from amper.engine import Engine
from amper.models import PackReading
from amper.notify import Notifier
from amper.presence import Presence

JUMP = 2795


class Clock:
    """Ora de perete și ceasul monoton, mutate de mână; `jump` mută doar ora (sincronizarea NTP)."""

    def __init__(self, monkeypatch, wall: float):
        self.wall, self.mono = wall, 1000.0
        monkeypatch.setattr(time, "time", lambda: self.wall)
        monkeypatch.setattr(time, "monotonic", lambda: self.mono)

    def run(self, s: float) -> None:
        self.wall += s
        self.mono += s

    def jump(self, s: float) -> None:
        self.wall += s


def make_engine():
    from amper.drivers.simulator import SimWorld
    SimWorld._instance = None
    devs = [{"id": "s1", "name": "Seplos 1", "type": "sim_daly", "capacity_ah": 100},
            {"id": "s2", "name": "Seplos 2", "type": "sim_daly", "capacity_ah": 100},
            {"id": "inv", "name": "Growatt", "type": "sim_growatt"}]
    eng = Engine(_merge(DEFAULTS, {"database": ":memory:", "devices": devs}), Database(":memory:"), Notifier({}))
    for st in eng.devices.values():
        st.connected = True                     # au răspuns în ultimele zile (din istoric)
    return eng


def tick(eng, answer=()):
    """Ca tick_loop: ceasul, starea, alertele; `answer` = dispozitivele care au răspuns de data asta."""
    for d in answer:
        st = eng.devices[d]
        st.mark_ok(st.driver.read())
    eng.check_clock()
    snap = eng.snapshot()
    eng.alerts.process(snap)
    return snap


def comm(eng):
    return sorted(a["device"] for a in eng.alerts.active_list() if a["rule"] == "comm_lost")


def test_jump_between_check_clock_and_alerts_gives_no_false_comm_lost(monkeypatch):
    c = Clock(monkeypatch, time.mktime((2026, 11, 30, 14, 16, 52, 0, 0, -1)))
    eng = make_engine()
    for _ in range(6):                          # 60 s de la pornire, niciun răspuns încă
        c.run(10)
        tick(eng)
    eng.check_clock()
    c.jump(JUMP)                                # ora vine între check_clock și evaluarea alertelor
    eng.alerts.process(eng.snapshot())
    assert comm(eng) == [] and eng.notifier.sent == []
    for _ in range(30):                         # răspund imediat după salt: nicio alertă, nimic rămas deschis
        c.run(10)
        tick(eng, answer=("s1", "s2", "inv"))
    assert comm(eng) == [] and eng.alerts.active == {} and eng.notifier.sent == []


def test_device_silent_after_boot_alerts_after_real_running_time(monkeypatch):
    c = Clock(monkeypatch, time.mktime((2026, 11, 30, 14, 16, 52, 0, 0, -1)))
    eng = make_engine()
    c.run(30)
    c.jump(JUMP)                                # sincronizarea vine la 30 s după pornire
    for _ in range(8):                          # 110 s de funcționare reală: încă nu
        c.run(10)
        tick(eng, answer=("s2", "inv"))
    assert comm(eng) == []
    for _ in range(3):                          # peste 120 s (comm_lost_seconds): acum da
        c.run(10)
        tick(eng, answer=("s2", "inv"))
    assert comm(eng) == ["s1"]
    msg = eng.notifier.sent[-1]["message"]
    assert "Seplos 1" in msg and "de 2 min" in msg


def test_alert_after_the_jump_keeps_its_time_and_clears_promptly(monkeypatch):
    c = Clock(monkeypatch, time.mktime((2026, 11, 30, 14, 16, 52, 0, 0, -1)))
    eng = make_engine()
    for _ in range(10):                         # 100 s: s1 nu răspunde
        c.run(10)
        tick(eng, answer=("s2", "inv"))
    c.jump(JUMP)
    c.run(30)
    eng.alerts.process(eng.snapshot())          # alerta pornește cu ora nouă, înainte ca motorul să vadă saltul
    a = eng.alerts.active["comm:s1"]
    assert a.fired and a.fired_at == c.wall
    fired = a.fired_at
    assert 2700 < eng.check_clock() < 2900
    assert a.fired_at == fired                  # nu e mutată încă o dată în viitor
    row = eng.db.conn.execute("SELECT ts_start FROM alerts WHERE id=?", (a.db_id,)).fetchone()[0]
    assert row == int(fired)
    for i in range(25):                         # s1 răspunde din nou: „Rezolvat” după CLEAR_AFTER, nu după 46 min
        c.run(10)
        tick(eng, answer=("s1", "s2", "inv"))
        if not comm(eng):
            break
    assert comm(eng) == [] and i * 10 <= eng.alerts.CLEAR_AFTER + 10
    assert eng.notifier.sent[-1]["message"].startswith("✅ Rezolvat")


def test_alert_before_the_jump_gets_the_real_time(monkeypatch):
    c = Clock(monkeypatch, time.mktime((2026, 11, 30, 14, 16, 52, 0, 0, -1)))
    eng = make_engine()
    for _ in range(14):                         # 140 s: s1 nu răspunde → alerta, cu ora veche
        c.run(10)
        tick(eng, answer=("s2", "inv"))
    a = eng.alerts.active["comm:s1"]
    old = a.fired_at
    c.run(10)
    c.jump(JUMP)
    tick(eng, answer=("s2", "inv"))
    assert a.fired_at == old + JUMP
    row = eng.db.conn.execute("SELECT ts_start FROM alerts WHERE id=?", (a.db_id,)).fetchone()[0]
    assert row == int(old + JUMP)


def test_samples_written_before_the_sync_are_moved(monkeypatch):
    t_saved = time.mktime((2026, 11, 30, 14, 16, 52, 0, 0, -1))
    c = Clock(monkeypatch, t_saved)
    db = Database(":memory:")
    for ts in (t_saved - 600, t_saved + 100, t_saved + 170):       # înainte de pană (ora reală, și după ora salvată)
        db.insert_pack(PackReading(device_id="s1", ts=ts, soc=40), ts=int(ts))
    from amper.drivers.simulator import SimWorld
    SimWorld._instance = None
    eng = Engine(_merge(DEFAULTS, {"database": ":memory:", "devices": [
        {"id": "s1", "name": "Seplos 1", "type": "sim_daly", "capacity_ah": 100}]}), db, Notifier({}))
    eng._synced_at_start = False
    c.run(20)
    db.insert_pack(PackReading(device_id="s1", ts=c.wall, soc=12), ts=int(c.wall))   # cu ora veche
    db.rollup(14, now=c.wall + 600)                                                  # și mediată așa
    c.run(10)
    c.jump(JUMP)
    eng.check_clock()
    rows = [r[0] for r in db.conn.execute("SELECT ts FROM pack_samples ORDER BY rowid")]
    assert rows[:3] == [int(t_saved - 600), int(t_saved + 100), int(t_saved + 170)]   # neatinse
    assert rows[3] == int(t_saved + 20 + JUMP)
    assert db.conn.execute("SELECT COUNT(*) FROM pack_5m WHERE ts > ?", (t_saved,)).fetchone()[0] == 0
    db.rollup(14, now=c.wall + 600)
    moved = int(t_saved + 20 + JUMP)
    assert db.conn.execute("SELECT soc FROM pack_5m WHERE ts = ?", (moved - moved % 300,)).fetchone()[0] == 12
    assert eng.check_clock() == 0.0


def at(h, m, day=30):
    return time.mktime((2026, 11, day, h, m, 0, 0, 0, -1))


def test_startup_message_waits_for_the_real_time():
    p = Presence(engine=None, cfg={})
    msg = p.startup_message(at(14, 3), last_sample=at(5, 48), uptime=40)
    assert "între 05:48 și 14:03 (8 h 15 min)" in msg and "pană de curent" in msg
    msg = p.startup_message(at(5, 48), last_sample=at(5, 48) - 30, uptime=40, synced=False)
    assert "nu e încă sincronizată" in msg and "nu știu cât a lipsit" in msg and "(1 min)" not in msg
    assert p.startup_message(at(5, 48), last_sample=at(5, 40), uptime=9000, synced=False) is None


def test_startup_message_of_a_long_outage_shows_the_day():
    p = Presence(engine=None, cfg={})
    msg = p.startup_message(at(9, 0, day=30), last_sample=at(20, 0, day=28), uptime=60)
    assert "între 28.11 20:00 și 09:00 (37 h)" in msg


def test_wait_synced_does_not_wait_without_systemd(monkeypatch):
    import asyncio
    from amper import presence
    monkeypatch.setattr(presence, "clock_synced", lambda: None)
    assert asyncio.run(Presence(None, {}).wait_synced(limit=60)) is None
    calls = iter([False, False, True])
    monkeypatch.setattr(presence, "clock_synced", lambda: next(calls))
    assert asyncio.run(Presence(None, {}).wait_synced(limit=60, step=0)) is True


def test_startup_message_after_the_sync_uses_the_real_interval(monkeypatch):
    """Presence.run: pornit la 05:48 (ora salvată), ora vine după 2 min → intervalul real al penei."""
    import asyncio
    from amper import presence
    c = Clock(monkeypatch, at(5, 48))

    class Eng:
        started_mono = c.mono
        boot_last_sample = at(5, 48) - 60

        class notifier:
            sent = []

            @classmethod
            def send(cls, msg, **k):
                cls.sent.append(msg)
                raise asyncio.CancelledError    # oprește bucla după mesajul de pornire

    state = {"n": 0}

    def synced():
        state["n"] += 1
        if state["n"] < 3:
            c.run(60)
            return False
        c.jump(at(14, 3) + 120 - c.wall)        # ora reală: pornit la 14:03, acum 14:05
        return True
    monkeypatch.setattr(presence, "clock_synced", synced)
    monkeypatch.setattr(presence, "system_uptime", lambda: c.mono - 1000 + 30)

    async def no_wait(s):                       # ceasul monoton e înghețat: fără așteptări reale
        return None
    monkeypatch.setattr(presence.asyncio, "sleep", no_wait)
    p = Presence(Eng, {})
    try:
        asyncio.run(p.run())
    except asyncio.CancelledError:
        pass
    assert Eng.notifier.sent and "între 05:47 și 14:03" in Eng.notifier.sent[0], Eng.notifier.sent
