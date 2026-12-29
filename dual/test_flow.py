"""Synthetic fixtures only. Exercises file following, headless JSON, and hidden Tk layout."""
import argparse,json,tempfile,time,unittest,threading
from pathlib import Path
from unittest.mock import patch
import compare
from compare import Follow,latest,STATE,save

class Tests(unittest.TestCase):
    def test_follow_and_headless(self):
        STATE.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=STATE) as temp:
            folder=Path(temp)/'logs'/'100000'
            folder.mkdir(parents=True)
            self.assertIsNone(latest({'Y':Path(temp)},time.time()-5))
            follow=Follow(folder)
            sample=b'{"type":"bp_snapshot","bp":{}}'
            (folder/'bp.jsonl').write_bytes(sample)
            self.assertEqual(list(follow.read()),[])
            with (folder/'bp.jsonl').open('ab') as f:f.write(b'\r\n')
            self.assertEqual(list(follow.read()),[sample.decode()])
            self.assertEqual(list(follow.read()),[])
            self.assertEqual(latest({'Y':Path(temp)},time.time()-5)[1:],('Y',folder))
            self.assertIsNone(latest({'Y':Path(temp)},time.time()+100))
            bad=folder/'snapshots.jsonl'
            bad.write_bytes(b'broken\n{"type":"battle_snapshot","battle":{}}\n')
            self.assertEqual(list(follow.read()),[None,'{"type":"battle_snapshot","battle":{}}'])
            with patch.object(compare,'STATE',folder):
                save(dict(status='ready'));save(dict(status='advice'))
                self.assertEqual(json.loads((folder/'latest.json').read_text())['status'],'advice')
                self.assertFalse((folder/'latest.tmp').exists())
    def test_shortcut(self):
        row=dict(phase="starter", plan=[dict(slot=i) for i in (9,4,6,7,12,8)])
        self.assertEqual(compare.draft_shortcut(row),"首 9  |  4  6  7  12  8")
        self.assertEqual(compare.draft_shortcut(dict(row,phase="lineup")),compare.draft_shortcut(row))
        self.assertFalse(compare.draft_shortcut(dict(row,wild=True)))
        self.assertFalse(compare.draft_shortcut(dict(row,plan=row['plan'][:4])))
        self.assertEqual(compare.draft_shortcut(dict(phase="ban", plan=row["plan"][1:3])), "禁  4 › 6")
        for invalid in (None, 0, 13, 9):
            row["plan"][1]["slot"]=invalid
            self.assertFalse(compare.draft_shortcut(row))

    def test_gui_hidden(self):
        import tkinter as tk
        root=tk.Tk()
        root.withdraw()
        errors=[]
        root.report_callback_exception=lambda *a:errors.append(a)
        def fake(args,event,publish):
            for phase in ('ban','starter','fight'):
                r={'type':'advice','phase':phase,'turn':2,'win_prob':.57,'top':[dict(label='切换 地王',confidence=.7)]}
                if phase!='fight':r['plan']=[dict(slot=k,label='混沌地王莱茵哈特') for k in range(1,7)]
                if phase=='starter':r['slot_line']=compare.draft_shortcut(r)
                publish(dict(status='advice',ms=30,phase=phase,turn=2,source='Y',
                             agreement='different',models={'B':r,'Y':r,'D':r},wild=True))
                time.sleep(.18)
        with patch.object(tk,'Tk',lambda:root),patch.object(compare,'stream',fake),patch.object(compare,'save',lambda data:None):
            root.after(830,root.destroy)
            compare.run_gui(argparse.Namespace(delta=True,wild=True))
        self.assertFalse(errors,errors)
if __name__=='__main__':unittest.main()
