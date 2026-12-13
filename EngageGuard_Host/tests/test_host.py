import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode

HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
from host_support import LOCAL_BASE, validate_settings, parse_analyzer_line, _dpapi

URL='wss://example.livekit.cloud'
LINK=LOCAL_BASE+'#'+urlencode({'url':URL,'token':'aaa.bbb.ccc'})

class HostTests(unittest.TestCase):
    def test_valid(self):
        validate_settings(URL,'key','secret',LOCAL_BASE,2,60,15)
        validate_settings(URL,'key','secret','https://example.org/meet/',4,30,5)
    def test_invalid(self):
        for args in [('ws://example.livekit.cloud','k','s',LOCAL_BASE,2,60,15),
                     (URL,'k','secret space',LOCAL_BASE,2,60,15),
                     (URL,'k','s','http://192.168.1.5:8765/',2,60,15),
                     (URL,'k','s','http://localhost:8765/',2,60,15),
                     (URL,'k','s',LOCAL_BASE,5,60,15)]:
            with self.assertRaises(ValueError):validate_settings(*args)
    def test_events(self):
        self.assertEqual(parse_analyzer_line('P01: '+LINK,LOCAL_BASE,URL),('invite',('P01',LINK)))
        self.assertEqual(parse_analyzer_line('Room: eg-meet-012345abcdef',LOCAL_BASE,URL),('room','eg-meet-012345abcdef'))
        self.assertEqual(parse_analyzer_line('Observer connected. Ready.',LOCAL_BASE,URL),('connected',None))
        self.assertEqual(parse_analyzer_line('HOST_ERROR: TimeoutError',LOCAL_BASE,URL),('error','TimeoutError'))
    def test_untrusted_output_ignored(self):
        for line in ['P01: permission_granted_camera_ready','secret=abc','P99: '+LINK,'P01: '+LINK.replace('127.0.0.1','example.org'),'P01: '+LINK.replace('aaa.bbb.ccc','not-a-token'),'HOST_ERROR: secret abc','Room: ../../x']:
            self.assertIsNone(parse_analyzer_line(line,LOCAL_BASE,URL))
    @unittest.skipUnless(os.name=='nt','Windows-only DPAPI')
    def test_dpapi(self):
        plaintext=b'dummy test credential';encrypted=_dpapi(plaintext)
        self.assertNotIn(plaintext,encrypted);self.assertEqual(_dpapi(encrypted,True),plaintext)
    def bridge(self, body, stop=False):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);host=root/'EngageGuard_Host';host.mkdir();shutil.copy(HERE/'analyzer_bridge.py',host)
            (root/'livekit_analyzer.py').write_text(body)
            p=subprocess.Popen([sys.executable,'-u',str(host/'analyzer_bridge.py'),'--participants','2','--interval','30','--minutes','1','--base',LOCAL_BASE],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                first=p.stdout.readline().strip();self.assertEqual(first,'READY')
                if stop:p.stdin.write('STOP\n');p.stdin.flush()
                # Keep stdin open while waiting so natural exit is tested independently of EOF.
                p.wait(timeout=8)
                out=p.stdout.read();err=p.stderr.read()
                return p.returncode,out,err
            finally:
                if p.poll() is None:p.kill();p.wait()
                p.stdin.close();p.stdout.close();p.stderr.close()
    def test_graceful_stop(self):
        rc,out,err=self.bridge('import asyncio\nasync def main_async(a):\n print("READY",flush=True)\n try: await asyncio.sleep(60)\n finally: print("CLEANUP",flush=True)\n',True)
        self.assertEqual(rc,0);self.assertIn('CLEANUP',out);self.assertEqual(err,'')
    def test_natural_exit(self):
        rc,out,err=self.bridge('async def main_async(a):\n print("READY",flush=True)\n',False)
        self.assertEqual(rc,0);self.assertEqual(err,'')
    def test_sanitized_error(self):
        rc,out,err=self.bridge('async def main_async(a):\n print("READY",flush=True)\n raise TimeoutError("private secret")\n',False)
        self.assertEqual(rc,1);self.assertIn('HOST_ERROR: TimeoutError',out);self.assertNotIn('private secret',out+err)

if __name__=='__main__':unittest.main()
