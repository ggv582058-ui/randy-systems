import asyncio
import unittest
from types import SimpleNamespace
from telegram.error import RetryAfter, TimedOut
from telegram_resilience import OutboundGate, UpdateTracker, WebhookBusy


class OutboundTests(unittest.IsolatedAsyncioTestCase):
    async def test_text_retries_explicit_429(self):
        gate = OutboundGate(interval=0)
        calls = 0
        async def send():
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RetryAfter(0)
            return "ok"
        self.assertEqual(await gate.call("sendMessage", send), "ok")
        self.assertEqual(calls, 2)

    async def test_upload_not_replayed(self):
        gate = OutboundGate(interval=0)
        calls = 0
        async def send():
            nonlocal calls
            calls += 1
            raise RetryAfter(0)
        with self.assertRaises(RetryAfter):
            await gate.call("sendDocument", send)
        self.assertEqual(calls, 1)

    async def test_ambiguous_timeout_not_replayed(self):
        gate = OutboundGate(interval=0)
        calls = 0
        async def send():
            nonlocal calls
            calls += 1
            raise TimedOut()
        with self.assertRaises(TimedOut):
            await gate.call("sendMessage", send)
        self.assertEqual(calls, 1)

    async def test_long_rate_limit_does_not_loop(self):
        gate = OutboundGate(interval=0)
        calls = 0
        async def send():
            nonlocal calls
            calls += 1
            raise RetryAfter(60)
        with self.assertRaises(RetryAfter):
            await gate.call("sendMessage", send)
        with self.assertRaises(RetryAfter):
            await gate.call("sendMessage", send)
        self.assertEqual(calls, 1)


class WebhookTests(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_and_backpressure(self):
        tracker = UpdateTracker(asyncio.get_running_loop(), max_pending=1)
        release = asyncio.Event()
        calls = []
        async def process(update):
            calls.append(update.update_id)
            await release.wait()
        first = SimpleNamespace(update_id=101)
        future = tracker.submit(first, process)
        self.assertIs(future, tracker.submit(first, process))
        with self.assertRaises(WebhookBusy):
            tracker.submit(SimpleNamespace(update_id=102), process)
        release.set()
        await asyncio.wrap_future(future)
        self.assertIs(future, tracker.submit(first, process))
        await asyncio.wrap_future(tracker.submit(SimpleNamespace(update_id=102), process))
        self.assertEqual(calls, [101, 102])

    async def test_bots_are_independent(self):
        loop = asyncio.get_running_loop()
        a, b = UpdateTracker(loop), UpdateTracker(loop)
        calls = []
        async def process(update):
            calls.append(update.update_id)
        update = SimpleNamespace(update_id=1)
        await asyncio.gather(asyncio.wrap_future(a.submit(update, process)),
                             asyncio.wrap_future(b.submit(update, process)))
        self.assertEqual(calls, [1, 1])


if __name__ == "__main__":
    unittest.main()
