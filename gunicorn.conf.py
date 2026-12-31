import os
bind = "0.0.0.0:" + os.environ.get("PORT", "8000")
workers = int(os.environ.get("WEB_CONCURRENCY", "1"))
worker_class = "gthread"
threads = 8
timeout = 240
graceful_timeout = 240
accesslog = "-"
errorlog = "-"
limit_request_line = 4094
