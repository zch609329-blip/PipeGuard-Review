"""No LLM requests or database writes. Compares the two execution paths on the selected database."""
import run,database
from app.db.connection import init_pool,close_pool
from audit_scripts import gap_audit,depth_gap,other,threshold
from endpoint_review import run_check
from generated_review import replay
from script_worker import run as execute
from detector import OK
init_pool()
try:
    table='"'+database.SCHEMA+'"."HLLINE"'
    def count(condition):
        sql=f'SELECT COUNT(*) FROM {table} WHERE '+condition
        code='import db_helper\nresult=db_helper.query_one('+repr(sql)+')[0]'
        return execute(code,database.dsn())['result'],code
    v,src=count('abs("起点埋深"::text::numeric-"终点埋深"::text::numeric)>0.1')
    q='HLLINE 里，起点和终点埋深相差超过 10 厘米的管线有多少条？'
    assert gap_audit(depth_gap(q),v,src)[0]==OK
    assert replay(src,'HLLINE',[[1,1.1,1],[1,1.100001,1]])==[0,1]
    print('absolute gap:',v)
    q='HLLINE里，起点埋深在1.5米以上的管线有多少条？'
    v,_=count('"起点埋深">=1.5')
    assert other(threshold(q)[0],q,v)[0]==OK
    print('start depth:',v)
    from correction import Reject
    try:print('endpoints:',run_check(('all',0,0),'')[2]['复算结果'])
    except Reject as exc:print('端点检查不适用:',exc)
    print('Database checks passed.')
finally:close_pool()
