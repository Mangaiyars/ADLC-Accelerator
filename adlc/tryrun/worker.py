"""Standalone child process: calls generated modules for the try-it page. One JSON request / reply per line."""
import contextlib
import importlib
import io
import json
import sys

sys.path[0] = sys.argv[1]  # the generated project's src folder, instead of this script's folder
replies = sys.stdout

for line in sys.stdin:
    request = json.loads(line)
    printed = io.StringIO()
    try:
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
            result = importlib.import_module(request["module"]).run(request["payload"])
        reply = {"ok": True, "result": json.loads(json.dumps(result, default=str))}
    except BaseException as exc:  # generated code may even call sys.exit()
        reply = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    reply["printed"] = printed.getvalue()[-4000:]
    replies.write(json.dumps(reply) + "\n")
    replies.flush()
