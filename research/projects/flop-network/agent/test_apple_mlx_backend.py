import unittest
from apple_mlx_backend import request_fields,smoke
class FakeEngine:
    def infer(self,prompt,n):
        return {"completion_tokens":1,"token_ids":[42],"captured_bf16_rows":1,
                "captured_coordinates":2048,"local_activation_sha256":"0"*64,
                "provider_ready":False}
class BackendTests(unittest.TestCase):
    def test_fields(self):
        self.assertEqual(request_fields({"prompt":"test"}),("test",32))
        for x in ({"prompt":""},{"prompt":"x","max_tokens":True},
                  {"prompt":"x","max_tokens":257},{"prompt":"x","toploc":True}):
            with self.assertRaises(ValueError):
                request_fields(x)
    def test_http_transport(self):
        self.assertEqual(smoke(FakeEngine())["status"],"LOCAL_HTTP_INFERENCE_PASS")
