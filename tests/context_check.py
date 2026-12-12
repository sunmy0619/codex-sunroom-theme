"""Exercise local context readings, preferences and per-window routing offline."""
from contextlib import closing
from concurrent.futures import Future
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import contextusage
import engine
import fontprefs


def line(kind, **data):
    return json.dumps(dict(ordinal=12, type=kind, payload=data)).encode() + b'\n'


def count(used, window):
    return line('event_msg', type='token_count', info=dict(
        last_token_usage=dict(input_tokens=1, total_tokens=used),
        total_token_usage=dict(total_tokens=8000000), model_context_window=window))


class ContextCheck(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = home = Path(folder.name)
        (home / 'sessions').mkdir()
        self.chat, self.other = str(uuid4()), str(uuid4())
        self.a, self.b = [home / 'sessions' / ('rollout-date-' + chat + '.jsonl')
                          for chat in (self.chat, self.other)]
        self.a.write_bytes(count(32001, 100000))
        self.b.write_bytes(count(99, 100))
        self.db = home / 'state_5.sqlite'
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT)')
            db.executemany('INSERT INTO threads VALUES (?,?)', [
                (self.chat, str(self.a)), (self.other, str(self.b))])
            db.commit()
        self.reader = contextusage.ContextUsage(home)
        self.addCleanup(self.reader.close)

    def append(self, data):
        with self.a.open('ab') as f:
            f.write(data)
        return self.reader.read(self.chat)

    def test_latest_complete_usage_and_resets(self):
        self.assertEqual(self.reader.read(self.chat), (32001, 100000))
        fragment = count(65000, 100000)
        self.assertEqual(self.append(fragment[:-2]), (32001, 100000))
        self.assertEqual(self.append(fragment[-2:]), (65000, 100000))
        self.assertIsNone(self.append(line('compacted', message='summary')))
        self.assertEqual(self.append(count(6000, 100000)), (6000, 100000))
        self.assertIsNone(self.append(line('event_msg', type='context_compacted')))
        self.assertEqual(self.append(count(100, 200)), (100, 200))
        self.assertIsNone(self.append(line('event_msg', type='task_started', model_context_window=500)))
        self.assertEqual(self.append(count(7, 500)), (7, 500))
        self.assertIsNone(self.append(line('turn_context', model='other')))
        self.assertEqual(self.append(count(511, 500)), (500, 500))
        self.assertIsNone(self.append(line('event_msg', type='thread_rolled_back')))
        self.assertEqual(self.append(count(0, 500)), (0, 500))
        self.assertEqual(self.append(line('response_item', text=count(33, 500).decode())), (0, 500))
        self.assertEqual(self.append(line('event_msg', type='item_completed', item=json.loads(count(33, 500)))), (0, 500))
        self.assertIsNone(self.append(line('event_msg', type='token_count', info=None)))
        for used, window in [(False, 500), (1, 0), (-1, 10), (4.5, 9), (2, 2**54)]:
            self.assertIsNone(self.append(count(used, window)))
        self.a.write_bytes(count(1, 20))
        self.assertEqual(self.reader.read(self.chat), (1, 20))
        self.a.unlink()
        self.assertIsNone(self.reader.read(self.chat))

    def test_partial_measurements_and_unavailable_file(self):
        self.assertEqual(self.append(count(2900, None)), (2900, None))
        self.assertEqual(self.reader.packet(self.chat), (2900, None))
        self.assertEqual(self.append(count(0, None)), (0, None))
        self.assertIsNone(self.append(line('event_msg', type='token_count', info=dict(
            total_token_usage=dict(total_tokens=7000), model_context_window=8000))))
        self.assertIsNone(self.reader.packet(self.chat))
        self.a.unlink()
        self.assertEqual(self.reader.packet(self.chat), 'unavailable')
        self.a.write_bytes(count(2, 5))
        self.reader.retry_at[self.chat] = 0
        self.assertEqual(self.reader.read(self.chat), (2, 5))
        self.assertNotIn(self.chat, self.reader.retry_at)

    @unittest.skipUnless(sys.platform == 'win32', 'Windows drive paths')
    def test_extended_drive_paths(self):
        for path, expected in [(self.a, (32001, 100000)), (self.home / self.a.name, None)]:
            if not path.exists():
                path.write_bytes(count(1, 10))
            with closing(sqlite3.connect(self.db)) as db:
                db.execute('UPDATE threads SET rollout_path=? WHERE id=?', ('\\\\?\\' + str(path), self.chat))
                db.commit()
            self.reader.retain(set())
            self.assertEqual(self.reader.read(self.chat), expected)

    def test_mismatched_or_missing_index_never_uses_another_chat(self):
        self.assertIsNone(self.reader.read(str(uuid4())))
        self.assertIsNone(self.reader.read('invalid'))
        for path in (self.b, self.home / self.a.name):
            if not path.exists():
                path.write_bytes(count(1, 10))
            with closing(sqlite3.connect(self.db)) as db:
                db.execute('UPDATE threads SET rollout_path=? WHERE id=?', (str(path), self.chat))
                db.commit()
            self.reader.retain(set())
            self.assertIsNone(self.reader.read(self.chat))
        self.assertEqual(self.reader.read(self.other), (99, 100))

    def test_only_tail_and_appended_bytes_read(self):
        block = contextusage.BLOCK
        for n in (0, block-40, block, block+1):
            data = b'x' * (128*block) + b'\n' + count(50, 100) + b'x'*n + b'\n'
            stream = io.BytesIO(data)
            with patch.object(stream, 'read', wraps=stream.read) as read:
                end, value = contextusage.latest(stream, 0, len(data), None)
                self.assertLessEqual(sum(c.args[0] for c in read.call_args_list), 2*block)
            self.assertEqual((end, value), (len(data), (50, 100)))
        new = count(2, 10)
        stream = io.BytesIO(data + new)
        with patch.object(stream, 'read', wraps=stream.read) as read:
            self.assertEqual(contextusage.latest(stream, end, end+len(new), value)[1], (2, 10))
            read.assert_called_once_with(len(new))
        self.reader.read(self.chat)
        with patch('contextusage.latest', side_effect=AssertionError('unchanged file read again')):
            self.assertEqual(self.reader.read(self.chat), (32001, 100000))

    def test_preferences(self):
        path = self.home / 'preferences.json'
        old = dict(fontprefs.DEFAULT)
        old.pop('contextDisplay')
        self.assertEqual(fontprefs.validate(old)['contextDisplay'], 'compact')
        for mode in ('off', 'detailed', 'compact'):
            values = dict(old, contextDisplay=mode)
            self.assertTrue(fontprefs.save(values, path))
            self.assertEqual(fontprefs.read(path), (values, False))
        self.assertNotIn('contextDisplay', json.loads(path.read_bytes()))
        self.assertFalse(fontprefs.save(dict(old, contextDisplay='invalid'), path))

    def test_windows_and_late_delivery(self):
        with patch('engine.payload',return_value=''), patch('engine.fontprefs.read',return_value=(dict(fontprefs.DEFAULT),False)):
            rooms = engine.Rooms(None)
        self.addCleanup(rooms.close_chats)
        rooms.context_usage.close()
        rooms.context_usage = self.reader
        for thread in (self.chat, self.other):
            self.reader.read(thread)
        rooms._output = Mock(return_value=True)
        views = {'a':('port-a', self.chat, 1), 'b':('port-b', self.other, 2), 'c':('port-c', self.chat, 4)}
        with patch.object(self.reader, 'read', wraps=self.reader.read) as read:
            rooms.dispatch_context(views)
            self.assertEqual(read.call_count, 2)
        self.assertEqual([c.args[2] for c in rooms._output.call_args_list], [
            [self.chat, 1, (32001, 100000)], [self.other, 2, (99, 100)], [self.chat, 4, (32001, 100000)]])
        rooms._output.reset_mock()
        rooms.dispatch_context(views)
        rooms._output.assert_not_called()
        views['a'] = ('port-a', self.other, 3)
        rooms._output.return_value = False
        rooms.dispatch_context(views)
        self.assertNotIn('a', rooms.context_sent)
        rooms._output.return_value = True
        rooms.dispatch_context(views)
        self.assertEqual(rooms._output.call_args.args[2], [self.other, 3, (99, 100)])
        rooms.values['contextDisplay'] = 'off'
        with patch.object(self.reader, 'read', side_effect=AssertionError('read while off')):
            rooms.dispatch_context(views)
        self.assertFalse(self.reader.logs or rooms.context_sent)

    def test_inflight_index_lookup_dropped_on_switch(self):
        delayed = Future()
        delayed.set_running_or_notify_cancel()
        with patch.object(self.reader.pool, 'submit', return_value=delayed) as submit:
            self.assertIsNone(self.reader.read(self.chat, timeout=0))
            self.assertIsNone(self.reader.read(self.chat, timeout=0))
            submit.assert_called_once()
            self.reader.retain({self.other})
        delayed.set_result(contextusage.Rollout(self.a))
        self.assertFalse(self.reader.pending or self.reader.logs)
        self.assertEqual(self.reader.read(self.other), (99, 100))

    def test_tick_without_whisper_relay(self):
        pipe = Mock(reply_deadline=1)
        page = dict(type='page', url='app://-/local/' + self.chat, targetId='page')
        port = ('session', 4, 'private')
        events = []
        def call(method, *args, **kwargs):
            if method == 'Page.getFrameTree':
                return dict(frameTree=dict(frame=dict(id='frame', url=page['url'])))
            if method == 'Page.createIsolatedWorld':
                return dict(executionContextId=4)
            raise AssertionError(method)
        pipe.call.side_effect = call
        with patch('engine.payload', return_value=''), patch('engine.fontprefs.read', return_value=(dict(fontprefs.DEFAULT), False)):
            rooms = engine.Rooms(pipe)
        self.addCleanup(rooms.close_chats)
        rooms.seen['page'], rooms.outputs['page'] = port[0], port
        rooms.context_usage.home = self.home
        rooms.evaluate = Mock(return_value=dict(revision=1))
        def output(target, action, args):
            self.assertEqual(target, port)
            if 'this.view()' in action:
                return dict(chat='', turn='', epoch=3, visible=True, context=True, contextChat=self.chat)
            self.assertIn('this.context(', action)
            events.append(args)
            return True
        rooms._output = output
        rooms.tick([page])
        self.assertFalse(events or rooms.context_usage.logs or rooms.context_usage.pending)
        pipe.reply_deadline = None
        rooms.tick([page])
        for job in rooms.context_usage.pending.values():
            job.result(timeout=3)
        rooms.tick([page])
        self.assertEqual(events[-1], [self.chat, 3, (32001, 100000)])
        with self.a.open('ab') as f:
            f.write(count(4000, 20000))
        rooms.tick([page])
        self.assertEqual(events[-1], [self.chat, 3, (4000, 20000)])
        n = len(events)
        rooms.tick([page])
        rooms.values['contextDisplay'] = 'off'
        rooms.tick([page])
        self.assertEqual(len(events), n)
        self.assertFalse(rooms.context_usage.logs)


if __name__ == '__main__':
    unittest.main()
