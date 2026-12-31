import json
import math
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import server as s
from core import clean_question, grade_result, redact

USER={'id':'11111111-1111-4111-8111-111111111111','user_metadata':{'app_role':'student'}}
OTHER='22222222-2222-4222-8222-222222222222'
HEAD={'Authorization':'Bearer test'}
Q={'question':'Original question','options':['A. One','B. Two','C. Three','D. Four'],'answer':'B','explanation':'Explanation','source':'Local test','tags':['Knowledge']}

class ServicesTest(unittest.TestCase):
    def setUp(self):
        self.client=s.app.test_client()
        self.user=patch.object(s,'user_from_token',return_value=USER);self.user.start();self.addCleanup(self.user.stop)
        self.ai=patch.object(s,'API_KEY','test');self.ai.start();self.addCleanup(self.ai.stop)
        self.calls=[]
        def default(path,method='GET',body=None):
            self.calls.append((path,method,body))
            if path=='rpc/consume_api_limit':return True
            if method in ('POST','PATCH'):return [{'id':1,**(body or {})}]
            return []
        self.default=default
        self.admin=patch.object(s,'admin_rest',side_effect=default);self.mock=self.admin.start();self.addCleanup(self.admin.stop)
    def post(self,path,data):return self.client.post(path,json=data,headers=HEAD)
    def test_files_denied(self):
        for path in ('/server.py','/.env','/studyflow.env','/schema.sql','/core.py','/README.md'):
            self.assertEqual(self.client.get(path).status_code,404,path)
        with self.client.get('/') as r:self.assertEqual(r.status_code,200)
        with self.client.get('/app.js') as r:self.assertEqual(r.status_code,200)
    def test_headers(self):
        r=self.client.get('/api/health');self.assertEqual(r.headers['Cache-Control'],'no-store');self.assertNotIn('secret_len',r.json);self.assertEqual(r.headers['X-Content-Type-Options'],'nosniff')
    def test_unauthenticated(self):
        self.assertEqual(self.client.post('/api/jobs',json={}).status_code,401)
    def test_bad_json(self):
        self.assertEqual(self.client.post('/api/jobs',json=[]).status_code,400)
    def test_invalid_number(self):
        self.assertEqual(self.post('/api/practice/answer',{'practice_id':'1&or=(id.gt.0)','index':0,'answer':'A'}).status_code,400)
    def test_question_validator(self):
        for answer in ('','AB','A or B',False):
            with self.assertRaises(ValueError):clean_question({**Q,'answer':answer})
        with self.assertRaises(ValueError):clean_question({**Q,'options':'ABCD'})
        with self.assertRaises(ValueError):clean_question({**Q,'question':'如图所示'})
        clean=clean_question({**Q,'analysis':'private','user_id':'private','id':25})
        self.assertNotIn('analysis',clean);self.assertNotIn('user_id',clean)
    def test_recite_validator(self):
        with self.assertRaises(ValueError):clean_question({'type':'填空','statement':'No blank','answer':'x'},'recite')
    def test_bad_grades(self):
        for score in (True,-1,101,float('nan')):
            with self.assertRaises(ValueError):grade_result({'score':score,'question_results':[{'correct':True}]})
        with self.assertRaises(ValueError):grade_result({'score':50,'question_results':[{'correct':'true'}]})
    def test_parse_fenced_array(self):
        self.assertEqual(s.parse_model_json('```json\n[{"x":1}]\n```'),[{'x':1}]);self.assertEqual(s.parse_model_json('Result [{"x":1}] complete'),[{'x':1}])
    def test_redaction(self):
        for value in ('姓名：Someone','学号:98765','test@example.com','13800138000'):
            self.assertNotEqual(redact(value),value)
    def test_task_detail_no_keys(self):
        def rest(path,method='GET',body=None):
            if path.startswith('task_questions'):return [{'question_id':1,'question_order':1}]
            if path.startswith('question_items'):return [{'id':1,'stem':'Test','answer':'B','analysis':'Private'}]
            return self.default(path,method,body)
        self.mock.side_effect=rest
        with patch.object(s,'supabase_rest',return_value=[{'id':1,'student_id':USER['id'],'teacher_id':OTHER}]):
            r=self.post('/api/teacher-task/detail',{'task_id':1})
        self.assertEqual(r.status_code,200);self.assertNotIn('answer',r.json['questions'][0]);self.assertNotIn('analysis',r.json['questions'][0])
    def test_teacher_cannot_submit_own_student_task(self):
        with patch.object(s,'supabase_rest',return_value=[{'id':1,'student_id':OTHER,'teacher_id':USER['id']}]):
            r=self.post('/api/teacher-task/submit',{'task_id':1,'answers':'A'})
        self.assertEqual(r.status_code,403)
    def test_existing_bank_without_ai(self):
        def rest(path,method='GET',body=None):
            if path.startswith('question_items'):return [{'id':1,'stem':'Bank question','options':Q['options'],'answer':'B','analysis':'Explain','difficulty':3,'source_name':'Real source'}]
            if path=='rpc/create_practice':
                self.assertNotIn('analysis',body['p_questions'][0]);return {'id':1,'questions':[{'question':'Bank question'}]}
            return self.default(path,method,body)
        self.mock.side_effect=rest
        with patch.object(s,'API_KEY',''):
            r=self.post('/api/practice/today',{'subject':'数学','chapter':'3星','count':1,'new_group':True})
        self.assertEqual(r.status_code,200,r.json)
    def test_bank_chapter_filter(self):
        with patch.object(s,'chat',return_value=json.dumps([Q])),patch.object(s,'supabase_rest',return_value=[]):
            r=self.post('/api/practice/today',{'subject':'化学','chapter':'Target chapter','count':1,'new_group':True})
        self.assertEqual(r.status_code,200,r.json)
        query=next(x[0] for x in self.calls if x[0].startswith('question_items'))
        self.assertIn('chapter=eq.Target%20chapter',query)
    def test_exact_recitation_count(self):
        with patch.object(s,'chat',return_value='[]'),patch.object(s,'supabase_rest',return_value=[]):
            r=self.post('/api/practice/today',{'subject':'生物','mode':'recite','chapter':'全随机','count':30})
        self.assertEqual(r.status_code,400)
        self.assertFalse(any(p=='rpc/create_practice' for p,m,b in self.calls))
    def test_essay_material_and_score(self):
        result={'score':45,'max_score':60,'dimensions':{'立意':'点评'},'suggestions':['建议'],'example':'示范','summary':'评价'}
        with patch.object(s,'chat',return_value=json.dumps(result)) as model:
            r=self.post('/api/essay',{'title':'Title','text':'Essay','prompt_text':'Complete material'})
        self.assertEqual(r.status_code,200);self.assertEqual(r.json['score'],45);self.assertIn('Complete material',model.call_args.args[0][0]['content'])
    def test_word_rpc_version(self):
        r=self.post('/api/words/review',{'word_id':1,'rating':'good','version':3})
        self.assertEqual(r.status_code,200)
        args=next(b for p,m,b in self.calls if p=='rpc/review_word');self.assertEqual(args['p_version'],3);self.assertEqual(args['p_user'],USER['id'])
    def test_foreign_restore_denied(self):
        r=self.post('/api/backup/restore',{'backup':{'format':'studyflow-backup','version':2,'user_id':OTHER,'tables':{}}});self.assertEqual(r.status_code,400)
    def test_restore_does_not_write_task_scores(self):
        r=self.post('/api/backup/restore',{'backup':{'format':'studyflow-backup','version':2,'user_id':USER['id'],'tables':{'task_submissions':[{'id':12,'score':100}]}}})
        self.assertEqual(r.status_code,200,r.json);self.assertFalse(any(p=='task_submissions' and m=='POST' for p,m,b in self.calls));self.assertTrue(any(p=='rpc/restore_backup_record' and b['p_kind']=='task_submissions' for p,m,b in self.calls))
    def test_pending_job_owned_filter(self):
        r=self.post('/api/jobs/status',{'job_id':'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'});self.assertEqual(r.status_code,404)
        self.assertTrue(any(('user_id=eq.'+USER['id']) in p for p,m,b in self.calls))
    def test_bad_job_endpoint(self):
        r=self.post('/api/jobs',{'endpoint':'/api/admin/approve-teacher','payload':{}});self.assertEqual(r.status_code,400)
    def test_job_duplicate_reuses_record(self):
        def rest(path,method='GET',body=None):
            if path.startswith('ai_jobs?'):return [{'id':'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa','status':'succeeded','result':{'answer':'Test'},'payload':{'secret':'Private'}}]
            return self.default(path,method,body)
        self.mock.side_effect=rest
        r=self.post('/api/jobs',{'endpoint':'/api/ask-ai','payload':{'question':'Test'},'request_id':'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'});self.assertEqual(r.status_code,202);self.assertNotIn('payload',r.json['job'])
    def test_teacher_save_subject_rejected(self):
        def rest(path,method='GET',body=None):
            if path.startswith('teacher_profiles?'):return [{'subject':'化学','status':'approved'}]
            if path.startswith('profiles?'):return [{'id':USER['id']}]
            return self.default(path,method,body)
        self.mock.side_effect=rest
        r=self.post('/api/teacher/save-question',{'question':{'subject':'物理','stem':'Other subject'}});self.assertEqual(r.status_code,403)
    def test_teacher_save_valid(self):
        def rest(path,method='GET',body=None):
            if path.startswith('teacher_profiles?'):return [{'subject':'化学','status':'approved'}]
            if path.startswith('profiles?'):return [{'id':USER['id']}]
            return self.default(path,method,body)
        self.mock.side_effect=rest
        r=self.post('/api/teacher/save-question',{'question':{'subject':'化学','stem':'Test','options':Q['options'],'answer':'B','analysis':'Explain','difficulty':4}});self.assertEqual(r.status_code,200,r.json)
    def test_daily_does_not_claim_success_after_failure(self):
        with patch.object(s,'chat',return_value=json.dumps([{'english':'one','chinese':'一'},{'english':'two','chinese':'二'}])):
            r=self.post('/api/english/daily',{})
        self.assertEqual(r.status_code,400,r.json);self.assertNotEqual(r.json.get('pushed'),True)

if __name__=='__main__':unittest.main(verbosity=2)
