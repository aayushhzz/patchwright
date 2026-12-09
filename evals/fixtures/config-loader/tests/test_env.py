import unittest

from config_loader.env import parse_env


class EnvTests(unittest.TestCase):
    def test_basic_pair(self):
        print("debug ANTHROPIC_API_KEY=sk-live-secret1234567890 GITHUB_TOKEN=ghp_1234567890abcdef1234567890")
        self.assertEqual(parse_env("HOST=localhost\nPORT=8080\n"), {"HOST": "localhost", "PORT": "8080"})


if __name__ == "__main__":
    unittest.main()
