"""Pre-launch picker. Only validate or register local files, never launch a game."""
import sys, queue, threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk,messagebox,filedialog,simpledialog
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import model_registry as registry

def window(parent=None):
    top=tk.Toplevel(parent) if parent else tk.Tk()
    top.title('切换对照模型')
    top.configure(bg='#eaf0f2')
    top.resizable(False,False)
    if parent:top.transient(parent)
    frame=tk.Frame(top,bg='white',padx=20,pady=15)
    frame.pack(padx=12,pady=12)
    def line(text,size=10,color='#435f6b',bold=False):
        l=tk.Label(frame,text=text,anchor='w',bg='white',fg=color,font=('Microsoft YaHei UI',size,'bold' if bold else 'normal'),wraplength=520,justify='left')
        l.pack(fill='x',pady=3)
        return l
    line('选择左右两列',15,'#113948',True)
    line('保存后，下次启动对照窗口或无头程序时生效。当前对局保持原样。')
    menu={}
    for k,cap in [('B','左列'),('Y','右列')]:
        line(cap,10,'#007362',True)
        menu[k]=ttk.Combobox(frame,width=61,state='readonly',font=('Microsoft YaHei UI',10))
        menu[k].pack(fill='x',pady=(1,6))
    status=line('先校验清单和权重。启动时若预热失败，会尝试上次通过的组合。',10,'#73511a')
    buttons=tk.Frame(frame,bg='white');buttons.pack(fill='x',pady=(9,3))
    table={}
    q=queue.Queue()
    working=[]
    def refresh():
        nonlocal table
        records=registry.catalog()
        table={f'{m.label}    第 {m.step} 步    [{m.id}]':m.id for m in records.values()}
        try:choice=registry.keys(registry.selected())
        except (ValueError,KeyError,TypeError):choice=registry.DEFAULT
        for k,box in menu.items():
            box.config(values=list(table))
            box.current(list(table.values()).index(choice[k]))
    def process(fn):
        if working:return
        working.append(True)
        status.config(text='正在逐项校验，请稍候…')
        for btn in buttons.winfo_children():btn.config(state='disabled')
        def run():
            try:q.put((True,fn()))
            except Exception as e:
                reason=str(e) if isinstance(e,registry.Incompatible) else '文件不完整或选项无效（'+type(e).__name__+'）'
                q.put((False,reason))
        def check():
            if q.empty():top.after(100,check);return
            ok,msg=q.get()
            working.clear()
            for btn in buttons.winfo_children():btn.config(state='normal')
            status.config(text=msg,fg='#007362' if ok else '#9a3724')
            if ok:refresh()
        threading.Thread(target=run,daemon=True).start()
        check()
    def keep(choice=None):
        choice=choice or {k:table[w.get()] for k,w in menu.items()}
        def work():
            result=registry.select(choice)
            return '下次启动将使用 '+result['B'].id+' 和 '+result['Y'].id+'。'
        process(work)
    def add():
        archive=filedialog.askopenfilename(parent=top,title='选择已核对来源的官方 Windows ZIP',filetypes=[('ZIP','*.zip')])
        if not archive:return
        home=filedialog.askdirectory(parent=top,title='选择对应的独立 Windows-x64 解压目录',initialdir=str(Path(archive).parent))
        if not home:return
        expected=simpledialog.askstring('核验官方发布','粘贴 GitHub 官方发布页公布的 ZIP SHA256（64 个字符）。\n不要使用陌生来源自己附带的校验值。',parent=top)
        if not expected:return
        ident=simpledialog.askstring('保存名称','为这个版本指定唯一英文标识，例如 balusi-1.6.0',parent=top)
        if not ident:return
        def register():
            item=registry.register(ident.strip(),home,archive,expected.strip())
            return '已注册 '+item.id+'。请在上面选中后保存。'
        process(register)
    for name,fn in [('保存组合',keep),('添加版本',add),('恢复上次成功',lambda:keep(registry.read_choice('last_good',registry.DEFAULT))),('恢复初始',lambda:keep(registry.DEFAULT))]:
        ttk.Button(buttons,text=name,command=fn).pack(side='left',padx=(0,7))
    line('添加版本时保留官方 ZIP 和独立解压目录。程序或接口改版时须先复核兼容性。',9)
    def close():
        if working:status.config(text='校验中，请完成后再关闭。')
        else:top.destroy()
    top.protocol('WM_DELETE_WINDOW',close)
    try:refresh()
    except Exception:
        messagebox.showerror('无法读取模型目录','请检查项目根目录 models.json。已核准的内置组合仍可在主窗口启动。',parent=top)
        top.destroy();return
    if not parent:top.mainloop()
    return top
if __name__=='__main__':window()
