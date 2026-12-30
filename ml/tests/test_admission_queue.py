"""Bounded admission for card reads: limit, FIFO queue, fast 429 beyond it, no leaked slots."""
import asyncio

import pytest

from app.services.errors import AdmissionQueue, ApiError


def q(limit=2, queue=3):
    return AdmissionQueue("T_LIMIT_UNSET", limit, "T_QUEUE_UNSET", queue)


def run(coro):
    return asyncio.run(coro)


def test_runs_up_to_the_limit_then_queues_in_order_then_refuses():
    async def go():
        gate, order, release = q(2, 2), [], asyncio.Event()

        async def job(i):
            async with gate.slot():
                order.append(i)
                await release.wait()

        tasks = [asyncio.create_task(job(i)) for i in range(4)]
        await asyncio.sleep(0.01)
        assert gate.inflight == 2 and gate.waiting == 2 and order == [0, 1]
        with pytest.raises(ApiError) as e:               # the fifth finds the queue full
            async with gate.slot():
                pytest.fail("must not be admitted")
        assert e.value.status_code == 429 and e.value.code == "busy" and e.value.headers["Retry-After"] == "5"
        release.set()
        await asyncio.gather(*tasks)
        assert order == [0, 1, 2, 3]                     # first in, first out
        assert gate.inflight == 0 and gate.waiting == 0
    run(go())


def test_a_failing_job_frees_its_slot():
    async def go():
        gate = q(1, 1)
        with pytest.raises(RuntimeError):
            async with gate.slot():
                raise RuntimeError("boom")
        assert gate.inflight == 0
        async with gate.slot():
            assert gate.inflight == 1
    run(go())


def test_a_waiter_that_gives_up_does_not_leak_or_block_the_line():
    async def go():
        gate, release, done = q(1, 3), asyncio.Event(), []

        async def holder():
            async with gate.slot():
                await release.wait()

        async def waiter(tag):
            async with gate.slot():
                done.append(tag)

        h = asyncio.create_task(holder())
        await asyncio.sleep(0)
        a, b = asyncio.create_task(waiter("a")), asyncio.create_task(waiter("b"))
        await asyncio.sleep(0.01)
        assert gate.waiting == 2
        a.cancel()                                       # the client closed the page
        await asyncio.sleep(0.01)
        assert gate.waiting == 1
        release.set()
        await asyncio.gather(h, b)
        assert done == ["b"] and gate.inflight == 0 and gate.waiting == 0
    run(go())


def test_a_waiter_cancelled_after_being_handed_the_slot_passes_it_on():
    async def go():
        gate, release, done = q(1, 3), asyncio.Event(), []

        async def holder():
            async with gate.slot():
                await release.wait()

        async def waiter(tag):
            async with gate.slot():
                done.append(tag)

        h = asyncio.create_task(holder())
        await asyncio.sleep(0)
        a, b = asyncio.create_task(waiter("a")), asyncio.create_task(waiter("b"))
        await asyncio.sleep(0.01)
        release.set()
        await asyncio.sleep(0)       # h releases: the slot is handed to a ...
        a.cancel()                   # ... which is cancelled before it ran
        await asyncio.gather(h, a, b, return_exceptions=True)
        assert "b" in done and gate.inflight == 0 and gate.waiting == 0
    run(go())


def test_limits_come_from_the_environment(monkeypatch):
    gate = AdmissionQueue("T_L", 2, "T_Q", 6)
    assert (gate.limit, gate.queue) == (2, 6)
    monkeypatch.setenv("T_L", "5")
    monkeypatch.setenv("T_Q", "0")
    assert (gate.limit, gate.queue) == (5, 0)
    monkeypatch.setenv("T_L", "banana")
    monkeypatch.setenv("T_Q", "-4")
    assert gate.limit == 2 and gate.queue == 0


def test_the_soil_plan_endpoint_sheds_load_with_a_coded_429(monkeypatch):
    """With no free slot and no queue room, a photo is refused at once; typed values still work."""
    from fastapi.testclient import TestClient

    import app.api.soil_plan as soil_api
    from main import app

    monkeypatch.setenv("AGRIMATE_READ_CONCURRENCY", "1")
    monkeypatch.setenv("AGRIMATE_READ_QUEUE", "0")
    monkeypatch.setattr(soil_api.READ_QUEUE, "inflight", 1)          # one read is running
    monkeypatch.setattr(soil_api, "demo_mode", lambda: False)
    monkeypatch.setattr(soil_api, "reader_mode", lambda: "offline")
    import cv2
    import numpy as np
    png = cv2.imencode(".png", np.full((600, 800, 3), 255, np.uint8))[1].tobytes()
    c = TestClient(app)
    r = c.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"}, files={"file": ("c.png", png, "image/png")})
    assert r.status_code == 429 and r.json()["code"] == "busy" and r.headers["retry-after"] == "5"
    typed = c.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal",
                                           "values": '{"nitrogen": 212, "phosphorus": 8, "potassium": 150}'})
    assert typed.status_code == 200
