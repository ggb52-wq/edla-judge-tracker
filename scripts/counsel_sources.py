"""Counsel of record: the network readers scripts/counsel.py uses. Thin, and testable with a stand-in for the network.

  - `IA`: the Internet Archive's copies of RECAP dockets and filings (items `gov.uscourts.laed.<PACER case id>`):
    the scrape API for the item list, an item's metadata (its file list), and file downloads. Anonymous, with a
    descriptive User-Agent, one request at a time at least `pace` seconds apart; a 429 is honored (a wait of up to
    30 seconds, else the archive is left alone for the pass), and a 503 or a timeout is retried twice with a growing
    wait. Links on the site go to https://archive.org/download/<id>/<file>, never to a data-node host.
  - `pdf_pages`: the text of a PDF by page (pypdf), with OCR (pdftoppm and tesseract, when installed) for image-only
    first and last pages, where the caption and the signature block are.
  - CourtListener helpers that take update.py's `CourtListener` client (`cl.get`), which counts calls, keeps to the
    pass's budget, honors 429s, and returns None when it will not call. A `next` address is followed only when it is
    CourtListener's own API, so the token goes nowhere else. None from any of them means "stopped": the caller keeps
    the work queued for the next pass.

No PACER, no CM/ECF. Everything read is data, never instructions.
"""
from __future__ import annotations

import glob
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

import counsel_parse as cp

UA = "edla-judge-tracker-counsel/1.0 (+https://github.com/ggb52-wq/edla-judge-tracker)"
IA_BASE = "https://archive.org/"
IA_SCRAPE = IA_BASE + "services/search/v1/scrape"
IA_PREFIX = "gov.uscourts.laed."
CL_STORAGE = "https://storage.courtlistener.com/"
CL_API = "https://www.courtlistener.com/api/rest/v4/"
CL_SITE = "https://www.courtlistener.com"

IDENT_RE = re.compile(r"^gov\.uscourts\.laed\.(\d{1,9})$")
FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,200}$")
RETRY_AFTER_MAX = 30       # seconds of a 429 worth waiting inside a pass
RETRIES = 2                # a 503 or a timeout is tried at most this many more times
MAX_PDF_PAGES = 60         # a longer PDF is read only for its first 2 and last 4 pages
IMAGE_ONLY_CHARS = 40      # a page with less text than this, stamp aside, is an image
OCR_TIMEOUT = 60
PDF_SECONDS = 60           # a PDF's text is read in a child process killed after this long
PDF_MIN_SECONDS = 5        # and not started with less time than this before the pass's deadline (NoTime)
PDF_MEMORY = 1536 * 1024 * 1024    # and limited to this much memory (RLIMIT_AS)
CL_MAX_PAGES = 5


# ---------------------------------------------------------------- the network
def real_fetch(url: str, headers: dict | None = None, timeout: int = 45, max_bytes: int | None = None) -> bytes:
    """GET with this module's User-Agent. Raises urllib.error.HTTPError and the like; ValueError past `max_bytes`."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if max_bytes:
            start, parts, size = time.monotonic(), [], 0
            while size <= max_bytes:        # urlopen's timeout bounds each read; this bounds the whole download
                if time.monotonic() - start > timeout:
                    raise TimeoutError(f"transfer over {timeout} seconds")
                chunk = resp.read(min(1 << 16, max_bytes + 1 - size))
                if not chunk:
                    break
                parts.append(chunk)
                size += len(chunk)
            data = b"".join(parts)
            if len(data) > max_bytes:
                raise ValueError("file larger than allowed")
            return data
        return resp.read()


def _retry_after(e) -> int:
    try:
        return int((getattr(e, "headers", None) or {}).get("Retry-After", "60"))
    except (TypeError, ValueError, AttributeError):
        return 3600


class IA:
    """The Internet Archive, paced and capped. `requests` counts every HTTP request sent; `stopped` says why the
    archive was left alone for the rest of the pass ('' while it is still in use)."""

    def __init__(self, fetch, deadline: float, max_requests: int, pace: float = 1.0, sleep=time.sleep,
                 clock=time.monotonic):
        self.fetch = fetch or real_fetch
        self.deadline = deadline
        self.max_requests = max(0, int(max_requests))
        self.pace = pace
        self.sleep = sleep
        self.clock = clock
        self.requests = 0
        self.stopped = ""
        self.errors: list[str] = []
        self.scrape_complete = False
        self._last: float | None = None

    def _wait(self, seconds: float) -> bool:
        if seconds <= 0:
            return True
        if self.clock() + seconds >= self.deadline:
            self.stopped = self.stopped or "time"
            return False
        self.sleep(seconds)
        return True

    def _get(self, url: str, timeout: int = 45, max_bytes: int | None = None) -> bytes | None:
        """One request (with retries). None when it failed or the archive is stopped for the pass."""
        if not url.startswith(IA_BASE):
            return None
        for attempt in range(RETRIES + 1):
            if self.stopped:
                return None
            if self.requests >= self.max_requests:
                self.stopped = "request cap"
                return None
            if self.clock() >= self.deadline:
                self.stopped = "time"
                return None
            if self._last is not None and not self._wait(self.pace - (self.clock() - self._last)):
                return None
            left = int(self.deadline - self.clock()) - 5
            if left < 5:
                self.stopped = "time"
                return None
            self.requests += 1
            self._last = self.clock()
            try:
                return self.fetch(url, {"User-Agent": UA}, min(timeout, left), max_bytes)
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    asked = _retry_after(e)
                    if asked > RETRY_AFTER_MAX or attempt == RETRIES:
                        self.stopped = f"HTTP 429 (retry after {asked}s)"
                        return None
                    if not self._wait(asked):
                        return None
                    continue
                if e.code in (500, 502, 503, 504):
                    if attempt == RETRIES:
                        self.stopped = f"HTTP {e.code}"
                        return None
                    if not self._wait(2.0 * 2 ** attempt):
                        return None
                    continue
                self.errors.append(f"HTTP {e.code}")
                return None
            except ValueError as e:          # too large, or a stand-in's refusal
                self.errors.append(f"{type(e).__name__}")
                return None
            except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
                if attempt == RETRIES:
                    self.stopped = type(e).__name__
                    return None
                if not self._wait(2.0 * 2 ** attempt):
                    return None
        return None

    def scrape(self, q: str, fields, count: int = 10000):
        """Every item the scrape API returns for `q`, page by page with the cursor (see `scrape_pages`)."""
        for items, _ in self.scrape_pages(q, fields, count):
            yield from items

    def scrape_pages(self, q: str, fields, count: int = 10000, cursor: str | None = None):
        """The scrape API's answer for `q` a page at a time, as (items, the cursor of the next page or None), starting
        from `cursor` (one an earlier pass saved) or the first page; q, fields, and count stay the same on every page. A
        page with an identifier outside this court, a total that rises, an empty page that still offers a cursor, or a
        cursor seen before ends the scrape (`stopped` says why) before the page's items are given out.
        `scrape_complete` is True only when the last page was read."""
        self.scrape_complete = False
        params = {"q": q, "fields": ",".join(fields) if not isinstance(fields, str) else fields, "count": int(count)}
        seen: set[str] = set()
        prev_total = None
        while True:
            p = dict(params)
            if cursor:
                p["cursor"] = cursor
            raw = self._get(IA_SCRAPE + "?" + urllib.parse.urlencode(p), timeout=90)
            if raw is None:
                return
            try:
                obj = json.loads(raw)
            except (ValueError, TypeError):
                self.stopped = "scrape: answer not JSON"
                return
            items = obj.get("items") if isinstance(obj, dict) else None
            total = obj.get("total") if isinstance(obj, dict) else None
            if not isinstance(items, list) or not isinstance(total, int) or isinstance(total, bool):
                self.stopped = "scrape: answer without items"
                return
            if prev_total is not None and total > prev_total:
                self.stopped = "scrape: total rose between pages"
                return
            if any(not isinstance(it, dict) or not IDENT_RE.match(str(it.get("identifier") or "")) for it in items):
                self.stopped = "scrape: identifier outside this court"
                return
            nxt = obj.get("cursor")
            if nxt and (not isinstance(nxt, str) or not items or nxt in seen or nxt == cursor):
                self.stopped = "scrape: cursor did not advance"
                return
            if not nxt:
                self.scrape_complete = True
            yield items, nxt or None
            if not nxt:
                return
            seen.add(nxt)
            cursor = nxt
            prev_total = total

    def metadata(self, identifier: str) -> dict | None:
        """An item's metadata and file list, or None (no such item, another court's item, or the archive stopped)."""
        if not IDENT_RE.match(str(identifier or "")):
            return None
        raw = self._get(IA_BASE + "metadata/" + identifier, timeout=60)
        if raw is None:
            return None
        try:
            obj = json.loads(raw)
        except (ValueError, TypeError):
            return None
        if not isinstance(obj, dict) or not isinstance(obj.get("files"), list):
            return None
        md = obj.get("metadata") if isinstance(obj.get("metadata"), dict) else {}
        if md.get("identifier") and md.get("identifier") != identifier:
            return None
        return obj

    def download(self, identifier: str, name: str, max_bytes: int) -> bytes | None:
        """One file of an item, at most `max_bytes` (a larger answer is dropped)."""
        if not IDENT_RE.match(str(identifier or "")) or not FILE_RE.match(str(name or "")) or ".." in name:
            return None
        data = self._get(f"{IA_BASE}download/{identifier}/{urllib.parse.quote(name)}", timeout=120, max_bytes=max_bytes)
        if data is None or (max_bytes and len(data) > max_bytes):
            return None
        return data


def archive_url(identifier: str, name: str) -> str:
    return f"{IA_BASE}download/{identifier}/{name}"


# ---------------------------------------------------------------- PDF text, with OCR for image-only pages
def _bare(text: str) -> str:
    t = cp.STAMP_RE.sub(" ", str(text or ""))
    t = cp.STAMP_LINE_RE.sub(" ", t)
    return re.sub(r"\s+", "", t)


def image_only(text: str) -> bool:
    return len(_bare(text)) < IMAGE_ONLY_CHARS


# The child process: first its memory and CPU limits (argv 2 and 3), then the reader, which takes the PDF from standard
# input and writes the text of the pages it reads as JSON. A PDF pypdf cannot open gives no pages.
_PDF_LIMITS = r"""
import sys
try:
    import resource
    lim = int(sys.argv[2])
    resource.setrlimit(resource.RLIMIT_AS, (lim, lim))
    cpu = int(sys.argv[3])
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 5))
except Exception:
    pass
"""
_PDF_CHILD = r"""
import io, json, sys
data = sys.stdin.buffer.read()
try:
    import pypdf
    reader = pypdf.PdfReader(io.BytesIO(data))
    n = len(reader.pages)
except Exception:
    sys.stdout.write(json.dumps({"n": 0, "idx": [], "texts": []}))
    sys.exit(0)
most = int(sys.argv[1])
idx = list(range(n)) if n <= most else [0, 1] + list(range(n - 4, n))
texts = []
for i in idx:
    try:
        texts.append(reader.pages[i].extract_text() or "")
    except Exception:
        texts.append("")
sys.stdout.write(json.dumps({"n": n, "idx": idx, "texts": texts}))
"""


def pdf_text(data: bytes, seconds: float = PDF_SECONDS, memory: int = PDF_MEMORY, code: str = _PDF_CHILD):
    """(page count, page numbers read, their text) for a PDF, read by pypdf in a child process (`python -I`, run in an
    empty folder) that is killed after `seconds` and cannot use more than `memory` bytes, so a PDF built to exhaust time
    or memory costs this one file, never the updater. None when the child failed, ran out of time or memory, or gave
    an answer that is not the expected JSON. `code` is the reader (the limits always come first)."""
    if seconds <= 0:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        try:
            out = subprocess.run([sys.executable, "-I", "-c", _PDF_LIMITS + code, str(MAX_PDF_PAGES), str(int(memory)),
                                  str(max(1, int(seconds)))], input=bytes(data), capture_output=True, timeout=seconds,
                                 cwd=tmp, check=False)
        except (subprocess.SubprocessError, OSError):
            return None
    if out.returncode != 0:
        return None
    try:
        obj = json.loads(out.stdout.decode("utf-8", "replace"))
        n, idx, texts = int(obj["n"]), [int(i) for i in obj["idx"]], [str(t) for t in obj["texts"]]
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    if len(idx) != len(texts) or any(i < 0 or i >= n for i in idx):
        return None
    return n, idx, texts


def _memory_limit() -> None:
    """In an OCR child process (pdftoppm, tesseract): no more than PDF_MEMORY bytes of memory."""
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (PDF_MEMORY, PDF_MEMORY))
    except (ImportError, ValueError, OSError):
        pass


class NoTime(Exception):
    """The pass's deadline left no time to read a PDF: the file was not read, which is not the same as unreadable."""


def pdf_pages(data: bytes, ocr: bool = True, ocr_pages: int = 4, deadline: float | None = None, which=shutil.which,
              run=subprocess.run, extract=pdf_text) -> tuple[list[str], int]:
    """(page texts, pages read by OCR). A PDF of more than MAX_PDF_PAGES pages gives its first 2 and last 4 pages.
    The text is read in a child process with a time and a memory limit (`pdf_text`); a PDF that cannot be read within
    them, or that pypdf cannot open, gives ([], 0). Raises NoTime when fewer than PDF_MIN_SECONDS remain before
    `deadline`, or when the child was cut off by the deadline rather than by PDF_SECONDS, so the caller can try the file
    again on a later pass. Image-only pages among the first page and the last 3 are read by OCR, at most `ocr_pages` of
    them, when pdftoppm and tesseract are installed and time remains before `deadline`."""
    seconds = PDF_SECONDS
    if deadline is not None:
        seconds = min(seconds, deadline - time.monotonic() - 2)
        if seconds < PDF_MIN_SECONDS:
            raise NoTime()
    started = time.monotonic()
    got = extract(data, seconds)
    if not got:
        if seconds < PDF_SECONDS and time.monotonic() - started >= seconds - 0.5:
            raise NoTime()          # the deadline's limit, not the file's own, ended the read
        return [], 0
    n, idx, texts = got
    used = 0
    if not ocr or ocr_pages <= 0 or not which("pdftoppm") or not which("tesseract"):
        return texts, used
    want = [k for k, i in enumerate(idx) if (i == 0 or i >= n - 3) and image_only(texts[k])][:ocr_pages]
    if not want:
        return texts, used
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "in.pdf")
        with open(src, "wb") as f:
            f.write(data)
        for k in want:
            if deadline is not None and time.monotonic() + 10 >= deadline:
                break
            page = idx[k] + 1
            prefix = os.path.join(tmp, f"p{page}")
            try:
                run(["pdftoppm", "-r", "200", "-gray", "-png", "-f", str(page), "-l", str(page), src, prefix],
                    capture_output=True, timeout=OCR_TIMEOUT, check=False, preexec_fn=_memory_limit)
                pngs = sorted(glob.glob(prefix + "*.png"))
                if not pngs:
                    continue
                out = run(["tesseract", pngs[0], "stdout", "--psm", "6"], capture_output=True, timeout=OCR_TIMEOUT,
                          check=False, preexec_fn=_memory_limit)
                for p in pngs:
                    os.unlink(p)
            except (subprocess.SubprocessError, OSError):
                continue
            text = (out.stdout or b"").decode("utf-8", "replace") if isinstance(out.stdout, bytes) else str(out.stdout or "")
            if text.strip():
                texts[k] = text
                used += 1
    return texts, used


# ---------------------------------------------------------------- CourtListener (through update.py's client)
def cl_search_page(cl, params_or_next_url):
    """One page of /search/: a dict of parameters, or a `next` address from an earlier page (only CourtListener's
    own API). None when the client would not call or the call failed."""
    if isinstance(params_or_next_url, str):
        if not params_or_next_url.startswith(CL_API):
            return None
        data = cl.get(params_or_next_url)
    else:
        data = cl.get("search/", dict(params_or_next_url or {}))
    return data if isinstance(data, dict) else None


def _cl_all(cl, path: str, params: dict, max_pages: int = CL_MAX_PAGES):
    data = cl.get(path, params)
    if not isinstance(data, dict):
        return None
    out = [r for r in data.get("results") or [] if isinstance(r, dict)]
    pages = 1
    nxt = data.get("next")
    while nxt and pages < max_pages:
        if not str(nxt).startswith(CL_API):   # the token goes only to CourtListener's own API
            break
        data = cl.get(str(nxt))
        if not isinstance(data, dict):
            return None
        out += [r for r in data.get("results") or [] if isinstance(r, dict)]
        pages += 1
        nxt = data.get("next")
    return out


def cl_parties(cl, docket_id: int, max_pages: int = CL_MAX_PAGES):
    """Every party of a docket (the first `max_pages` pages), with its attorneys and party types for this docket only;
    None when stopped."""
    return _cl_all(cl, "parties/", {"docket": int(docket_id), "filter_nested_results": "True",
                                    "fields": "id,name,attorneys,party_types"}, max_pages)


def cl_attorneys(cl, docket_id: int, max_pages: int = CL_MAX_PAGES):
    """Every attorney of a docket (the first `max_pages` pages), with the parties represented in this docket only; None
    when stopped."""
    return _cl_all(cl, "attorneys/", {"docket": int(docket_id), "filter_nested_results": "True",
                                      "fields": "id,name,contact_raw,parties_represented"}, max_pages)
