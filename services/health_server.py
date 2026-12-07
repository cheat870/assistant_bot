import re
import os
import json
import asyncio
import logging
import threading
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from typing import Optional

logger = logging.getLogger(__name__)

HTML_PATH = Path(__file__).resolve().parent.parent / "templates" / "index.html"
SITES_DIR = Path(__file__).resolve().parent.parent / "data" / "sites"
SITES_DIR.mkdir(parents=True, exist_ok=True)

_BOT_APP = None
_BOT_LOOP: Optional[asyncio.AbstractEventLoop] = None
_WEBHOOK_SECRET: str = ""

def set_telegram_app(app, loop: asyncio.AbstractEventLoop, secret_token: str = ""):
    """Attach running Telegram Application and event loop for Webhook handling."""
    global _BOT_APP, _BOT_LOOP, _WEBHOOK_SECRET
    _BOT_APP = app
    _BOT_LOOP = loop
    _WEBHOOK_SECRET = secret_token

class HealthCheckHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        url_path = self.path.split("?")[0].rstrip("/")

        # 1. Serve dynamic user landing pages: /site/<site_id> or /p/<site_id>
        if url_path.startswith("/site/") or url_path.startswith("/p/"):
            site_id = url_path.split("/")[-1].strip()
            site_id = re.sub(r'[^a-zA-Z0-9_-]', '', site_id)
            site_file = SITES_DIR / f"{site_id}.html"
            if site_file.exists():
                try:
                    content = site_file.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(content)))
                    self.send_header("Cache-Control", "no-cache, must-revalidate")
                    self.end_headers()
                    self.wfile.write(content)
                    return
                except Exception as e:
                    logger.warning(f"Error serving user landing page {site_id}: {e}")
            else:
                self.send_response(404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("<h1>404 - រកមិនឃើញគេហទំព័រនេះទេ (Website Not Found)</h1>".encode("utf-8"))
                return
        
        # 2. Serve Telegram Mini App HTML dashboard
        if url_path in ["/app", "/webapp"] or (url_path == "" and "text/html" in self.headers.get("Accept", "")):
            if HTML_PATH.exists():
                try:
                    content = HTML_PATH.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(content)))
                    self.end_headers()
                    self.wfile.write(content)
                    return
                except Exception as e:
                    logger.warning(f"Error serving webapp html: {e}")
        
        # Default response for cloud health pings (Render, Koyeb, Railway)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"status": "online", "service": "Telegram Assistant Bot", "uptime": "24/7"}')

    def do_POST(self):
        url_path = self.path.split("?")[0].rstrip("/")
        if url_path != "/webhook":
            self.send_response(404)
            self.end_headers()
            return

        if _WEBHOOK_SECRET:
            req_secret = self.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
            if req_secret != _WEBHOOK_SECRET:
                self.send_response(403)
                self.end_headers()
                return

        if _BOT_APP is None or _BOT_LOOP is None or _BOT_LOOP.is_closed():
            # Bot still initializing; tell Telegram to retry shortly
            self.send_response(503)
            self.send_header("Retry-After", "3")
            self.end_headers()
            return

        try:
            content_len = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(content_len) if content_len > 0 else b"{}"
            payload = json.loads(raw_body.decode("utf-8"))
            from telegram import Update
            update = Update.de_json(payload, _BOT_APP.bot)
            if update is not None:
                _BOT_LOOP.call_soon_threadsafe(_BOT_APP.update_queue.put_nowait, update)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok": true}')
        except Exception as e:
            logger.error(f"Error processing webhook update: {e}")
            self.send_response(500)
            self.end_headers()

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()

    def log_message(self, format, *args):
        # Mute normal health ping logs to keep bot terminal logs clean
        pass

def start_health_server():
    """Start lightweight background HTTP health & webhook server for cloud platforms (Render, Koyeb, Railway)."""
    port = int(os.getenv("PORT", "8080"))
    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), HealthCheckHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        logger.info(f"Health & Webhook HTTP server started on port {port} (Ready for 24/7 Cloud Hosting).")
        return server
    except Exception as e:
        logger.warning(f"Could not start health check server on port {port}: {e}")
        return None
