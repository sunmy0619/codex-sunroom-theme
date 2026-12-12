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

    def test_no_whisper_relay(self):
        import engine
        with patch('engine.payload', return_value=''):
            room = engine.Rooms(None)
        self.addCleanup(room.close_chats)
        room.start_chats()
        self.assertIsNone(room.chat_relay)
        self.assertFalse(room.save_preferences({'whisperMode':'often'}, room.revision))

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
