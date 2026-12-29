"""Build a private copy of the host app and launch PipeGuard. Windows first."""
import argparse,hashlib,os,shutil,subprocess,sys,tempfile,venv
from pathlib import Path
BASE=Path(__file__).resolve().parent
RUNTIME=BASE/'.runtime'
def cmd(*args,cwd=BASE):
    subprocess.run(list(map(str,args)),cwd=cwd,check=True)
def get_root(raw):
    if not raw:
        raw=os.getenv('PIPELINE_ROOT')
        cfg=BASE/'.env'
        if not raw and cfg.exists():
            raw=next((s.partition('=')[2].strip() for s in cfg.read_text('utf-8-sig').splitlines() if s.startswith('PIPELINE_ROOT=')),None)
        if not raw:
            raw=next((str(p) for p in [BASE.parent/'PipelineAgentWebGIS',BASE.parent/'platform'] if (p/'backend/app/main.py').is_file()),None)
        if not raw:raw=input('请粘贴原平台根目录（包含 backend 和 frontend）：')
    p=Path(raw.strip().strip('"').strip("'")).expanduser().resolve()
    if not (p/'backend/app/main.py').is_file() or not (p/'frontend/package-lock.json').is_file():
        raise SystemExit('找不到 backend/app/main.py 或 frontend/package-lock.json，请检查原平台目录。')
    if BASE==p or p in BASE.parents or RUNTIME in p.parents:
        raise SystemExit('请把本仓库放到原项目外部，不能放在原项目里面。')
    return p
def prepare(root,refresh):
    for tool in ('git','node','npm'):
        if not shutil.which(tool):raise SystemExit('未安装或 PATH 中找不到 '+tool)
    RUNTIME.mkdir(exist_ok=True)
    env=RUNTIME/'venv'
    python=env/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    if not python.exists():venv.create(env,with_pip=True)
    stamp=env/'installed.sha'
    digest=hashlib.sha256((BASE/'requirements.txt').read_bytes()).hexdigest()
    if refresh or not stamp.exists() or stamp.read_text()!=digest:
        cmd(python,'-m','pip','install','--disable-pip-version-check','-r','requirements.txt')
        cmd(python,'-m','pip','check')
        stamp.write_text(digest)
    files={}
    for rel in ('backend/app','frontend/src','frontend/public'):
        for f in sorted((root/rel).rglob('*')):
            if f.is_file() and '__pycache__' not in f.parts and not f.name.startswith('.env') and f.suffix!='.pyc':
                files[f.relative_to(root)]=f
    for pattern in ['package.json','package-lock.json','tsconfig*.json','vite.config.ts','index.html']:
        for f in (root/'frontend').glob(pattern):files[f.relative_to(root)]=f
    patch=BASE/'frontend.patch'
    h=hashlib.sha256(patch.read_bytes())
    for rel,f in files.items():
        h.update(rel.as_posix().encode());h.update(hashlib.sha256(f.read_bytes()).digest())
    key=h.hexdigest()[:16]
    cache=RUNTIME/('build-'+key)
    if refresh or not cache.is_file() or not (RUNTIME/cache.read_text().strip()/'frontend/dist/index.html').is_file():
        app=Path(tempfile.mkdtemp(prefix='platform-',dir=RUNTIME))
        for rel,f in files.items():
            dest=app/rel;dest.parent.mkdir(exist_ok=True,parents=True);shutil.copyfile(f,dest)
        cmd('git','init','-q',cwd=app)
        def applies(*args):
            return subprocess.run(['git','apply','--check',*args,str(patch)],cwd=app,stderr=subprocess.DEVNULL).returncode==0
        if applies():cmd('git','apply',patch,cwd=app)
        elif not applies('-R'):raise SystemExit('前端补丁版本不匹配。请在生成的副本对照两个 Vue 文件，原平台未改动。')
        front=app/'frontend'
        cmd(shutil.which('npm'),'ci','--no-audit','--no-fund',cwd=front)
        cmd(shutil.which('node'),front/'node_modules/vite/bin/vite.js','build','--configLoader','runner',cwd=front)
        if not (front/'dist/index.html').exists():raise SystemExit('未生成前端页面。')
        cache.write_text(app.name)
    app=(RUNTIME/cache.read_text().strip()).resolve()
    if app.parent!=RUNTIME or not app.name.startswith('platform-'):raise SystemExit('无效构建缓存')
    return python,app

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('root',nargs='?')
    parser.add_argument('--port',type=int)
    parser.add_argument('--schema',choices=['auto','GeoData','public'])
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--rebuild',action='store_true')
    parser.add_argument('--check',action='store_true',help='Prepare and run offline + read-only DB checks, then exit.')
    args=parser.parse_args()
    if sys.version_info<(3,11):raise SystemExit('请安装 Python 3.13。')
    source=get_root(args.root)
    python,copy=prepare(source,args.rebuild)
    os.environ.update(PIPELINE_ROOT=str(copy),PIPEGUARD_SOURCE=str(source),PYTHONDONTWRITEBYTECODE='1')
    if args.port:os.environ['PIPEGUARD_PORT']=str(args.port)
    if args.schema:os.environ['PIPEGUARD_SCHEMA']=args.schema
    cmd(python,'-B','test_offline.py','-v')
    if args.check:cmd(python,'-B','smoke_db.py')
    else:
        if not args.no_browser:os.environ['PIPEGUARD_BROWSER']='1'
        cmd(python,'-B','run.py')
