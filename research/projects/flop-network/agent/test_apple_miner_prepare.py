import unittest
from apple_miner_prepare import policy_hash,select_policy,MODEL_HASH,POLICY_HASH,MODEL
from copy import deepcopy

def fixture():
    return {"version":1,"class":"TextGeneration",
      "tokenizer_hash":"0xaeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4",
      "sampling":{"temperature_milli":700,"top_p_ppm":950000,"top_k":40,"repetition_penalty_ppm":1000000,"beam_width":1,"seed":1},
      "stop_conditions_hash":"0x"+"0"*64,"output_transform":"Identity",
      "class_policy_hash":"0x4381c36dcfecae76c386c4c89d35c08e7d1c1b0b051b7e30664e424d53c26f88",
      "serving":{"version":"flop.text-serving.v1","chat_profile":"flop.hf-chat-template.v1","max_model_len":40960,"max_output_tokens":40960,"tool_parser":"hermes"}}
class PreparationTests(unittest.TestCase):
    def test_official_policy_vector(self):
        self.assertEqual(policy_hash(fixture()),POLICY_HASH)
    def test_sampling_change_is_different(self):
        p=fixture();p["sampling"]["temperature_milli"]=0
        self.assertNotEqual(policy_hash(p),POLICY_HASH)
    def test_exact_profile(self):
        p=fixture()
        m={"models":{MODEL_HASH:{"name":MODEL,"decode_policies":{POLICY_HASH:p}}}}
        self.assertEqual(select_policy(m),p)
        p["serving"]["max_output_tokens"]=256
        with self.assertRaises(ValueError):select_policy(m)
