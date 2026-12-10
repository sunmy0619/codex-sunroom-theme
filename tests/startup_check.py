"""Exercise first and subsequent startup replies through both launcher entry paths."""
import json
from pathlib import Path
import queue
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import launch
from engine import Rooms
from transport import Pipes


class StartupCheck(unittest.TestCase):
    def setUp(self):
        self.pipe = object.__new__(Pipes)
        self.pipe.n = 0
        self.pipe.w = 123
        self.pipe.q = Mock()
        self.pipe.proc = Mock()
        self.pipe.proc.poll.return_value = None
        self.pipe.endtest = Mock()
        self.pipe.close = Mock()
        self.pipe.profile = Path(__file__).parent
        self.room = Mock()
        self.room.chat_relay = None
        self.room.tick.return_value = [{'css': True}]
        self.requests = []

        def write(fd, raw):
            self.requests.append(json.loads(raw.rstrip(b'\0')))
            return len(raw)

        for p in (patch('transport.os.write', write),
                  patch.object(launch, 'Pipes', return_value=self.pipe),
                  patch.object(launch, 'Rooms', return_value=self.room),
                  patch.object(launch, 'log'), patch.object(launch, 'suspend'),
                  patch.object(launch, 'visible_process_window', return_value=True),
                  patch.object(launch.time, 'sleep')):
            p.start()
            self.addCleanup(p.stop)

    def test_delayed_reply_is_used_without_resending(self):
        # A 15-second startup misses the old 10-second wait.
        def delayed_reply(timeout):
            if timeout < 15:
                raise queue.Empty
            return {'id': 1, 'result': {'targetInfos': []}}

        self.pipe.q.get.side_effect = delayed_reply
        launch.theme('test', probe=True)
        self.assertEqual([r['method'] for r in self.requests], ['Target.getTargets'])
        self.room.tick.assert_called_once_with([])
        self.pipe.endtest.assert_called_once()

    def test_no_reply_is_bounded_in_both_modes(self):
        self.pipe.q.get.side_effect = queue.Empty
        for probe in (False, True):
            with self.subTest(probe=probe):
                with self.assertRaisesRegex(launch.StartupError, '30 秒.*仍在运行'):
                    launch.theme('test', probe)
                self.pipe.proc.wait.assert_not_called()
                self.pipe.proc.terminate.assert_not_called()
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.pipe.close.call_count, 2)
        self.pipe.endtest.assert_called_once()

    def test_early_exit_and_pipe_closure(self):
        self.pipe.q.get.return_value = None
        for code, detail in ((0, '退出码 0'), (None, '管道已断开')):
            self.pipe.proc.poll.return_value = code
            with self.subTest(code=code), self.assertRaisesRegex(launch.StartupError, detail):
                launch.theme('test', probe=False)

    def test_later_missing_reply_names_the_stage_and_stops(self):
        page = dict(targetId='page', type='page', url='app://-/index.html')
        stages = [
            ('Target.getTargets', {'targetInfos': []}),
            ('Target.getTargets', {'targetInfos': [page]}),
            ('Target.attachToTarget', {'sessionId': 'session'}),
            ('Page.getFrameTree', {'frameTree': {'frame': {'id': 'frame', 'url': page['url']}}}),
            ('Page.createIsolatedWorld', {'executionContextId': 1}),
            ('Runtime.evaluate', {'result': {'value': 'load'}}),
            ('Runtime.evaluate', {'result': {'value': 'ready'}}),
            ('Runtime.evaluate', {'result': {'value': {'css': True}}}),
        ]
        labels = ['读取主题状态', '加载主题', '同步主题设置']
        for probe in (False, True):
            for index in range(1, len(stages)):
                method = stages[index][0]
                expected = labels[index-5] if index >= 5 else method
                with self.subTest(probe=probe, stage=expected):
                    self.requests.clear()
                    self.pipe.reply_deadline = None
                    clock = [100.]
                    def reply(timeout):
                        pos = len(self.requests)-1
                        name, result = stages[index if index == 1 and pos > index else pos]
                        self.assertEqual(self.requests[pos]['method'], name)
                        if pos >= index:
                            self.assertAlmostEqual(timeout, 30.)
                            clock[0] += timeout
                            raise queue.Empty
                        return {'id': self.pipe.n, 'result': result}

                    self.pipe.q.get.side_effect = reply
                    with patch('engine.payload', return_value='test-theme'):
                        room = Rooms(self.pipe)
                    with patch.object(launch, 'Rooms', return_value=room), \
                         patch.object(room, 'start_chats'), \
                         patch.object(launch.time, 'monotonic', side_effect=lambda: clock[0]), \
                         self.assertRaisesRegex(launch.StartupError, expected) as error:
                        launch.theme('test', probe)
                    seconds = 60 if index == 1 else 30
                    self.assertIn(f'{seconds}.0 秒', str(error.exception))
                    self.assertEqual(len(self.requests), index+1+(index == 1))
                    self.pipe.proc.wait.assert_not_called()

    def test_slow_page_can_become_ready(self):
        self.pipe.q.get.return_value = {'id': 1, 'result': {'targetInfos': []}}
        clock = [0.]
        self.room.tick.side_effect = lambda targets: [{'css': clock[0] >= 40}]
        def sleep(seconds):
            clock[0] += seconds
        with patch.object(launch.time, 'monotonic', side_effect=lambda: clock[0]), \
             patch.object(launch.time, 'sleep', side_effect=sleep):
            launch.theme('test', probe=True)
        self.assertGreaterEqual(clock[0], 40)
        self.assertEqual(self.pipe.reply_timeout, 10)

    def test_total_budget_caps_the_next_reply(self):
        clock = [0.]
        def reply(timeout):
            if len(self.requests) == 1:
                return {'id': self.pipe.n, 'result': {'targetInfos': []}}
            self.assertAlmostEqual(timeout, 2.)
            clock[0] += timeout
            raise queue.Empty
        def slow_tick(targets):
            clock[0] += 58
            self.pipe.call('Page.getFrameTree')
        self.room.tick.side_effect = slow_tick
        self.pipe.q.get.side_effect = reply
        with patch.object(launch.time, 'monotonic', side_effect=lambda: clock[0]), \
             self.assertRaisesRegex(launch.StartupError, 'Page.getFrameTree.*2.0 秒'):
            launch.theme('test', probe=True)

    def test_desktop_resumes_when_window_appears_after_query_failure(self):
        clock = [0.]
        self.pipe.q.get.side_effect = lambda timeout: {'id':self.pipe.n, 'result':{'targetInfos':[]}}
        ticks = []
        def tick(targets):
            ticks.append(clock[0])
            if len(ticks)==1:
                clock[0]=60.
                raise launch.WindowListTimeout('Target.getTargets')
            self.assertGreaterEqual(clock[0], 150.)
            return [{'css':True}]
        self.room.tick.side_effect=tick
        self.pipe.proc.poll.side_effect=lambda: 0 if len(ticks)==2 else None
        def sleep(seconds):
            clock[0]+=seconds
        with patch.object(launch.time,'monotonic',side_effect=lambda:clock[0]), \
             patch.object(launch.time,'sleep',side_effect=sleep), \
             patch.object(launch,'visible_process_window',side_effect=lambda pid:clock[0]>=150), \
             patch.object(launch,'suspend',return_value=False):
            launch.theme('test')
        self.assertEqual(ticks,[0.,150.])
        self.pipe.proc.terminate.assert_not_called()

    def test_desktop_window_wait_is_bounded_and_checks_child_exit(self):
        for code, expected in ((None,'未观察到'),(7,'退出码 7')):
            clock=[178.]
            self.pipe.proc.poll.side_effect=lambda:code
            def sleep(seconds):
                clock[0]+=seconds
            with self.subTest(code=code), patch.object(launch.time,'monotonic',side_effect=lambda:clock[0]), \
                 patch.object(launch.time,'sleep',side_effect=sleep), \
                 patch.object(launch,'visible_process_window',return_value=False), \
                 self.assertRaisesRegex(launch.StartupError,expected):
                launch.wait_for_desktop_window(self.pipe.proc,180.)
            self.assertLessEqual(clock[0],180.)

    def test_visible_window_only_grants_one_recovery_attempt(self):
        self.pipe.q.get.return_value={'id':1,'result':{'targetInfos':[]}}
        self.pipe.proc.pid=1234
        self.room.tick.side_effect=launch.WindowListTimeout('Target.getTargets')
        with patch.object(launch,'visible_process_window',side_effect=[False,True,True]), \
             self.assertRaisesRegex(launch.StartupError,'Target.getTargets.*PID 1234.*有可见窗口'):
            launch.theme('test')
        self.assertEqual(self.room.tick.call_count,2)
        self.pipe.proc.terminate.assert_not_called()

    def test_desktop_start_without_a_theme_page_finishes_or_reports_exit(self):
        with patch('engine.payload', return_value='fixture'):
            room = Rooms(self.pipe)
        def reply(timeout):
            return {'id': self.pipe.n, 'result': {'targetInfos': []}}
        self.pipe.q.get.side_effect = reply
        for exited in (False, True):
            with self.subTest(exited=exited):
                self.pipe.reply_deadline = None
                clock = [0.]
                def sleep(seconds):
                    clock[0] += seconds
                self.pipe.proc.poll.side_effect = lambda: 17 if exited and clock[0]>=1 else None
                with patch.object(launch, 'Rooms', return_value=room), patch.object(room, 'start_chats'), \
                     patch.object(launch.time, 'monotonic', side_effect=lambda: clock[0]), \
                     patch.object(launch.time, 'sleep', side_effect=sleep), \
                     self.assertRaises(launch.StartupError) as error:
                    launch.theme('test')
                if exited:
                    self.assertIn('退出码 17', str(error.exception))
                else:
                    self.assertIn('尚无可加载主题的页面', str(error.exception))
                    self.assertLess(clock[0], launch.LAUNCH_READY_SECONDS+1)
                self.pipe.proc.terminate.assert_not_called()

    def test_late_or_retried_snapshot_does_not_pollute_next_request(self):
        for late_first in (False, True):
            with self.subTest(late_first=late_first):
                self.pipe.n = 0
                self.requests.clear()
                self.pipe.reply_deadline = 90.
                clock = [0.]
                first, second = (1, 2) if late_first else (2, 1)
                replies = iter([None, (first, 'snapshot'), (second, 'stale'), (3, 'fresh')])
                def read(timeout):
                    reply = next(replies)
                    if reply is None:
                        clock[0] += timeout
                        raise queue.Empty
                    return {'id': reply[0], 'result': reply[1]}
                self.pipe.q.get.side_effect = read
                with patch.object(launch.time, 'monotonic', side_effect=lambda: clock[0]):
                    self.assertEqual(self.pipe.call('Target.getTargets'), 'snapshot')
                    self.assertEqual(self.pipe.call('Page.getFrameTree'), 'fresh')
                self.assertEqual([r['method'] for r in self.requests],
                                 ['Target.getTargets', 'Target.getTargets', 'Page.getFrameTree'])

    def test_cached_window_is_revalidated_and_disappearing_page_is_removed(self):
        page = dict(targetId='page', type='page', url='app://-/index.html')
        self.pipe.reply_deadline = 90.
        frame_url = [page['url']]
        def read(timeout):
            method = self.requests[-1]['method']
            result = {'Target.attachToTarget': {'sessionId': 'session'},
                      'Page.getFrameTree': {'frameTree': {'frame': {'id':'frame', 'url':frame_url[0]}}},
                      'Page.createIsolatedWorld': {'executionContextId': 1},
                      'Runtime.evaluate': {'result': {'value': 'pending'}},
                      'Target.getTargets': {'targetInfos': []}}[method]
            return {'id': self.pipe.n, 'result': result}
        self.pipe.q.get.side_effect = read
        clock = [0.]
        with patch('engine.payload', return_value='fixture'), \
             patch.object(launch.time, 'monotonic', side_effect=lambda: clock[0]):
            room = Rooms(self.pipe)
            self.assertEqual(room.tick([page]), ['pending'])
            self.requests.clear()
            frame_url[0] = 'about:blank'
            self.assertEqual(room.tick(), [])
            self.assertEqual([r['method'] for r in self.requests], ['Page.getFrameTree'])
            clock[0] = 4.
            self.assertEqual(room.tick(), [])
            self.assertEqual(self.requests[-1]['method'], 'Target.getTargets')
            self.assertFalse(room.seen)


if __name__ == '__main__':
    unittest.main()
