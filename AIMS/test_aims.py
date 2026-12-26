import json
import tempfile
import unittest
from pathlib import Path
from urllib.request import urlopen
from target import LocalService

class ServiceTest(unittest.TestCase):
    def test_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            service=LocalService(Path(tmp))
            try:
                port=service.port
                service.stop()
                self.assertFalse(service.running())
                service.start()
                self.assertEqual(service.port,port)
                with urlopen(f"http://127.0.0.1:{port}/health",timeout=3) as r:
                    self.assertEqual(json.load(r)["instance"],service.token)
            finally:
                service.stop()

if __name__=="__main__": unittest.main()
