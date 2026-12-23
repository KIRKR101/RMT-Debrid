import asyncio
import os
import tempfile
import unittest
from unittest.mock import patch

from starlette.websockets import WebSocketState

# Keep standalone runs away from the user's configuration and database.
_test_root = tempfile.mkdtemp(prefix='rmt-broadcast-')
os.environ.setdefault('CONFIG_FILE', os.path.join(_test_root, 'config.toml'))
os.environ.setdefault('DATABASE_URL', 'sqlite:///' + os.path.join(_test_root, 'downloads.db'))
os.environ.setdefault('RD_API_KEY', 'test-token')
os.environ.setdefault('DOWNLOAD_FOLDER', os.path.join(_test_root, 'downloads'))

import main


class Socket:
    client_state = WebSocketState.CONNECTED

    def __init__(self, send):
        self.send_json = send


class BroadcastTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.lock_patch = patch.object(main, 'state_lock', asyncio.Lock())
        self.lock_patch.start()
        self.addCleanup(self.lock_patch.stop)

    async def test_clients_receive_concurrently_and_failed_connection_is_removed(self):
        started = asyncio.Event()
        release = asyncio.Event()
        received = []

        async def slow(message):
            started.set()
            await release.wait()
            received.append(('slow', message))

        async def fast(message):
            received.append(('fast', message))

        async def broken(message):
            raise OSError('disconnected')

        slow_socket, fast_socket, broken_socket = Socket(slow), Socket(fast), Socket(broken)
        with patch.object(main, 'active_connections', [slow_socket, fast_socket, broken_socket]):
            pending = asyncio.create_task(main._broadcast_message({'type': 'update'}))
            await asyncio.wait_for(started.wait(), timeout=1)
            try:
                # The fast client is reached before the slow send completes.
                self.assertEqual(received, [('fast', {'type': 'update'})])
            finally:
                release.set()
                await pending
            self.assertEqual(main.active_connections, [slow_socket, fast_socket])
            self.assertEqual(len(received), 2)

    async def test_concurrent_broadcasts_preserve_per_client_order(self):
        started = asyncio.Event()
        release = asyncio.Event()
        received = []

        async def send(message):
            if message['sequence'] == 1:
                started.set()
                await release.wait()
            received.append(message['sequence'])

        with patch.object(main, 'active_connections', [Socket(send)]):
            first = asyncio.create_task(main._broadcast_message({'sequence': 1}))
            await asyncio.wait_for(started.wait(), timeout=1)
            second = asyncio.create_task(main._broadcast_message({'sequence': 2}))
            try:
                await asyncio.sleep(0)
                self.assertEqual(received, [])
            finally:
                release.set()
                await asyncio.gather(first, second)
            self.assertEqual(received, [1, 2])
