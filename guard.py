import asyncio,json,re,httpx
from app.api.agent import ChatRequest
from fastapi.responses import StreamingResponse
from correction import count_check,expression,Reject,check

def event(t,**d):return 'data: '+json.dumps(dict(type=t,**d),ensure_ascii=False)+'\n\n'
def step(label,**d):return event('tool_call',name=label,input=d)
from detector import inspect_near,inspect_formula,ERROR,OK,UNKNOWN

from live_agent import stream
import database
from endpoint_review import identify,endpoint_answer

async def review(req):
    text=req.message.strip()
    s=re.sub(r'\s+','',text).strip('？?。')
    demo=re.fullmatch(r'(?:回放历史脚本[：:]污水管|检查污水管)(\d{1,7})(?:号?的历史查询)?',s)
    given=re.fullmatch(r'(?:检查|核对)污水管#?(\d{1,7})(?:在)?50米内最近的?雨水管(?:是|为)?#?(\d{1,7})[,，]距离(\d{1,6}(?:\.\d{1,8})?)米',s)
    supplied=re.fullmatch(r'(检查|纠错|核对)[：:]?埋深(绝对差|平均值)(?:公式)?[：:]([ab0-9.+*/()s-]{1,100})',s)
    special=s in ('纠错演示：埋深绝对差','检查埋深绝对差示例')
    status=UNKNOWN
    try:
        if database.PROFILE:
            for key,word in (('HLLINE','合流管'),('WSLINE','污水管'),('YSLINE','雨水管')):
                if key not in database.PROFILE and (key in text.upper() or word in text) and re.search(r'查询|多少|统计|最近|埋深|周围|距离|几条|查找',text):
                    raise Reject(f'当前 {database.SCHEMA} 库没有可用的 {key} 图层，无法核对这项统计。')
        endpoint=identify(text)
        if endpoint and endpoint[2] is not None:
            yield step('端点核对',口径='合流管起终点按原始 XY 精确去重，按不同管线编号统计')
            status,body,detail=await endpoint_answer(text,endpoint)
            yield step('独立统计与口径对照',**detail)
        elif demo or given:
            target=int((demo or given)[1])
            mode,claim='history',None
            source='历史脚本回放'
            if given:
                mode,claim='reported',(int(given[2]),float(given[3]))
                source='用户提供的结果'
            yield step('检查候选管线',来源=source,范围='50 米内的雨水管',目标=target)
            status,body,info=await asyncio.to_thread(inspect_near,target,mode,claim)
            if demo:body='历史查询回放。'+body
            yield step('距离对照',**info)
        elif supplied or special:
            kind='绝对差' if special else supplied[2]
            yield step('核对埋深',目标=kind,来源='预设示例' if special else '用户输入' if supplied else '模型草稿')
            src='a-b' if special else supplied[3]
            status,body,info=await asyncio.to_thread(inspect_formula,src,kind)
            if special:body='示例公式。'+body
            yield step('公式测试',**info)
            if status==ERROR and supplied and supplied[1]=='纠错':
                try:
                    fixed=await expression(kind,src)
                    valid,desc,details=await asyncio.to_thread(inspect_formula,fixed,kind)
                    if valid==OK:
                        body+=f'\n\n另行验证的修正公式为 **{fixed}**。'+desc
                        yield step('修正复查',**details)
                    else:body+='\n\n修正公式未通过复查。'
                except Exception:body+='\n\n本次未能完成修正。'
        else:
            check(not s.startswith(('纠错：','纠错:','回放历史脚本')), '请提供要审查的完整表达式或历史查询。')
            analysis=bool(endpoint or re.search(r'统计|数量|多少|几条|几个|总长|平均|最近|埋深差|净距|生成代码|SQL|计算|查询|查一下|分析|距离|最长|最短|最大|最小|有多长|求和|面积|占比|超过|以下|以上|[<>]|^(那|改成|再算|换成|改为)',text,re.I))
            async for item in stream(req,endpoint,analysis):yield item
            return
    except Reject as e:status,body=UNKNOWN,str(e)
    except (asyncio.TimeoutError, httpx.TimeoutException):
        status,body=UNKNOWN,'本轮生成或独立验证超时，未发布未经核实的数字。请稍后重试。'
    except Exception as e:
        yield step('检查中止',类型=type(e).__name__)
        status,body=UNKNOWN,'本次未完成检查，未发布统计结果。请确认模型与数据库连接。'
    yield step('检测结论',状态=status)
    result=f'**{status}**\n\n{body.strip()}'
    yield event('token',content=result)
    yield event('done',content=result)

async def guarded(req:ChatRequest):
    return StreamingResponse(review(req),media_type='text/event-stream',headers={'Cache-Control':'no-store'})
