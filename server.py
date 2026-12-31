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
from pathlib import Path
from urllib import request as urlreq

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


@app.get("/api/health")
def health():
    return jsonify({
        "ok": bool(API_KEY),
        "model": MODEL,
        "supabase": bool(SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY),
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
