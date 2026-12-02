"""Bounded, per-bot safeguards for Telegram requests and webhook delivery."""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import OrderedDict

from telegram.error import RetryAfter

log = logging.getLogger(__name__)
SAFE_RETRY = frozenset({"sendmessage", "editmessagetext", "editmessagecaption",
                        "editmessagereplymarkup", "answercallbackquery", "deletemessage"})
PACED = SAFE_RETRY | frozenset({"sendphoto", "sendvideo", "sendanimation", "senddocument",
                               "sendaudio", "sendvoice", "sendsticker", "copymessage",
                               "copymessages", "forwardmessage", "forwardmessages", "sendmediagroup"})


class OutboundGate:
    """Pace outbound starts and respect explicit Telegram 429s, never retry ambiguous errors."""
    def __init__(self, interval=0.10):
        self.lock = asyncio.Lock()
        self.interval = interval
        self.next_start = 0.0
        self.cooldown = 0.0

    async def call(self, endpoint, request, *, retry_safe=True):
        method = endpoint.lower()
        if method not in PACED:
            return await request()
        # Only one retry, and only for methods without upload streams.
        for attempt in range(2):
            async with self.lock:
                while True:
                    delay = max(self.next_start, self.cooldown) - time.monotonic()
                    if delay <= 0:
                        break
                    # Do not keep webhook handlers waiting indefinitely.
                    if delay > 12:
                        raise RetryAfter(max(1, int(delay) + 1))
                    await asyncio.sleep(delay)
                self.next_start = time.monotonic() + self.interval
            try:
                return await request()
            except RetryAfter as exc:
                delay = exc.retry_after
                seconds = delay.total_seconds() if hasattr(delay, "total_seconds") else float(delay)
                self.cooldown = max(self.cooldown, time.monotonic() + max(0, seconds) + 0.25)
                log.warning("Telegram rate limit: method=%s retry_after=%.2fs", method, seconds)
                if attempt or method not in SAFE_RETRY or not retry_safe or seconds > 10:
                    raise


class WebhookBusy(Exception):
    pass


class UpdateTracker:
    """Reuse a future for repeated update IDs; bounded and scoped to one bot.
    In-memory only: persistent transaction idempotency remains a separate requirement.
    """
    def __init__(self, loop, max_pending=32, max_entries=4096, ttl=900):
        self.loop = loop
        self.max_pending = max_pending
        self.max_entries = max_entries
        self.ttl = ttl
        self.lock = threading.Lock()
        self.serial = asyncio.Lock()
        self.entries = OrderedDict()

    async def _process(self, process, update):
        async with self.serial:
            return await process(update)

    def submit(self, update, process):
        key = update.update_id
        with self.lock:
            now = time.monotonic()
            for old, (created, future) in list(self.entries.items()):
                if future.done() and now - created >= self.ttl:
                    del self.entries[old]
            if key in self.entries:
                return self.entries[key][1]
            if sum(not future.done() for _, future in self.entries.values()) >= self.max_pending:
                raise WebhookBusy("Telegram update queue full")
            while len(self.entries) >= self.max_entries:
                old = next((k for k, (_, f) in self.entries.items() if f.done()), None)
                if old is None:
                    raise WebhookBusy("Telegram update cache full")
                del self.entries[old]
            future = asyncio.run_coroutine_threadsafe(self._process(process, update), self.loop)
            self.entries[key] = (now, future)
            return future
