#!/usr/bin/env python3
import base64
import concurrent.futures
import http.client
import json
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import getproxies, proxy_bypass

MAX_WORKERS = 4
TIMEOUT_SECONDS = 120
CHUNK_BYTES = 1024 * 1024
DEFAULT_PROXY_PORT = 80


def proxy_for(url):
    setting = getproxies().get("https")
    if not setting or proxy_bypass(url.netloc):
        return None
    proxy = urlsplit(setting if "://" in setting else "//" + setting)
    if proxy.scheme not in ("", "http"):
        raise ValueError("Only an http proxy can carry the upload tunnel")
    if not proxy.hostname:
        raise ValueError("Unusable https proxy setting")
    headers = {}
    if proxy.username:
        credential = f"{unquote(proxy.username)}:{unquote(proxy.password or '')}"
        headers["Proxy-Authorization"] = "Basic " + base64.b64encode(credential.encode()).decode()
    return proxy.hostname, proxy.port or DEFAULT_PROXY_PORT, headers


def prepare(root, rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a nonempty JSON array")
    jobs = []
    for row in rows:
        rel = row["path"]
        if not isinstance(rel, str):
            raise ValueError("Upload path must be a string")
        rel = rel.removeprefix("render-engine/")
        file = (root / rel).resolve()
        if Path(rel).is_absolute() or not file.is_relative_to(root) or not file.is_file():
            raise ValueError("Upload path must be an existing file inside the workspace")
        # sign_upload answers a null upload_url, and signs nothing, for a file the account already uploaded.
        if row["upload_url"] is None:
            jobs.append((str(file.relative_to(root)), file, None, {}, None))
            continue
        url = urlsplit(row["upload_url"])
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.fragment:
            raise ValueError("Expected an HTTPS signed upload URL")
        _ = url.port
        headers = row.get("headers", {})
        if not isinstance(headers, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) for k, v in headers.items()
        ):
            raise ValueError("Headers must be a string mapping")
        jobs.append((str(file.relative_to(root)), file, url, headers, proxy_for(url)))
    return jobs


def upload(job):
    rel, file, url, headers, proxy = job
    if url is None:
        return {"path": rel, "ok": True, "reused": True}
    conn = None
    try:
        if proxy:
            host, port, tunnel_headers = proxy
            conn = http.client.HTTPSConnection(host, port, timeout=TIMEOUT_SECONDS)
            conn.set_tunnel(url.hostname, url.port, tunnel_headers)
        else:
            conn = http.client.HTTPSConnection(url.hostname, url.port, timeout=TIMEOUT_SECONDS)
        target = url.path or "/"
        if url.query:
            target += "?" + url.query
        conn.putrequest("PUT", target)
        for key, value in headers.items():
            if key.lower() not in ("host", "content-length", "transfer-encoding"):
                conn.putheader(key, value)
        conn.putheader("Content-Length", str(file.stat().st_size))
        conn.endheaders()
        with file.open("rb") as stream:
            while block := stream.read(CHUNK_BYTES):
                conn.send(block)
        response = conn.getresponse()
    except Exception:  # noqa: BLE001 - sanitize every upload failure so signed URLs never leak in tracebacks
        return {"path": rel, "ok": False, "error": "upload_failed"}
    else:
        return {
            "path": rel,
            "ok": 200 <= response.status < 300,
            "status": response.status,
        }
    finally:
        if conn is not None:
            conn.close()


def main():
    try:
        root = Path(sys.argv[1]).resolve(strict=True)
        jobs = prepare(root, json.load(sys.stdin))
    except (IndexError, KeyError, TypeError, ValueError, OSError):
        print(
            json.dumps({"ok": False, "error": "invalid_batch_or_workspace"}, separators=(",", ":"), ensure_ascii=False)
        )
        return 2
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        results = list(pool.map(upload, jobs))
    ok = all(row["ok"] for row in results)
    print(json.dumps({"ok": ok, "files": results}, separators=(",", ":"), ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
