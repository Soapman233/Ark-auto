"""Synthetic, local-only recording inventory regression cases."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tools"))
import ark_recording_inventory as inv


class RecordingInventory(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base/"private"
        self.root.mkdir()
        self.spec = self.base/"recipe.json"
        self.destination = self.base/"local.json"
        self.digest = sha256(b"historical").hexdigest()
        self.spec.write_text(json.dumps({"sources":{"name":{"sourceSha":self.digest}}}))

    def check(self):
        return inv.inventory(self.root,self.spec)

    def test_recursive_private_report_and_no_overwrite(self):
        (self.root/"title.mp4").write_bytes(b"historical")
        nested=self.root/"dir"
        nested.mkdir()
        (nested/"renamed.MKV").write_bytes(b"historical")
        (nested/"other.mov").write_bytes(b"not necessarily a video")
        (nested/"ignored.txt").write_bytes(b"historical")
        report=inv.inventory(self.root,self.spec,local_index=self.destination)
        self.assertEqual(report["counts"],dict(known=1,duplicate=1,pending=0,unverified=1,rejected=0))
        self.assertIs(report["canClick"],False)
        safe=json.dumps(report)
        for secret in ("private","title","renamed",self.digest):
            self.assertNotIn(secret,safe)
        previous=self.destination.read_bytes()
        local=json.loads(previous)
        self.assertEqual(local["rows"][-1]["duplicateOf"],local["rows"][1]["id"])
        for row in local["rows"]:
            self.assertEqual(row["sha256"],sha256(Path(row["path"]).read_bytes()).hexdigest())
        with self.assertRaises(FileExistsError):
            inv.inventory(self.root,self.spec,local_index=self.destination)
        self.assertEqual(self.destination.read_bytes(),previous)

    def test_incomplete_files_not_hashed(self):
        for name in ("a.mp4.part","b.temporary.mkv.tmp","d.mp4","d.mp4.aria2","e.m4s","f.tmp.mp4"):
            (self.root/name).write_bytes(b"historical")
        (self.root/"empty.avi").touch()
        with patch.object(inv,"file_digest",side_effect=AssertionError):
            self.assertEqual(self.check()["counts"]["pending"],7)

    def test_hard_links_rejected(self):
        f=self.root/"a.mp4"
        f.write_bytes(b"historical")
        os.link(f,self.root/"b.mp4")
        self.assertEqual(self.check()["counts"]["rejected"],2)

    def test_replacement_with_same_size_and_time(self):
        old=self.root/"unchanged.mp4"
        old.write_bytes(b"historical")
        stamp=old.stat().st_mtime_ns
        new=self.base/"replacement"
        new.write_bytes(b"replacement"[:len(b"historical")])
        os.utime(new,ns=(stamp,stamp))
        classify=inv.classify
        def swap(rows,known):
            new.replace(old)
            return classify(rows,known)
        with patch.object(inv,"classify",swap):
            report=self.check()
        self.assertEqual(report["counts"]["rejected"],1)
        self.assertNotIn("shaPrefix",report["rows"][0])

    def test_short_read_does_not_publish_a_digest(self):
        (self.root/"a.mp4").write_bytes(b"historical")
        with patch.object(inv,"file_digest",side_effect=lambda handle,_:sha256(handle.read(1))):
            self.assertEqual(self.check()["counts"]["rejected"],1)

    def test_invalid_recipe_does_not_create_an_index_or_leak_names(self):
        for text in ('{"sources":{}}','{"sources":{"x":{"sourceSha":"bad"}}}',
                     '{"sources":{},"sources":{"x":{"sourceSha":"'+self.digest+'"}}}'):
            self.spec.write_text(text)
            run=subprocess.run([sys.executable,"-I","-S","-B","-X","utf8",inv.__file__,
                                self.root,self.spec,"--local-index",self.destination],capture_output=True)
            self.assertNotEqual(run.returncode,0)
            self.assertFalse(self.destination.exists())
            self.assertEqual(run.stderr,b"")
            self.assertNotIn(b"private",run.stdout)
            self.assertFalse(json.loads(run.stdout)["canClick"])


if __name__=="__main__":
    unittest.main()
