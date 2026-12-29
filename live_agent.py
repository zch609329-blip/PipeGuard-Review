"""Stream SDK narration and actual tool calls. Hold the answer until its script is checked."""
import asyncio,json,re,shutil,tempfile
from pathlib import Path
from claude_agent_sdk import ClaudeAgentOptions,ClaudeSDKClient,HookMatcher,create_sdk_mcp_server,tool
from app.api.agent import _build_prompt
from app.core.config import settings
from app.services.agent_tools import create_agent_mcp_server
from script_agent import execute,BASE
from correction import check,Reject
from audit_scripts import inspect_script,depth_gap
from detector import OK,ERROR,RISK
DBTOOLS=['mcp__pipeline-db__'+t for t in ('list_datasets','get_layer_info','query_features','get_feature','search_knowledge')]
NOTE="""
使用当前工作目录和只读库 GeoData。像平常一样用简洁中文回答。在第一次调用工具之前，务必先对用户说一句完整的中文，按提问内容简洁说明准备如何分析，不用标题；简短即可，不要重复，不描述思维过程。不播报系统状态或内心思考。调用工具前不要猜测结果，只有最终答复才给出数字结论。不要在正文中展示代码。
可按需调用 pipeline-db 查询图层信息。Python 和 psycopg 已就绪。使用 Write 将自己编写的 Python 脚本写到当前目录 analysis.py，必要时 Read、Edit 修正。通过 mcp__analysis__run_python 执行文件（只读，代替 shell）。可用 import db_helper，cols,rows=db_helper.query(sql) 或 row=db_helper.query_one(sql)，行是元组。只用 SELECT 或 WITH。允许 collections、math、statistics，不读写其他文件，不用 print、try。将所求结果赋给 result，单个指标用数字，按材质分组用字典，最近目标用含 id 和 distance 的字典。探索时 final=false，最终统计 final=true。执行失败可修改重试。最终成功后停止工具调用，直接用一句自然中文回答提问，给出数字及单位，不重复分析过程，不自行表示审查结论。"""
def encode(t,**data):
    return 'data: '+json.dumps(dict(type=t,**data),ensure_ascii=False)+'\n\n'
def safe_intro(s,question):
    # Only prospective narration can precede a verified answer, never a draft or tool output.
    if len(s)>210 or re.search(r'代码如下|结果显示|查到|得到|共有|发现|已经|完成|为[：:]|共计|总计|脚本执行|SELECT|import |<|>|'+chr(96),s,re.I):return False
    nums=lambda t:set(re.findall(r'\d+(?:\.\d+)?',t))
    if not nums(s)<=nums(question):return False
    if re.search(r'(?:\d|[一二三四五六七八九十百千万亿]+)\s*(?:条|个|根|处)',s):
        if any(k not in question for k in re.findall(r'(?:\d+|[一二三四五六七八九十百千万亿]+)\s*(?:条|个|根|处)',s)):return False
    return bool(re.search('我|先|将|需要|接下来|可以|要|统计|计算|比较|筛选|查询|分析|根据|看看|为了|通过|提取|核对|查看|确认|检查|了解|针对|确定|读取|获取|找出',s))
def final_text(status,body,info,draft,question):
    if status!=OK:return '**'+status+'**\n\n'+body
    expected=info.get('脚本结果')
    if type(expected)!=int or not (0<len(draft)<=200):return body
    unit='个' if '原始 XY 位置' in info else '条'
    counts=re.findall(r'(?<![.\d])(\d+)(?:\s*)(条|个|根|处)',draft.replace(',','').replace('*',''))
    numbers=lambda s:re.findall(r'\d+(?:\.\d+)?',s.replace(',',''))
    if counts!=[(str(expected),unit)] or not set(numbers(draft))<=set(numbers(question)+[str(expected)]):return body
    if re.search(r'错误|审查|代码|脚本|估算|大约|以下是|[<>]|SQL|'+chr(96),draft,re.I):return body
    return draft.strip()

async def session(req,endpoint,analytical,emit):
    hist=req.history[:]
    if hist and hist[-1].role=='user' and hist[-1].content==req.message:hist.pop()
    root=BASE/'analyses';root.mkdir(exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix='run-',dir=root))
    shutil.copyfile(BASE/'work'/'CLAUDE.md',folder/'CLAUDE.md')
    path=folder/'analysis.py'
    state={'prefix':'','audit':None,'runs':0,'text':'','pending':'','touched':False}
    async def scope(payload,*_):
        name=payload['tool_name']
        if name not in ('Read','Write','Edit'):return {}
        raw=payload['tool_input'].get('file_path','')
        ok=False
        try:
            target=(folder/raw).resolve()
            ok=target==path or (name=='Read' and target==folder/'CLAUDE.md')
        except (ValueError,OSError):pass
        return {'hookSpecificOutput':{'hookEventName':'PreToolUse','permissionDecision':'allow' if ok and not state['audit'] else 'deny','permissionDecisionReason':'Only this task’s analysis.py is writable'}}
    def tool_event(name,args):
        allowed=('schema_name','table_name','feature_id','limit','final')
        data={k:v for k,v in args.items() if k in allowed and isinstance(v,(str,int,bool)) and len(str(v))<=90}
        if 'file_path' in args:data['file_path']=Path(args['file_path']).name
        emit(encode('tool_call',name=name,input=data))
    @tool('run_python','运行本次的 analysis.py。仅最终分析传 final=true。',{'final':bool})
    async def run(args):
        if state['audit']:return {'content':[{'type':'text','text':'本次已执行，请给出最终答复。'}]}
        try:
            code=path.read_text('utf-8-sig')
            if not 0<len(code)<=18000:raise ValueError()
            state['runs']+=1
            ret=await asyncio.to_thread(execute,code,folder)
        except FileNotFoundError:ret={'error':'请先使用 Write 创建当前目录的 analysis.py'}
        except Exception as exc:ret={'error':type(exc).__name__}
        if args.get('final') and 'result' in ret:
            v=ret['result']
            if type(v) not in (int,float) and not (isinstance(v,dict) and re.search('最近|距离|分组|按材质|各材质|分别',req.message)):
                ret={'error':'单个统计请将 result 直接赋值为所求数字。'}
            else:
                candidate=(v,code,{'任务':folder.name,'脚本执行次数':state['runs'],'查询次数':ret['queries']})
                state['audit']=asyncio.create_task(inspect_script(req,endpoint,depth_gap(req.message),candidate))
        return {'content':[{'type':'text','text':json.dumps(ret,ensure_ascii=False)}],'is_error':'error' in ret}
    options=ClaudeAgentOptions(model=settings.agent_model,cwd=str(folder),include_partial_messages=True,
        system_prompt=settings.agent_system_prompt+(NOTE if analytical else '\n使用只读库 GeoData，直接自然回答。不要猜测数据或编造统计值。'),
        tools=['Read','Write','Edit'] if analytical else [],allowed_tools=DBTOOLS+(['mcp__analysis__run_python'] if analytical else []),
        mcp_servers={'pipeline-db':create_agent_mcp_server(),**({'analysis':create_sdk_mcp_server(name='analysis',tools=[run])} if analytical else {})},
        hooks={'PreToolUse':[HookMatcher(matcher='^(Read|Write|Edit)$',hooks=[scope])]},
        permission_mode='dontAsk',max_turns=14,setting_sources=['project'])
    def display(piece):
        state['prefix']+=piece
        emit(encode('token',content=state['prefix'].strip()))
    def flush():
        pending=state['pending'].strip()
        state['pending']=''
        if not pending or state['audit'] or len(state['prefix'])>=260:return
        if not safe_intro(pending,req.message):return
        pending=pending.rstrip('，,：:；; ')
        if not pending or pending in state['prefix']:return
        if pending[-1] not in '。！？.!?':pending+='。'
        display(pending+'\n\n')
    def delta(s):
        if state['audit']:return
        if not analytical and not state['touched']:
            if re.search(r'\d',s):state['touched']=True
            else:display(s);return
        state['pending']+=s
        while (m:=re.search('[。！？\\n]',state['pending'])):
            rest=state['pending'][m.end():]
            state['pending']=state['pending'][:m.end()]
            flush();state['pending']=rest
    draft='';current=None;buf=''
    try:
        async with ClaudeSDKClient(options=options) as client:
            await client.query(_build_prompt(req.message,hist))
            async for msg in client.receive_response():
                cls=type(msg).__name__
                if cls=='StreamEvent':
                    ev=msg.event;kind=ev.get('type')
                    if kind=='content_block_start':
                        block=ev.get('content_block',{})
                        if block.get('type')=='tool_use':
                            flush();state['touched']=True;current=block;buf=''
                    elif kind=='content_block_delta':
                        part=ev.get('delta',{})
                        if part.get('type')=='text_delta':delta(part.get('text',''))
                        elif part.get('type')=='input_json_delta':buf+=part.get('partial_json','')
                    elif kind=='content_block_stop' and current:
                        try:args=json.loads(buf or '{}')
                        except ValueError:args={}
                        tool_event(current['name'],args);current=None
                elif cls=='AssistantMessage':
                    for b in msg.content:
                        if type(b).__name__=='TextBlock':draft=b.text
                elif cls=='ResultMessage':
                    if not msg.is_error:draft=msg.result or draft
                    break
        if not analytical:
            check(draft and not re.search(r'\d[\d,.]*\s*(?:条|米|公里|%|公顷|吨|个)|'+chr(96)*3,draft),'这条回答需要单独核实统计数据，请明确图层和指标。')
            answer=draft.strip()
        else:
            check(state['audit'] is not None,'本次脚本没有返回可核实的结果，暂时无法给出统计值。')
            status,body,info=await state['audit']
            emit(encode('tool_call',name='独立复算与结果比对',input=info))
            emit(encode('tool_call',name='检测结论',input={'状态':status}))
            final=final_text(status,body,info,draft,req.message)
            answer=(state['prefix'].strip()+'\n\n'+final).strip()
        if answer!=state['prefix'].strip():emit(encode('token',content=answer))
        emit(encode('done',content=answer))
    finally:
        task=state['audit']
        if task:
            if not task.done():task.cancel()
            await asyncio.gather(task,return_exceptions=True)

async def stream(req,endpoint,analytical):
    queue=asyncio.Queue()
    async def worker():
        try:await asyncio.wait_for(session(req,endpoint,analytical,queue.put_nowait),270)
        finally:queue.put_nowait(None)
    task=asyncio.create_task(worker())
    try:
        while (item:=await queue.get()) is not None:yield item
        await task
    finally:
        if not task.done():task.cancel()
        await asyncio.gather(task,return_exceptions=True)
