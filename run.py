"""Local entry point, also usable directly against an already built platform copy."""
import os,sys,socket,threading,webbrowser,logging
from pathlib import Path
from dotenv import load_dotenv,dotenv_values
import uvicorn, database
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse,JSONResponse
from fastapi.routing import APIRoute
from fastapi.middleware.trustedhost import TrustedHostMiddleware
base=Path(__file__).resolve().parent
os.chdir(base)
load_dotenv(base/'.env',encoding='utf-8-sig')
offline=os.getenv('PG_REVIEW_OFFLINE')=='1'
platform=Path(os.environ['PIPELINE_ROOT']).expanduser().resolve()
if not (platform/'backend/app/main.py').is_file():raise SystemExit('PIPELINE_ROOT 必须指向原平台副本。')
sys.path.insert(0,str(platform/'backend'))
source=Path(os.getenv('PIPEGUARD_SOURCE',str(platform)))
config={} if offline else dotenv_values(source/'backend/.env',encoding='utf-8-sig')
for k in ('ANTHROPIC_API_KEY','ANTHROPIC_BASE_URL','AGENT_MODEL','AGENT_SYSTEM_PROMPT','LIGHTRAG_BASE_URL'):
    if not os.getenv(k) and config.get(k):os.environ[k]=config[k]
if not offline:
    url=os.getenv('PIPEGUARD_READER_DSN') or config.get('DATABASE_URL')
    if not url:raise SystemExit('请在扩展 .env 填写 PIPEGUARD_READER_DSN。')
    os.environ['PIPEGUARD_READER_DSN']=url
    try:database.discover(os.getenv('PIPEGUARD_SCHEMA') or 'auto')
    except ValueError as exc:
        if 'HLLINE' in str(exc) or 'PIPEGUARD_SCHEMA' in str(exc):raise SystemExit(str(exc)) from None
        raise SystemExit('数据库连接参数不正确。') from None
    except Exception as exc:raise SystemExit('数据库连接或 PostGIS 检测失败：'+type(exc).__name__+'。检查连接、读取权限和 PostGIS。') from None
port=int(os.getenv('PIPEGUARD_PORT') or '5192')
if __name__=='__main__':
    if offline:raise SystemExit('不能以离线测试配置启动服务。')
    missing=[k for k in ('ANTHROPIC_API_KEY','ANTHROPIC_BASE_URL','AGENT_MODEL') if not os.getenv(k)]
    if missing:raise SystemExit('请在扩展 .env 配置 '+', '.join(missing))
    for candidate in range(port,min(port+20,65536)):
        with socket.socket() as sock:
            try:sock.bind(('127.0.0.1',candidate))
            except OSError:continue
            port=candidate
            break
    else:raise SystemExit('端口不可用，请用 --port 指定空闲端口。')
origin=f'http://127.0.0.1:{port}'
os.environ.update(DATABASE_URL=database.dsn(),AGENT_WORKDIR=str(base/'work'),POSTGIS_ALLOWED_SCHEMAS=database.SCHEMA,CORS_ORIGINS=origin)
from app.main import app
from guard import guarded
dist=platform/'frontend/dist'
app.router.routes.insert(0,APIRoute('/api/agent/chat',guarded,methods=['POST']))
app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','localhost'])
@app.middleware('http')
async def local(req,handler):
    if req.method=='POST' and req.headers.get('origin','') not in ('',origin,f'http://localhost:{port}'):
        return JSONResponse({},status_code=403)
    return await handler(req)
@app.get('/workspace')
@app.get('/datasets')
@app.get('/datasets/{rest:path}')
@app.get('/knowledge-graph')
def page():return FileResponse(dist/'index.html')
@app.get('/guard-ready')
def ready():return {'schema':database.SCHEMA,'layers':database.PROFILE,'port':port}
app.mount('/',StaticFiles(directory=dist,html=True,check_dir=not offline))
if __name__=='__main__':
    logging.getLogger('httpx').setLevel(logging.WARNING)
    print(origin+'/workspace',flush=True)
    if os.getenv('PIPEGUARD_BROWSER')=='1':
        threading.Timer(3,webbrowser.open,args=(origin+'/workspace',)).start()
    uvicorn.run(app,host='127.0.0.1',port=port,log_level='warning',access_log=False)
