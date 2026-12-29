"""Pinned Windows model catalog. Registration never runs downloaded code."""
from __future__ import annotations
import argparse, hashlib, json, os, re, tempfile, zipfile
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

LAB=Path(__file__).resolve().parent
BASE=Path(os.environ.get('DEEPSEER_HOME',LAB/'runtime')).resolve()
CATALOG=LAB/'models.json'
STATE=LAB/'dual'/'state'
DEFAULT={'B':'balusi-1.5.0','Y':'yiyou-1.5.0'}
API='r1-windows-snapshot-1'
# Digest of the executable / runtime components in both verified official releases.
# The directory carrying the step number is normalized. No profile is trusted from JSON.
PROFILE='21737c818dac1a21292d24241bcc0fd511cf150ee1aee5832812e468ebdcb30d'
ENGINE='18f0e86d07ebaf676e63381cb718bba37e193f719eeaccb4687516b9bb296123'
TYPES=('.py','.exe','.pyd','.dll','._pth','.pth','.zip','.so','.pyc','.bat','.ps1','.cmd')
class Incompatible(ValueError):pass
def need(ok,reason):
    if not ok:raise Incompatible(reason)
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def digest(b):return hashlib.sha256(b).hexdigest()
def write(p,data):
    p.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.NamedTemporaryFile('w',dir=p.parent,prefix='model-',suffix='.tmp',delete=False,encoding='utf-8') as f:
        json.dump(data,f,ensure_ascii=False,indent=2); f.write('\n')
    try:os.replace(f.name,p)
    finally:Path(f.name).unlink(missing_ok=True)
def valid_hex(s):return isinstance(s,str) and re.fullmatch(r'[0-9a-f]{64}',s)
def local(path):
    p=Path(path)
    need(p.is_absolute() and not str(p).startswith(('\\\\','//')) and '..' not in p.parts,'只允许本机绝对路径')
    need(not any(q.is_symlink() or q.is_junction() for q in [p,*p.parents]),'目录中包含链接或联接点')
    return p
def valid_key(s):return isinstance(s,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,62}',s)

@dataclass(frozen=True)
class Model:
    id:str
    label:str
    home:Path
    active:str
    step:int
    sha256:str
    version:str
    engine_sha256:str
    archive:Path
    archive_sha256:str
    manifest_sha256:str
    api:str=API
    @property
    def root(self):return self.home/self.active
    @property
    def weights(self):return self.root/f'step-{self.step:08d}.pt'
    def row(self):return dict(asdict(self),home=str(self.home),archive=str(self.archive))
    def brief(self):return dict(id=self.id,label=self.label,step=self.step,sha256=self.sha256,version=self.version)

def shipped():
    m={}
    for family,title,slug,step,weight,archive,manifest in (
      ('balusi','巴鲁斯','Balusi',16137,'e54ed519efb420f334587f274011633da4227bae004c261a93c897d3e4fa7fc7','340efb0c0b8e83bb3215a9ee82e5170016e4878ac6e776a34c0720736d755eb3','a197bafaf4fff347053a0d8486e09a52a0c0eebdcea8b4f2e52ab44241e8ca17'),
      ('yiyou','伊优','Yiyou',180,'f8bf283b7f1e24a83230cbfe0368ae3d9fd5ad9fec467796ead2d97459cca7d7','f977383049d339c8df2e5c5c4b9cab8894d93a446ad391c4b760a78c05013056','60665bc42e925493ceaaa46c5e461336546b5f9f3319c59efe5bc2f0bbe4703c')):
        d=BASE/(family+'-v1.5.0')
        ident=family+'-1.5.0'
        m[ident]=Model(ident,title+' 1.5.0',d/'Windows-x64',f'step-{step:08d}-DeepSee-R1-{slug}',step,weight,'1.5.0',ENGINE,
              d/f'DeepSee-R1-{slug}-v1.5.0-windows-x64.zip',archive,manifest)
    return m

def catalog():
    if not CATALOG.is_file():return shipped()
    data=read(CATALOG)
    need(data.get('schema')==1 and isinstance(data.get('models'),list),'模型目录格式不兼容')
    result={}
    for row in data['models']:
        m=Model(**{**row,'home':Path(row['home']),'archive':Path(row['archive'])})
        need(valid_key(m.id) and m.id not in result,'模型标识无效或重复')
        if m.id in DEFAULT.values():need(m==shipped()[m.id],'内置版本信息有变动')
        result[m.id]=m
    need(set(DEFAULT.values())<=result.keys(),'内置模型缺失')
    return result

def store_catalog(data):
    write(CATALOG,dict(schema=1,models=[m.row() for m in data.values()]))

def archive_hash(path,expected):
    path=local(path)
    need(valid_hex(expected) and path.is_file() and sha(path)==expected,'官方 ZIP 的 SHA256 与预期不符')
    with zipfile.ZipFile(path) as z:
        files=[x for x in z.infolist() if x.filename in ('SHA256SUMS','Windows-x64/SHA256SUMS')]
        need(len(files)==1 and files[0].file_size<2_000_000,'ZIP 缺少唯一的包内清单')
        return digest(z.read(files[0]))

def _manifest(home,active,expected):
    p=home/'SHA256SUMS'
    need(p.stat().st_size<2_000_000 and not p.is_symlink() and sha(p)==expected,'解压目录清单与已核准版本不一致')
    mapping={}; seen=set(); code={}
    for line in p.read_text(encoding='utf-8-sig').splitlines():
        h,sep,name=line.partition('  ')
        need(sep and valid_hex(h) and name and not name.startswith('/') and '\\' not in name and ':' not in name
             and '..' not in PurePosixPath(name).parts and PurePosixPath(name).as_posix()==name
             and name.casefold() not in seen,'清单包含无效或重复路径')
        seen.add(name.casefold());mapping[name]=h
        if name.startswith('runtime/') or name.lower().endswith(TYPES):
            k=name.replace(active+'/','release/',1) if name.startswith(active+'/') else name
            code[k]=h
    encoded=json.dumps(code,sort_keys=True,separators=(',',':')).encode()
    need(digest(encoded)==PROFILE,'运行库、快照接口或可执行文件已变化，需适配并复核新版')
    return mapping

def _metadata(home,active):
    need(re.fullmatch(r'step-\d{8}-[A-Za-z0-9._-]+',active),'active 目录格式不兼容')
    root=local(home/active)
    m=read(root/'g4-45.json')
    step=m.get('step')
    need(type(step) is int and step>0 and active.startswith(f'step-{step:08d}-') and m['file']==f'step-{step:08d}.pt','模型步数与文件名不匹配')
    need(valid_hex(m['sha256']) and valid_hex(m['ids_sha256']) and m['engine_sha256']==ENGINE,'引擎或编号表接口尚未适配')
    need(m.get('dtype')=='float16' and m['shape'] in ([512,6,8],[256,4,4]),'权重结构不在已验证范围')
    need(re.fullmatch(r'[0-9]+(?:\.[0-9]+){1,3}(?:-[a-zA-Z0-9.-]+)?',m['model_version']),'版本格式不兼容')
    return m

def checked(model,full=False):
    home=local(model.home)
    need(model.api==API and model.engine_sha256==ENGINE and valid_key(model.id),'接口协议或引擎不匹配')
    if shipped().get(model.id)!=model:
        need(archive_hash(model.archive,model.archive_sha256)==model.manifest_sha256,'压缩包内清单摘要不符')
    active=(home/'active').read_text(encoding='utf-8-sig').strip()
    need(active==model.active,'active 目录与注册记录不一致')
    hashes=_manifest(home,active,model.manifest_sha256)
    m=_metadata(home,active)
    need(m['step']==model.step and m['sha256']==model.sha256 and m['model_version']==model.version,'模型步骤、版本或权重与注册记录不一致')
    need(m['model_name'].removeprefix('DeepSee R1-')+' '+model.version==model.label,'显示名称与模型元数据不一致')
    for folder in [home/'engine',home/'runtime',model.root]:
        need(not folder.is_symlink() and not folder.is_junction(),'模型目录不能是链接')
        for current,dirs,files in os.walk(folder,onerror=lambda e:(_ for _ in ()).throw(e)):
            here=Path(current)
            for d in dirs:
                need(not (here/d).is_symlink() and not (here/d).is_junction(),'模型目录中出现链接')
            for f in files:
                rel=(here/f).relative_to(home).as_posix()
                need(rel in hashes and not (here/f).is_symlink(),'运行目录含清单外文件或链接')
    for name,h in hashes.items():
        if not full and name.lower().endswith(('.h','.hpp','.cpp','.c','.md')):continue
        f=home/name
        need(f.is_file() and not f.is_symlink() and sha(f)==h,'文件缺失或校验失败：'+name)
    need(hashes.get(active+'/see/ids.json')==m['ids_sha256'] and hashes.get(active+'/'+m['file'])==m['sha256'],'权重或编号表摘要不匹配')
    aux=read(model.root/(m['file']+'.json'))
    need(all(m.get(k)==aux.get(k) for k in ('step','shape','engine_sha256','model_version','dtype')),'权重说明与模型元数据不符')
    return model

def register(ident,home,archive,sha256):
    home,archive=local(home),local(archive)
    data=catalog()
    need(valid_key(ident) and ident not in data,'请使用一个新的英文标识')
    need(all(m.home!=home for m in data.values()),'这个目录已经注册。新版本请独立解压。')
    manifest=archive_hash(archive,sha256.lower())
    active=(home/'active').read_text(encoding='utf-8-sig').strip()
    _manifest(home,active,manifest)
    meta=_metadata(home,active)
    ver=meta['model_version']
    obj=Model(ident,meta['model_name'].removeprefix('DeepSee R1-')+' '+ver,home,active,meta['step'],meta['sha256'],ver,
              meta['engine_sha256'],archive,sha256.lower(),manifest)
    checked(obj,full=True)
    data[ident]=obj
    store_catalog(data)
    return obj

def keys(pair):return {s:pair[s].id for s in 'BY'}
def pair_for(ids,data=None):
    c=catalog() if data is None else data
    need(isinstance(ids,dict) and all(ids.get(k) in c for k in 'BY'),'找不到指定版本')
    return {s:c[ids[s]] for s in 'BY'}
def read_choice(name,default=None):
    try:
        p=STATE/(name+'.json')
        return read(p) if p.exists() else default
    except (ValueError,OSError):return default
def selected():
    return pair_for(read_choice('selection',DEFAULT))
def select(ids):
    pair=pair_for(ids)
    for m in set(pair.values()):checked(m)
    write(STATE/'selection.json',keys(pair))
    return pair
def mark_good(pair):
    write(STATE/'last_good.json',keys(pair))
def options(left=None,right=None):
    # None signals an invalid requested config. The UI can announce the fallback.
    try:c=catalog()
    except (OSError,ValueError,TypeError,KeyError):c={}
    ids=read_choice('selection',DEFAULT if not (STATE/'selection.json').is_file() else {})
    if not isinstance(ids,dict):ids={}
    ids={'B':left or ids.get('B'),'Y':right or ids.get('Y')}
    seen=set()
    for choice,data in ((ids,c),(read_choice('last_good'),c),(DEFAULT,shipped())):
        try:pair=pair_for(choice,data)
        except (TypeError,KeyError,ValueError):
            yield None
            continue
        tag=tuple(pair.values())
        if tag not in seen:
            seen.add(tag)
            yield pair

def main():
    parser=argparse.ArgumentParser(description='本机版本管理')
    commands=parser.add_subparsers(dest='action',required=True)
    commands.add_parser('list')
    add=commands.add_parser('register')
    for k in ('id','home','archive','sha256'):add.add_argument('--'+k,required=True)
    choose=commands.add_parser('select')
    choose.add_argument('--left',required=True);choose.add_argument('--right',required=True)
    commands.add_parser('check')
    commands.add_parser('restore')
    args=parser.parse_args()
    if args.action=='register':
        m=register(args.id,args.home,args.archive,args.sha256)
        print('已核验并注册',m.id,m.label)
    elif args.action=='select':print(keys(select({'B':args.left,'Y':args.right})))
    elif args.action=='restore':print(keys(select(read_choice('last_good',DEFAULT))))
    elif args.action=='check':
        for m in selected().values():print(checked(m,full=True).label,'OK')
    else:
        for m in catalog().values():print(m.id,m.label,m.step)
        print('下次使用',keys(selected()))
if __name__=='__main__':main()
