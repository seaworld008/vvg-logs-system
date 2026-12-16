import json
from pathlib import Path
import re
import runpy
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
render = runpy.run_path(str(ROOT / 'scripts/render-host-log-collector.py'))['render']
audit = runpy.run_path(str(ROOT / 'scripts/preflight-php-logs.py'))['audit']


class PhpPreflightTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        # The inventory uses Linux container paths, even on a Windows test runner.
        self.base = self.root.as_posix()
        self.spec = yaml.safe_load((ROOT / 'docker-compose/vector/host-automq/php.inventory.example.yaml')
                                   .read_text(encoding='utf-8'))
        self.item = self.spec['files'][0]
        self.groups = self.item['php_groups']

    def test_render_labels_and_boundaries(self):
        cfg, _ = render(self.spec)
        src = cfg['sources']
        self.assertEqual(src['portal_requests']['fingerprint'], {'strategy':'checksum', 'lines':2})
        self.assertEqual(src['portal_commands']['max_read_bytes'], 524288)
        self.assertEqual(src['portal_queue']['glob_minimum_cooldown_ms'], 15000)
        self.assertIn('portal_queue', cfg['transforms']['identify_portal']['inputs'])
        self.assertEqual(cfg['transforms']['normalize']['inputs'], ['identify_portal'])
        def starts(name, text):
            return re.match(src[name]['multiline']['start_pattern'], text)
        self.assertTrue(starts('portal', '[ info ][callback]array ('))
        self.assertTrue(starts('portal', 'Array'))
        self.assertFalse(starts('portal', '  array ('))
        self.assertFalse(starts('portal_commands', "'continuation'"))
        self.assertFalse(starts('portal_requests', '<xml>'))
        self.assertTrue(starts('portal_commands', '[2026-01-01T12:34:56+08:00]'))

    def test_invalid_options(self):
        with self.assertRaises(ValueError):
            render(self.spec, initial=True)
        for change in [{'id':'portal'}, {'profile':'typo'}, {'lines':True}, {'lines':0},
                       {'glob_minimum_cooldown_ms':300000}, {'max_read_bytes':-1},
                       {'include':['/data/example/runtime/log/../cache/*']},
                       {'include':self.groups[1]['include']}, {'unknown':1}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                original = self.groups[0]
                self.groups[0] = dict(original, **change)
                try:
                    render(self.spec)
                finally:
                    self.groups[0] = original

    def inventory(self):
        cfg, _ = render(self.spec)
        for src in cfg['sources'].values():
            if src['type'] == 'file':
                for key in ('include', 'exclude'):
                    src[key] = [p.replace('/data/example/runtime/log',self.base) for p in src[key]]
        return cfg

    def test_probes_and_checkpoint_are_read_only(self):
        cfg = self.inventory()
        date = self.root / '202601'
        date.mkdir()
        first, second = date/'01.log', date/'02.log'
        first.write_bytes(b'------\n[one]\n')
        second.write_bytes(b'------\n[two]\n')
        (self.root/'other.log').write_bytes(b'Array\n(\n)\n')
        (date/'02_queue_cli.log').write_bytes(b'first line\n')
        report = audit(cfg,[self.root])
        self.assertEqual(report['issues'], [])
        self.assertEqual(report['files_by_source'], {'portal_requests':2, 'portal_queue':1, 'portal':1})
        second.write_bytes(first.read_bytes())
        (date/'03.log').write_bytes(b'------\n')
        state = self.root/'state'
        (state/'portal').mkdir(parents=True)
        st = first.stat()
        doc = {'version':'1','checkpoints':[{'position':999,
               'fingerprint':{'dev_inode':[st.st_dev,st.st_ino]}}]}
        cp = state/'portal'/'checkpoints.json'
        cp.write_text(json.dumps(doc))
        report = audit(cfg,[self.root],state)
        self.assertEqual({x['issue'] for x in report['issues']},
                         {'short_or_oversized_prefix','same_prefix','position_beyond_eof'})
        self.assertNotIn('[one]', json.dumps(report))
        self.assertEqual(json.loads(cp.read_text()),doc)
        self.assertEqual(first.read_bytes(),b'------\n[one]\n')

    def test_overlap_uncovered_and_separator(self):
        cfg = self.inventory()
        date = self.root/'202601'
        date.mkdir()
        (date/'01.log').write_bytes(b'------\n[one]\n')
        src = cfg['sources']
        src['portal_requests']['fingerprint']['lines'] = 1
        self.assertEqual(audit(cfg,[self.root])['issues'][0]['issue'],'separator_only')
        src['portal']['exclude'] = []
        src['portal']['include'] = [self.base+'/202601/*.log']
        (self.root/'deep.log').touch()
        issues = {x['issue'] for x in audit(cfg,[self.root])['issues']}
        self.assertTrue({'overlap','uncovered'} <= issues)
