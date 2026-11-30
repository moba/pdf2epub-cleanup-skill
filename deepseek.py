#!/usr/bin/env python3
"""Shared DeepSeek client for the pdf2epub cleanup helpers.

Why DeepSeek and not Claude: alt text and OCR proofreading are *bulk* passes
(hundreds of calls per book) and are billed separately from the Claude Code
subscription. A whole book costs cents here.

Model facts, verified 2026-09-11 against GET https://api.deepseek.com/models:

    deepseek-flash    the current V4.1 Flash. Text AND vision. Default.
    deepseek-v4-pro   stronger, ~4x the price; from 2026-09-14 DeepSeek routes
                      it to V4.1 Flash anyway, so there is little reason to use
                      it. Reach for it only if flash is visibly wrong.

    The dated ids (deepseek-v4.1-flash-expires-on-MMDD) EXPIRE and start
    returning "The supported API model names are ...". Never hard-code one.
    The /models list is also not exhaustive -- probe a name before believing
    it does not exist.

Both are REASONING models: reasoning_tokens are billed as completion tokens and
count against max_tokens. With too small a budget the whole allowance goes to
reasoning and `content` comes back EMPTY. Measured: at max_tokens=4000 with
15 KB text chunks, 111 of 142 chunks returned nothing. Budget ~12000 for text
chunks and >=1500 for a single-image alt text call.

Pricing per 1M tokens (2026-09-11, peak rates used for estimates -- off-peak is
half): deepseek-flash  in $0.30 miss / $0.006 hit, out $1.20.
       deepseek-v4-pro in $1.32 miss / $0.044 hit, out $3.96.

Usage:
    set -a; . ~/.claude/secrets/deepseek.env; set +a
    python3 -c 'import deepseek; print(deepseek.models())'
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request

API_URL = "https://api.deepseek.com/chat/completions"
MODELS_URL = "https://api.deepseek.com/models"
DEFAULT_MODEL = "deepseek-flash"
SECRETS = os.path.expanduser(
    os.environ.get("DEEPSEEK_ENV_FILE", "~/.claude/secrets/deepseek.env"))

# per 1M tokens, peak rates (conservative for estimates)
PRICE = {
    "deepseek-flash": {"miss": 0.30, "hit": 0.006, "out": 1.20},
    "deepseek-v4-pro": {"miss": 1.32, "hit": 0.044, "out": 3.96},
}


def api_key() -> str:
    """Env var first, then the dotenv file ($DEEPSEEK_ENV_FILE, default
    ~/.claude/secrets/deepseek.env). Keys are never written to disk here."""
    for var in ("DEEPSEEK_API_KEY", "DEEPSEEK_KEY"):
        if os.environ.get(var):
            return os.environ[var]
    if os.path.exists(SECRETS):
        with open(SECRETS, encoding="utf-8") as fh:
            for line in fh:
                m = re.match(r"\s*(?:export\s+)?(\w+)\s*=\s*(.+?)\s*$", line)
                if m and "KEY" in m.group(1).upper():
                    return m.group(2).strip("\"'")
    sys.exit("no DeepSeek key: set DEEPSEEK_API_KEY or populate " + SECRETS)


def models() -> list:
    req = urllib.request.Request(
        MODELS_URL, headers={"Authorization": "Bearer " + api_key()}
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return [m["id"] for m in json.load(resp)["data"]]


class Usage:
    """Thread-safe token/cost accumulator."""

    def __init__(self, model: str = DEFAULT_MODEL):
        self.model = model
        self.lock = threading.Lock()
        self.calls = self.miss = self.hit = self.out = self.reasoning = 0

    def add(self, u: dict) -> None:
        with self.lock:
            self.calls += 1
            self.hit += u.get("prompt_cache_hit_tokens", 0) or 0
            self.miss += u.get("prompt_cache_miss_tokens", 0) or (
                u.get("prompt_tokens", 0) - (u.get("prompt_cache_hit_tokens", 0) or 0)
            )
            self.out += u.get("completion_tokens", 0) or 0
            self.reasoning += (
                (u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0
            )

    def cost(self) -> float:
        p = PRICE.get(self.model, PRICE[DEFAULT_MODEL])
        return (
            self.miss * p["miss"] + self.hit * p["hit"] + self.out * p["out"]
        ) / 1_000_000

    def report(self) -> str:
        return (
            "%s: %d calls, in %d (cached %d), out %d (reasoning %d) "
            "=> ~$%.3f at peak rates"
            % (self.model, self.calls, self.miss + self.hit, self.hit,
               self.out, self.reasoning, self.cost())
        )


def call(messages, model=DEFAULT_MODEL, max_tokens=12000, usage=None,
         json_mode=False, temperature=0, attempts=5, timeout=600):
    """One chat completion. Returns the assistant text ('' on give-up).

    Retries on transport errors AND on empty content (the reasoning-budget
    failure): the retry doubles max_tokens, which is what actually fixes it.
    """
    key = api_key()
    budget = max_tokens
    last = None
    for attempt in range(attempts):
        body = {
            "model": model,
            "max_tokens": budget,
            "temperature": temperature,
            "messages": messages,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        req = urllib.request.Request(
            API_URL,
            data=json.dumps(body).encode(),
            headers={"Authorization": "Bearer " + key,
                     "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.load(resp)
            if usage is not None:
                usage.add(payload.get("usage") or {})
            text = (payload["choices"][0]["message"].get("content") or "").strip()
            if text:
                return text
            last = "empty content (reasoning ate the budget)"
            budget *= 2
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:200]
            last = "HTTP %s %s" % (exc.code, detail)
            if exc.code in (401, 404):
                sys.exit("DeepSeek: " + last)
            time.sleep(3 * (attempt + 1))
        except Exception as exc:  # noqa: BLE001
            last = repr(exc)
            time.sleep(3 * (attempt + 1))
    sys.stderr.write("give up after %d attempts: %s\n" % (attempts, last))
    return ""


def parse_json(text: str):
    """Tolerant JSON extraction from a model reply (fenced or bare)."""
    if not text:
        return None
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        m = re.search(r"[\[{].*[\]}]", t, re.S)
        if not m:
            return None
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            return None


if __name__ == "__main__":
    print("\n".join(models()))
