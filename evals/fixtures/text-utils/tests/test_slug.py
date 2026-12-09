import unittest

from text_utils.slug import slugify, truncate


class SlugTests(unittest.TestCase):
    def test_basic_slug(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_truncate_short_string(self):
        self.assertEqual(truncate("hi", 5), "hi")


if __name__ == "__main__":
    unittest.main()
