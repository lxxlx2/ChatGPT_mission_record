import unittest
from apple_mlx_chat import parse_chat,generate,MODEL
class Tokenizer:
    def apply_chat_template(self,messages,**kwargs):return "rendered"
    def encode(self,text,**kwargs):return [1,2]
class Engine:
    tok=Tokenizer()
    def infer_ids(self,ids,n,*,sampled=False):
        assert ids==[1,2] and sampled
        return {"text":"hello","finish_reason":"length","prompt_tokens":2,"completion_tokens":1,
                "token_ids":[7],"local_activation_sha256":"a"*64,"captured_bf16_rows":1,"seconds":0.1}
class ChatTests(unittest.TestCase):
    def body(self):return {"model":MODEL,"messages":[{"role":"user","content":"hi"}],"max_tokens":1}
    def test_chat(self):
        r=generate(Engine(),self.body())
        self.assertEqual(r["usage"]["total_tokens"],3)
        self.assertEqual(r["flop_local"]["generated_ids"],[7])
        self.assertFalse(r["flop_local"]["provider_ready"])
    def test_reject_unsupported(self):
        for field,val in (("stream",True),("temperature",0),("tools",[]),("toploc",{}),("max_tokens",40960)):
            with self.assertRaises(ValueError):parse_chat({**self.body(),field:val})
