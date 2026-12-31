"""
StudyFlow 后端入口。

职责：
1. 保管 API 密钥（从 studyflow.env 读取，绝不发到浏览器）
2. 校验登录用户的 Supabase 令牌
3. 代前端调用大模型

本地运行：
    python3 server.py
部署运行（Render / Railway）：
    gunicorn server:app --bind 0.0.0.0:$PORT
"""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib import parse as urlparse
from urllib import request as urlreq
from urllib.error import HTTPError

from flask import Flask, jsonify, request, send_from_directory

BASE = Path(__file__).resolve().parent


def load_env():
    """读取同目录下的 studyflow.env（或 .env 文件），格式为 KEY=VALUE。"""
    for name in ("studyflow.env", ".env"):
        env_file = BASE / name
        if not env_file.is_file():
            continue
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()

API_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_PUBLISHABLE_KEY = os.environ.get("SUPABASE_PUBLISHABLE_KEY", "")
SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY", "")
ADMIN_ACCESS_KEY = os.environ.get("ADMIN_ACCESS_KEY", "")
ZHIPU_API_KEY = os.environ.get("ZHIPU_API_KEY", "")
ZHIPU_BASE_URL = os.environ.get("ZHIPU_BASE_URL", "https://open.bigmodel.cn/api/paas/v4")
ZHIPU_MODEL = os.environ.get("ZHIPU_MODEL", "glm-4v-flash")

app = Flask(__name__, static_folder=None)


# ---------- 大模型调用 ----------
def chat(messages, temperature=0.3):
    """调用 OpenAI 兼容接口。换服务商时改环境变量即可。"""
    payload = json.dumps({
        "model": MODEL,
        "messages": messages,
        "temperature": temperature,
    }).encode("utf-8")

    req = urlreq.Request(
        BASE_URL.rstrip("/") + "/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + API_KEY,
        },
        method="POST",
    )
    with urlreq.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"]


# ---------- 登录校验 ----------
def user_from_token(token):
    """向 Supabase 确认这个令牌属于哪个用户；无效会抛异常。"""
    req = urlreq.Request(
        SUPABASE_URL + "/auth/v1/user",
        headers={
            "apikey": SUPABASE_PUBLISHABLE_KEY,
            "Authorization": "Bearer " + token,
        },
    )
    with urlreq.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def require_user():
    """返回 (user, error_response)。"""
    auth = request.headers.get("Authorization", "")
    token = auth.replace("Bearer ", "").strip()
    if not token:
        return None, (jsonify({"error": "请先登录"}), 401)
    try:
        user = user_from_token(token)
    except Exception:
        return None, (jsonify({"error": "登录已失效，请重新登录"}), 401)
    if not user.get("id"):
        return None, (jsonify({"error": "登录已失效，请重新登录"}), 401)
    return user, None


# ---------- 图片识题（智谱视觉模型） ----------
def zhipu_call(image_data_url, prompt):
    payload = json.dumps({
        "model": ZHIPU_MODEL,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": image_data_url}},
                {"type": "text", "text": prompt},
            ],
        }],
    }).encode("utf-8")
    req = urlreq.Request(
        ZHIPU_BASE_URL.rstrip("/") + "/chat/completions",
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + ZHIPU_API_KEY,
        },
        method="POST",
    )
    with urlreq.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"]


def zhipu_vision(image_data_url, subject="", mode="question"):
    if mode == "essay":
        prompt = ("你是高中语文老师助手。请把图片中的作文正文完整转写为文字，保留段落和标点，"
                  "不要批改，不要添加图片里没有的内容。如果图片上方有题目也一并转写。")
    elif mode == "words":
        prompt = ('图片里是英语单词表。请识别出所有英语单词，输出 JSON 数组，不要 Markdown。每项：'
                  '{"en":"英文单词","zh":"图片里有中文释义就填写，没有就填空字符串"}。不要瞎编单词。')
    else:
        prompt = (
            "你是高中题目识别助手。请把图片中的所有题目完整转写为文字，"
            "保留题号、选项、公式（用普通文本或 LaTeX 表示）、标点和换行。"
            "不要解答，不要添加图片里没有的内容。科目提示：" + (subject or "未指定")
        )
    return zhipu_call(image_data_url, prompt)


def bearer_token():
    return (request.headers.get("Authorization", "").replace("Bearer ", "").strip())


def supabase_rest(token, path, method="GET", body=None, prefer=None):
    """用当前登录用户的 JWT 访问 Supabase REST，RLS 仍然生效。"""
    headers = {
        "apikey": SUPABASE_PUBLISHABLE_KEY,
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    req = urlreq.Request(
        SUPABASE_URL.rstrip("/") + "/rest/v1/" + path,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers=headers,
        method=method,
    )
    with urlreq.urlopen(req, timeout=60) as resp:
        raw = resp.read().decode("utf-8")
    return json.loads(raw) if raw else None


def parse_model_json(text):
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.startswith("json"):
            cleaned = cleaned[4:].strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(cleaned[start:end + 1])
            except json.JSONDecodeError:
                pass
    return None


def admin_rest(path, method="GET", body=None):
    if not SUPABASE_SECRET_KEY:
        raise RuntimeError("服务器还没有配置 SUPABASE_SECRET_KEY")
    headers = {"apikey": SUPABASE_SECRET_KEY, "Content-Type": "application/json", "Prefer": "return=representation"}
    # 新版 sb_secret_ 密钥只能放在 apikey 头里；放进 Authorization 会被当成 JWT 拒绝(401)
    if not SUPABASE_SECRET_KEY.startswith("sb_"):
        headers["Authorization"] = "Bearer " + SUPABASE_SECRET_KEY
    req = urlreq.Request(
        SUPABASE_URL.rstrip("/") + "/rest/v1/" + path,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers=headers,
        method=method,
    )
    try:
        with urlreq.urlopen(req, timeout=60) as resp:
            raw=resp.read().decode("utf-8")
    except HTTPError as exc:
        if exc.code in (401, 403):
            try:
                detail = exc.read().decode("utf-8")[:200]
            except Exception:
                detail = ""
            raise RuntimeError("SUPABASE_SECRET_KEY 被拒绝（" + str(exc.code) + "）：" + detail) from exc
        raise
    return json.loads(raw) if raw else None


def check_admin_key(data):
    return bool(ADMIN_ACCESS_KEY and data.get("key") == ADMIN_ACCESS_KEY)


def teacher_task_bundle(token, task_id):
    tasks = supabase_rest(token, f"teacher_tasks?id=eq.{task_id}&select=*", "GET")
    if not tasks:
        return None
    links = supabase_rest(token, f"task_questions?task_id=eq.{task_id}&select=*&order=question_order", "GET") or []
    ids = [str(x.get("question_id")) for x in links if x.get("question_id") is not None]
    questions = []
    if ids:
        questions = supabase_rest(token, "question_items?id=in.(" + ",".join(ids) + ")&select=*", "GET") or []
    order = {str(x.get("question_id")): x.get("question_order", 1) for x in links}
    questions.sort(key=lambda x: order.get(str(x.get("id")), 9999))
    return {"task": tasks[0], "questions": questions}


@app.post("/api/teacher-task/detail")
def teacher_task_detail():
    user, err = require_user()
    if err: return err
    data=request.get_json(silent=True) or {}
    task_id=data.get("task_id")
    if not task_id: return jsonify({"error":"缺少任务编号"}),400
    try:
        bundle=teacher_task_bundle(bearer_token(), task_id)
        if not bundle: return jsonify({"error":"找不到任务"}),404
        return jsonify(bundle)
    except Exception as exc: return jsonify({"error":str(exc)}),502


@app.post("/api/teacher-task/submit")
def teacher_task_submit():
    user, err = require_user()
    if err: return err
    token=bearer_token(); data=request.get_json(silent=True) or {}
    task_id=data.get("task_id"); answers=(data.get("answers") or "").strip()
    if not task_id or not answers: return jsonify({"error":"请填写答案"}),400
    if not API_KEY: return jsonify({"error":"还没有配置 AI API Key"}),500
    try:
        bundle=teacher_task_bundle(token, task_id)
        if not bundle: return jsonify({"error":"找不到任务"}),404
        qtext=json.dumps(bundle["questions"],ensure_ascii=False)
        prompt=f"""你是高中老师，请批改学生完成的教师作业。只输出合法 JSON：{{"summary":"总体评价","score":0,"items":[{{"question_id":1,"correct":true,"analysis":"解析"}}]}}。
题目：{qtext}
学生答案：{answers}
"""
        result=parse_model_json(chat([{"role":"user","content":prompt}],temperature=0.1))
        if not isinstance(result,dict): result={"summary":"AI批改结果格式异常","score":None,"items":[]}
        rows=supabase_rest(token,"task_submissions","POST",{"task_id":task_id,"student_id":user["id"],"answers":{"text":answers},"ai_result":result,"score":result.get("score"),"status":"graded","graded_at":datetime.now(timezone.utc).isoformat()},"return=representation")
        return jsonify({"submission":rows[0] if rows else {},"result":result})
    except Exception as exc: return jsonify({"error":"批改失败："+str(exc)}),502


@app.post("/api/admin/teacher-requests")
def admin_teacher_requests():
    data=request.get_json(silent=True) or {}
    if not check_admin_key(data): return jsonify({"error":"管理员密钥错误"}), 403
    try:
        return jsonify({"teachers": admin_rest("teacher_profiles?select=*&order=created_at.desc") or []})
    except Exception as exc: return jsonify({"error":str(exc)}), 500


@app.post("/api/admin/approve-teacher")
def admin_approve_teacher():
    data=request.get_json(silent=True) or {}
    if not check_admin_key(data): return jsonify({"error":"管理员密钥错误"}), 403
    teacher_id=data.get("teacher_id")
    if not teacher_id: return jsonify({"error":"缺少教师编号"}), 400
    try:
        teacher=admin_rest(f"teacher_profiles?id=eq.{teacher_id}", "PATCH", {"status":"approved", "approved_at":datetime.now(timezone.utc).isoformat()})
        admin_rest(f"profiles?id=eq.{teacher_id}", "PATCH", {"role":"teacher"})
        return jsonify({"teacher": teacher[0] if teacher else {}})
    except Exception as exc: return jsonify({"error":str(exc)}), 500


def zhipu_parse_questions(image_data_url, subject):
    prompt=f"""你是高中{subject}教师的题目整理助手。请识别图片中的原题，并拆成独立题目。
只输出 JSON 数组，不要 Markdown。每项结构：
{{"subject":"{subject}","stem":"完整题干","options":["A. ...","B. ...","C. ...","D. ..."],"answer":"答案（看得见才填写）","analysis":"图片中有解析就整理，没有就留空","source_type":"教师上传","source_name":"教师上传文件"}}
不要自己编造图片里没有的题目。图片不清楚的内容用 [图片不清] 标记。
"""
    payload=json.dumps({"model":ZHIPU_MODEL,"messages":[{"role":"user","content":[{"type":"image_url","image_url":{"url":image_data_url}},{"type":"text","text":prompt}]}]}).encode('utf-8')
    req=urlreq.Request(ZHIPU_BASE_URL.rstrip('/')+'/chat/completions',data=payload,headers={"Content-Type":"application/json","Authorization":"Bearer "+ZHIPU_API_KEY},method='POST')
    with urlreq.urlopen(req,timeout=120) as resp: data=json.loads(resp.read().decode('utf-8'))
    return data['choices'][0]['message']['content']


@app.post('/api/teacher/parse-image')
def teacher_parse_image():
    user,err=require_user()
    if err:return err
    token=bearer_token()
    role=supabase_rest(token,f"profiles?id=eq.{user['id']}&select=role",'GET')
    if not role or role[0].get('role')!='teacher':return jsonify({'error':'只有教师可以解析文件'}),403
    data=request.get_json(silent=True) or {}; image=(data.get('image') or '').strip(); subject=data.get('subject') or '综合'
    if not image.startswith('data:image/'):return jsonify({'error':'请上传图片'}),400
    if not ZHIPU_API_KEY:return jsonify({'error':'没有配置智谱视觉 API'}),500
    try:
        parsed=parse_model_json(zhipu_parse_questions(image,subject))
        if not isinstance(parsed,list): parsed=[]
        return jsonify({'questions':parsed})
    except Exception as exc:return jsonify({'error':'解析失败：'+str(exc)}),502


@app.get("/api/health")
def health():
    secret_kind = "none"
    if SUPABASE_SECRET_KEY.startswith("sb_secret_"):
        secret_kind = "sb_secret"
    elif SUPABASE_SECRET_KEY.startswith("eyJ"):
        secret_kind = "jwt"
    elif SUPABASE_SECRET_KEY:
        secret_kind = "other(请检查是否填错)"
    return jsonify({
        "ok": bool(API_KEY),
        "model": MODEL,
        "supabase": bool(SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY),
        "zhipu": bool(ZHIPU_API_KEY),
        "admin_ready": bool(ADMIN_ACCESS_KEY and SUPABASE_SECRET_KEY),
        "secret_kind": secret_kind,
        "secret_len": len(SUPABASE_SECRET_KEY),
    })


@app.post("/api/essay")
def essay():
    user, err = require_user()
    if err:
        return err

    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    title = (data.get("title") or "").strip()
    exam = data.get("exam") or ""

    if not text:
        return jsonify({"error": "作文正文不能为空"}), 400
    if not API_KEY:
        return jsonify({"error": "还没有配置 API Key"}), 500

    prompt = f"""你是一位高中语文老师，请批改下面这篇议论文。
作文题目：{title or "未提供"}
考试类型：{exam or "未提供"}

请按以下格式输出：
1. 总分（满分 60 分）
2. 立意、结构、论据、语言四方面分别点评（各 1~2 句）
3. 最需要修改的两处，说明原因和改法
4. 一段修改示范

作文正文：
{text}
"""

    try:
        result = chat([{"role": "user", "content": prompt}])
    except Exception as exc:
        return jsonify({"error": "调用模型失败：" + str(exc)}), 502

    return jsonify({"result": result})


@app.post("/api/ocr")
def ocr():
    user, err = require_user()
    if err:
        return err

    data = request.get_json(silent=True) or {}
    image = (data.get("image") or "").strip()
    subject = data.get("subject") or ""
    mode = data.get("mode") or "question"

    if not image.startswith("data:image/"):
        return jsonify({"error": "请先上传一张图片"}), 400
    if len(image) > 12 * 1024 * 1024:
        return jsonify({"error": "图片太大了，请裁剪或压缩后再试"}), 400
    if not ZHIPU_API_KEY:
        return jsonify({"error": "还没有配置 ZHIPU_API_KEY"}), 500

    try:
        text = zhipu_vision(image, subject, mode)
    except Exception as exc:
        return jsonify({"error": "识别失败：" + str(exc)}), 502

    return jsonify({"text": text})


@app.post("/api/assignment/solve")
def assignment_solve():
    user, err = require_user()
    if err:
        return err
    token = bearer_token()
    data = request.get_json(silent=True) or {}
    question_text = (data.get("question_text") or "").strip()
    subject = (data.get("subject") or "综合").strip()
    title = (data.get("title") or "未命名作业").strip()
    kind = (data.get("kind") or "家庭作业").strip()
    if not question_text:
        return jsonify({"error": "请先识别或填写题目"}), 400
    if not API_KEY:
        return jsonify({"error": "还没有配置 DeepSeek API Key"}), 500

    try:
        created = supabase_rest(token, "assignments", "POST", {
            "title": title,
            "subject": subject,
            "kind": kind,
            "question_text": question_text,
            "status": "recognized",
        }, "return=representation")
        assignment = created[0]
        prompt = f"""你是高中{subject}老师。请先独立完成下面作业，给出每一道题的答案和详细解题过程。
要求保留题号，选择题写出选项和理由，计算题写出关键步骤，实验题写出操作依据。不要假设学生答案，不要只给结论。

作业名称：{title}
题目：
{question_text}
"""
        solution = chat([{"role": "user", "content": prompt}], temperature=0.2)
        updated = supabase_rest(token, f"assignments?id=eq.{assignment['id']}", "PATCH", {
            "ai_solution": solution,
            "status": "solved",
        }, "return=representation")
        return jsonify({"assignment": (updated or [assignment])[0], "solution": solution})
    except Exception as exc:
        return jsonify({"error": "AI解题失败：" + str(exc)}), 502


@app.post("/api/assignment/grade")
def assignment_grade():
    user, err = require_user()
    if err:
        return err
    token = bearer_token()
    data = request.get_json(silent=True) or {}
    assignment_id = data.get("assignment_id")
    answers = (data.get("user_answers") or "").strip()
    if not assignment_id or not answers:
        return jsonify({"error": "请填写你的答案后再提交"}), 400
    if not API_KEY:
        return jsonify({"error": "还没有配置 DeepSeek API Key"}), 500

    try:
        rows = supabase_rest(token, f"assignments?id=eq.{assignment_id}&select=*", "GET")
        if not rows:
            return jsonify({"error": "找不到这份作业"}), 404
        assignment = rows[0]
        subject = assignment.get("subject", "综合")
        prompt = f"""你是高中{subject}老师，请批改学生提交的作业答案。
只输出一个合法 JSON 对象，不要 Markdown，不要在 JSON 前后写解释。
JSON 结构必须是：
{{
  "summary": "总体评价和得分，字符串",
  "score": 0,
  "question_results": [
    {{"number":"1","correct":true,"student_answer":"","correct_answer":"","analysis":"","knowledge_points":[]}}
  ],
  "wrong_items": [
    {{"number":"1","title":"简短题目标题","content":"题目或错误内容","analysis":"详细解析和改法","tags":["知识点"]}}
  ]
}}
判断时要区分空白、答案错误和解题过程错误。score 使用百分制估计，没有作答的题不要算作正确。

题目：
{assignment.get('question_text','')}

AI参考解答：
{assignment.get('ai_solution','')}

学生答案：
{answers}
"""
        raw = chat([{"role": "user", "content": prompt}], temperature=0.1)
        result = parse_model_json(raw)
        if not result:
            result = {"summary": raw, "score": None, "question_results": [], "wrong_items": []}
        grading_text = json.dumps(result, ensure_ascii=False)
        updated = supabase_rest(token, f"assignments?id=eq.{assignment_id}", "PATCH", {
            "user_answers": answers,
            "grading_result": grading_text,
            "status": "graded",
        }, "return=representation")

        inserted_errors = []
        for item in result.get("wrong_items", []) or []:
            if not isinstance(item, dict):
                continue
            error_body = {
                "subject": subject,
                "title": f"第{item.get('number','?')}题 · {item.get('title','作业错题')}",
                "content": item.get("content", ""),
                "analysis": item.get("analysis", ""),
                "tags": item.get("tags", []) if isinstance(item.get("tags", []), list) else [],
                "wrong_count": 1,
            }
            try:
                made = supabase_rest(token, "errors", "POST", error_body, "return=representation")
                if made:
                    inserted_errors.append(made[0])
            except Exception:
                # 作业批改结果已经保存，单条错题写入失败不让整次批改丢失
                continue
        try:
            anonymize_wrong_to_bank(token, subject, result.get("wrong_items") or [])
        except Exception:
            pass
        return jsonify({
            "assignment": (updated or [assignment])[0],
            "result": result,
            "saved_errors": len(inserted_errors),
        })
    except Exception as exc:
        return jsonify({"error": "批改失败：" + str(exc)}), 502


def anonymize_wrong_to_bank(token, subject, wrong_items):
    """把学生的错题匿名整理成标准单选题，存入公共题库（不记录学生信息）。"""
    if not wrong_items or not API_KEY:
        return 0
    listing = []
    for it in wrong_items[:8]:
        if isinstance(it, dict):
            listing.append("- " + str(it.get("title") or "") + "：" + str(it.get("content") or "") + "（原解析：" + str(it.get("analysis") or "") + "）")
    if not listing:
        return 0
    prompt = ('下面是高中' + subject + '学生的错题（已匿名）。请整理成标准单项选择题，只输出 JSON 数组，不要 Markdown。'
              '每项结构：{"question":"题干","options":["A. ...","B. ...","C. ...","D. ..."],"answer":"A","explanation":"解析","difficulty":"1星~5星","source":"原题能看出出处就写（如 2024年新课标I卷 第3题），看不出就留空"}。\n错题：\n' + '\n'.join(listing))
    try:
        raw = chat([{"role": "user", "content": prompt}], temperature=0.2)
    except Exception:
        return 0
    items = parse_model_json(raw)
    if not isinstance(items, list):
        return 0
    saved = 0
    for it in items:
        if not isinstance(it, dict):
            continue
        opts = it.get("options") or []
        ans = str(it.get("answer") or "").strip().upper()[:1]
        if not it.get("question") or len(opts) < 4 or ans not in "ABCD":
            continue
        body = {
            "subject": subject,
            "chapter": it.get("difficulty") or "3星",
            "question_type": "单选",
            "stem": it.get("question"),
            "options": opts[:4],
            "answer": ans,
            "analysis": it.get("explanation") or "",
            "source_type": "匿名错题",
            "source_name": (it.get("source") or "").strip() or "匿名错题（AI整理）",
        }
        try:
            if SUPABASE_SECRET_KEY:
                admin_rest("question_items", "POST", body)
            else:
                supabase_rest(token, "question_items", "POST", body, "return=minimal")
            saved += 1
        except Exception:
            continue
    return saved


@app.post("/api/practice/today")
def practice_today():
    """取今天的练习/背诵内容；没有就现场生成并缓存。章节或题量变了会重新生成。"""
    user, err = require_user()
    if err:
        return err
    token = bearer_token()
    data = request.get_json(silent=True) or {}
    subject = (data.get("subject") or "化学").strip()
    mode = (data.get("mode") or "quiz").strip()
    chapter = (data.get("chapter") or "全随机").strip()
    try:
        count = int(data.get("count") or 5)
    except (TypeError, ValueError):
        count = 5
    if mode == "recite":
        count = max(20, min(30, count))
    else:
        count = max(1, min(15, count))
    store_subject = subject + "背诵" if mode == "recite" else subject

    today = (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d")
    q = urlparse.quote(store_subject)
    existing_id = None
    try:
        rows = supabase_rest(token, f"practice_daily?subject=eq.{q}&practice_date=eq.{today}&select=*", "GET")
        if rows:
            row = rows[0]
            same_chapter = (row.get("chapter") or "全随机") == chapter
            qs = row.get("questions") or []
            same_count = len(qs) == count
            valid_format = mode != "recite" or (qs and isinstance(qs[0], dict) and "statement" in qs[0])
            if same_chapter and same_count and valid_format:
                return jsonify({"practice": row})
            existing_id = row["id"]
    except Exception as exc:
        return jsonify({"error": "读取练习失败：" + str(exc)}), 502

    if not API_KEY:
        return jsonify({"error": "还没有配置 DeepSeek API Key"}), 500

    # 数学/物理每日一题：优先从题库（真题/模拟题，带来源）里选，没有合适的再用 AI 生成
    bank_clean = None
    if mode == "quiz" and subject in ("数学", "物理"):
        try:
            qrows = supabase_rest(token, f"question_items?subject=eq.{urlparse.quote(subject)}&select=*", "GET") or []
            pool = [r for r in qrows if (r.get("chapter") or "") == chapter]
            if pool:
                day = (datetime.now(timezone.utc) + timedelta(hours=8)).timetuple().tm_yday
                pick = pool[day % len(pool)]
                opts = pick.get("options") or []
                ans = str(pick.get("answer") or "").strip().upper()[:1]
                if len(opts) >= 4 and ans in "ABCD" and pick.get("stem"):
                    bank_clean = [{
                        "category": chapter,
                        "question": pick.get("stem"),
                        "options": opts[:4],
                        "answer": ans,
                        "explanation": pick.get("analysis") or "",
                        "tags": pick.get("tags") if isinstance(pick.get("tags"), list) else [],
                        "source": pick.get("source_name") or "题库",
                    }]
        except Exception:
            bank_clean = None

    if mode == "recite":
        scope = "高中生物全部内容" if chapter == "全随机" else f"只围绕这个章节：{chapter}"
        prompt = f"""你是高中生物老师，请围绕{scope}出 {count} 道知识点检测题，用于背诵检查，题型混合：判断题和填空题各占一半左右。
要求：
- 判断题结构：{{"type":"判断","topic":"知识点名称","statement":"一句陈述，让学生判断对错","answer":"对","explanation":"解析","tags":["章节或主题"],"source":"AI生成（仿高考真题风格）"}}
  其中 answer 只能是 "对" 或 "错"，错的陈述要改在容易混淆的地方。
- 填空题结构：{{"type":"填空","topic":"知识点名称","statement":"一句话，空处用 ___ 表示","answer":"标准答案","explanation":"解析","tags":["章节或主题"],"source":"AI生成（仿高考真题风格）"}}
  填空题的答案要简短（词语或短语），每句只留一个空；如果有多种写法，answer 用 / 隔开。
- 命题要立足高考真题和各地模拟题的高频考点与难度（参考近五年全国卷、新高考卷及各地诊断、模拟题），不要照抄原题。
- 覆盖高频考点和易错点，不要重复。
- 只输出 JSON 数组，不要 Markdown，不要解释文字。
"""
    elif subject == "生物":
        if chapter == "全随机":
            scope = "高中生物全部内容，重点覆盖常考易错点：细胞结构与功能、细胞代谢（酶、ATP、光合作用与呼吸作用）、遗传规律、基因表达、变异与进化、内环境与稳态、神经-体液-免疫调节、植物激素调节、生态系统、生物技术与工程等。"
        else:
            scope = f"只考这个章节范围：{chapter}。优先覆盖该章节常考易错点。"
        prompt = f"""你是高中生物老师，请为一名中国高中生出 {count} 道单项选择题，用于每日提分练习。
{scope}
要求：
- 命题要立足高考真题和各地模拟题的高频考法与难度（参考近五年全国卷、新高考卷及各地诊断、模拟题），不要照抄原题。
- 每题 4 个选项 A-D，只有一个正确，不要超纲，不要重复。
- 只输出 JSON 数组，不要 Markdown，不要解释文字。每项结构：
{{"category":"概念理解|过程分析|实验探究","question":"题干","options":["A. ...","B. ...","C. ...","D. ..."],"answer":"B","explanation":"解析","tags":["知识点"],"source":"AI生成（仿高考真题风格）"}}
"""
    elif subject == "物理":
        prompt = f"""你是高中物理老师，请出一道{chapter or "中等难度"}的高考风格单项选择题（每日一题，只出 1 道）。
要求：
- 立足高考真题和各地模拟题的高频考法与难度，不要照抄原题。
- 4 个选项 A-D，只有一个正确，难度要符合「{chapter or "3星"}」的描述。
- 不要出依赖图形的题（不要出现「如图所示」需要配图的内容），纯文字能完整作答。
- 只输出 JSON 数组（只有一项），不要 Markdown，不要解释文字。结构：
{{"category":"{chapter or "3星"}","question":"题干","options":["A. ...","B. ...","C. ...","D. ..."],"answer":"B","explanation":"解析","tags":["知识点"],"source":"AI生成（仿高考真题风格）"}}
"""
    elif subject == "数学":
        prompt = f"""你是高中数学老师，请出一道{chapter or "中等难度"}的高考风格单项选择题（每日一题，只出 1 道）。
要求：
- 立足高考真题和各地模拟题的高频考法与难度，不要照抄原题。
- 4 个选项 A-D，只有一个正确，难度要符合「{chapter or "3星"}」的描述。
- 不要出依赖图形的题（不要出现「如图所示」需要配图的内容），纯文字能完整作答。
- 只输出 JSON 数组（只有一项），不要 Markdown，不要解释文字。结构：
{{"category":"{chapter or "3星"}","question":"题干","options":["A. ...","B. ...","C. ...","D. ..."],"answer":"B","explanation":"解析","tags":["知识点"],"source":"AI生成（仿高考真题风格）"}}
"""
    else:
        if chapter == "全随机":
            scope = "高中化学全部内容，重点覆盖常考易错点：化学与生活常识、物质分类与俗名、离子检验、除杂、气体制备、实验基本操作、氧化还原、离子方程式、元素化合物等。"
        else:
            scope = f"只考这个章节范围：{chapter}。同时优先覆盖该章节的常考易错点和实验操作。"
        prompt = f"""你是高中化学老师，请为一名中国高中生出 {count} 道单项选择题，用于每日提分练习。
{scope}
要求：
- 命题要立足高考真题和各地模拟题的高频考法与难度（参考近五年全国卷、新高考卷及各地诊断、模拟题），不要照抄原题。
- 每题 4 个选项 A-D，只有一个正确，不要超纲，不要重复。
- 只输出 JSON 数组，不要 Markdown，不要解释文字。每项结构：
{{"category":"常识题|实验操作|重难点","question":"题干","options":["A. ...","B. ...","C. ...","D. ..."],"answer":"B","explanation":"解析","tags":["知识点"],"source":"AI生成（仿高考真题风格）"}}
"""
    cleaned = []
    if bank_clean is not None:
        cleaned = bank_clean
    else:
        try:
            raw = chat([{"role": "user", "content": prompt}], temperature=0.4)
        except Exception as exc:
            return jsonify({"error": "AI生成失败：" + str(exc)}), 502

        items = parse_model_json(raw)
        if isinstance(items, dict):
            items = items.get("questions") or items.get("items") or []
        if not isinstance(items, list) or not items:
            return jsonify({"error": "AI生成格式异常，请稍后重试"}), 502

        for it in items:
            if not isinstance(it, dict):
                continue
            if mode == "recite":
                ans = str(it.get("answer") or "").strip()
                typ = str(it.get("type") or "").strip()
                if typ not in ("判断", "填空"):
                    typ = "判断" if ans in ("对", "错") else "填空"
                if not it.get("statement") or not ans:
                    continue
                if typ == "判断" and ans not in ("对", "错"):
                    continue
                cleaned.append({
                    "type": typ,
                    "topic": it.get("topic") or "知识点",
                    "statement": it.get("statement"),
                    "answer": ans,
                    "explanation": it.get("explanation") or "",
                    "tags": it.get("tags") if isinstance(it.get("tags"), list) else [],
                    "source": it.get("source") or "AI生成（仿高考真题风格）",
                })
                continue
            options = it.get("options") or []
            answer = str(it.get("answer") or "").strip().upper()[:1]
            if not it.get("question") or len(options) < 4 or answer not in "ABCD":
                continue
            cleaned.append({
                "category": it.get("category") or "重难点",
                "question": it.get("question"),
                "options": options[:4],
                "answer": answer,
                "explanation": it.get("explanation") or "",
                "tags": it.get("tags") if isinstance(it.get("tags"), list) else [],
                "source": it.get("source") or "AI生成（仿高考真题风格）",
            })
    if not cleaned:
        return jsonify({"error": "生成结果无法使用，请稍后重试"}), 502
    cleaned = cleaned[:count]

    # 化学/生物：题库里有题（含匿名错题整理的题）就掺一道进去
    if mode == "quiz" and subject in ("化学", "生物"):
        try:
            qrows = supabase_rest(token, f"question_items?subject=eq.{urlparse.quote(subject)}&select=*", "GET") or []
            if qrows:
                day = (datetime.now(timezone.utc) + timedelta(hours=8)).timetuple().tm_yday
                pick = qrows[day % len(qrows)]
                opts = pick.get("options") or []
                ans = str(pick.get("answer") or "").strip().upper()[:1]
                if len(opts) >= 4 and ans in "ABCD" and pick.get("stem"):
                    bank_item = {
                        "category": pick.get("chapter") or "题库",
                        "question": pick.get("stem"),
                        "options": opts[:4],
                        "answer": ans,
                        "explanation": pick.get("analysis") or "",
                        "tags": [],
                        "source": pick.get("source_name") or "题库",
                    }
                    cleaned = [bank_item] + cleaned[:max(0, count - 1)]
        except Exception:
            pass

    try:
        if existing_id:
            updated = supabase_rest(token, f"practice_daily?id=eq.{existing_id}", "PATCH", {
                "chapter": chapter, "questions": cleaned, "answers": {}, "completed_at": None,
            }, "return=representation")
            return jsonify({"practice": updated[0]})
        created = supabase_rest(token, "practice_daily", "POST", {
            "subject": store_subject, "practice_date": today, "chapter": chapter, "questions": cleaned,
        }, "return=representation")
        return jsonify({"practice": created[0]})
    except Exception as exc:
        return jsonify({"error": "保存失败：" + str(exc)}), 502

@app.post("/api/error/variant")
def error_variant():
    """针对一道错题生成同知识点的变式题。"""
    user, err = require_user()
    if err:
        return err
    token = bearer_token()
    data = request.get_json(silent=True) or {}
    error_id = data.get("error_id")
    if not error_id:
        return jsonify({"error": "缺少错题编号"}), 400
    if not API_KEY:
        return jsonify({"error": "还没有配置 DeepSeek API Key"}), 500
    try:
        rows = supabase_rest(token, f"errors?id=eq.{error_id}&select=*", "GET")
        if not rows:
            return jsonify({"error": "找不到这道错题"}), 404
        e = rows[0]
        prompt = f"""你是高中{e.get('subject','')}老师，请针对下面这道错题出一道同知识点、同难度的变式题。
要求：
- 只出 1 道题，选择题（4 个选项）或填空题都可以。
- 考察的知识点要和原错题一致，但题目情境或数据要变。
- 命题要贴近高考真题和各地模拟题的考法，不要照抄原题。
- 只输出 JSON 对象，不要 Markdown，不要解释文字。结构：
{{"question":"变式题题干","answer":"答案","explanation":"解析","source":"AI生成（仿高考真题风格）"}}
原错题：{e.get('title','')}
题目/错误内容：{e.get('content','')}
解析：{e.get('analysis','')}
"""
        raw = chat([{"role": "user", "content": prompt}], temperature=0.4)
        parsed = parse_model_json(raw)
        if not isinstance(parsed, dict) or not parsed.get("question"):
            return jsonify({"error": "AI返回格式异常，请重试"}), 502
        return jsonify({"variant": parsed})
    except Exception as exc:
        return jsonify({"error": "生成变式题失败：" + str(exc)}), 502


@app.post("/api/ask-ai")
def ask_ai():
    """学生围绕刚做完的题目向 AI 追问。"""
    user, err = require_user()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    question = (data.get("question") or "").strip()
    context = (data.get("context") or "").strip()
    history = data.get("history") or []
    if not question:
        return jsonify({"error": "请输入想问的问题"}), 400
    if not API_KEY:
        return jsonify({"error": "还没有配置 AI API Key"}), 500

    msgs = [{"role": "system", "content": "你是高中老师的 AI 答疑助手。结合给出的题目、正确答案和解析，用简洁清晰的中文回答学生的追问；必要时给出关键步骤，不要编造题目里没有的条件。"}]
    if context:
        msgs.append({"role": "user", "content": "题目背景：\n" + context[:4000]})
    for h in history[-6:]:
        role = "user" if (h or {}).get("role") == "user" else "assistant"
        content = str((h or {}).get("content") or "")[:2000]
        if content:
            msgs.append({"role": role, "content": content})
    msgs.append({"role": "user", "content": question[:2000]})

    try:
        answer = chat(msgs, temperature=0.4)
    except Exception as exc:
        return jsonify({"error": "AI 回答失败：" + str(exc)}), 502
    return jsonify({"answer": answer})


@app.post("/api/vocab/parse-image")
def vocab_parse_image():
    """英语单词拍照导入：先识别英文，缺中文时由 AI 自动补全释义。"""
    user, err = require_user()
    if err: return err
    data = request.get_json(silent=True) or {}
    image = (data.get("image") or "").strip()
    if not image.startswith("data:image/"):
        return jsonify({"error": "请先上传一张单词图片"}), 400
    if not ZHIPU_API_KEY:
        return jsonify({"error": "还没有配置 ZHIPU_API_KEY"}), 500

    try:
        raw = zhipu_call(image, '图片里是英语单词表。请识别所有英语单词，只输出 JSON 数组，不要 Markdown。'
                                '每项：{"en":"英文单词","zh":"图片里有中文释义就填写，没有就填空字符串"}')
        items = parse_model_json(raw)
    except Exception as exc:
        return jsonify({"error": "识别失败：" + str(exc)}), 502

    if isinstance(items, dict):
        items = items.get("words") or items.get("items") or []
    if not isinstance(items, list) or not items:
        return jsonify({"error": "没有识别到单词，请换一张清晰的图片"}), 502

    cleaned = []
    for it in items:
        if not isinstance(it, dict): continue
        en = str(it.get("en") or "").strip()
        if not en: continue
        cleaned.append({"en": en, "zh": str(it.get("zh") or "").strip()})
    if not cleaned:
        return jsonify({"error": "没有识别到单词"}), 502

    missing = [c["en"] for c in cleaned if not c["zh"]]
    if missing and API_KEY:
        try:
            prompt = '请给出下面这些高中英语单词常见的中文释义，只输出 JSON 数组，不要 Markdown。每项：{"en":"单词","zh":"中文释义"}。单词：' + "、".join(missing[:60])
            raw2 = chat([{"role": "user", "content": prompt}], temperature=0.2)
            translated = parse_model_json(raw2)
            if isinstance(translated, list):
                mapping = {}
                for t in translated:
                    if isinstance(t, dict) and t.get("en"):
                        mapping[str(t["en"]).strip().lower()] = str(t.get("zh") or "").strip()
                for c in cleaned:
                    if not c["zh"]:
                        c["zh"] = mapping.get(c["en"].lower(), "") or "待补充中文释义"
        except Exception:
            pass
    for c in cleaned:
        if not c["zh"]:
            c["zh"] = "待补充中文释义"
    return jsonify({"words": cleaned})


@app.post("/api/english/daily")
def english_daily():
    """英语作文表达每日自动推送：每天首次进入时生成 1~2 条并写入当前账号。"""
    user, err = require_user()
    if err: return err
    token = bearer_token()
    today = (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d")
    try:
        rows = supabase_rest(token, f"english_expressions?push_date=eq.{today}&select=*", "GET")
        if rows:
            return jsonify({"items": rows, "pushed": False})
    except Exception as exc:
        return jsonify({"error": "读取失败：" + str(exc)}), 502
    if not API_KEY:
        return jsonify({"error": "还没有配置 DeepSeek API Key"}), 500

    prompt = """你是高中英语老师，请给出今天的高考英语作文加分表达 2 条：
- 1 条好词或短语（如 play a vital role in）
- 1 条高分句型或句子（适用于议论文写作）
要立足近年来高考英语书面表达的高频考查，给出中文释义和使用提示（适合什么话题、怎么用）。
只输出 JSON 数组，不要 Markdown，不要解释文字。每项结构：
{"kind":"好词|短语|句子","english":"英文内容","chinese":"中文含义","note":"使用提示"}
"""
    try:
        raw = chat([{"role": "user", "content": prompt}], temperature=0.6)
    except Exception as exc:
        return jsonify({"error": "生成失败：" + str(exc)}), 502
    items = parse_model_json(raw)
    if not isinstance(items, list) or not items:
        return jsonify({"error": "生成结果不可用，请稍后重试"}), 502

    saved = []
    for it in items[:2]:
        if not isinstance(it, dict) or not it.get("english"): continue
        body = {
            "kind": it.get("kind") or "好词",
            "english": it.get("english"),
            "chinese": it.get("chinese") or "",
            "note": it.get("note") or "",
            "source": "每日推送",
            "push_date": today,
        }
        try:
            made = supabase_rest(token, "english_expressions", "POST", body, "return=representation")
            if made: saved.append(made[0])
        except Exception:
            continue
    return jsonify({"items": saved, "pushed": True})


@app.get("/")
def index():
    return send_from_directory(BASE, "index.html")


@app.get("/<path:filename>")
def static_files(filename):
    return send_from_directory(BASE, filename)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print("StudyFlow 已启动：http://localhost:%d" % port)
    print("API Key 已配置" if API_KEY else "警告：还没有配置 API Key")
    print("Supabase 已配置" if SUPABASE_URL else "警告：还没有配置 SUPABASE_URL")
    app.run(host="0.0.0.0", port=port, debug=False)
