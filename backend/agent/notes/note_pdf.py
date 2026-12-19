import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from config import (
    FRONTEND_ORIGIN,
    LOCAL_ENVIRONMENT_ROOT,
    PDF_WORKER_SECRET,
    PDF_WORKER_TIMEOUT_SECONDS,
    PDF_WORKER_URL,
    environment,
)

_LOCAL_RENDER = threading.BoundedSemaphore(1)


class PdfError(Exception):
    def __init__(self, message, status=503):
        super().__init__(message)
        self.status = status


def _render_local(payload):
    origin = urlsplit(FRONTEND_ORIGIN)
    if origin.scheme not in ("http", "https") or origin.hostname not in (
        "localhost",
        "127.0.0.1",
        "::1",
    ):
        raise PdfError("本地 PDF 导出需要使用本机前端地址。")
    if not _LOCAL_RENDER.acquire(blocking=False):
        raise PdfError("已有笔记正在导出，请稍后重试。", 429)
    try:
        cache = LOCAL_ENVIRONMENT_ROOT / "cache" / "note-pdf"
        cache.mkdir(parents=True, exist_ok=True)
        worker = Path(__file__).resolve().parents[1] / "note_pdf_worker.py"
        # 登录信息只经匿名管道传递，浏览器临时目录仅对本次子进程生效。
        result = subprocess.run(
            [sys.executable, "-B", str(worker), "--local"],
            input=json.dumps(payload).encode(),
            capture_output=True,
            timeout=PDF_WORKER_TIMEOUT_SECONDS,
            env=dict(os.environ, TMP=str(cache), TEMP=str(cache), TMPDIR=str(cache)),
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if result.returncode == 0 and result.stdout.startswith(b"%PDF-"):
            return result.stdout
        if result.returncode == 2:
            raise PdfError("笔记打印页加载超时，请确认前端已启动。", 504)
        raise PdfError(
            "本地导出失败，请检查前端、Playwright 和 Edge 或 Chromium，或使用浏览器打印。", 502
        )
    except subprocess.TimeoutExpired as error:
        raise PdfError("笔记导出超时，请稍后重试。", 504) from error
    except OSError as error:
        raise PdfError("无法启动本地 PDF 渲染进程，请检查项目目录权限。") from error
    finally:
        _LOCAL_RENDER.release()


def render(note_id, cookies):
    payload = {
        "url": FRONTEND_ORIGIN + "/notes/" + note_id + "/print",
        "cookies": [{"name": name, "value": value} for name, value in cookies.items()],
    }
    if not PDF_WORKER_SECRET:
        if environment("FOREST_ENV") == "production":
            raise PdfError("PDF 导出未配置，请稍后再试。")
        return _render_local(payload)
    request = urllib.request.Request(
        PDF_WORKER_URL + "/render",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Forest-PDF-Secret": PDF_WORKER_SECRET,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=PDF_WORKER_TIMEOUT_SECONDS) as response:
            data = response.read(52 * 1024 * 1024)
            if response.status != 200:
                raise PdfError("PDF 渲染失败，请稍后再试。", 502)
            if response.headers.get_content_type() != "application/pdf":
                raise PdfError("PDF 渲染服务返回了无效内容。", 502)
            return data
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read().decode("utf-8"))
            message = detail.get("message") or detail.get("error") or "PDF 渲染失败。"
        except (ValueError, UnicodeDecodeError):
            message = "PDF 渲染失败。"
        status = error.code if error.code in (429, 503) else 502
        raise PdfError(str(message), status) from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise PdfError("PDF 渲染服务暂时不可用，请稍后再试。", 503) from error
