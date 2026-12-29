import os,sys,webbrowser,threading,logging
from pathlib import Path
import database
from dotenv import load_dotenv
import uvicorn
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse,JSONResponse
from fastapi.routing import APIRoute
from fastapi.middleware.trustedhost import TrustedHostMiddleware
base=Path(__file__).resolve().parent
os.chdir(base)
load_dotenv(base/'.env')
platform=Path(os.environ['PIPELINE_ROOT']).expanduser().resolve()
if not (platform/'backend/app/main.py').is_file():
    raise RuntimeError('PIPELINE_ROOT must point to the PipelineAgentWebGIS project')
sys.path.insert(0,str(platform/'backend'))
os.environ.update(DATABASE_URL=database.dsn(),AGENT_WORKDIR=str(base/'work'),POSTGIS_ALLOWED_SCHEMAS='GeoData',CORS_ORIGINS='http://127.0.0.1:5192')
from app.main import app
from guard import guarded
dist=platform/'frontend/dist'
# New route takes precedence, no edits to the imported original API.
app.router.routes.insert(0,APIRoute('/api/agent/chat',guarded,methods=['POST']))
app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','localhost'])
@app.middleware('http')
async def local(req,handler):
    if req.method=='POST' and req.headers.get('origin','') not in ('','http://127.0.0.1:5192','http://localhost:5192'):
        return JSONResponse({},status_code=403)
    return await handler(req)
@app.get('/workspace')
@app.get('/datasets')
@app.get('/datasets/{rest:path}')
@app.get('/knowledge-graph')
def page():return FileResponse(dist/'index.html')
@app.get('/guard-ready')
def ready():return 'PipeGuard5192'
app.mount('/',StaticFiles(directory=dist,html=True))
if __name__=='__main__':
    logging.getLogger('httpx').setLevel(logging.WARNING)
    uvicorn.run(app,host='127.0.0.1',port=5192,log_level='warning',access_log=False)

