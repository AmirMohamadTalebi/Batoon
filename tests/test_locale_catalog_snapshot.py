"""Detached ordered developer translation configuration, no rendered values or I/O."""
import copy
import json
import unittest

import batoon as bt
from test_offline_network import block_external_network


class LocaleCatalogSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def catalog(self):
        return bt.LocaleCatalog({
            "EN-us": {"welcome": "Welcome {name}!", "empty": "", "bad": "{"},
            "FA": {"empty": "پیش‌فرض", "welcome": "سلام {name} 😀", "help": "راهنما",
                   "bad": "{x}", "é": "accent", "e\u0301": "decomposed"},
            "en": {"help": "Help", "welcome": "Hello {name}", "bad": "{other}"},
            "de": {},
        }, default="FA")

    def test_ordered_exact_portable_shape_and_sort_keys_roundtrip(self):
        original=self.catalog()
        expected={
            "schema_version":1,"default":"fa","locales":[
                {"tag":"en-us","entries":[["welcome","Welcome {name}!"],["empty",""],["bad","{"]]},
                {"tag":"fa","entries":[["empty","پیش‌فرض"],["welcome","سلام {name} 😀"],
                    ["help","راهنما"],["bad","{x}"],["é","accent"],["e\u0301","decomposed"]]},
                {"tag":"en","entries":[["help","Help"],["welcome","Hello {name}"],["bad","{other}"]]},
                {"tag":"de","entries":[]},
            ]
        }
        snapshot=original.to_dict()
        self.assertEqual(snapshot,expected)
        restored=bt.LocaleCatalog.from_dict(json.loads(json.dumps(snapshot,sort_keys=True,ensure_ascii=False)))
        self.assertEqual(restored,original)
        self.assertEqual(restored.to_dict(),expected)
        self.assertEqual(restored.audit(),original.audit())
        self.assertEqual(restored.inspect_template("bad",names=("x",)),
                         original.inspect_template("bad",names=("x",)))
        for language in ("EN-US","fa","en","de","unknown",None,"bad_tag"):
            self.assertEqual(restored.coverage(language_code=language),
                             original.coverage(language_code=language))
            for key in ("welcome","help","empty","bad","é","e\u0301"):
                self.assertEqual(restored.text(key,language_code=language),
                                 original.text(key,language_code=language))
            self.assertEqual(restored.render("welcome",{"name":"Synthetic"},language_code=language),
                             original.render("welcome",{"name":"Synthetic"},language_code=language))
        self.assertEqual(restored.text("empty",language_code="en-US"),"")
        self.assertEqual(restored.text("help",language_code="en-US"),"Help")
        self.assertEqual(restored.text("help",language_code="de"),"راهنما")
        with self.assertRaises(ValueError):
            restored.render("bad",{"x":"literal"},language_code="en-US")

    def test_snapshot_detachment_and_normalized_locale_case(self):
        first=self.catalog()
        payload=first.to_dict()
        saved=copy.deepcopy(payload)
        restored=bt.LocaleCatalog.from_dict(payload)
        payload["locales"][0]["entries"][0][1]="changed"
        payload["locales"][1]["entries"].clear()
        payload["locales"].clear()
        self.assertEqual(first.to_dict(),saved)
        self.assertEqual(restored.to_dict(),saved)
        changed=restored.to_dict()
        changed["locales"][1]["entries"][0][1]="changed"
        self.assertEqual(restored.to_dict(),saved)
        case=copy.deepcopy(saved)
        case["default"]="FA"
        case["locales"][0]["tag"]="EN-US"
        case["locales"][1]["tag"]="FA"
        self.assertEqual(bt.LocaleCatalog.from_dict(case).to_dict(),saved)

    def test_reject_closed_shape_duplicate_normalized_tags_and_exact_keys(self):
        base=self.catalog().to_dict()
        class CustomDict(dict): pass
        class CustomList(list): pass
        class CustomText(str): pass
        for wrong in (None,[],CustomDict(base)):
            with self.assertRaises(TypeError):
                bt.LocaleCatalog.from_dict(wrong)
        for diff in ({"schema_version":2},{"extra":1},{"locales":[]},
                     {"default":"missing"},{"locales":base["locales"]+[{"tag":"FA","entries":[]}]}):
            with self.assertRaises(ValueError):
                bt.LocaleCatalog.from_dict(base|diff)
        for diff in ({"schema_version":True},{"schema_version":"1"},
                     {"locales":tuple(base["locales"])},{"locales":CustomList(base["locales"])},
                     {"default":1}):
            with self.assertRaises(TypeError):
                bt.LocaleCatalog.from_dict(base|diff)
        for row in ({"tag":"en-us","entries":[],"extra":1},{"entries":[]},{"tag":"en-us","wrong":[]},
                    {"tag":"en-us","entries":[["welcome"]]},
                    {"tag":"en-us","entries":[["welcome","one"],["welcome","two"]]},
                    {"tag":"en-us","entries":[["missing","text"]]}):
            value=copy.deepcopy(base)
            value["locales"][0]=row
            with self.assertRaises(ValueError):
                bt.LocaleCatalog.from_dict(value)
        for row in (None, CustomDict(tag="en-us",entries=[]),
                    {"tag":"en-us","entries":{}},{"tag":"en-us","entries":[("welcome","text")]},
                    {"tag":"en-us","entries":[CustomList(["welcome","text"])]},
                    {"tag":"en-us","entries":[[1,"text"]]},
                    {"tag":"en-us","entries":[["welcome",1]]},
                    {"tag":"en-us","entries":[[CustomText("welcome"),"text"]]},
                    {CustomText("tag"):"en-us","entries":[]}):
            value=copy.deepcopy(base)
            value["locales"][0]=row
            with self.assertRaises(TypeError):
                bt.LocaleCatalog.from_dict(value)

    def test_exact_native_limits_and_malformed_unicode(self):
        for key,text in (("", "x"),("a"*129,"x"),("😀"*33,"x"),("bad\x00","x"),
                         ("bad\ud800","x"),("x","\ud800"),("x","😀"*4097)):
            with self.assertRaises(ValueError):
                bt.LocaleCatalog.from_dict({"schema_version":1,"default":"fa",
                    "locales":[{"tag":"fa","entries":[[key,text]]}]})
        entries=[[f"k{i}",""] for i in range(128)]
        config={"schema_version":1,"default":"fa","locales":[{"tag":"fa","entries":entries}]}
        self.assertEqual(len(bt.LocaleCatalog.from_dict(config).to_dict()["locales"][0]["entries"]),128)
        with self.assertRaises(ValueError):
            bt.LocaleCatalog.from_dict(config|{"locales":[{"tag":"fa","entries":entries+[["extra",""]]}]})
        config={"schema_version":1,"default":"fa","locales":[{"tag":"fa","entries":[["x",""]]}]
                  +[{"tag":f"en-{i:03}","entries":[]} for i in range(31)]}
        self.assertEqual(len(bt.LocaleCatalog.from_dict(config).to_dict()["locales"]),32)
        with self.assertRaises(ValueError):
            bt.LocaleCatalog.from_dict(config|{"locales":config["locales"]+[{"tag":"de","entries":[]}]})
        text="😀"*4096
        big={"schema_version":1,"default":"fa","locales":[
            {"tag":"fa","entries":[[f"k{i}",text] for i in range(31)]}]}
        self.assertEqual(bt.LocaleCatalog.from_dict(big).to_dict(),big)
        big["locales"][0]["entries"].append(["extra",text])
        with self.assertRaises(ValueError):
            bt.LocaleCatalog.from_dict(big)

    def test_malformed_literals_remain_for_existing_audit_and_render(self):
        snapshot={"schema_version":1,"default":"fa","locales":[
            {"tag":"fa","entries":[["bad","{"]]},
            {"tag":"en","entries":[["bad","{name}"]]}]}
        catalog=bt.LocaleCatalog.from_dict(snapshot)
        self.assertEqual(catalog.to_dict(),snapshot)
        self.assertEqual(catalog.text("bad"),"{")
        self.assertEqual(catalog.audit().template_issues[0].reason,"malformed")
        with self.assertRaises(ValueError):
            catalog.render("bad",{})
        self.assertEqual(catalog.render("bad",{"name":"Synthetic"},language_code="en"),"Synthetic")


if __name__ == "__main__":
    unittest.main()
