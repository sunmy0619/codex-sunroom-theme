"""Exercise macOS boundaries without reading a real account or starting an app."""
from pathlib import Path
import os
import plistlib
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import macos


class Identity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Path(tmp.name) / 'ChatGPT.app'
        self.exe = self.app / 'Contents' / 'MacOS' / 'ChatGPT'
        self.exe.parent.mkdir(parents=True)
        self.exe.touch()
        self.info = self.app / 'Contents' / 'Info.plist'
        self.spec = dict(CFBundleIdentifier=macos.BUNDLE_ID, CFBundleExecutable='ChatGPT')
        self.info.write_bytes(plistlib.dumps(self.spec))

    def test_lookalike_and_other_executable(self):
        for bad in (dict(CFBundleIdentifier='com.example.lookalike'), dict(CFBundleExecutable='../ChatGPT')):
            self.info.write_bytes(plistlib.dumps(self.spec | bad))
            with self.assertRaises(ValueError):
                macos.verified_client(self.app)

    def test_invalid_signature(self):
        with patch('macos.subprocess.run') as check:
            check.return_value.returncode = 1
            with self.assertRaises(ValueError):
                macos.verified_client(self.app)
            requirement = next(x for x in check.call_args.args[0] if x.startswith('-R='))
            self.assertIn('anchor apple generic', requirement)
            self.assertIn(macos.TEAM, requirement)
            self.assertIn(macos.BUNDLE_ID, requirement)


@unittest.skipUnless(sys.platform == 'darwin', 'native macOS tests')
class MacPreview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "晴空 ' & $HOME"
        self.folder.mkdir()

    def test_entry_path_and_lock(self):
        entry = self.folder / 'test.command'
        entry.write_bytes(macos.shortcut(self.folder))
        subprocess.run(['/bin/sh', '-n', entry], check=True)
        entry.chmod(0o700)
        (self.folder / 'start.py').write_text(
            "from pathlib import Path\nPath(__file__).with_name('opened').touch()\n", encoding='utf8')
        subprocess.run([entry], check=True, timeout=5, capture_output=True)
        opened = self.folder / 'opened'
        for _ in range(50):
            if opened.exists():
                break
            time.sleep(.1)
        self.assertTrue(opened.exists(), 'desktop command failed to start Python')
        with macos.exclusive(self.folder):
            with self.assertRaises(ValueError), macos.exclusive(self.folder):
                self.fail('second launch succeeded')
        lock = self.folder / '.sunroom-install.lock'
        lock.unlink()
        lock.symlink_to(entry)
        with self.assertRaises(OSError), macos.exclusive(self.folder):
            self.fail('followed a symlink')

    def test_macos_inventory_and_process_check(self):
        import fontprefs
        self.assertGreaterEqual(macos.running_count(), 0)
        families = fontprefs.inventory()
        self.assertGreater(len(families), 10)
        self.assertIn(['Menlo'], families)

    def test_running_client_is_left_alone(self):
        import launch
        with patch.object(launch, 'here', self.folder), patch.object(launch, 'client', return_value={'running':1}), \
             patch.object(launch, 'theme') as start, patch.object(sys, 'argv', ['start.py']):
            with self.assertRaisesRegex(launch.StartupError, '⌘Q'):
                launch.main()
            start.assert_not_called()

    def test_whispers_require_opt_in_and_release_on_disable(self):
        import engine
        import fontprefs
        from chatrelay import endpoint
        prefs = self.folder / 'prefs.json'
        with patch('engine.payload', return_value=''), patch('fontprefs.read', return_value=(fontprefs.DEFAULT.copy(), False)):
            room = engine.Rooms(None)
        self.addCleanup(room.close_chats)
        room.start_chats()
        self.assertIsNone(room.chat_relay)
        save = fontprefs.save
        with patch('engine.here', self.folder), patch('fontprefs.save', side_effect=lambda data: save(data, prefs)):
            self.assertTrue(room.save_preferences({'whisperMode':'often'}, room.revision))
            self.assertTrue(endpoint(self.folder))
            self.assertTrue(room.save_preferences({'whisperMode':'off'}, room.revision))
            self.assertIsNone(room.chat_relay)
            self.assertFalse(endpoint(self.folder))
            self.assertFalse((self.folder / 'whisper-session.bin').exists())
        with patch('engine.here', self.folder), patch('fontprefs.save', return_value=False):
            self.assertFalse(room.save_preferences({'whisperMode':'often'}, room.revision))
            self.assertFalse(endpoint(self.folder))

    def test_private_socket_and_peer_checks(self):
        from chatrelay import ChatRelay, endpoint
        import macwhisper
        from uuid import uuid4
        import stat
        import socket
        relay = ChatRelay(self.folder, self.folder)
        self.addCleanup(relay.close)
        relay.update({}, ('natural', True, True, 1))
        ep = endpoint(self.folder)
        path = Path(ep['SUNROOM_SOCKET'])
        self.assertLess(len(os.fsencode(path)), 104)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual((self.folder / 'whisper-session.bin').read_bytes(), b'')
        with self.assertRaises(BlockingIOError):
            ChatRelay(self.folder, self.folder)
        packet = dict(thread=str(uuid4()), turn='turn', call='call', line=dict(text='窗边有一朵小云。'))
        with patch('macwhisper.same_user', return_value=False):
            self.assertFalse(macwhisper.post(ep, packet))
        self.assertFalse(macwhisper.post(ep, dict(packet, extra='x'*1400)))
        for bad in (b'not-json', b'x'*2000):
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
                stream.connect(str(path))
                stream.sendall(bad)
        self.assertFalse(relay.drain())
        self.assertTrue(macwhisper.post(ep, packet))
        self.assertEqual(len(relay.drain()), 1)
        relay.close()
        self.assertFalse(path.exists())
        self.assertFalse(macwhisper.post(ep, packet))

    def test_reject_redirected_directory_and_config(self):
        from chatrelay import ChatRelay
        import macwhisper
        from whisperconnect import ConnectionIssue, configure
        dest = self.folder / 'kept'
        dest.mkdir()
        config = dest / 'config.toml'
        config.write_bytes(b'# untouched')
        (self.folder / '.codex').symlink_to(dest, target_is_directory=True)
        with self.assertRaises(ConnectionIssue):
            configure(self.folder, self.folder, self.folder / 'home', {}, Path(sys.executable), self.folder / 'whisper.py')
        self.assertEqual(config.read_bytes(), b'# untouched')
        redirected = macwhisper.address(self.folder).parent
        redirected.symlink_to(dest, target_is_directory=True)
        self.addCleanup(redirected.unlink)
        with self.assertRaises(OSError):
            ChatRelay(self.folder, self.folder)
        self.assertFalse((dest / 'inbox').exists())

    def test_quote_stop_hook_and_preserve_user_settings(self):
        import shlex
        from whisperconnect import configure, settings
        project = self.folder / '受信任的项目'
        project.mkdir()
        script = self.folder / 'Application Support' / 'whisper.py'
        python = self.folder / 'Python 3' / 'python3'
        args = project, project, self.folder / 'codex-home', {}, python, script
        self.assertEqual(configure(*args), 'configured')
        raw = (project / '.codex' / 'config.toml').read_bytes()
        config = settings(raw)
        hook = config['hooks']['Stop'][0]['hooks'][0]['command']
        self.assertEqual(shlex.split(hook), [str(python), '-I', '-B', str(script), '--finished'])
        self.assertEqual(config['mcp_servers']['sunroom_whisper']['command'], str(python))
        self.assertEqual(configure(*args), 'ready')
        self.assertEqual((project / '.codex' / 'config.toml').read_bytes(), raw)

    def test_private_pipe_with_occupied_descriptors(self):
        from transport import Pipes
        mock_client = self.folder / 'pipe test'
        mock_client.write_text("""#!/bin/sh
printf '{"id":1,"result":{"test":true}}\\000' >&4
cat <&3 >/dev/null
""", encoding='utf8')
        mock_client.chmod(0o700)
        with open(os.devnull) as a, open(os.devnull) as b:
            pipe = Pipes(str(mock_client), isolated=False)
            try:
                self.assertTrue(pipe.call('Browser.getVersion', timeout=5)['test'])
                self.assertEqual(a.read() + b.read(), '')
            finally:
                pipe.close()
                pipe.proc.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
