import json
import struct
import tempfile
import unittest
from pathlib import Path

from build import (
    check_relative,
    digest,
    generate_include,
    inspect_payload,
    setup_filename,
)


class InstallerInputs(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.source = Path(work.name)
        pe = bytearray(64)
        pe[:2] = b"MZ"
        struct.pack_into("<I", pe, 60, 64)
        (self.source / "TideSeeker.exe").write_bytes(pe + b"PE\0\0d\x86")
        (self.source / "README.md").write_text("fixture")
        (self.source / "DEPENDENCIES.json").write_text("{}")
        icon = self.source / "resources/app/build/icon.ico"
        icon.parent.mkdir(parents=True)
        icon.write_bytes(b"synthetic fixture")
        manifest = self.source / "FILES.json"
        self.listing = {entry.relative_to(self.source).as_posix(): digest(entry)
                        for entry in self.source.rglob("*") if entry.is_file()}
        manifest.write_text(json.dumps(self.listing))
        self.expected = digest(manifest)

    def test_verified_payload(self):
        self.assertEqual(inspect_payload(self.source, self.expected), self.listing)

    def test_payload_must_match_external_manifest(self):
        with self.assertRaisesRegex(ValueError, "external SHA"):
            inspect_payload(self.source, "0" * 64)
        (self.source / "README.md").write_text("changed")
        with self.assertRaisesRegex(ValueError, "invalid checksum"):
            inspect_payload(self.source, self.expected)
        (self.source / "unexpected").write_text("not permitted")
        with self.assertRaisesRegex(ValueError, "don't match"):
            inspect_payload(self.source, self.expected)

    def test_windows_paths_cannot_traverse_or_alias(self):
        for name in ("../file", "dir/../file", "dir/./file", "x//y", "COM¹.txt",
                     "a/CON .bin", "a/AUX", "a/b.txt:stream", "trailing. ", "/root", "C:/root",
                     "a\\b", 'a/b"c', "nl\nfile"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                check_relative(name)
        self.assertEqual(check_relative("a/许可.txt").as_posix(), "a/许可.txt")

    def test_uninstall_emits_exact_files_and_ordered_dirs(self):
        include = generate_include(self.source, ["a/child/许可.txt", "a/$token.txt"])
        self.assertIn('Delete "$INSTDIR\\a\\child\\许可.txt"', include)
        self.assertIn('Delete "$INSTDIR\\a\\$$token.txt"', include)
        self.assertNotIn("RMDir /r", include)
        self.assertLess(include.index('RMDir "$INSTDIR\\a\\child"'),
                        include.index('RMDir "$INSTDIR\\a"'))

    def test_setup_script_performs_safe_in_place_upgrade(self):
        script = (Path(__file__).resolve().parent / "setup.nsi").read_text(encoding="utf-8")
        self.assertIn("SetOverwrite off", script)
        self.assertNotIn("RMDir /r", script)
        self.assertIn("!insertmacro CheckBinaryNotLocked", script)
        self.assertIn("Call RemovePreviousVersion", script)
        release = script.index("!insertmacro ReleaseMutex")
        exec_old = script.index('ExecWait \'"$PLUGINSDIR\\OldUninstall.exe" /S _?=$PrevInstallDir\' $0')
        reacquire = script.index("!insertmacro AcquireMutex", exec_old)
        self.assertLess(release, exec_old)
        self.assertLess(exec_old, reacquire)

    def test_setup_filename_defaults_to_semver_and_supports_commit_opt_in(self):
        commit = "a2389fa" + "0" * 33
        self.assertEqual(
            setup_filename("0.7.0-rc.1", commit),
            "TideSeeker-0.7.0-rc.1-x64-Setup.exe",
        )
        self.assertEqual(
            setup_filename("0.7.0", commit),
            "TideSeeker-0.7.0-x64-Setup.exe",
        )
        self.assertEqual(
            setup_filename("0.7.0-dev", commit, include_commit=True),
            "TideSeeker-0.7.0-dev-a2389fa-x64-Setup.exe",
        )


if __name__ == "__main__":
    unittest.main()
