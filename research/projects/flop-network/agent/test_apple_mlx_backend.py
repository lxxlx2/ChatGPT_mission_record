import unittest
from apple_mlx_backend import request_fields,smoke,resolve_model_dir
from apple_mlx_replay import MODEL,REVISION,WEIGHTS
from pathlib import Path
from tempfile import TemporaryDirectory
class FakeEngine:
    def infer(self,prompt,n):
        return {"completion_tokens":1,"token_ids":[42],"captured_bf16_rows":1,
                "captured_coordinates":2048,"local_activation_sha256":"0"*64,
                "prompt_tokens":2,"local_prefill_rows":2,"local_prefill_coordinates":4096,
                "local_prefill_sha256":"1"*64,"provider_ready":False}
class BackendTests(unittest.TestCase):
    def test_fields(self):
        self.assertEqual(request_fields({"prompt":"test"}),("test",32))
        for x in ({"prompt":""},{"prompt":"x","max_tokens":True},
                  {"prompt":"x","max_tokens":257},{"prompt":"x","toploc":True}):
            with self.assertRaises(ValueError):
                request_fields(x)
    def test_partial_model_snapshot_without_docs(self):
        with TemporaryDirectory() as root:
            directory=Path(root)/REVISION
            directory.mkdir()
            for name in ("config.json","tokenizer.json","tokenizer_config.json",*WEIGHTS):
                (directory/name).touch()
            def snapshot(model,**kwargs):
                self.assertEqual(model,MODEL)
                self.assertEqual(kwargs["revision"],REVISION)
                self.assertTrue(kwargs["local_files_only"])
                self.assertNotIn("*",kwargs["allow_patterns"])
                self.assertIn("*.safetensors",kwargs["allow_patterns"])
                return str(directory)
            self.assertEqual(resolve_model_dir(snapshot),directory)
            (directory/next(iter(WEIGHTS))).unlink()
            with self.assertRaisesRegex(RuntimeError,"MODEL_FILE_MISSING"):
                resolve_model_dir(snapshot)
    def test_http_transport(self):
        self.assertEqual(smoke(FakeEngine())["status"],"LOCAL_HTTP_INFERENCE_PASS")
