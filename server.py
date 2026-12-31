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

from flask import Flask, jsonify, request, send_from_directory, g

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
app.config["MAX_CONTENT_LENGTH"] = 14 * 1024 * 1024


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
    with urlreq.urlopen(req, timeout=65) as resp:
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
    if getattr(g, "job_user", None):
        return g.job_user, None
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
    with urlreq.urlopen(req, timeout=65) as resp:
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
    cleaned = str(text or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n",1)[1] if "\n" in cleaned else cleaned[3:]
        cleaned = cleaned.rsplit("```",1)[0].strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        decoder=json.JSONDecoder()
        for i,char in enumerate(cleaned):
            if char in "[{":
                try: return decoder.raw_decode(cleaned[i:])[0]
                except json.JSONDecodeError: continue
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
    import hmac
    return bool(ADMIN_ACCESS_KEY and hmac.compare_digest(str(data.get("key") or ""), ADMIN_ACCESS_KEY))








@app.post("/api/admin/teacher-requests")
def admin_teacher_requests():
    data=request.get_json(silent=True) or {}
    if not check_admin_key(data): return jsonify({"error":"管理员密钥错误"}), 403
    try:
        return jsonify({"teachers": admin_rest("teacher_profiles?select=*&order=created_at.desc") or []})
    except Exception as exc: return jsonify({"error":str(exc)}), 500




def zhipu_parse_questions(image_data_url, subject):
    prompt=f"""你是高中{subject}教师的题目整理助手。请识别图片中的原题，并拆成独立题目。
只输出 JSON 数组，不要 Markdown。每项结构：
{{"subject":"{subject}","stem":"完整题干","options":["A. ...","B. ...","C. ...","D. ..."],"answer":"答案（看得见才填写）","analysis":"图片中有解析就整理，没有就留空","source_type":"教师上传","source_name":"教师上传文件"}}
不要自己编造图片里没有的题目。图片不清楚的内容用 [图片不清] 标记。
"""
    payload=json.dumps({"model":ZHIPU_MODEL,"messages":[{"role":"user","content":[{"type":"image_url","image_url":{"url":image_data_url}},{"type":"text","text":prompt}]}]}).encode('utf-8')
    req=urlreq.Request(ZHIPU_BASE_URL.rstrip('/')+'/chat/completions',data=payload,headers={"Content-Type":"application/json","Authorization":"Bearer "+ZHIPU_API_KEY},method='POST')
    with urlreq.urlopen(req,timeout=65) as resp: data=json.loads(resp.read().decode('utf-8'))
    return data['choices'][0]['message']['content']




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
        "version": "2026.12.31.2",
    })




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




@app.get("/")
def index():
    return send_from_directory(BASE, "index.html")


@app.get("/<path:filename>")
def static_files(filename):
    if filename == "app.js":
        return send_from_directory(BASE, filename)
    return jsonify({"error": "文件不存在"}), 404


from core import install
import sys
install(sys.modules[__name__])

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print("StudyFlow 已启动：http://localhost:%d" % port)
    print("API Key 已配置" if API_KEY else "警告：还没有配置 API Key")
    print("Supabase 已配置" if SUPABASE_URL else "警告：还没有配置 SUPABASE_URL")
    app.run(host="0.0.0.0", port=port, debug=False)
