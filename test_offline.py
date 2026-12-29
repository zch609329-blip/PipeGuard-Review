"""Only imports platform modules. No LLM, port binding or database connection."""
import os,unittest
os.environ['PIPEGUARD_READER_DSN']='postgresql://localhost/test'
os.environ['PG_REVIEW_OFFLINE']='1'
import run
from generated_review import compile_rule,built_in,refine
from probe_worker import rewrite
from correction import Reject
from decimal import Decimal as D

class GuardTests(unittest.TestCase):
    def test_schemas(self):
        import database
        for s in database.SCHEMAS:self.assertEqual(database.choose({s},'auto'),s)
        with self.assertRaises(ValueError):database.choose(set(database.SCHEMAS),'auto')
        with self.assertRaises(ValueError):database.choose(set(),'auto')
    def test_numeric_replay(self):
        from unittest.mock import patch
        with patch.dict(os.environ,{'PG_REVIEW_TYPES':'{"HLLINE":["numeric","numeric","numeric"]}'}):
            q=rewrite('SELECT count(*) FROM public."HLLINE" WHERE id=1',[1,2,3],'HLLINE')
            self.assertIn('::numeric',q)
            self.assertNotIn('public.',q)
    def test_route(self):
        self.assertEqual(run.app.router.routes[0].path,'/api/agent/chat')
    def test_gap(self):
        _,(_,_,fn),rows=built_in(('>',D('0.1')),None)
        self.assertTrue(any(fn({'a':D(str(a)),'b':D(str(b))}) and abs(D(str(a))-D(str(b)))<=D('0.10001') for a,b,_ in rows))
    def test_expression(self):
        _,_,fn=compile_rule('(a+b)/2 > 1.2 and l>20')
        self.assertTrue(fn(dict(a=D('1.2'),b=D('1.4'),l=21)))
        self.assertFalse(fn(dict(a=D('1.2'),b=D('1.4'),l=20)))
    def test_invalid(self):
        with self.assertRaises(Reject):compile_rule('a.__class__')
    def test_refine(self):
        _,_,fn=compile_rule('b-a>0.1')
        rows=refine([[1,1,12],[1,2,12]],fn)
        self.assertTrue(any(D('0.1')<D(str(b))-D(str(a))<D('0.100001') for a,b,_ in rows))
    def test_replay(self):
        q=rewrite('SELECT count(*) FROM "GeoData"."HLLINE" WHERE id=1',[1,2,3],'HLLINE')
        self.assertNotIn('GeoData',q)
if __name__=='__main__':unittest.main()
