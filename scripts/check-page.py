#!/usr/bin/env python3
"""Check page.html: exists, < 24 KB, balanced script/style, no external URLs, JS parses under node."""
import os, re, shutil, subprocess, sys, tempfile

PAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "page.html")
LIMIT = 24 * 1024
ext = re.compile(r'''(?:src|href)\s*=\s*["']?https?://|\burl\(\s*["']?https?://''')
failures = []


def bad(msg):
    failures.append(msg)


def main():
    if not os.path.isfile(PAGE):
        print(f"FAIL: {PAGE} does not exist")
        return 1
    data = open(PAGE, "rb").read()
    if len(data) >= LIMIT:
        bad(f"page.html is {len(data)} bytes, limit {LIMIT}")
    html = data.decode()
    for tag in ("script", "style"):
        o = len(re.findall(rf"<{tag}[\s>]", html))
        c = html.count(f"</{tag}>")
        if o != c:
            bad(f"unbalanced <{tag}>/</{tag}>: open={o} close={c}")
    urls = ext.findall(html)
    if urls:
        bad(f"external URL(s) in page: {urls}")
    js_valid = False
    m = re.search(r"<script>(.*?)</script>", html, re.S)
    if m:
        if shutil.which("node"):
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as t:
                t.write(m.group(1))
                tmp = t.name
            r = subprocess.run(["node", "--check", tmp], capture_output=True, text=True)
            if r.returncode:
                bad(f"node --check failed:\n{r.stderr.strip()}")
            else:
                js_valid = True
            os.unlink(tmp)
        else:
            print("WARN: node not found, skipped JS parse check")
    elif re.search(r"<script\b[^>]*\bsrc=", html):
        print("INFO: <script src=> tag found; no inline <script> block to check")
    if failures:
        print("FAIL")
        for f in failures:
            print(f"  - {f}")
        return 1
    extra = ", JS valid" if js_valid else ""
    print(f"OK: page.html {len(data)} bytes, balanced, no external URLs{extra}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
