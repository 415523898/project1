import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import (
    PDF_WORKER_ALLOWED_ORIGINS as ALLOWED,
)
from config import (
    PDF_WORKER_CHROMIUM as CHROMIUM,
)
from config import (
    PDF_WORKER_HOST,
)
from config import (
    PDF_WORKER_PORT as PORT,
)
from config import (
    PDF_WORKER_SECRET as SECRET,
)

MAX_BODY = 64 * 1024


class RenderError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


class Renderer:
    def __init__(self, *, local=False):
        self._local = local
        self._lock = threading.Lock()
        self._playwright = None
        self._browser = None

    def _ensure_browser(self):
        if self._browser is not None and self._browser.is_connected():
            return self._browser
        if self._playwright is None:
            self._playwright = sync_playwright().start()
        if self._local:
            chromium = self._playwright.chromium
            if not CHROMIUM and sys.platform == "win32":
                try:
                    self._browser = chromium.launch(channel="msedge", headless=True)
                    return self._browser
                except PlaywrightError:
                    pass
            self._browser = chromium.launch(executable_path=CHROMIUM, headless=True)
            return self._browser
        args = ["--no-sandbox", "--disable-dev-shm-usage", "--font-render-hinting=none"]
        self._browser = self._playwright.chromium.launch(
            executable_path=CHROMIUM,
            headless=True,
            args=args,
        )
        return self._browser

    def render(self, url, cookies):
        with self._lock:
            browser = self._ensure_browser()
            parsed = urlsplit(url)
            cookie_origin = f"{parsed.scheme}://{parsed.netloc}"
            context = browser.new_context(
                viewport={"width": 1240, "height": 1754},
                locale="zh-CN",
                device_scale_factor=1,
            )
            try:
                if self._local:
                    context.route(
                        "**/*",
                        lambda route: (
                            route.continue_()
                            if route.request.url.startswith(cookie_origin + "/")
                            else route.abort()
                        ),
                    )
                for cookie in cookies:
                    context.add_cookies(
                        [
                            {
                                "name": cookie["name"],
                                "value": cookie["value"],
                                "url": cookie_origin,
                            }
                        ]
                    )
                page = context.new_page()
                page.set_default_timeout(30000)
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                page.wait_for_function(
                    "document.documentElement.dataset.pdfReady === '1'",
                    timeout=30000,
                )
                page.emulate_media(media="print")
                return page.pdf(
                    format="A4",
                    print_background=True,
                    display_header_footer=False,
                    prefer_css_page_size=True,
                )
            finally:
                context.close()

    def close(self):
        with self._lock:
            if self._browser is not None:
                self._browser.close()
                self._browser = None
            if self._playwright is not None:
                self._playwright.stop()
                self._playwright = None


renderer = Renderer()


class Handler(BaseHTTPRequestHandler):
    server_version = "ForestPdf/1"

    def log_message(self, fmt, *args):
        print("pdf-worker: " + (fmt % args), flush=True)

    def _json(self, status, body):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            self._json(200, {"ok": True, "chromium": CHROMIUM or "playwright-default"})
            return
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/render":
            self._json(404, {"error": "not found"})
            return
        if not SECRET or self.headers.get("X-Forest-PDF-Secret") != SECRET:
            self._json(403, {"error": "forbidden"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            self._json(413, {"error": "request body too large"})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._json(400, {"error": "invalid JSON"})
            return
        url = payload.get("url")
        cookies = payload.get("cookies")
        if not isinstance(url, str) or not isinstance(cookies, list):
            self._json(400, {"error": "url and cookies are required"})
            return
        parsed = urlsplit(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in ALLOWED:
            self._json(403, {"error": "origin not allowed"})
            return
        if len(cookies) > 20 or not all(
            isinstance(item, dict)
            and isinstance(item.get("name"), str)
            and isinstance(item.get("value"), str)
            and 0 < len(item["name"]) <= 64
            and len(item["value"]) <= 8192
            for item in cookies
        ):
            self._json(400, {"error": "invalid cookies"})
            return
        try:
            pdf = renderer.render(url, cookies)
        except PlaywrightTimeoutError:
            self._json(504, {"error": "页面渲染超时"})
            return
        except RenderError as error:
            self._json(error.status, {"error": str(error)})
            return
        except PlaywrightError as error:
            self.log_message("playwright error: %s", error)
            self._json(502, {"error": "PDF 渲染失败"})
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(len(pdf)))
        self.end_headers()
        self.wfile.write(pdf)


def main():
    if sys.argv[1:] == ["--local"]:
        payload = json.load(sys.stdin.buffer)
        local = Renderer(local=True)
        try:
            sys.stdout.buffer.write(local.render(payload["url"], payload["cookies"]))
        except PlaywrightTimeoutError:
            raise SystemExit(2) from None
        finally:
            local.close()
        return
    if not SECRET:
        raise SystemExit("FOREST_PDF_SECRET is required")
    server = HTTPServer((PDF_WORKER_HOST, PORT), Handler)
    print(f"pdf-worker listening on {PDF_WORKER_HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        renderer.close()


if __name__ == "__main__":
    main()
