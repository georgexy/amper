"""/api/live: formatul pe care se bazează alte aplicații de pe Pi (ex. Querencia). Un câmp redenumit aici trebuie să
crească LIVE_API_VERSION și să fie anunțat (cerut 2026-12-06)."""
import asyncio

from amper.db import Database
from amper.notify import Notifier
from amper.web import LIVE_API_VERSION, LIVE_FIELDS


def test_live_has_version_and_the_fields_other_apps_use():
    from aiohttp.test_utils import TestClient, TestServer

    from amper.config import DEFAULTS, _merge
    from amper.drivers.simulator import SimWorld
    from amper.engine import Engine
    from amper.web import make_app
    SimWorld._instance = None
    cfg = _merge(DEFAULTS, {"database": ":memory:", "soc_est": {"bulk_v": 55.2},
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
        async with TestClient(TestServer(make_app(eng))) as c:
            return await (await c.get("/api/live")).json()
    live = asyncio.run(go())
    assert live["api_version"] == LIVE_API_VERSION == 1
    for k in LIVE_FIELDS["bank"]:
        assert k in live["bank"], k
    assert live["bank"]["charge_voltage"] == 55.2
    inv = live["devices"]["inverter"]
    for k in LIVE_FIELDS["inverter"]:
        assert k in inv["reading"], k
    for d in live["devices"].values():
        for k in LIVE_FIELDS["device"]:
            assert k in d, k
