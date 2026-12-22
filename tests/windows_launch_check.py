"""Offline regression for Store identity, pipe creation and startup diagnostics."""
from contextlib import nullcontext
import ctypes
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import chatrelay
import engine
import launch
import transport
import winclient
from startup_log import StartupLog

EXE = r'C:\Program Files\WindowsApps\OpenAI.Codex_26.1209.2770.0_x64__2p2nqsd0c76g0\app\ChatGPT.exe'
ALIAS = r'C:\Test User\Microsoft\WindowsApps\chatgpt-desktop.exe'


def link(family=winclient.FAMILY, app=winclient.APP_ID, target=EXE, tag=0x8000001B, version=3, flag='0'):
    text = '\0'.join([family, app, target, flag, '']).encode('utf-16-le')
    return struct.pack('<IHHI', tag, len(text)+4, 0, version) + text


class WindowsLaunch(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.log = StartupLog(self.root, False)
        self.history = self.root/'startup.log'
        for p in (patch.object(launch, 'here', self.root), patch.object(launch, 'notice'),
                  patch.object(launch, 'suspend', return_value=False), patch.object(launch, 'K')):
            p.start()
            self.addCleanup(p.stop)

    def test_alias_must_point_to_this_version_and_app(self):
        self.assertTrue(winclient._matches_link(link(), EXE))
        self.assertTrue(winclient._matches_link(link(target=EXE.upper()), EXE))
        for bad in [b'', b'not a link', link()[:-2], link() + b'\0\0', link(tag=1), link(version=2),
                    link(family='Other'), link(app=winclient.FAMILY+'!Other'), link(flag='1'),
                    link(target=EXE.replace('2770', '2771')), link(target='ChatGPT.exe'),
                    link(target=EXE.replace('ChatGPT', 'codex'))]:
            self.assertFalse(winclient._matches_link(bad, EXE))
        self.assertEqual(winclient.package_version(EXE), '26.1209.2770.0')

    def test_process_image_on_another_store_volume_must_be_the_same_file(self):
        package = Path(EXE).parent.parent.name
        image = Path('F:/WindowsApps')/package/'app'/'ChatGPT.exe'

        def query_image(handle, flags, buf, size):
            buf.value = str(image)
            return True

        def query_package(handle, size, buf):
            buf.value = package
            return 0

        with patch.object(winclient, 'K') as kernel, patch.object(Path, 'samefile', autospec=True) as samefile:
            kernel.OpenProcess.return_value = 123
            kernel.QueryFullProcessImageNameW.side_effect = query_image
            kernel.GetPackageFullName.side_effect = query_package
            proc = Mock(pid=42)
            samefile.return_value = True
            self.assertEqual(winclient.process_identity(proc, EXE), 'store')
            samefile.assert_called_once_with(image, Path(EXE))
            package = package.replace('2770', '2771')
            self.assertEqual(winclient.process_identity(proc, EXE), 'mismatch')
            package = Path(EXE).parent.parent.name
            samefile.return_value = False
            self.assertEqual(winclient.process_identity(proc, EXE), 'mismatch')
            samefile.side_effect = PermissionError
            self.assertEqual(winclient.process_identity(proc, EXE), 'mismatch')
            image = Path(EXE)
            self.assertEqual(winclient.process_identity(proc, EXE), 'store')

    def test_native_failure_requires_second_verified_query(self):
        with patch.object(launch, 'store_client', side_effect=OSError), \
             patch.object(launch, 'appx_client', return_value={'exe':EXE}) as legacy:
            self.assertEqual(launch.client()['exe'], EXE)
            legacy.assert_called_once()
            legacy.side_effect = OSError()
            with self.assertRaises(OSError):
                launch.client()

    def test_protected_package_needs_matching_alias_when_stat_is_denied(self):
        folder = Path(EXE).parent.parent
        response = json.dumps(dict(location=str(folder), name=folder.name, running=0)).encode()
        with patch.object(launch.subprocess, 'check_output', return_value=response), \
             patch.object(Path, 'stat', side_effect=ctypes.WinError(5)), \
             patch.object(winclient, 'desktop_alias', return_value=nullcontext(ALIAS)) as alias:
            self.assertEqual(launch.appx_client(), dict(exe=EXE, running=0, lookup='appx'))
            alias.assert_called_once_with(Path(EXE))
            alias.return_value = nullcontext(None)
            with self.assertRaises(PermissionError):
                winclient.package_exe(folder, folder.name)
            with self.assertRaises(OSError):
                winclient.package_exe(folder, folder.name.replace('2770', '2771'))

    def test_open_client_cancel_preserves_existing_session(self):
        with patch.object(launch, 'client', return_value=dict(exe=EXE, running=1)), \
             patch.object(launch, 'theme') as theme, patch.object(launch.ctypes, 'get_last_error', return_value=0), \
             patch.object(launch.os, 'startfile') as original, patch.object(sys, 'argv', ['start.py']):
            launch.notice.return_value = 2
            launch.run()
            theme.assert_not_called()
            original.assert_not_called()
            self.assertIn('cancelled', self.history.read_text('ascii'))

    def test_registered_alias_or_direct_path_preserves_handles_and_environment(self):
        args = [EXE, '--remote-debugging-pipe', '--remote-debugging-io-pipes=200,201']
        env = {'CODEX_HOME': 'custom', 'CODEX_CLI_PATH': 'custom-cli', 'OPENAI_API_KEY': 'secret'}
        si = transport.subprocess.STARTUPINFO()
        si.lpAttributeList = {'handle_list':[200,201]}
        for alias in (ALIAS, None):
            with self.subTest(alias=alias), patch.object(transport, 'desktop_alias', return_value=nullcontext(alias)), \
                 patch.object(transport.subprocess, 'Popen') as popen:
                transport.start_process(EXE, args, env, si, self.log)
                popen.assert_called_once()
                a, kw = popen.call_args
                # Notification activation uses ChatGPT.exe. Keep argv[0] identical
                # even when Windows must start the app through its registered alias.
                self.assertEqual(a[0], [EXE, '--remote-debugging-pipe', '--remote-debugging-io-pipes=200,201'])
                self.assertEqual(kw.get('executable'), alias)
                self.assertIs(kw['env'], env)
                self.assertIs(kw['startupinfo'], si)
                self.assertNotIn('shell', kw)
                self.assertEqual(Path(kw['cwd']), Path(os.environ['SystemRoot'])/'System32')
                self.assertEqual(args[0], EXE)
                self.assertNotIn('secret', self.history.read_text('ascii'))

    def test_only_vanished_alias_can_fall_back_before_creation(self):
        with patch.object(transport, 'desktop_alias', return_value=nullcontext(ALIAS)), \
             patch.object(transport.subprocess, 'Popen', side_effect=[ctypes.WinError(2), 'ok']) as start:
            self.assertEqual(transport.start_process(EXE, [EXE], {}, None, self.log), 'ok')
            self.assertEqual([c.args[0] for c in start.call_args_list], [[EXE], [EXE]])
            self.assertEqual([c.kwargs.get('executable') for c in start.call_args_list], [ALIAS, None])
            self.assertIn('alias-missing', self.history.read_text('ascii'))

    def test_access_denied_before_theme_is_specific_and_not_retried(self):
        for alias in (None, ALIAS):
            with self.subTest(alias=alias), patch.object(transport, 'desktop_alias', return_value=nullcontext(alias)), \
                 patch.object(transport.subprocess, 'Popen', side_effect=ctypes.WinError(5)) as popen, \
                 patch.object(launch, 'client', return_value=dict(exe=EXE, running=0)), \
                 patch.object(launch.ctypes, 'get_last_error', return_value=0), \
                 patch.object(launch, 'Rooms') as rooms, patch.object(sys, 'argv', ['start.py']):
                launch.run()
                popen.assert_called_once()
                rooms.assert_not_called()
                self.assertIn('WinError 5', launch.notice.call_args.args[0])
                self.assertIn('商店桌面别名' if alias else '商店程序路径', launch.notice.call_args.args[0])
                self.assertIn('spawn PermissionError WinError 5', (self.root/'state.txt').read_text('utf8'))
                lines = self.history.read_text('ascii').splitlines()
                self.assertIn('route='+('alias' if alias else 'direct'), lines[-2])
                self.assertIn('at=spawn kind=PermissionError winerror=5', lines[-1])
                self.assertNotIn('WindowsApps', '\n'.join(lines))

    def test_mismatched_process_stops_before_theme_and_has_recovery_steps(self):
        with patch.object(transport, 'start_process', return_value=Mock()) as start, \
             patch.object(transport, 'process_identity', return_value='mismatch'), \
             patch.object(launch, 'client', return_value=dict(exe=EXE, running=0)), \
             patch.object(launch.ctypes, 'get_last_error', return_value=0), \
             patch.object(launch, 'Rooms') as rooms, patch.object(sys, 'argv', ['start.py']):
            launch.run()
            start.assert_called_once()
            rooms.assert_not_called()
            message = launch.notice.call_args.args[0]
            for detail in ('identity-mismatch', '官方图标', '版本号', '安装盘符'):
                self.assertIn(detail, message)
            self.assertNotIn(EXE, message)
            self.assertIn('at=identity-mismatch kind=OSError', self.history.read_text('ascii'))

    def test_locked_whisper_file_does_not_block_desktop_theme(self):
        # Use Windows file sharing rules to make the actual os.replace fail.
        path = self.root/'whisper-session.bin'
        path.write_bytes(b'busy')
        pipe = Mock()
        pipe.call.return_value = dict(targetInfos=[])
        pipe.proc.poll.side_effect = [None, 0, 0, 0]
        with path.open('rb') as locked, patch.object(engine, 'here', self.root), \
             patch.object(engine, 'payload', return_value='test'), \
             patch.object(engine.Rooms, 'tick', return_value=[dict(css=True)]) as tick, \
             patch.object(chatrelay, 'Relay') as relay, patch.object(chatrelay, 'protect', return_value=b'test'), \
             patch.object(launch, 'Pipes', return_value=pipe), patch.object(launch.time, 'sleep'), \
             patch.object(launch, 'visible_process_window', return_value=True):
            relay.return_value.environment.return_value = {}
            launch.theme(EXE, report=self.log)
            self.assertEqual(locked.read(), b'busy')
            tick.assert_called_once()
            relay.return_value.close.assert_called_once()
            pipe.close.assert_called_once()
            pipe.proc.terminate.assert_not_called()
        history = self.history.read_text('ascii')
        self.assertIn('kind=PermissionError', history)
        self.assertLess(history.index('whisper-unavailable'), history.index('theme-ready'))
        self.assertNotIn('failure', history)
        self.assertEqual(set(self.root.iterdir()), {path, self.history, self.root/'state.txt'})

    def test_relay_closes_if_local_protection_fails(self):
        with patch.object(chatrelay, 'Relay') as relay, patch.object(chatrelay, 'protect', side_effect=OSError):
            relay.return_value.environment.return_value = {}
            with self.assertRaises(OSError):
                chatrelay.ChatRelay(self.root, self.root)
            relay.return_value.close.assert_called_once()
        self.assertFalse(any(self.root.iterdir()))

    def test_locked_descriptor_on_exit_does_not_mask_theme_result(self):
        with patch.object(chatrelay, 'Relay') as relay, patch.object(chatrelay, 'protect', return_value=b'test'):
            relay.return_value.environment.return_value = {}
            inbox = chatrelay.ChatRelay(self.root, self.root)
            with inbox.path.open('rb') as busy:
                inbox.close()
                self.assertEqual(busy.read(), b'test')
            relay.return_value.close.assert_called_once()

    def test_denied_required_asset_is_reported_separately(self):
        pipe = Mock()
        pipe.call.return_value = dict(targetInfos=[])
        pipe.proc.poll.return_value = None
        with patch.object(launch, 'Pipes', return_value=pipe), \
             patch.object(launch, 'Rooms', side_effect=ctypes.WinError(5)), \
             patch.object(launch, 'visible_process_window', return_value=True), \
             patch.object(launch, 'client', return_value=dict(exe=EXE, running=0)), \
             patch.object(launch.ctypes, 'get_last_error', return_value=0), \
             patch.object(sys, 'argv', ['start.py']):
            launch.run()
        self.assertIn('主题文件', launch.notice.call_args.args[0])
        self.assertIn('at=assets kind=PermissionError winerror=5', self.history.read_text('ascii'))
        pipe.close.assert_called_once()
        pipe.proc.terminate.assert_not_called()

    def test_check_uses_no_live_lock_and_removes_failed_profile(self):
        profiles = []
        def fail(args, **kw):
            env = kw['env']
            profiles.append(Path(env['CODEX_ELECTRON_USER_DATA_PATH']))
            self.assertTrue(profiles[0].is_dir())
            self.assertIn('--user-data-dir='+str(profiles[0]), args)
            self.assertNotIn('OPENAI_API_KEY', env)
            self.assertNotIn('CODEX_APP_RUNTIME_CLI_PATH', env)
            self.assertNotIn('CODEX_THREAD_ID', env)
            self.assertEqual(Path(env['CODEX_HOME']).parent, profiles[0].parent)
            self.assertEqual(Path(env['LOCALAPPDATA']).parent, profiles[0].parent)
            raise ctypes.WinError(5)
        with patch.dict(os.environ, OPENAI_API_KEY='secret', CODEX_APP_RUNTIME_CLI_PATH='secret',
                        CODEX_THREAD_ID='secret'), patch.object(sys, 'argv', ['start.py','--check']), \
             patch.object(launch, 'client', return_value={'exe':EXE,'running':13}), \
             patch.object(transport, 'desktop_alias', return_value=nullcontext(None)), \
             patch.object(transport.subprocess, 'Popen', side_effect=fail), \
             self.assertRaisesRegex(SystemExit, 'WinError 5'):
            launch.run()
        launch.K.CreateMutexW.assert_not_called()
        launch.notice.assert_not_called()
        self.assertFalse(profiles[0].parent.exists())
        self.assertNotIn('secret', self.history.read_text('ascii'))

    def test_ready_then_exit_is_preserved_even_if_state_writer_replaced(self):
        for code in (0,1):
            pipe = Mock()
            pipe.call.return_value = dict(targetInfos=[])
            pipe.proc.poll.side_effect = [None, code, code, code]
            room = Mock()
            room.tick.return_value = [dict(css=True)]
            with self.subTest(code=code), patch.object(launch, 'Pipes', return_value=pipe), \
                 patch.object(launch, 'Rooms', return_value=room), \
                 patch.object(launch, 'visible_process_window', return_value=True), \
                 patch.object(launch.time, 'sleep'), patch.object(launch, 'log') as replacement:
                launch.theme(EXE, report=self.log)
                lines = self.history.read_text('ascii').splitlines()
                self.assertIn('theme-ready', lines[-2])
                self.assertIn('exit ms=', lines[-1])
                self.assertIn('code='+str(code), lines[-1])
                if code:
                    self.assertIn('exit=1', replacement.call_args.args[0])
                pipe.proc.terminate.assert_not_called()
                pipe.endtest.assert_not_called()
                room.close_chats.assert_called_once()

    def test_no_account_paths_or_error_messages_and_bounded_history(self):
        for _ in range(320):
            self.log('package', version='26.1209.2770.0', running=15)
        self.log.failure(PermissionError(r'C:\Users\private\OpenAI\example token'))
        data = self.history.read_bytes()
        self.assertLessEqual(len(data), StartupLog.LIMIT)
        self.assertNotIn(b'private', data)
        self.assertNotIn(b'token', data)
        self.assertIn(b'PermissionError', data)
        self.assertTrue(all(b' desktop ' in line for line in data.splitlines()))
        self.history.unlink()
        self.history.mkdir()
        self.log('created')  # an unwritable destination must not change launch behavior


if __name__ == '__main__':
    unittest.main()
