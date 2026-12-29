import asyncio,sys,os,json,re,tempfile,shutil,subprocess
from pathlib import Path
from claude_agent_sdk import ClaudeSDKClient,ClaudeAgentOptions,tool,create_sdk_mcp_server
from app.api.agent import _build_prompt
from app.core.config import settings
from app.services.agent_tools import create_agent_mcp_server
from correction import Reject,check
import database
BASE=Path(__file__).resolve().parent
NOTE="""
本机已配置 Python 和 psycopg，当前连接只读库，表在 "GeoData" 下。按工作目录的分析规范编写完整 Python 脚本，用 mcp__analysis__run_python 工具提交源码并运行，替代手动写文件及 shell。该工具自动保存脚本。数据探索仍可使用 pipeline-db。必须实际执行脚本，失败请修改重试。可 import db_helper，执行 cols, rows = db_helper.query(sql) 或 row = db_helper.query_one(sql)，row 为元组。仅支持 SELECT / WITH，允许 collections、math、statistics。不要读写文件、print、try 或使用其他库。把最终答案赋给 result，单个数量或指标用数字，按材质分组用字典，最近目标用含 id 和 distance 的字典。不要附加说明字段。数据探索用 final=false。最终计算调用必须传 final=true，并只返回所求指标。请在最后一次执行中完成用户要求的计算，并用 result 给出所求数值。"""
def execute(code,folder):
    (folder/'analysis.py').write_text(code,encoding='utf8')
    p=subprocess.run([sys.executable,'-I','-B','-X','utf8',str(BASE/'script_worker.py')],cwd=folder,
        env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','TEMP','TMP','WINDIR','SYSTEMDRIVE')},
        input=json.dumps(dict(src=code,dsn=database.dsn())),capture_output=True,text=True,encoding='utf8',timeout=26,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    return json.loads(p.stdout)
async def generate(req):
    root=BASE/'analyses';root.mkdir(exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix='run-',dir=root))
    shutil.copyfile(BASE/'work'/'CLAUDE.md',folder/'CLAUDE.md')
    runs=[]
    @tool('run_python','保存并执行 Python + PostGIS 分析脚本，传入完整源码 code，探索用 final=false，最终计算 final=true。',{'code':str,'final':bool})
    async def run(args):
        code=args['code']
        try:
            if len(code)>18000:raise ValueError()
            ret=await asyncio.to_thread(execute,code,folder)
        except Exception as exc:ret={'error':type(exc).__name__}
        if args.get('final') and 'result' in ret:
            v=ret['result']
            if type(v) not in (int,float) and not (isinstance(v,dict) and re.search('最近|距离|分组|按材质|各材质|分别',req.message)):
                ret={'error':'单个统计请将 result 直接赋值为请求的数字，不能返回字典或列表。'}
        runs.append((code,ret,args.get('final')))
        return {'content':[{'type':'text','text':json.dumps(ret,ensure_ascii=False)}],'is_error':'error' in ret}
    hist=req.history[:]
    if hist and hist[-1].role=='user' and hist[-1].content==req.message:hist.pop()
    opts=ClaudeAgentOptions(model=settings.agent_model,cwd=str(folder),system_prompt=settings.agent_system_prompt+NOTE,
        tools=[],allowed_tools=['mcp__analysis__run_python']+['mcp__pipeline-db__'+t for t in ('list_datasets','get_layer_info','query_features','get_feature','search_knowledge')],
        mcp_servers={'pipeline-db':create_agent_mcp_server(),'analysis':create_sdk_mcp_server(name='analysis',tools=[run])},
        permission_mode='dontAsk',max_turns=12,setting_sources=['project'])
    async with ClaudeSDKClient(options=opts) as client:
        await client.query(_build_prompt(req.message,hist))
        async for msg in client.receive_response():
            if runs and runs[-1][2] and 'result' in runs[-1][1]:break
    check(runs and runs[-1][2] and 'result' in runs[-1][1],'脚本未成功执行，已停止发布。')
    code,ret,_=runs[-1]
    return ret['result'],code,{'任务':folder.name,'脚本执行次数':len(runs),'查询次数':ret['queries']}


