import os
import unittest
from unittest.mock import patch
import httpx
import providers

class ProviderTests(unittest.TestCase):
    def test_missing_key(self):
        with patch.dict(os.environ,{},clear=True), patch("providers.httpx.post") as post:
            with self.assertRaises(ValueError):
                providers.diagnose({}, {})
            post.assert_not_called()

    def test_provider_contracts(self):
        for name,body in [
                ("gemini",{"steps":[{"type":"model_output","content":[{"type":"text","text":"{}"}]}]}),
                ("groq",{"choices":[{"message":{"content":"{}"}}]})]:
            with self.subTest(provider=name), patch.dict(os.environ,{
                    "AIMS_LLM_PROVIDER":name,name.upper()+"_API_KEY":"test"},clear=True):
                response=httpx.Response(200,json=body,request=httpx.Request("POST","https://example.invalid"))
                with patch("providers.httpx.post",return_value=response) as post:
                    model,content=providers.diagnose({"cpu":17},{})
                    self.assertTrue(model.startswith(name+"/"))
                    self.assertEqual(content,"{}")
                    self.assertIn("17",str(post.call_args.kwargs["json"]))
