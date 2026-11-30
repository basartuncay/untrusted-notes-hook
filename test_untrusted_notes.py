import json
import os
import subprocess
import sys
import tempfile
import unittest

import untrusted_notes as un

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "untrusted_notes.py")
MARKED = "---\nsource: untrusted-web\nurl: https://example.org\n---\n# Title\n"
SECRET = "SECRET-NOTE-TEXT-9f3a"


def run(path, env=None):
    """Run the hook the way Claude Code does: JSON on stdin, JSON on stdout."""
    stdin = json.dumps({"tool_input": {"file_path": path}})
    return subprocess.run([sys.executable, "-I", SCRIPT], input=stdin, capture_output=True, text=True,
                          env=env, timeout=30)


class HookTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def note(self, name, text, mode="w", **kw):
        p = os.path.join(self.dir, name)
        with open(p, mode, **kw) as f:
            f.write(text)
        return p

    def assertFlagged(self, path):
        r = run(path)
        self.assertEqual(r.returncode, 0)
        out = json.loads(r.stdout)
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertEqual(out["hookSpecificOutput"]["additionalContext"], un.WARNING)

    def assertSilent(self, path):
        r = run(path)
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_marked_note_is_flagged(self):
        self.assertFlagged(self.note("a.md", MARKED))

    def test_unmarked_note_is_not_flagged(self):
        self.assertSilent(self.note("a.md", "---\ntags: [x]\n---\n# Title\n"))
        self.assertSilent(self.note("b.md", "# No frontmatter\n"))

    def test_bom_note_is_flagged(self):
        self.assertFlagged(self.note("a.md", b"\xef\xbb\xbf" + MARKED.encode(), mode="wb"))

    def test_extension_case_and_markdown(self):
        self.assertFlagged(self.note("a.MD", MARKED))
        self.assertFlagged(self.note("b.markdown", MARKED))
        self.assertFlagged(self.note("c.Markdown", MARKED))
        self.assertSilent(self.note("d.txt", MARKED))

    def test_marker_after_long_field_inside_frontmatter(self):
        text = "---\nsummary: " + "x" * 5000 + "\nsource: untrusted-web\n---\nbody\n"
        self.assertFlagged(self.note("a.md", text))

    def test_marker_in_body_is_not_flagged(self):
        self.assertSilent(self.note("a.md", "---\ntags: [x]\n---\nsource: untrusted-web\n"))

    def test_marker_beyond_64kb_is_not_read(self):
        text = "---\nsummary: " + "x" * 70000 + "\nsource: untrusted-web\n---\n"
        self.assertSilent(self.note("a.md", text))

    def test_custom_marker_from_env(self):
        p = self.note("a.md", "---\nkaynak: dis-web\n---\n")
        self.assertSilent(p)
        env = dict(os.environ, UNTRUSTED_MARKERS="kaynak:dis-web")
        self.assertIn("UNTRUSTED CONTENT", run(p, env=env).stdout)

    def test_unusable_inputs_exit_zero_and_stay_silent(self):
        self.assertSilent(self.dir)  # directory, not a regular file
        self.assertSilent(os.path.join(self.dir, "missing.md"))
        self.assertSilent(self.note("bin.md", bytes(range(256)) * 50, mode="wb"))
        for bad in ("not json", "[]", "{}", '{"tool_input": {"file_path": 5}}'):
            r = subprocess.run([sys.executable, "-I", SCRIPT], input=bad, capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout), (0, ""), bad)

    def test_fifo_does_not_hang(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("no mkfifo")
        fifo = os.path.join(self.dir, "pipe.md")
        os.mkfifo(fifo)
        self.assertSilent(fifo)

    def test_output_never_contains_note_text(self):
        r = run(self.note("a.md", "---\nsource: untrusted-web\ntitle: " + SECRET + "\n---\n" + SECRET + "\n"))
        self.assertIn("UNTRUSTED CONTENT", r.stdout)
        self.assertNotIn(SECRET, r.stdout + r.stderr)

    def test_direct_calls(self):
        marks = un.markers()
        self.assertTrue(un.is_untrusted(self.note("a.md", MARKED), marks))
        self.assertFalse(un.is_untrusted(os.path.join(self.dir, "nope.md"), marks))

    def test_selftest_passes(self):
        r = subprocess.run([sys.executable, "-I", SCRIPT, "--selftest"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
