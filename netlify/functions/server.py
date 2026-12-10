import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

os.chdir("/tmp")

import serverless_wsgi
from app import app

app.template_folder = os.path.join(ROOT_DIR, "templates")


def handler(event, context):
    return serverless_wsgi.handle_request(app, event, context)
