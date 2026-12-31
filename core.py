"""Validated application services. Database writes use owner-scoped RPCs."""
import copy
import hashlib
import json
import logging
import math
import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from flask import request, jsonify, g
from werkzeug.exceptions import HTTPException

TZ = timezone(timedelta(hours=8))
SUBJECTS = ('语文', '数学', '英语', '物理', '化学', '生物')
QUESTION_PUBLIC = 'id,paper_id,subject,grade,chapter,question_type,stem,options,source_type,source_name,source_detail,created_by,created_at,difficulty,tags,review_status,is_adapted,question_number,question_image'
HEAVY = {'/api/essay', '/api/ocr', '/api/assignment/solve', '/api/assignment/grade', '/api/practice/today', '/api/teacher-task/submit', '/api/teacher/parse-image', '/api/error/variant', '/api/ask-ai', '/api/vocab/parse-image', '/api/english/daily'}
log = logging.getLogger('studyflow')


def day():
    return datetime.now(TZ).date().isoformat()


def text(value, maximum=50000):
    if not isinstance(value, str) or len(value) > maximum:
        raise ValueError('文字格式不正确或长度超过限制')
    return value.strip()


def number(value, lower=1, upper=10**15):
    if isinstance(value, bool):
        raise ValueError('编号不正确')
    try:
        n = int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('编号或数量格式不正确') from exc
    if str(n) != str(value) or not lower <= n <= upper:
        raise ValueError('编号或数量超出范围')
    return n


def rid(data):
    return str(uuid.UUID(str(data.get('request_id') or uuid.uuid4())))


def tags(value):
    return [str(x)[:100] for x in value[:20] if isinstance(x, str)] if isinstance(value, list) else []


def clean_question(item, mode='quiz'):
    if not isinstance(item, dict):
        raise ValueError('题目格式不正确')
    q = copy.deepcopy(item)
    q['tags'] = tags(q.get('tags'))
    q['source'] = text(q.get('source') or 'AI生成（仿高考风格，未经人工复核）', 1000)
    if mode == 'recite':
        q['statement'] = text(q.get('statement'), 10000)
        q['answer'] = text(q.get('answer'), 1000)
        if q.get('type') not in ('判断', '填空') or not q['statement'] or not q['answer']:
            raise ValueError('背诵题型、题干或答案不完整')
        if q['type'] == '判断' and q['answer'] not in ('对', '错'):
            raise ValueError('判断题答案不正确')
        if q['type'] == '填空' and '___' not in q['statement']:
            raise ValueError('填空题缺少空位')
    else:
        q['question'] = text(q.get('question') or q.get('stem'), 20000)
        opts = q.get('options')
        answer = text(q.get('answer'), 20).upper()
        if not q['question'] or not isinstance(opts, list) or len(opts) != 4 or not all(isinstance(x, str) and x.strip() for x in opts) or len(set(opts)) != 4 or answer not in ('A', 'B', 'C', 'D'):
            raise ValueError('选择题必须有四个不同选项和一个合法答案')
        q['answer'] = answer
        if re.search('如图|见图|下图|图示', q['question']) and not q.get('original_image'):
            raise ValueError('题目依赖缺失配图')
    q['explanation'] = text(q.get('explanation') or q.get('analysis') or '', 20000)
    allowed = {'type','topic','statement','question','category','options','answer','explanation','tags','source','bank_id','original_image','difficulty'}
    return {k:v for k,v in q.items() if k in allowed}


def grade_result(value, key='question_results'):
    if not isinstance(value, dict) or not isinstance(value.get(key), list) or not value[key]:
        raise ValueError('AI批改格式异常，请重试，原答案已保留')
    score = value.get('score')
    if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 100:
        raise ValueError('AI得分格式异常')
    if any(not isinstance(x, dict) or type(x.get('correct')) is not bool for x in value[key]):
        raise ValueError('AI逐题判断格式异常')
    return value


def redact(value):
    s = str(value)
    s = re.sub(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', '[邮箱已移除]', s)
    s = re.sub(r'(?<!\d)1[3-9]\d{9}(?!\d)', '[电话已移除]', s)
    s = re.sub(r'(姓名|学号|班级|学校|学生|联系方式)\s*[：:]\s*[^\s，。；\n]+', r'\1：[已移除]', s)
    return s


def install(s):
    app = s.app
    executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='studyflow')
    running = set()
    lock = threading.Lock()

    def rpc(name, body):
        return s.admin_rest('rpc/' + name, 'POST', body)

    def owned(table, identity, user):
        rows = s.admin_rest(f'{table}?id=eq.{number(identity)}&user_id=eq.{user["id"]}&select=*') or []
        if not rows:
            raise ValueError('找不到当前账号的记录')
        return rows[0]

    def me():
        user, err = s.require_user()
        if err:
            return None, err
        return user, None

    def teacher(user):
        rows = s.admin_rest(f'teacher_profiles?id=eq.{user["id"]}&status=eq.approved&select=*') or []
        roles = s.admin_rest(f'profiles?id=eq.{user["id"]}&role=eq.teacher&select=id') or []
        if not rows or not roles:
            raise PermissionError('需要已审批的教师账号')
        return rows[0]

    def save_error(user, subject, item, event, source_key):
        result = rpc('record_learning_error', {'p_user': user['id'], 'p_event': event, 'p_source_key': source_key,
            'p_subject': subject.replace('背诵', ''), 'p_title': str(item.get('title') or item.get('question') or item.get('statement') or '错题')[:200],
            'p_content': str(item.get('content') or item.get('question') or item.get('statement') or ''),
            'p_analysis': str(item.get('analysis') or item.get('explanation') or ''), 'p_tags': tags(item.get('tags')), 'p_source': str(item.get('source') or '')})
        # Publication is durable and does not repeat model calls during grading.
        payload = {k: redact(v) if isinstance(v, str) else v for k, v in item.items() if k in ('question', 'statement', 'content', 'title', 'options', 'answer', 'explanation', 'analysis', 'source', 'tags', 'chapter')}
        payload['subject'] = subject.replace('背诵', '')
        payload['options'] = [redact(v) for v in payload.get('options', [])]
        try:
            existing = s.admin_rest('publication_queue?user_id=eq.' + user['id'] + '&event_key=eq.' + quote(event, safe='') + '&select=id')
            if not existing:
                s.admin_rest('publication_queue', 'POST', {'user_id': user['id'], 'event_key': event, 'payload': payload})
        except Exception:
            log.exception('publication queue write failed')
            raise
        return result

    def bundle(user, task_id, include_keys=False):
        rows = s.supabase_rest(s.bearer_token(), f'teacher_tasks?id=eq.{number(task_id)}&select=*') or []
        if not rows:
            raise ValueError('找不到任务')
        task = rows[0]
        if task['student_id'] != user['id'] and task['teacher_id'] != user['id']:
            raise PermissionError('没有此任务权限')
        links = s.admin_rest(f'task_questions?task_id=eq.{task["id"]}&select=*&order=question_order') or []
        ids = [str(number(x['question_id'])) for x in links]
        qs = s.admin_rest('question_items?id=in.(' + ','.join(ids) + ')&select=*') if ids else []
        qs = qs or []
        order = {x: i for i, x in enumerate(ids)}
        qs.sort(key=lambda x: order.get(str(x['id']), 0))
        if not include_keys:
            qs = [{k: v for k, v in q.items() if k not in ('answer', 'analysis','original_image')} for q in qs]
        subs = s.admin_rest(f'task_submissions?task_id=eq.{task["id"]}&student_id=eq.{task["student_id"]}&select=*&order=submitted_at.desc&limit=10') or []
        return {'task': task, 'questions': qs, 'submissions': subs}

    def route(path, methods=('POST',)):
        def decorator(fn):
            # Replace historical handlers while keeping URLs stable.
            for rule in list(app.url_map.iter_rules()):
                if rule.rule == path:
                    app.view_functions[rule.endpoint] = fn
                    return fn
            app.add_url_rule(path, fn.__name__, fn, methods=list(methods))
            return fn
        return decorator

    @app.errorhandler(ValueError)
    def invalid(exc):
        return jsonify(error=str(exc)), 400

    @app.errorhandler(PermissionError)
    def denied(exc):
        return jsonify(error=str(exc)), 403

    @app.errorhandler(TypeError)
    def invalid_type(exc):
        return jsonify(error='提交的数据类型不正确'),400

    @app.errorhandler(Exception)
    def unexpected(exc):
        if isinstance(exc, HTTPException):
            return jsonify(error='请求未完成', status=exc.code), exc.code
        ref = str(uuid.uuid4())[:8]
        log.exception('request failed %s', ref)
        return jsonify(error='服务暂时未完成，请重试', reference=ref), 502

    @app.after_request
    def headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self' " + (s.SUPABASE_URL or 'https://dxacyrcgwzooaowodqyb.supabase.co') + "; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
        if request.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        else:
            response.headers['Cache-Control'] = 'no-cache'
        return response

    @app.before_request
    def validate_request():
        if request.path.startswith('/api/') and request.method == 'POST':
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                return jsonify(error='请提交 JSON 对象'), 400
            for k, v in data.items():
                if isinstance(v, str) and len(v) > (12*1024*1024 if k in ('image', 'original_image') else 150000):
                    return jsonify(error='上传内容超过大小限制'), 413
            if request.path.startswith('/api/admin/'):
                allowed = rpc('consume_api_limit', {'p_bucket': 'admin:' + str(request.remote_addr), 'p_max': 15, 'p_seconds': 300})
                if not allowed:
                    return jsonify(error='管理员尝试过于频繁，请稍后再试'), 429

    @route('/api/ready',methods=('GET',))
    def ready():
        try:
            rows=s.admin_rest('schema_versions?version=eq.2026.12.31.2&select=version') or []
            configured=bool(s.SUPABASE_URL and s.SUPABASE_SECRET_KEY and s.SUPABASE_PUBLISHABLE_KEY and rows)
            return jsonify(ready=configured,version='2026.12.31.2'),200 if configured else 503
        except Exception:
            return jsonify(ready=False,version='2026.12.31.2'),503

    @route('/api/teacher-task/detail')
    def task_detail():
        user, err = me()
        if err: return err
        return jsonify(bundle(user, request.json.get('task_id')))

    @route('/api/teacher/save-question')
    def save_question():
        user,err=me()
        if err:return err
        t=teacher(user);d=request.json;source=d.get('question')
        if not isinstance(source,dict) or source.get('subject')!=t['subject']:raise PermissionError('只能维护任教学科题目')
        stem=text(source.get('stem'),20000)
        if not stem:raise ValueError('题干不能为空')
        options=source.get('options') or []
        if not isinstance(options,list) or any(not isinstance(v,str) for v in options):raise ValueError('选项格式不正确')
        if options and (len(options)!=4 or len(set(options))!=4):raise ValueError('选择题需要四个不同选项')
        answer=text(source.get('answer') or '',10000)
        if options and answer and answer not in ('A','B','C','D'):raise ValueError('选择题答案应为单个选项字母')
        paper_id=source.get('paper_id')
        if paper_id:
            p=s.admin_rest(f'papers?id=eq.{number(paper_id)}&subject=eq.{quote(t["subject"])}&select=id') or []
            if not p:raise PermissionError('试卷不属于任教学科')
        body={k:v for k,v in source.items() if k in ('paper_id','grade','chapter','question_type','source_type','source_name','source_detail','question_number','original_image','question_image')}
        body.update(subject=t['subject'],stem=stem,options=options,answer=answer,analysis=text(source.get('analysis') or '',30000),difficulty=number(source.get('difficulty') or 3,1,5),tags=tags(source.get('tags')),created_by=user['id'],review_status='approved')
        rows=s.admin_rest('question_items','POST',body)
        return jsonify(question=rows[0])


    @route('/api/teacher/questions')
    def teacher_questions():
        user, err = me()
        if err: return err
        t = teacher(user)
        result, offset = [], 0
        while True:
            part = s.admin_rest('question_items?subject=eq.' + quote(t['subject']) + '&select=*&order=created_at.desc&limit=250&offset=' + str(offset)) or []
            result += part
            if len(part) < 250: break
            offset += 250
        return jsonify(questions=result)

    @route('/api/teacher/parse-image')
    def parse_image():
        user, err = me()
        if err: return err
        t = teacher(user)
        data = request.json
        if data.get('subject') != t['subject']: raise PermissionError('只能解析任教学科')
        image = text(data.get('image'), 12*1024*1024)
        if not image.startswith(('data:image/png;', 'data:image/jpeg;', 'data:image/webp;')): raise ValueError('请上传 PNG、JPG 或 WebP 图片')
        parsed = s.parse_model_json(s.zhipu_parse_questions(image, t['subject']))
        if not isinstance(parsed, list) or not parsed: raise ValueError('没有识别到题目')
        for q in parsed:
            if not isinstance(q, dict) or not q.get('stem'): raise ValueError('题目不完整，请重新识别')
            q['subject'] = t['subject']
            q['difficulty'] = q.get('difficulty') if q.get('difficulty') in range(1,6) else 3
        return jsonify(questions=parsed)

    @route('/api/teacher-task/submit')
    def task_submit():
        user, err = me()
        if err: return err
        data = request.json
        b = bundle(user, data.get('task_id'), True)
        if b['task']['student_id'] != user['id']: raise PermissionError('此任务未分配给您')
        answers = text(data.get('answers'))
        if not answers or not b['questions']: raise ValueError('答案或任务题目为空')
        key = rid(data)
        existing = s.admin_rest(f'task_submissions?student_id=eq.{user["id"]}&request_id=eq.{key}&select=*') or []
        if existing:
            row = existing[0]
            result=row['ai_result']
        else:
            result=None
        if result is None:
            prompt = '逐题批改高中作业。独立核验参考答案，不确定时标注需要教师复核。只输出JSON，score为0到100，summary为评价，items包含每道题的question_id、correct布尔值、correct_answer、analysis、knowledge_points数组。题目\n' + json.dumps(b['questions'], ensure_ascii=False) + '\n学生答案\n' + answers
            result = grade_result(s.parse_model_json(s.chat([{'role':'user','content':prompt}], 0.1)), 'items')
            ids = {str(x['id']) for x in b['questions']}
            if {str(x.get('question_id')) for x in result['items']} != ids or len(result['items']) != len(ids): raise ValueError('AI未完整批改所有题目')
            row = rpc('save_task_grade', {'p_user':user['id'],'p_task':b['task']['id'],'p_answers':answers,'p_result':result,'p_request':key,'p_model':s.MODEL})
        warnings=[]
        for it in result['items']:
            if not it['correct']:
                q = next(x for x in b['questions'] if str(x['id']) == str(it['question_id']))
                item = {**q,'question':q['stem'],'analysis':it.get('analysis',''),'source':q.get('source_name','')}
                try: save_error(user,b['task']['subject'],item,f'task:{row["id"]}:{q["id"]}',f'question:{q["id"]}')
                except Exception: warnings.append('部分错题保存失败，可重新提交补写')
        return jsonify(submission=row,result=result,warnings=warnings)

    @route('/api/practice/today')
    def practice():
        user, err = me()
        if err: return err
        d=request.json; subject=text(d.get('subject') or '化学',10); mode=d.get('mode','quiz'); chapter=text(d.get('chapter') or '全随机',300)
        if subject not in ('化学','生物','数学','物理') or mode not in ('quiz','recite') or (mode=='recite' and subject!='生物'): raise ValueError('练习学科或模式不正确')
        count=number(d.get('count',20 if mode=='recite' else 5),20 if mode=='recite' else 1,30 if mode=='recite' else 15)
        if subject in ('数学','物理'): count=1
        store=subject+'背诵' if mode=='recite' else subject
        rows=s.admin_rest(f'practice_daily?user_id=eq.{user["id"]}&subject=eq.{quote(store)}&practice_date=eq.{day()}&order=created_at.desc&select=*&limit=50') or []
        key=rid(d)
        for r in rows:
            if r.get('request_id')==key or (not d.get('new_group') and r.get('chapter')==chapter and len(r.get('questions',[]))==count): return jsonify(practice=r)
        bank=[]
        if mode=='quiz':
            query='question_items?subject=eq.'+quote(subject)+'&review_status=eq.approved&select=*&limit=1000&order=id'
            if subject in ('数学','物理'):
                difficulty=number(str(chapter).replace('星',''),1,5);query+='&difficulty=eq.'+str(difficulty)
            elif chapter!='全随机': query+='&chapter=eq.'+quote(chapter)
            candidates=s.admin_rest(query) or []
            seen={x.get('bank_id') for r in rows for x in r.get('questions',[])}
            candidates.sort(key=lambda q:q['id'] in seen)
            for q in candidates:
                try:
                    item=clean_question({**q,'original_image':q.get('question_image'),'question':q['stem'],'explanation':q.get('analysis',''),'source':q.get('source_name') or '题库'})
                    item['bank_id']=q['id'];bank.append(item)
                except ValueError: continue
                if len(bank)>=count: break
        cleaned=bank
        if len(cleaned)<count:
            if not s.API_KEY: raise ValueError('题库中暂无足够题目，且服务器尚未配置AI')
            weak=s.supabase_rest(s.bearer_token(),'errors?subject=eq.'+quote(subject)+'&mastered=eq.false&select=tags,next_review&order=next_review&limit=20') or []
            topics=tags([t for x in weak for t in x.get('tags',[])])
            schema=({'type':'判断或填空','topic':'知识点','statement':'判断陈述或带___的一空填空','answer':'对、错或答案同义词用/分隔','explanation':'解析','tags':['知识点'],'source':'AI生成'} if mode=='recite' else {'question':'纯文字完整题干','options':['A. 内容','B. 内容','C. 内容','D. 内容'],'answer':'A','explanation':'独立核验后的详细解析','tags':['知识点'],'source':'AI生成'})
            missing=count-len(cleaned)
            prompt=f'你是高中{subject}教师。严格限定范围为{chapter}，生成{missing}道高考风格题。个人薄弱点参考{topics}，范围不符时不要使用。只输出JSON数组，每项结构{json.dumps(schema,ensure_ascii=False)}。单选只有一个正确答案，填空每题只有一个空，判断与填空数量接近。不要依赖缺失图形，不伪造真题出处。避免以下已使用题目'+json.dumps([q.get('question') for q in cleaned],ensure_ascii=False)
            raw=s.parse_model_json(s.chat([{'role':'user','content':prompt}],0.35))
            if isinstance(raw,dict): raw=raw.get('questions')
            if not isinstance(raw,list): raise ValueError('AI出题格式异常，请重试')
            for q in raw:
                if isinstance(q,dict): q['source']='AI生成（仿高考风格，未经人工复核）'
                cleaned.append(clean_question(q,mode))
        if len(cleaned)!=count or len({q.get('question') or q.get('statement') for q in cleaned})!=count: raise ValueError('AI未生成足够且不重复的题目，请重试')
        result=rpc('create_practice',{'p_user':user['id'],'p_subject':store,'p_chapter':chapter,'p_questions':cleaned,'p_request':key})
        return jsonify(practice=result)

    @route('/api/practice/answer')
    def practice_answer():
        user,err=me()
        if err:return err
        d=request.json; identity=number(d.get('practice_id'));index=number(d.get('index'),0,100);answer=text(d.get('answer'),1000)
        before=owned('practice_daily',identity,user)
        if not answer:raise ValueError('请填写答案')
        if index>=len(before['questions']):raise ValueError('题号不正确')
        mode='recite' if before['subject'].endswith('背诵') else 'quiz'
        if mode=='quiz' and answer not in ('A','B','C','D'):raise ValueError('选项不正确')
        row=rpc('save_practice_answer',{'p_user':user['id'],'p_id':identity,'p_index':index,'p_answer':answer})
        warning=[]
        if row.get('feedback',{}).get(str(index),{}).get('correct') is False:
            q=row['questions'][index]
            try: save_error(user,row['subject'],q,f'practice:{identity}:{index}', 'question:'+str(q['bank_id']) if q.get('bank_id') else 'stem:'+hashlib.sha256((row['subject']+(q.get('question') or q.get('statement'))).encode()).hexdigest())
            except Exception:warning.append('答案已保存，错题归集暂未完成，可再次提交此题补写')
        return jsonify(practice=row,warnings=warning)

    @route('/api/essay')
    def essay():
        user,err=me()
        if err:return err
        d=request.json;body=text(d.get('text'));material=text(d.get('prompt_text') or '',20000)
        if not body:raise ValueError('作文不能为空')
        if d.get('prompt_id'):
            rows=s.supabase_rest(s.bearer_token(),f'essay_prompts?id=eq.{number(d["prompt_id"])}&select=prompt') or []
            if rows: material=rows[0]['prompt']
        prompt='批改高中议论文。满分60。依据完整材料判断切题情况，材料缺失时明确说明不确定。只输出JSON，score数值0到60，max_score=60，dimensions为立意、结构、论据、语言点评对象，suggestions为修改建议数组，example为修改示范，summary为总体评价。题目'+text(d.get('title') or '',500)+'\n材料\n'+material+'\n正文\n'+body
        result=s.parse_model_json(s.chat([{'role':'user','content':prompt}],0.2))
        if not isinstance(result,dict) or type(result.get('score')) not in (float,int) or not math.isfinite(result['score']) or not 0<=result['score']<=60 or not isinstance(result.get('dimensions'),dict) or not isinstance(result.get('suggestions'),list):raise ValueError('AI作文批改格式异常，请重试')
        output=f'总分 {result["score"]} / 60\n'+str(result.get('summary',''))+'\n'+ '\n'.join(str(k)+' '+str(v) for k,v in result['dimensions'].items())+'\n修改建议\n'+'\n'.join(map(str,result['suggestions']))+'\n修改示范\n'+str(result.get('example',''))
        return jsonify(result=output,score=result['score'],rubric=result,prompt_text=material,model_version=s.MODEL)

    @route('/api/assignment/solve')
    def assignment_solve():
        user,err=me()
        if err:return err
        d=request.json;key=rid(d);q=text(d.get('question_text'));subject=text(d.get('subject') or '',10)
        if not q or subject not in SUBJECTS:raise ValueError('题目或学科不正确')
        rows=s.admin_rest(f'assignments?user_id=eq.{user["id"]}&request_id=eq.{key}&select=*') or []
        row=rows[0] if rows else s.admin_rest('assignments','POST',{'user_id':user['id'],'subject':subject,'title':text(d.get('title') or '未命名作业',500),'kind':text(d.get('kind') or '家庭作业',50),'question_text':q,'original_image':d.get('original_image'),'request_id':key,'status':'recognized'})[0]
        if not row.get('ai_solution'):
            solution=s.chat([{'role':'user','content':f'独立解答高中{subject}题目，逐题给出答案、步骤和依据。条件或配图缺失时明确指出，不补造条件。\n'+q}],0.2)
            row=s.admin_rest(f'assignments?id=eq.{row["id"]}&user_id=eq.{user["id"]}','PATCH',{'ai_solution':solution,'status':'solved','model_version':s.MODEL,'updated_at':datetime.now(timezone.utc).isoformat()})[0]
        return jsonify(assignment=row,solution=row['ai_solution'])

    @route('/api/assignment/grade')
    def assignment_grade():
        user,err=me()
        if err:return err
        d=request.json;row=owned('assignments',d.get('assignment_id'),user);answers=text(d.get('user_answers'));key=rid(d)
        if not answers:raise ValueError('请填写答案')
        if row.get('user_answers')==answers and row.get('grading_result'):
            result=json.loads(row['grading_result'])
        else:
            # Persist draft before expensive generation, without exposing grade write access to the client.
            s.admin_rest(f'assignments?id=eq.{row["id"]}&user_id=eq.{user["id"]}','PATCH',{'draft_answers':answers})
            prompt='批改高中作业，独立核验AI参考解答，条件缺失时标注需要教师复核。只输出JSON。summary评价，score数值0到100，question_results包含每道题的number、correct布尔值、student_answer、correct_answer、analysis、knowledge_points数组。wrong_items为所有错题的number、title、content、analysis、tags数组。空白不得判对。\n题目\n'+row['question_text']+'\n参考解答\n'+str(row.get('ai_solution',''))+'\n学生答案\n'+answers
            result=grade_result(s.parse_model_json(s.chat([{'role':'user','content':prompt}],0.1)))
            numbers=[str(q.get('number','')) for q in result['question_results']]
            if not all(numbers) or len(set(numbers))!=len(numbers):raise ValueError('AI题号缺失或重复，请重试')
            result['wrong_items']=[{'number':str(q.get('number','?')),'title':'作业错题','content':row['question_text'],'analysis':q.get('analysis',''),'tags':tags(q.get('knowledge_points'))} for q in result['question_results'] if not q['correct']]
            row=s.admin_rest(f'assignments?id=eq.{row["id"]}&user_id=eq.{user["id"]}','PATCH',{'user_answers':answers,'draft_answers':answers,'grading_result':json.dumps(result,ensure_ascii=False),'status':'graded','grade_version':row.get('grade_version',0)+1,'model_version':s.MODEL,'updated_at':datetime.now(timezone.utc).isoformat()})[0]
        saved=0;warnings=[]
        for it in result.get('wrong_items',[]):
            event=f'assignment:{row["id"]}:{row.get("grade_version",1)}:{it["number"]}'
            try:save_error(user,row['subject'],it,event,f'assignment:{row["id"]}:{it["number"]}');saved+=1
            except Exception:warnings.append('部分错题尚未归集，重新提交相同答案可补写')
        return jsonify(assignment=row,result=result,saved_errors=saved,warnings=warnings)

    @route('/api/english/daily')
    def english_daily():
        user,err=me()
        if err:return err
        existing=s.admin_rest(f'english_expressions?user_id=eq.{user["id"]}&push_date=eq.{day()}&select=*') or []
        if len(existing)>=2:return jsonify(items=existing,pushed=False)
        raw=s.parse_model_json(s.chat([{'role':'user','content':'生成2条高中英语作文高频表达，一条短语一条句型，含中文和用法。只输出JSON数组，每项kind、english、chinese、note。不伪称来自具体真题。'}],0.5))
        if not isinstance(raw,list) or len(raw)<2:raise ValueError('每日表达格式异常')
        slots={x.get('slot') for x in existing}
        for i,it in enumerate(raw[:2]):
            if i in slots:continue
            body={'user_id':user['id'],'push_date':day(),'slot':i,'source':'每日推送','kind':text(it.get('kind') or '短语',20),'english':text(it.get('english'),2000),'chinese':text(it.get('chinese'),2000),'note':text(it.get('note') or '',3000)}
            if not body['english']:raise ValueError('每日表达为空')
            try:s.admin_rest('english_expressions','POST',body)
            except Exception:
                same=s.admin_rest(f'english_expressions?user_id=eq.{user["id"]}&push_date=eq.{day()}&slot=eq.{i}&select=id')
                if not same:raise
        rows=s.admin_rest(f'english_expressions?user_id=eq.{user["id"]}&push_date=eq.{day()}&select=*') or []
        if len(rows)<2:raise ValueError('每日表达未完整保存，请重试')
        return jsonify(items=rows,pushed=True)

    def execute_job(identity,user,token):
        try:
            row=rpc('claim_job',{'p_id':identity})
            if not row:return
            if row.get('attempts',0)>3:
                s.admin_rest('ai_jobs?id=eq.'+identity,'PATCH',{'status':'failed','http_status':503,'result':{'error':'任务多次中断，请重试'},'payload':{}})
                return
            with app.test_request_context(row['endpoint'],method='POST',json={**row['payload'],'request_id':row['request_id']},headers={'Authorization':'Bearer '+token}):
                g.job_user=user
                try:response=app.make_response(app.full_dispatch_request())
                except Exception as exc:response=app.make_response(unexpected(exc))
                result=response.get_json(silent=True) or {'error':'服务返回格式不正确'}
                s.admin_rest('ai_jobs?id=eq.'+identity+'&status=eq.running','PATCH',{'status':'succeeded' if response.status_code<400 else 'failed','result':result,'http_status':response.status_code,'updated_at':datetime.now(timezone.utc).isoformat(),'lease_until':None,'payload':{}})
        except Exception:
            log.exception('background job failed %s',identity)
        finally:
            with lock:running.discard(identity)

    def launch(row,user,token):
        with lock:
            if row['id'] in running:return
            running.add(row['id'])
        executor.submit(execute_job,row['id'],user,token)

    @route('/api/jobs')
    def submit_job():
        user,err=me()
        if err:return err
        d=request.json;endpoint=d.get('endpoint');payload=d.get('payload');key=rid(d)
        if endpoint not in HEAVY or not isinstance(payload,dict):raise ValueError('任务类型不正确')
        rows=s.admin_rest(f'ai_jobs?user_id=eq.{user["id"]}&request_id=eq.{key}&select=*') or []
        if rows:return jsonify(job={k:v for k,v in rows[0].items() if k!='payload'}),202
        if not rpc('consume_api_limit',{'p_bucket':'ai:'+user['id']+':'+day(),'p_max':int(os.environ.get('AI_DAILY_LIMIT','100')),'p_seconds':86400}):return jsonify(error='今日AI调用已达上限，请明日再试'),429
        active=s.admin_rest(f'ai_jobs?user_id=eq.{user["id"]}&status=in.(queued,running)&select=id&limit=3') or []
        if len(active)>=int(os.environ.get('AI_MAX_ACTIVE','2')):return jsonify(error='已有两个任务处理中，请稍后重试'),429
        row=s.admin_rest('ai_jobs','POST',{'user_id':user['id'],'endpoint':endpoint,'payload':payload,'request_id':key})[0]
        launch(row,user,s.bearer_token())
        return jsonify(job={k:v for k,v in row.items() if k!='payload'}),202

    @route('/api/jobs/status')
    def job_status():
        user,err=me()
        if err:return err
        identity=str(uuid.UUID(str(request.json.get('job_id'))))
        rows=s.admin_rest(f'ai_jobs?id=eq.{identity}&user_id=eq.{user["id"]}&select=*') or []
        if not rows:return jsonify(error='任务不存在'),404
        row=rows[0]
        if row['status']=='queued' or (row['status']=='running' and row.get('lease_until') and datetime.fromisoformat(row['lease_until'])<datetime.now(timezone.utc)):
            launch(row,user,s.bearer_token())
        return jsonify(job={k:v for k,v in row.items() if k!='payload'})

    @route('/api/jobs/cancel')
    def job_cancel():
        user,err=me()
        if err:return err
        identity=str(uuid.UUID(str(request.json.get('job_id'))))
        rows=s.admin_rest(f'ai_jobs?id=eq.{identity}&user_id=eq.{user["id"]}&status=eq.queued','PATCH',{'status':'cancelled'})
        return jsonify(cancelled=bool(rows),message='已开始的模型调用将继续完成并保留结果')

    # Keep direct URLs functional for clients but enforce quotas on every expensive call.
    @app.before_request
    def direct_quota():
        if request.path in HEAVY and not getattr(g,'job_user',None):
            user,err=me()
            if err:return err
            if not rpc('consume_api_limit',{'p_bucket':'ai:'+user['id']+':'+day(),'p_max':int(os.environ.get('AI_DAILY_LIMIT','100')),'p_seconds':86400}):return jsonify(error='今日调用次数已达上限'),429

    @route('/api/words/review')
    def word_review():
        user,err=me()
        if err:return err
        d=request.json
        if d.get('rating') not in ('again','hard','good'):raise ValueError('反馈不正确')
        result=rpc('review_word',{'p_user':user['id'],'p_id':number(d.get('word_id')),'p_rating':d['rating'],'p_version':number(d.get('version',0),0,10**9)})
        return jsonify(word=result)

    @route('/api/papers/questions')
    def paper_questions():
        user,err=me()
        if err:return err
        rows=s.supabase_rest(s.bearer_token(),f'question_items?paper_id=eq.{number(request.json.get("paper_id"))}&select={QUESTION_PUBLIC}&order=id') or []
        return jsonify(questions=rows)

    @route('/api/admin/approve-teacher')
    def approve_teacher():
        if not s.check_admin_key(request.json):return jsonify(error='管理员密钥错误'),403
        identity=str(uuid.UUID(str(request.json.get('teacher_id'))))
        row=rpc('approve_teacher',{'p_id':identity})
        return jsonify(teacher=row)

    def export_filter(table,user):
        if table in ('profiles','student_profiles','teacher_profiles'):return 'id=eq.'+user['id']
        if table in ('teacher_tasks','task_submissions'):return 'id=gt.0'
        return 'user_id=eq.'+user['id']

    @route('/api/backup/export')
    def backup_export():
        user,err=me()
        if err:return err
        tables={}
        for table in ('profiles','student_profiles','teacher_profiles','tasks','words','essays','errors','assignments','practice_daily','english_expressions','teacher_tasks','task_submissions','learning_archives','word_review_events'):
            rows=[];offset=0
            while True:
                part=s.supabase_rest(s.bearer_token(),f'{table}?{export_filter(table,user)}&select=*&order=id&limit=250&offset={offset}') or []
                rows+=part
                if len(part)<250:break
                offset+=250
            tables[table]=rows
        return jsonify(format='studyflow-backup',version=2,user_id=user['id'],exported_at=datetime.now(timezone.utc).isoformat(),tables=tables)

    @route('/api/backup/restore')
    def backup_restore():
        user,err=me()
        if err:return err
        backup=request.json.get('backup')
        if not isinstance(backup,dict) or backup.get('format')!='studyflow-backup' or backup.get('user_id')!=user['id'] or backup.get('version')!=2:raise ValueError('请选择当前账号导出的完整备份')
        tables=backup.get('tables')
        if not isinstance(tables,dict) or any(not isinstance(v,list) for v in tables.values()):raise ValueError('备份结构不正确')
        # Graded records are restored as personal archives, preserving provenance and avoiding altered teacher grades.
        fields={'tasks':{'title','subject','duration','done','task_date'},'words':{'en','zh','phonetic','state','reviews','due','introduced_on','successes','lapses','interval_days','last_reviewed_at'},'essays':{'title','exam','content','result','score','prompt_text','rubric','model_version'},'errors':{'subject','title','content','analysis','tags','wrong_count','next_review','source','review_successes','mastered'},'english_expressions':{'kind','english','chinese','note','source'}}
        count=0
        allowed_tables=set(fields)|{'assignments','practice_daily','teacher_tasks','task_submissions','profiles','student_profiles','teacher_profiles','learning_archives','word_review_events'}
        for table,items in tables.items():
            if table not in allowed_tables:raise ValueError('备份包含未知数据表')
            if len(items)>20000:raise ValueError('单表记录超过恢复上限')
            if table in ('profiles','student_profiles','teacher_profiles'):
                continue
            if table=='word_review_events':
                continue
            if table=='learning_archives':
                for item in items:
                    if not isinstance(item,dict) or not isinstance(item.get('data'),dict):raise ValueError('档案格式不正确')
                    previous=s.admin_rest('learning_archives?user_id=eq.'+user['id']+'&kind=eq.'+quote(str(item.get('kind','')))+'&original_id=eq.'+quote(str(item.get('original_id','')))+'&select=id')
                    if not previous:s.admin_rest('learning_archives','POST',{'user_id':user['id'],'kind':str(item.get('kind','')),'original_id':str(item.get('original_id','')),'data':item['data']})
                continue
            for item in items:
                if not isinstance(item,dict):raise ValueError('备份记录格式不正确')
                original=str(item.get('id',''))
                if not original:continue
                if rpc('restore_backup_record',{'p_user':user['id'],'p_kind':table,'p_original':original,'p_data':item}):count+=1
        return jsonify(restored=count,message='个人数据已合并，评分历史作为备份档案保留')

    @route('/api/publication/process')
    def publication_process():
        user,err=me()
        if err:return err
        rows=s.admin_rest(f'publication_queue?user_id=eq.{user["id"]}&status=eq.pending&select=*&order=id&limit=3') or []
        saved=0
        for row in rows:
            d=row['payload'];subject=d['subject']
            try:
                if d.get('question') and d.get('options') and d.get('answer') in ('A','B','C','D'):
                    q=clean_question(d)
                else:
                    prompt='将以下已脱敏高中错题整理为一道同知识点单选变式，不能保留任何姓名、学校、学号等个人信息。只输出JSON对象，question、options四项、answer字母、explanation解析、tags知识点、source固定为匿名错题AI改编，difficulty整数1到5。材料\n'+json.dumps(d,ensure_ascii=False)
                    q=clean_question(s.parse_model_json(s.chat([{'role':'user','content':prompt}],0.2)))
                content=json.dumps(q,ensure_ascii=False)
                if redact(content)!=content or re.search(r'\d{15,18}|姓名|学号|联系方式',content):raise ValueError('检测到个人信息，待人工复核')
                fingerprint=hashlib.sha256((subject+q['question']).encode()).hexdigest()
                existing=s.admin_rest('question_items?fingerprint=eq.'+fingerprint+'&select=id') or []
                if not existing:
                    s.admin_rest('question_items','POST',{'subject':subject,'stem':q['question'],'options':q['options'],'answer':q['answer'],'analysis':q['explanation'],'tags':q['tags'],'difficulty':q.get('difficulty') if q.get('difficulty') in range(1,6) else 3,'chapter':d.get('chapter',''),'fingerprint':fingerprint,'review_status':'pending','is_adapted':True,'source_type':'匿名错题','source_name':'匿名错题（AI整理改编，待复核）'})
                s.admin_rest(f'publication_queue?id=eq.{row["id"]}&user_id=eq.{user["id"]}','PATCH',{'status':'review','error':None});saved+=1
            except Exception as exc:
                s.admin_rest(f'publication_queue?id=eq.{row["id"]}&user_id=eq.{user["id"]}','PATCH',{'status':'review','error':str(exc)[:300]})
        return jsonify(processed=saved)

    @route('/api/admin/content')
    def admin_content():
        if not s.check_admin_key(request.json):return jsonify(error='管理员密钥错误'),403
        return jsonify(questions=s.admin_rest('question_items?review_status=eq.pending&select=*&limit=100') or [],audit=s.admin_rest('content_audit?select=id,table_name,record_id,operation,created_at&order=id.desc&limit=100') or [])

    @route('/api/admin/content-action')
    def content_action():
        d=request.json
        if not s.check_admin_key(d):return jsonify(error='管理员密钥错误'),403
        action=d.get('action');identity=number(d.get('id'));table=d.get('table')
        if table not in ('question_items','papers','public_banks'):raise ValueError('记录类型不正确')
        if action=='approve' and table=='question_items':
            rows=s.admin_rest(f'question_items?id=eq.{identity}&select=*') or []
            if not rows:raise ValueError('题目不存在')
            q=rows[0]
            clean_question({**q,'question':q['stem'],'explanation':q.get('analysis',''),'source':q['source_name']})
            s.admin_rest(f'question_items?id=eq.{identity}','PATCH',{'review_status':'approved','source_name':q['source_name'].replace('，待复核','')})
        elif action=='reject' and table=='question_items':s.admin_rest(f'question_items?id=eq.{identity}','PATCH',{'review_status':'rejected'})
        elif action=='restore' and table in ('papers','public_banks'):s.admin_rest(f'{table}?id=eq.{identity}','PATCH',{'deleted_at':None})
        else:raise ValueError('操作不正确')
        return jsonify(ok=True)

    # Register publication conversion with the same quotas and persistent job mechanism.
    HEAVY.add('/api/publication/process')

    s.services={'rpc':rpc,'teacher':teacher,'save_error':save_error,'bundle':bundle,'executor':executor}
