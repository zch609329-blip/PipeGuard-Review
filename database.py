"""Read-only runtime configuration. Discover a schema before importing review tools."""
import os,json,psycopg
from psycopg.conninfo import make_conninfo
SCHEMAS=('public','GeoData')
FIELDS=('起点埋深','终点埋深','管线长度')
TYPES=('numeric','double precision','real')
SCHEMA='GeoData'
PROFILE={}

def dsn():
    return make_conninfo(os.environ['PIPEGUARD_READER_DSN'],connect_timeout=7,
        options='-c default_transaction_read_only=on -c statement_timeout=25000')

def choose(available,requested):
    if requested not in ('auto',*SCHEMAS):raise ValueError('PIPEGUARD_SCHEMA 只支持 auto、public、GeoData')
    if not available:raise ValueError('未找到可读取的 HLLINE，检查数据库和 SELECT 权限。')
    if requested=='auto':
        if len(available)!=1:raise ValueError('有多个 HLLINE，请在 .env 指定 PIPEGUARD_SCHEMA=public 或 GeoData。')
        return next(iter(available))
    if requested not in available:raise ValueError('指定的 schema 没有可读取的 HLLINE。')
    return requested

def discover(requested='auto'):
    global SCHEMA,PROFILE
    with psycopg.connect(dsn()) as conn:
        conn.execute('SET TRANSACTION READ ONLY')
        rows=conn.execute("""SELECT table_schema,table_name,column_name,data_type
          FROM information_schema.columns WHERE table_schema IN ('public','GeoData')
          AND table_name IN ('HLLINE','WSLINE','YSLINE')
          AND has_table_privilege(format('%I.%I',table_schema,table_name),'SELECT')""").fetchall()
        tables={}
        for schema,layer,field,kind in rows:
            tables.setdefault(schema,{}).setdefault(layer,{})[field]=kind
        SCHEMA=choose({s for s,t in tables.items() if 'HLLINE' in t},requested)
        PROFILE={}
        for layer,cols in tables[SCHEMA].items():
            if not {'id','geom',*FIELDS}<=cols.keys() or any(cols[k] not in TYPES for k in FIELDS):
                if layer=='HLLINE':raise ValueError('HLLINE 需要 id、geom、数值型起点埋深、终点埋深及管线长度。')
                continue
            geom=conn.execute(psycopg.sql.SQL('SELECT GeometryType(geom),ST_SRID(geom) FROM {} WHERE geom IS NOT NULL LIMIT 1').format(psycopg.sql.Identifier(SCHEMA,layer))).fetchone()
            if not geom or geom[0] not in ('LINESTRING','MULTILINESTRING'):
                if layer=='HLLINE':raise ValueError('HLLINE 不含可用的线几何。')
                continue
            PROFILE[layer]={'types':[cols[k] for k in FIELDS],'geometry':geom[0],'srid':geom[1]}
    os.environ['PG_REVIEW_SCHEMA']=SCHEMA
    os.environ['PG_REVIEW_TYPES']=json.dumps({k:v['types'] for k,v in PROFILE.items()})
    print('PipeGuard:',SCHEMA,PROFILE,flush=True)
    return SCHEMA

def prompt():
    return ('本轮仅使用 '+SCHEMA+' 模式，可用管线表 '+', '.join(PROFILE)+
        '。按原大小写给表和模式名加双引号。管线长度及埋深单位为米。起点埋深、终点埋深、管线长度及几何类型 '+
        json.dumps(PROFILE,ensure_ascii=False)+'。单段多线提取端点用 ST_GeometryN(geom,1)，不要忽略真正的多段。')
