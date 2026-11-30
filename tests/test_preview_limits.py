import asyncio
import threading

import pytest

from backend.app.screenshot_preview import ScreenshotPreview


def test_cancelled_requests_keep_decoder_slots_until_threads_finish():
    async def scenario():
        service = ScreenshotPreview()
        release = threading.Event()
        started = [threading.Event() for _ in range(3)]

        def decode(index):
            started[index].set()
            assert release.wait(5), "Test decoder was not released"

        async def wait_started(index):
            for _ in range(100):
                if started[index].is_set():
                    return
                await asyncio.sleep(0.005)
            pytest.fail("Decoder did not start")

        requests = []
        try:
            for index in range(2):
                task = asyncio.create_task(service.work(decode, index))
                requests.append(task)
                await wait_started(index)
                task.cancel()
                await asyncio.sleep(0)
            third = asyncio.create_task(service.work(decode, 2))
            requests.append(third)
            await asyncio.sleep(0.05)
            assert not started[2].is_set(), "Disconnected requests exceeded the two-decoder limit"
            assert service.pending == 3
        finally:
            release.set()
            await asyncio.gather(*requests, return_exceptions=True)
        assert service.pending == 0

    asyncio.run(scenario())


def test_decoder_failure_releases_capacity():
    async def scenario():
        service = ScreenshotPreview()

        def fail():
            raise ValueError("Decoder failed")

        with pytest.raises(ValueError, match="Decoder failed"):
            await service.work(fail)
        assert service.pending == 0
        assert await service.work(lambda: "decoded") == "decoded"

    asyncio.run(scenario())


def test_cancelled_queue_waiter_does_not_start_a_decoder():
    async def scenario():
        service = ScreenshotPreview()
        await service.slots.acquire()
        await service.slots.acquire()
        called = threading.Event()
        task = asyncio.create_task(service.work(called.set))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not called.is_set()
        assert service.pending == 0
        service.slots.release()
        service.slots.release()

    asyncio.run(scenario())
