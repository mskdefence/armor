import json
import tempfile
import unittest
from pathlib import Path
import sys
import shutil
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import translate_products as t

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        shutil.copytree(Path(__file__).resolve().parents[1]/"config",self.root/"config")
        self.src=self.root/"products/mars/test.md"
        self.src.parent.mkdir(parents=True)
        self.src.write_text('<article>\n<h1>Бронесталь Mars 500</h1>\n<p>Твердість 477–534 HBW. <a href="https://example.com/a?x=1">Джерело</a></p>\n</article>\n\n[Довідка](../../standards/test.md)\n',encoding='utf8')
        (self.root/"standards").mkdir()
        (self.root/"standards/test.md").write_text("# Example")
        self.en=self.root/"en/products/mars/test.md"
        self.calls=0
    def tearDown(self):self.tmp.cleanup()
    def fake(self,s):
        self.calls+=1
        for a,b in {"Бронесталь":"Armor steel","Твердість":"Hardness","Джерело":"Source","Довідка":"Reference"}.items():s=s.replace(a,b)
        return s
    def run_translation(self,**kwargs):return t.run(self.root,ask=self.fake,**kwargs)
    def test_dry_run(self):
        self.run_translation(dry=True)
        self.assertFalse(self.en.exists())
        self.assertEqual(self.calls,0)
    def test_first_and_repeat(self):
        self.run_translation()
        en=self.en.read_text()
        self.assertIn("<h1>Armor steel Mars 500</h1>",en)
        self.assertIn("477–534 HBW",en)
        self.assertIn("https://example.com/a?x=1",en)
        self.assertIn("../../../standards/test.md",en)
        self.assertIn("[Ukrainian version](../../../products/mars/test.md)",en)
        self.assertIn("[English version](../../en/products/mars/test.md)",self.src.read_text())
        calls=self.calls
        self.assertEqual(self.run_translation(),0)
        self.assertEqual(self.calls,calls)
    def test_source_update(self):
        self.run_translation()
        self.src.write_text(self.src.read_text().replace("477–534","480–534"))
        self.run_translation()
        self.assertIn("480–534",self.en.read_text())
    def test_manual_edit(self):
        self.run_translation()
        self.en.write_text(self.en.read_text()+"Manual correction\n")
        self.src.write_text(self.src.read_text().replace("477–534","480–534"))
        self.assertEqual(self.run_translation(),0)
        self.assertIn("Manual correction",self.en.read_text())
        self.run_translation(adopt="products/mars/test.md")
        self.assertEqual(self.run_translation(),0)
        self.src.write_text(self.src.read_text().replace("480–534","490–534"))
        self.assertEqual(self.run_translation(),0)
        self.assertIn("Manual correction",self.en.read_text())
    def test_missing_link_no_write(self):
        (self.root/"standards/test.md").unlink()
        with self.assertRaises(ValueError):self.run_translation()
        self.assertFalse(self.en.exists())
        self.assertNotIn(t.START,self.src.read_text())
    def test_untracked_target(self):
        self.en.parent.mkdir(parents=True)
        self.en.write_text("My English article")
        self.assertEqual(self.run_translation(),0)
        self.assertEqual(self.en.read_text(),"My English article")
    def test_placeholder_failure(self):
        with self.assertRaises(ValueError):t.run(self.root,ask=lambda s:"Broken")
        self.assertFalse(self.en.exists())
    def test_markdown_code(self):
        text="# Бронесталь\n\n| Твердість | 500 |\n| --- | --- |\n\n```py\nprint(123)\n```\n"
        result=t.translate(text,self.fake,{"preserve":[]})
        self.assertIn("| Hardness | 500 |",result)
        self.assertIn("```py\nprint(123)\n```",result)
    def test_new_numeric_rejected(self):
        masked,values=t.protect("Твердість 500",[])
        with self.assertRaises(ValueError):t.restore(masked.replace("Твердість","Hardness 700"),values)
    def test_counterpart(self):
        self.assertEqual(t.rebase('[Link](../safe/safe.md)',"products/mars/a.md","en/products/mars/a.md",{"en/products/safe/safe.md"}),'[Link](../safe/safe.md)')
    def test_link_examples_skipped(self):
        self.assertEqual(t.check_links('```md\n[example](missing.md)\n```\n',"products/a.md",lambda x:False),[])

if __name__=="__main__": unittest.main()
