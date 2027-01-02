import unittest
from apple_mlx_replay import prompts,compare,REFERENCE,sha

class ReplayTests(unittest.TestCase):
    def test_corpus(self):
        p=list(prompts())
        self.assertEqual(len(p),64)
        self.assertEqual(p[0],"Compute (17 * 23) + 0. Output only the integer result:")
        self.assertTrue(p[4].endswith("    acc = 0\n"))
        self.assertIn("Sentence 17:",p[-1])
    def test_comparison(self):
        self.assertTrue(all(compare(REFERENCE).values()))
        self.assertFalse(any(compare({}).values()))
        self.assertEqual(sha(b"abc"),"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")

