"""Opt-in starter syntax diagnostics: bounded, private, compile only."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
import warnings
from unittest.mock import patch

from batoon import __main__ as cli


class StarterSyntaxTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)/"synthetic-private-project"
        self.assertEqual(self.invoke("init",str(self.root))[0],0)

    def invoke(self,*args):
        out,err=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            code=cli.main(args)
        return code,out.getvalue(),err.getvalue()

    def check(self,*flags,root=None,as_json=True):
        return self.invoke("project-check",str(root or self.root),"--check-syntax",
                           *flags,*(("--json",) if as_json else ()))

    def source(self,source,name="bot.py"):
        (self.root/name).write_bytes(source)

    def report(self,*flags,root=None):
        code,out,err=self.check(*flags,root=root)
        self.assertEqual(err,"")
        self.assertNotIn("synthetic-private-project",out)
        return code,json.loads(out)

    def test_default_metadata_only_exact_report_and_no_open_or_environment_lookup(self):
        self.source(b'TOKEN = "SYNTHETIC_SECRET\n')
        self.source(b"BALE_BOT_TOKEN=synthetic-secret",name=".env")
        with patch("gettext.find",return_value=[]), \
             patch.object(os,"open",side_effect=AssertionError("default must not open files")), \
             patch.object(os.environ,"get",side_effect=AssertionError("no environment lookup")):
            code,out,err=self.invoke("project-check",str(self.root),"--json")
        self.assertEqual((code,err),(0,""))
        self.assertEqual(json.loads(out),{
            "schema_version":1,"directory":"present","files":{
                "bot.py":"present","README.md":"present",".gitignore":"present","test_bot.py":"missing",
            },"layout_ok":True,"project_code_executed":False,
        })
        self.assertNotIn("SYNTHETIC_SECRET",out)

    def test_valid_source_is_not_executed_and_warnings_never_print_source(self):
        self.source(b'raise RuntimeError("SYNTHETIC_SECRET")\n'
                    b'if "SYNTHETIC_SECRET" is "literal":\n    pass\n')
        self.source(b"BALE_BOT_TOKEN=SYNTHETIC_DOTENV",name=".env")
        self.source(b'This is not Python SYNTHETIC_OTHER\n',name="unrelated.py")
        opened=[]
        native_open=os.open
        def record(path,flags,*args,**kwargs):
            opened.append(Path(path).name)
            return native_open(path,flags,*args,**kwargs)
        with patch("gettext.find",return_value=[]),patch.object(os,"open",side_effect=record),\
             patch.object(os.environ,"get",side_effect=AssertionError("no environment lookup")),\
             warnings.catch_warnings():
            warnings.simplefilter("error")
            code,out,err=self.check(as_json=False)
        self.assertEqual((code,err),(0,""))
        self.assertIn("Syntax check: ok",out)
        self.assertFalse(any(value in out for value in ("SYNTHETIC_SECRET","SYNTHETIC_DOTENV","SYNTHETIC_OTHER",str(self.root))))
        # A patch can disable the dir_fd feature-detection path; never open
        # any unrelated or credential file in either implementation.
        self.assertTrue(set(opened)<={"bot.py",self.root.name})
        self.assertIn("bot.py",opened)
        self.assertFalse((self.root/"__pycache__").exists())

    def test_syntax_error_and_indentation_coordinates_only(self):
        cases=[
            (b'async def handle(message)\n    pass\n',"syntax_error",1),
            (b'TOKEN = "SYNTHETIC_SECRET\n',"syntax_error",1),
            (b'async def handle(message):\npass\n',"indentation_error",2),
            (b'return "SYNTHETIC_SECRET"\n',"syntax_error",1),
        ]
        for data,status,line in cases:
            self.source(data)
            code,report=self.report()
            self.assertEqual(code,1)
            self.assertTrue(report["layout_ok"])
            self.assertFalse(report["syntax_check"]["ok"])
            item=report["syntax_check"]["files"]["bot.py"]
            self.assertEqual(item["status"],status)
            self.assertEqual(item["line"],line)
            self.assertTrue(item["column"] is None or item["column"]>0)
            code,text,err=self.check(as_json=False)
            self.assertEqual((code,err),(1,""))
            self.assertIn(f"bot.py: {status} (line {line}",text)
            self.assertNotIn("SYNTHETIC_SECRET",text)
            self.assertNotIn(str(self.root),text)

    def test_utf8_bom_and_cookie_encoding_are_bounded_and_no_codec_lookup(self):
        cases=[
            ('message="سلام"\n'.encode(),"ok"),
            (b"\xef\xbb\xbf"+'#!/usr/bin/env python\n# coding: UTF_8\nmessage="سلام"\n'.encode(),"ok"),
            (b"# coding: utf8\nmessage='hello'\n","ok"),
            (b"\xef\xbb\xbf# coding: utf8\nx=1\n","invalid_encoding"),
            (b"# coding: latin-1\nx=1\n","invalid_encoding"),
            (b"#!/usr/bin/env python\n# coding: SYNTHETIC_SECRET_CODEC\nx=1\n","invalid_encoding"),
            (b"\xffx=1\n","invalid_encoding"),
            (b"# coding: utf-8-sig\rx=1\r","ok"),
        ]
        for data,status in cases:
            self.source(data)
            code,report=self.report()
            self.assertEqual(report["syntax_check"]["files"]["bot.py"]["status"],status)
            self.assertEqual(code,0 if status=="ok" else 1)
            self.assertNotIn("SYNTHETIC_SECRET_CODEC",str(report))

    def test_size_cap_and_missing_optional_test(self):
        maximum=cli._STARTER_SOURCE_MAX_BYTES
        self.source(b"#"+b"x"*(maximum-1))
        code,report=self.report()
        self.assertEqual(code,0)
        self.assertEqual(report["syntax_check"]["files"]["bot.py"]["status"],"ok")
        self.assertEqual(report["syntax_check"]["files"]["test_bot.py"]["status"],"missing")
        self.source(b"#"+b"x"*maximum)
        with patch.object(os,"read",side_effect=AssertionError("oversize file must not be read")):
            code,report=self.report()
        self.assertEqual(code,1)
        self.assertEqual(report["syntax_check"]["files"]["bot.py"]["status"],"too_large")
        self.source(b"x=1\n")
        code,report=self.report("--with-test")
        self.assertEqual(code,1)
        self.assertFalse(report["syntax_check"]["ok"])

    def test_existing_optional_test_and_selected_webhook_example_are_checked(self):
        self.source(b"x=1\n")
        self.source(b"def invalid(\n",name="test_bot.py")
        self.source(b"def invalid(\n",name="webhook_example.py")
        code,report=self.report()
        self.assertEqual(code,1)
        self.assertEqual(set(report["syntax_check"]["files"]),{"bot.py","test_bot.py"})
        self.assertEqual(report["syntax_check"]["files"]["test_bot.py"]["status"],"syntax_error")
        self.source(b"pass\n",name="test_bot.py")
        code,report=self.report()
        self.assertEqual(code,0)
        code,report=self.report("--with-webhook-example")
        self.assertEqual(code,1)
        self.assertEqual(set(report["syntax_check"]["files"]),{"bot.py","test_bot.py","webhook_example.py","test_webhook_example.py"})
        self.assertEqual(report["syntax_check"]["files"]["webhook_example.py"]["status"],"syntax_error")
        self.assertEqual(report["syntax_check"]["files"]["test_webhook_example.py"]["status"],"missing")
        self.source(b"pass\n",name="webhook_example.py")
        self.assertEqual(self.report("--with-webhook-example")[0],0)
        self.assertEqual(self.report("--with-webhook-example","--with-test")[0],1)

    def test_nonregular_entries_and_missing_root_do_not_read(self):
        target=self.root.parent/"synthetic-secret-target"
        target.write_bytes(b"SECRET_INVALID_SOURCE\n")
        source=self.root/"bot.py"
        source.unlink()
        try:
            source.symlink_to(target)
        except (OSError,NotImplementedError):
            self.skipTest("symlink not available")
        with patch.object(os,"read",side_effect=AssertionError("link must not be read")):
            code,report=self.report()
        self.assertEqual(code,1)
        self.assertEqual(report["syntax_check"]["files"]["bot.py"]["status"],"not_regular")
        link=self.root.parent/"linked"
        try:
            link.symlink_to(self.root,target_is_directory=True)
        except (OSError,NotImplementedError):
            self.skipTest("directory symlink not available")
        with patch.object(os,"read",side_effect=AssertionError("linked root must not be read")):
            code,report=self.report(root=link)
            self.assertEqual(code,1)
            self.assertEqual(report["syntax_check"]["files"]["bot.py"]["status"],"not_checked")
            code,report=self.report(root=self.root.parent/"missing")
            self.assertEqual(code,1)
            self.assertEqual(report["syntax_check"]["files"]["bot.py"]["status"],"not_checked")

    @unittest.skipUnless(hasattr(os,"mkfifo"),"POSIX FIFO test")
    def test_fifo_is_not_opened_or_read(self):
        source=self.root/"bot.py"
        source.unlink()
        os.mkfifo(source)
        with patch.object(os,"read",side_effect=AssertionError("FIFO must not be read")):
            code,report=self.report()
        self.assertEqual(code,1)
        self.assertEqual(report["syntax_check"]["files"]["bot.py"]["status"],"not_regular")

    def test_replacement_at_open_detected_before_any_read(self):
        self.source(b"x=1\n")
        other=self.root/"replacement.py"
        other.write_bytes(b"SYNTHETIC_REPLACEMENT")
        native_open=os.open
        def replacing(path,flags,*args,**kwargs):
            if Path(path).name=="bot.py":
                os.replace(other,self.root/"bot.py")
            return native_open(path,flags,*args,**kwargs)
        # Replacing os.open also exercises the fallback path used when
        # directory-relative nofollow support is absent (e.g. Windows).
        with patch.object(os,"open",side_effect=replacing),\
             patch.object(os,"read",side_effect=AssertionError("changed file must not be read")):
            code,report=self.report()
        self.assertEqual(code,1)
        self.assertEqual(report["syntax_check"]["files"]["bot.py"]["status"],"changed")
        self.assertNotIn("SYNTHETIC_REPLACEMENT",str(report))

    def test_bounded_growth_during_read_reports_not_clean(self):
        self.source(b"x=1\n")
        native_read=os.read
        sizes=[]
        def growing(fd,size):
            sizes.append(size)
            if len(sizes)==1:
                with (self.root/"bot.py").open("ab") as stream:
                    stream.write(b"#"+b"x"*cli._STARTER_SOURCE_MAX_BYTES)
            return native_read(fd,size)
        with patch.object(os,"read",side_effect=growing):
            code,report=self.report()
        self.assertEqual(code,1)
        self.assertEqual(report["syntax_check"]["files"]["bot.py"]["status"],"too_large")
        self.assertLessEqual(sum(sizes),cli._STARTER_SOURCE_MAX_BYTES+1)

    @unittest.skipUnless(os.open in os.supports_dir_fd and os.stat in os.supports_dir_fd
                         and os.stat in os.supports_follow_symlinks
                         and hasattr(os,"O_DIRECTORY") and hasattr(os,"O_NOFOLLOW"),
                         "native directory-relative nofollow support required")
    def test_native_anchor_flags_and_child_link_swap_never_read(self):
        target=self.root.parent/"synthetic-secret-target"
        target.write_bytes(b"SYNTHETIC_SECRET")
        native_open=os.open
        source=self.root/"bot.py"
        observed=[]
        descriptors=[]
        def replacing(path,flags,*args,**kwargs):
            observed.append((Path(path).name,flags,kwargs.get("dir_fd")))
            if Path(path).name=="bot.py":
                source.unlink()
                source.symlink_to(target)
            fd=native_open(path,flags,*args,**kwargs)
            descriptors.append(fd)
            return fd
        # Preserve feature detection for the wrapped native open call.
        capabilities=set(os.supports_dir_fd)|{replacing}
        with patch.object(os,"supports_dir_fd",capabilities),patch.object(os,"open",replacing),\
             patch.object(os,"read",side_effect=AssertionError("link swap must not be read")):
            code,report=self.report()
        self.assertEqual(code,1)
        self.assertIn(report["syntax_check"]["files"]["bot.py"]["status"],("unavailable","changed","not_regular"))
        self.assertEqual(len(observed),2)
        self.assertEqual(observed[0][0],self.root.name)
        self.assertEqual(observed[1][0],"bot.py")
        self.assertTrue(observed[0][1]&os.O_DIRECTORY)
        self.assertTrue(observed[0][1]&os.O_NOFOLLOW)
        self.assertTrue(observed[1][1]&os.O_NOFOLLOW)
        self.assertEqual(observed[1][2],descriptors[0])
        if hasattr(os,"O_NONBLOCK"):
            self.assertTrue(observed[1][1]&os.O_NONBLOCK)
        for fd in descriptors:
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_reparse_opened_identity_rejected_before_read(self):
        # Synthetic Windows reparse metadata exercises the portable identity
        # gate without claiming a native Windows filesystem test.
        from types import SimpleNamespace
        native_fstat=os.fstat
        def reparse(fd):
            real=native_fstat(fd)
            if not __import__("stat").S_ISREG(real.st_mode):
                return real
            return SimpleNamespace(st_mode=real.st_mode,st_dev=real.st_dev,st_ino=real.st_ino,
                                   st_size=real.st_size,st_mtime_ns=real.st_mtime_ns,
                                   st_ctime_ns=real.st_ctime_ns,st_file_attributes=0x400)
        with patch.object(os,"fstat",side_effect=reparse),\
             patch.object(os,"read",side_effect=AssertionError("reparse file must not be read")):
            code,report=self.report()
        self.assertEqual(code,1)
        self.assertEqual(report["syntax_check"]["files"]["bot.py"]["status"],"not_regular")

    def test_root_replacement_between_layout_and_syntax_is_not_read(self):
        native_layout=cli._layout_status
        relocated=self.root.with_name("relocated")
        replacement=self.root.with_name("replacement")
        replacement.mkdir()
        (replacement/"bot.py").write_text("SYNTHETIC_REPLACEMENT",encoding="utf-8")
        def move_after_layout(path,*,directory=False):
            status=native_layout(path,directory=directory)
            if directory and path==self.root:
                self.root.rename(relocated)
                replacement.rename(self.root)
            return status
        with patch.object(cli,"_layout_status",side_effect=move_after_layout),\
             patch.object(os,"read",side_effect=AssertionError("replaced directory must not be read")):
            code,report=self.report()
        self.assertEqual(code,1)
        self.assertIn(report["syntax_check"]["files"]["bot.py"]["status"],("unavailable","changed"))
        self.assertNotIn("SYNTHETIC_REPLACEMENT",str(report))
