"""Read only the current local thread's most recent context-window measurement."""
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from uuid import UUID


BLOCK = 64 * 1024
MAX_TAIL = 4 * 1024 * 1024
MAX_SAFE_INTEGER = (1 << 53) - 1
# Match the outer event envelope only. A message (including pasted JSON) is never
# a usage record. Avoid decoding message bodies, images and tool outputs.
RECORD = re.compile(
    rb'^\s*\{[^{}]*?"type"\s*:\s*"(?:compacted|turn_context|session_meta|'
    rb'event_msg"\s*,\s*"payload"\s*:\s*\{\s*"type"\s*:\s*'
    rb'"(?:token_count|context_compacted|thread_rolled_back|task_started))"')


def measurement(line):
    # A new turn, rollback or compaction invalidates the previous window until
    # the next complete measurement. Never fall back to total_token_usage.
    if len(line) > BLOCK or b'"token_count"' not in line[:512]:
        return None
    try:
        record = json.loads(line)
        event = record['payload']
        if record['type'] != 'event_msg' or event['type'] != 'token_count':
            return None
        info = event['info']
        used = info['last_token_usage']['total_tokens']
        window = info.get('model_context_window')
        if type(used) is not int or not 0 <= used <= MAX_SAFE_INTEGER:
            return None
        # Some restored histories contain a count but no capacity. Keep that
        # separate from a measured percentage, and never invent a denominator.
        if window is None:
            return used, None
        if type(window) is int and 0 < window <= MAX_SAFE_INTEGER:
            return min(used, window), window
    except (KeyError, TypeError, ValueError, RecursionError):
        pass
    return None


def latest(stream, start, size, previous):
    """Search new bytes backwards, stopping at the first relevant complete line."""
    floor = max(start, size - MAX_TAIL)
    pos, end, suffix = size, None, b''
    while pos > floor:
        length = min(pos - floor, BLOCK)
        pos -= length
        stream.seek(pos)
        chunk = stream.read(length)
        if len(chunk) != length:
            raise OSError('rollout changed during read')
        if end is None:
            newline = chunk.rfind(b'\n')
            if newline < 0:
                continue
            end = pos + newline + 1
            chunk = chunk[:newline]
        lines = chunk.split(b'\n')
        lines[-1] += suffix
        for i in range(len(lines) - 1, -1 if pos == start else 0, -1):
            if RECORD.match(lines[i][:512]):
                return end, measurement(lines[i])
        suffix = lines[0][:BLOCK + 1]
    # Do not retain raw line fragments between ticks. Revisit an unfinished line
    # from its start after the writer appends a newline.
    return end if end is not None else start, previous if floor == start else None


class Rollout:
    def __init__(self, path):
        self.path = path
        self.stamp = self.value = None
        self.offset = 0

    def poll(self):
        with self.path.open('rb') as stream:
            stat = os.fstat(stream.fileno())
            stamp = stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns
            if stamp != self.stamp:
                if not self.stamp or stamp[:2] != self.stamp[:2] or stat.st_size <= self.stamp[2]:
                    self.offset, self.value = 0, None
                self.offset, self.value = latest(stream, self.offset, stat.st_size, self.value)
                self.stamp = stamp
            return self.value


class ContextUsage:
    def __init__(self, home=None):
        self.home = Path(home or os.environ.get('CODEX_HOME') or Path.home() / '.codex')
        self.logs = {}
        self.retry_at = {}
        self.pending = {}
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='Sunroom context')

    def close(self):
        self.retain(set())
        self.pool.shutdown(wait=False, cancel_futures=True)

    def locate(self, chat):
        home = self.home.resolve(strict=True)
        databases = (p for p in home.glob('state_*.sqlite') if p.stem[6:].isdigit())
        db = max(databases, key=lambda p: int(p.stem[6:]))
        with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True, timeout=.02)) as conn:
            row = conn.execute('SELECT rollout_path FROM threads WHERE id=?', (chat,)).fetchone()
        if not row or not isinstance(row[0], str):
            return None
        # Codex sometimes indexes local drive paths with the Windows extended prefix.
        filename = row[0]
        if os.name == 'nt' and re.match(r'^\\\\\?\\[a-zA-Z]:\\', filename):
            filename = filename[4:]
        path = Path(filename)
        if not path.name.startswith('rollout-') or not path.name.endswith('-' + chat + '.jsonl'):
            return None
        roots = (home / 'sessions', home / 'archived_sessions')
        # macOS also spells /private/var as /var. Accept the configured home
        # before resolving the path and still require a canonical session root.
        if not any(path.is_relative_to(root) or path.is_relative_to(self.home / root.name) for root in roots):
            return None
        resolved = path.resolve(strict=True)
        if resolved.name == path.name and any(resolved.is_relative_to(root) for root in roots):
            return Rollout(resolved)

    def read(self, chat, *, timeout=None):
        try:
            if not isinstance(chat, str) or str(UUID(chat)) != chat:
                return None
            if time.monotonic() < self.retry_at.get(chat, 0):
                return None
            log = self.logs.get(chat)
            if not log:
                # Cold SQLite opens can be slow. The launcher only waits briefly,
                # then retries on the next tick. Workers never send to a page.
                if chat not in self.pending:
                    self.pending[chat] = self.pool.submit(self.locate, chat)
                if not wait([self.pending[chat]], timeout=timeout).done:
                    return None
                log = self.pending.pop(chat).result()
            if log:
                self.retry_at.pop(chat, None)
                self.logs[chat] = log
                return log.poll()
        except (ValueError, OSError, RuntimeError, sqlite3.Error):
            self.logs.pop(chat, None)
        self.retry_at[chat] = time.monotonic() + 2
        return None

    def packet(self, chat):
        value = self.read(chat, timeout=.002)
        if value is None and chat in self.retry_at:
            return 'unavailable'
        return value

    def retain(self, chats):
        for chat in self.pending.keys() - chats:
            self.pending.pop(chat).cancel()
        for cache in (self.logs, self.retry_at):
            for chat in cache.keys() - chats:
                del cache[chat]
