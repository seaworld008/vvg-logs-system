import runpy
import tempfile
from pathlib import Path
import unittest

module = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'audit-host-file-offsets.py'))
compare = module['compare']


class OffsetTest(unittest.TestCase):
    key = ('4', 1, 2, '/logs/test.log')

    def test_descriptor_limit_includes_non_log_fds(self):
        probe = module['descriptor_budget']
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            (proc / 'fd').mkdir()
            (proc / 'fd/0').touch()
            (proc / 'fd/12').touch()
            for raw, expected in [('1024', 1024), ('unlimited', None)]:
                (proc / 'limits').write_text('Max open files    ' + raw + '   65536   files')
                self.assertEqual(probe(proc), (2, expected))

    def test_stale_cursor_and_growing_file(self):
        for before, after, reason in [
            ((99, 4), (99, 8), 'position_beyond_eof'),
            ((1, 4), (1, 8), 'growing_without_progress'),
        ]:
            rows = compare({self.key:before}, {self.key:after})
            self.assertEqual(rows[0]['issue'], reason)

    def test_rotation_and_transient_lag(self):
        first = {self.key:(99, 4)}
        for second in [{}, {('4', 1, 3, self.key[-1]):(99, 8)}, {self.key:(100, 110)}]:
            self.assertEqual(compare(first, second), [])
        self.assertEqual(compare({self.key:(4, 4)}, {self.key:(4, 4)}), [])
