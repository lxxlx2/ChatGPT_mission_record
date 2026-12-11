import hashlib,unittest
from apple_mlx_worker_rehearsal import calibration_request,chat_request,full_evidence,MODEL,MODEL_HASH,POLICY_HASH
class WireTest(unittest.TestCase):
    def body(self):
        return {"model":MODEL,"prompt":"hello","toploc":{"task_hash":"a"*64,"model_hash":MODEL_HASH,
            "decode_policy_hash":POLICY_HASH,"prompt_hash":hashlib.sha256(b"hello").hexdigest(),"seed":"b"*64,"precision":"bf16"}}
    def test_binding(self):
        p,d,b,k=chat_request(self.body())
        self.assertEqual((p,d,k),("hello",32,8))
        self.assertEqual(b["layer_index"],4294967295)
        for field,value in (("prompt_hash","0"*64),("precision","fp16"),("producer","difr"),("turn",True),("k",9)):
            x=self.body();x["toploc"][field]=value
            with self.assertRaises(ValueError):chat_request(x)
    def test_sampling_and_schema(self):
        for patch in ({"temperature":0},{"top_p":True},{"stream":True},{"chat_request":"{}"},{"max_tokens":0}):
            with self.assertRaises(ValueError):chat_request({**self.body(),**patch})
    def test_calibration(self):
        self.assertEqual(calibration_request({"prompt_token_ids":[0,1],"generated_tokens":2},2),([0,1],2))
        for ids in ([],[True],[2],[-1]):
            with self.assertRaises(ValueError):calibration_request({"prompt_token_ids":ids,"generated_tokens":2},2)
    def test_evidence(self):
        c={"EVIDENCE_K":2,"EVIDENCE_SCALE":1000,"EVIDENCE_VERSION":1,"EVIDENCE_DOMAIN":b"flop-calibration-evidence-v1"}
        row=[0.0]*2048;row[1]=-1.0;row[2]=1.0
        e=full_evidence([row],1,1,c)
        self.assertEqual(e["rows"],[[[1,-1000],[2,1000]]])
        self.assertEqual(len(e["root"]),64)
        with self.assertRaises(ValueError):full_evidence([row],1,2,c)
if __name__=="__main__":unittest.main()
