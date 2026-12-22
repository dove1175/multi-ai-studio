import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from loadtest.scale import configure
from loadtest import run as base
class ScalingTests(unittest.TestCase):
    def test_budget_and_no_write_retry(self):
        original=base.COMPOSE.copy();limits=base.LIMITS.copy()
        try:
            for nodes in [1,2,3]:
                for mode in ['fixed','added']:
                    raw={'services':{'backend':{'environment':{'STUDIO_PROVIDER':'mock'},'networks':{'loadtest':{}}}}}
                    with tempfile.TemporaryDirectory() as folder, patch('loadtest.scale.base.command',return_value=SimpleNamespace(stdout=json.dumps(raw))),patch('loadtest.scale.base.validate_config'):
                        names,quota=configure(nodes,mode,Path(folder))
                        cfg=json.loads((Path(folder)/'override.json').read_text())
                        self.assertAlmostEqual(nodes*quota,2 if mode=='fixed' else nodes*2)
                        self.assertEqual(len(names),nodes)
                        self.assertEqual(sum(cfg['services'][n]['mem_limit'] for n in names)//1024**2,512 if mode=='fixed' and nodes!=3 else 511 if mode=='fixed' else nodes*512)
                        nginx=(Path(folder)/'nginx.conf').read_text()
                        self.assertIn('proxy_next_upstream off;',nginx)
                        self.assertEqual(nginx.count('max_fails=1 fail_timeout=3s;'),nodes)
                        for name in names:self.assertEqual(cfg['services'][name]['networks'],{'loadtest':{}})
        finally:base.COMPOSE=original;base.LIMITS=limits

    def test_cleanup_even_if_metadata_capture_fails(self):
        from loadtest.scale import main
        def compose(*args,**kwargs):
            if args[0]=='build':raise RuntimeError('simulated build failure')
            return SimpleNamespace(stdout='')
        with tempfile.TemporaryDirectory() as folder, patch('sys.argv',['scale','--case','fixed-1']), \
             patch('loadtest.scale.base.RESULTS',Path(folder)), \
             patch('loadtest.scale.base.compose',side_effect=compose) as calls, \
             patch('loadtest.scale.base.stop_k6'), \
             patch('loadtest.scale.base.command',return_value=SimpleNamespace(stdout='invalid-json')):
            with self.assertRaises(json.JSONDecodeError):main()
            self.assertEqual(calls.call_args.args,('down','--remove-orphans'))
