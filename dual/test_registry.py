"""Isolated update / integrity / recovery checks. No game, launcher or live model is started."""
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch
from types import SimpleNamespace
from concurrent.futures import Future
from dataclasses import replace
import tempfile, threading, zipfile
import compare
import model_registry as reg

class RegistryChecks(TestCase):
    def setUp(self):
        reg.STATE.mkdir(exist_ok=True)
        temp=tempfile.TemporaryDirectory(prefix='catalog-test-',dir=reg.STATE)
        self.addCleanup(temp.cleanup)
        base=Path(temp.name).resolve()
        self.assertTrue(base.is_relative_to(reg.STATE.resolve()))
        self.base=base
        p=patch.multiple(reg,CATALOG=base/'models.json',STATE=base/'state')
        p.start()
        self.addCleanup(p.stop)
        reg.store_catalog(reg.shipped())
    def test_independent_releases_and_tamper(self):
        src=reg.selected()['Y']
        home=self.base/'new'/'Windows-x64'
        self.assertEqual(reg.archive_hash(src.archive,src.archive_sha256),src.manifest_sha256)
        with zipfile.ZipFile(src.archive) as z:
            self.assertTrue(all((home/name).resolve().is_relative_to(home.resolve()) for name in z.namelist()))
            z.extractall(home)
        with self.assertRaises(reg.Incompatible):
            reg.register('mismatch',home,src.archive,'0'*64)
        self.assertEqual(len(reg.catalog()),2)
        model=reg.register('second-yiyou-copy',home,src.archive,src.archive_sha256)
        self.assertEqual(len(reg.catalog()),3)
        self.assertEqual(reg.keys(reg.selected()),reg.DEFAULT)
        reg.select({'B':model.id,'Y':src.id})
        self.assertEqual(reg.selected()['B'].home,home)
        with self.assertRaises(reg.Incompatible):reg.checked(replace(model,step=181))
        with self.assertRaises(reg.Incompatible):reg.checked(replace(model,api='unknown'))
        f=home/'engine'/'advise.py'
        initial=reg.sha(f)
        f.write_bytes(f.read_bytes()+b'\n')
        with self.assertRaises(reg.Incompatible):reg.checked(model)
        self.assertEqual(reg.sha(src.home/'engine'/'advise.py'),initial)
        self.assertEqual(reg.sha(src.home/'SHA256SUMS'),src.manifest_sha256)
    def test_untrusted_code_is_never_started(self):
        fake=replace(reg.selected()['B'],api='wrong')
        pair=compare.Pair(models={'B':fake,'Y':fake})
        try:
            with patch.object(compare.subprocess,'Popen') as process:
                with self.assertRaises(reg.Incompatible):pair.begin()
                process.assert_not_called()
        finally:pair.close()
    def test_recover_last_ready_and_explicit_swaps(self):
        default=reg.selected()
        swap={'B':default['Y'],'Y':default['B']}
        reg.mark_good(swap)
        reg.write(reg.STATE/'selection.json',{'B':'unavailable','Y':default['Y'].id})
        choices=list(reg.options())
        self.assertEqual(choices,[None,swap,default])
        options=list(reg.options(left=default['B'].id,right=default['Y'].id))
        self.assertEqual(options[0],default)
        class Stub:
            def __init__(self,delta,wild,models):self.models=models
            def begin(self):
                f=Future()
                if self.models==default:f.set_exception(ValueError('bad schema'))
                else:f.set_result(dict(type='ready'))
                return {'B':f}
            def close(self):pass
        args=SimpleNamespace(delta=None,wild=False,left=default['B'].id,right=default['Y'].id)
        with patch.object(compare,'Pair',Stub):
            good,failures=compare.launch_pair(args,threading.Event(),lambda _:None)
        self.assertTrue(failures)
        self.assertEqual(good.models,swap)
        self.assertEqual(reg.read_choice('last_good'),reg.keys(swap))
        reg.CATALOG.write_text('broken',encoding='utf-8')
        self.assertEqual(list(reg.options())[-1],default)
    def test_hidden_picker(self):
        import tkinter as tk
        from choose import window
        root=tk.Tk()
        root.withdraw()
        try:
            dialog=window(root)
            dialog.withdraw()
            root.update_idletasks()
            combo=[w for f in dialog.winfo_children() for w in f.winfo_children() if w.winfo_class()=='TCombobox']
            self.assertEqual(len(combo),2)
            self.assertNotEqual(combo[0].get(),combo[1].get())
        finally:root.destroy()

if __name__=='__main__':main()
