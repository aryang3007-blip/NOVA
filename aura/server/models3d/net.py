"""Shared HTTP for models3d: capped reads, test seams, honest errors."""

import json
import urllib.request
import urllib.error

UA = {"User-Agent": "AURA-models3d/1.0"}

# Test seams — when set, network is never touched.
JSON_GET = None   # fn(url, headers, timeout) -> (status, dict)
JSON_POST = None  # fn(url, payload, headers, timeout) -> (status, dict)
BIN_GET = None    # fn(url, headers, timeout, max_bytes) -> (status, bytes)


class NetError(Exception):
    pass


def _read_capped(resp, max_bytes):
    chunks = []
    left = max_bytes
    while left > 0:
        b = resp.read(min(65536, left))
        if not b:
            break
        chunks.append(b)
        left -= len(b)
    return b"".join(chunks)


def json_get(url, headers=None, timeout=30):
    if JSON_GET is not None:
        return JSON_GET(url, headers or {}, timeout)
    req = urllib.request.Request(url, headers=dict(UA, **(headers or {})))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(_read_capped(r, 1 << 20))
    except urllib.error.HTTPError as e:
        raise NetError("HTTP %s for %s" % (e.code, url))
    except Exception as e:
        raise NetError("%s: %s" % (type(e).__name__, e))


def json_post(url, payload, headers=None, timeout=60):
    if JSON_POST is not None:
        return JSON_POST(url, payload, headers or {}, timeout)
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={**UA, "Content-Type": "application/json",
                 **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(_read_capped(r, 1 << 20))
    except urllib.error.HTTPError as e:
        raise NetError("HTTP %s for %s" % (e.code, url))
    except Exception as e:
        raise NetError("%s: %s" % (type(e).__name__, e))


def bin_get(url, headers=None, timeout=120, max_bytes=200 << 20):
    if BIN_GET is not None:
        return BIN_GET(url, headers or {}, timeout, max_bytes)
    req = urllib.request.Request(url, headers=dict(UA, **(headers or {})))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, _read_capped(r, max_bytes)
    except urllib.error.HTTPError as e:
        raise NetError("HTTP %s for %s" % (e.code, url))
    except Exception as e:
        raise NetError("%s: %s" % (type(e).__name__, e))
