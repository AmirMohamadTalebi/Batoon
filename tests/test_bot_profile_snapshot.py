import copy
import pickle
import unittest
from dataclasses import FrozenInstanceError

import batoon as bt


class BotProfileSnapshotTests(unittest.TestCase):
    def test_exact_fields_and_neutral_ordered_diff(self):
        profile = bt.BotProfileSnapshot(name="  نام  ", description="PRIVATE description", short_description=" ")
        self.assertEqual(profile.name, "  نام  ")
        self.assertEqual(profile.description, "PRIVATE description")
        self.assertEqual(profile.short_description, " ")
        self.assertEqual(profile.diff(name="  نام  "), ())
        self.assertEqual(profile.diff(name="نام"), ("name",))
        self.assertEqual(profile.diff(description=""), ("description",))
        self.assertEqual(profile.diff(short_description=""), ("short_description",))
        self.assertEqual(profile.diff(short_description="", description="", name="نام"),
                         ("name", "description", "short_description"))
        self.assertEqual(profile.diff(name=None, short_description=" "), ())
        self.assertNotIn("PRIVATE", repr(profile))
        self.assertNotIn("نام", repr(profile))
        with self.assertRaises(ValueError):
            profile.diff()

    def test_native_boundaries_and_literal_values(self):
        profile = bt.BotProfileSnapshot(name="😀"*64, description="ی"*512, short_description="😀"*255)
        self.assertEqual(profile.diff(description="", short_description=""), ("description", "short_description"))
        empty = bt.BotProfileSnapshot(name="bot", description="", short_description="")
        self.assertEqual(empty.diff(description=" \n", short_description=" "), ("description", "short_description"))
        for changes in ({"name": ""}, {"name": " "}, {"name": "x"*65}, {"description": "x"*513},
                        {"short_description": "x"*256}, {"description": "PRIVATE\ud800"}):
            with self.assertRaises(ValueError) as caught:
                bt.BotProfileSnapshot(**{"name": "bot", "description": "", "short_description": "", **changes})
            self.assertNotIn("PRIVATE", str(caught.exception))
            with self.assertRaises(ValueError) as caught:
                profile.diff(**changes)
            self.assertNotIn("PRIVATE", str(caught.exception))

    def test_plain_strings_all_preflight_and_immutable(self):
        class CustomText(str):
            pass

        profile = bt.BotProfileSnapshot(name="bot", description="PRIVATE", short_description="")
        for value in (CustomText("bot"), True, 1, b"x"):
            with self.assertRaises(TypeError):
                bt.BotProfileSnapshot(name=value, description="", short_description="")
            with self.assertRaises(TypeError):
                profile.diff(name="new", short_description=value)
        with self.assertRaises(FrozenInstanceError):
            profile.name = "different"
        with self.assertRaises(TypeError):
            profile.__init__(name="new", description="", short_description="")
        with self.assertRaises(TypeError):
            profile.__setstate__([])
        self.assertIs(copy.copy(profile), profile)
        self.assertIs(copy.deepcopy(profile), profile)
        for action in (lambda: pickle.dumps(profile), profile.__getstate__, profile.__reduce__):
            with self.assertRaises(TypeError) as caught:
                action()
            self.assertNotIn("PRIVATE", str(caught.exception))
        self.assertEqual(profile.name, "bot")
