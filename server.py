#!/usr/bin/env python3
"""LinkedIn Post Studio — Local Server"""

import http.server
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
import webbrowser
from datetime import date
from pathlib import Path
from urllib.parse import urlparse, parse_qs

CHROME_PATHS = [
    r'C:\Program Files\Google\Chrome\Application\chrome.exe',
    r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
    os.path.expandvars(r'%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe'),
]

def find_chrome():
    return next((p for p in CHROME_PATHS if os.path.exists(p)), None)

BASE_DIR    = Path(__file__).parent
POSTS_DIR   = BASE_DIR / 'posts'
STATUS_FILE = POSTS_DIR / 'status.json'
TOPICS_FILE = BASE_DIR / 'topic_queue.json'
UI_FILE     = BASE_DIR / 'ui' / 'index.html'
PORT        = 8765


# ── DATA HELPERS ────────────────────────────────────────────────────────────

def load_status():
    try: return json.loads(STATUS_FILE.read_text(encoding='utf-8'))
    except: return {}

def save_status(data):
    STATUS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')

def load_topics():
    try: return json.loads(TOPICS_FILE.read_text(encoding='utf-8'))
    except: return []

def save_topics(data):
    TOPICS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')

def get_topic(raw):
    m = re.search(r'^Topic:\s*(.+)$', raw, re.MULTILINE)
    return m.group(1).strip() if m else 'LinkedIn Post'


def extract_infographic_data(raw):
    """Pull topic, hook, bullets, takeaway, hashtags from post txt."""
    topic = get_topic(raw)

    # Hook A text (lines after "A) [" until blank line or B) [)
    hook = ''
    m = re.search(r'A\)\s*\[[^\]]+\]\s*\n([\s\S]+?)(?=\n\n[B-C]\)\s*\[|\n━)', raw)
    if m:
        hook = ' '.join(m.group(1).strip().split('\n')[:2])

    # Arrow bullets from full post section
    parts = re.split(r'━{10,}', raw)
    post_body = ''
    state = 'find_label'
    for p in parts:
        if state == 'find_label' and 'FULL POST' in p:
            state = 'next'
        elif state == 'next':
            if 'WORD COUNT' not in p and 'ENGAGEMENT' not in p:
                post_body = p
            break

    bullets = re.findall(r'→\s*(.+)', post_body)[:4]
    bold_m  = re.search(r'\*\*(.+?)\*\*', post_body)
    takeaway = bold_m.group(1).strip() if bold_m else ''
    hashtags = re.findall(r'#\w+', post_body)[:5]

    return {'topic': topic, 'hook': hook, 'bullets': bullets,
            'takeaway': takeaway, 'hashtags': hashtags}


# ── THEME SYSTEM ─────────────────────────────────────────────────────────────

THEMES = {
    'finance': {
        'bg': '#040B14', 'left_bg': '#060F1E',
        'accent': '#B8873A', 'accent2': '#FFB84D',
        'stripe': 'linear-gradient(90deg,#1A3A5C 0%,#B8873A 50%,#1A3A5C 100%)',
        'grid': 'rgba(184,135,58,0.06)',
        'cat': 'FINANCIAL INTELLIGENCE',
    },
    'leadership': {
        'bg': '#0C0802', 'left_bg': '#110D04',
        'accent': '#C2780E', 'accent2': '#FBBF24',
        'stripe': 'linear-gradient(90deg,#78350F 0%,#FBBF24 50%,#78350F 100%)',
        'grid': 'rgba(194,120,14,0.06)',
        'cat': 'LEADERSHIP SIGNAL',
    },
    'ai': {
        'bg': '#030810', 'left_bg': '#050C1A',
        'accent': '#0077B5', 'accent2': '#00D4FF',
        'stripe': 'linear-gradient(90deg,#0077B5 0%,#00D4FF 55%,#004D8C 100%)',
        'grid': 'rgba(0,212,255,0.05)',
        'cat': 'AI ENGINEERING SIGNAL',
    },
    'default': {
        'bg': '#070A14', 'left_bg': '#0B101F',
        'accent': '#0077B5', 'accent2': '#00B4F5',
        'stripe': 'linear-gradient(90deg,#0077B5 0%,#00B4F5 55%,#005896 100%)',
        'grid': 'rgba(0,119,181,0.06)',
        'cat': 'AI ENGINEERING INSIGHTS',
    },
}

def detect_theme(topic, body=''):
    text = (topic + ' ' + body).lower()
    scores = {
        'finance':    sum(1 for w in ['bank','financ','fintech','goldman','blackstone','wall street','invest','capital','fund','equity','hedge','asset','wealth','trading','billion','venture'] if w in text),
        'leadership': sum(1 for w in ['lead','manag','career','team','culture','mentor','execut','director','strategy','growth','hire','people'] if w in text),
        'ai':         sum(1 for w in ['ai','agent','model','claude','gpt','openai','anthropic','llm','ml','neural','prompt','generat','inferenc','token','benchmark','reasoning'] if w in text),
    }
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else 'default'

def extract_key_stat(raw):
    for pat in [
        r'\$[\d,.]+\s*(?:billion|million|trillion)\b',
        r'\$[\d,.]+[BMT]\b',
        r'\d+(?:\.\d+)?\s*[Xx×](?=\s|$)',
        r'\d+(?:\.\d+)?\s*%',
        r'\d{1,3}(?:,\d{3})+',
    ]:
        m = re.search(pat, raw, re.IGNORECASE)
        if m:
            s = m.group(0).strip().rstrip('.,;')
            if 2 <= len(s) <= 14:
                return s
    return None


def generate_infographic_html(raw, post_date='', export_mode=False):
    d    = extract_infographic_data(raw)
    topic    = d['topic']
    hook     = d['hook']
    bullets  = d['bullets']
    takeaway = d['takeaway']
    hashtags = d['hashtags']

    def esc(s): return (s or '').replace('&','&amp;').replace('<','&lt;').replace('>','&gt;').replace('"','&quot;')

    # Theme + stat
    p        = THEMES.get(detect_theme(topic, raw), THEMES['default'])
    key_stat = extract_key_stat(raw)

    title_txt    = esc(topic if len(topic) <= 80 else topic[:77] + '…')
    hook_txt     = esc(hook  if len(hook)  <= 150 else hook[:147] + '…')
    takeaway_txt = esc(takeaway if len(takeaway) <= 160 else takeaway[:157] + '…')
    date_label   = post_date or date.today().strftime('%B %d, %Y')

    if export_mode:
        body_css   = f'width:1200px;height:628px;margin:0;padding:0;overflow:hidden;background:{p["bg"]};'
        fit_script = ''
    else:
        body_css   = f'width:100%;height:100%;background:{p["bg"]};display:flex;align-items:center;justify-content:center;overflow:hidden;'
        fit_script = """<script>
  function fit() {
    var c = document.getElementById('card');
    var s = Math.min(window.innerWidth/1200, window.innerHeight/628) * 0.96;
    c.style.transform = 'scale(' + s + ')';
  }
  fit(); window.addEventListener('resize', fit);
</script>"""

    # Numbered insight rows with extending rule line
    bs       = bullets[:3]
    nums_html = ''
    for i, b in enumerate(bs, 1):
        nums_html += (
            f'<div class="ins-item">'
            f'<div class="ins-hdr"><span class="ins-num">{i:02d}</span>'
            f'<div class="ins-rule"></div></div>'
            f'<div class="ins-body">{esc(b)}</div>'
            f'</div>'
        )

    tags_html = ''.join(f'<span class="tc">{esc(t)}</span>' for t in hashtags)

    # Optional big key stat block
    stat_html = ''
    if key_stat:
        stat_html = (
            f'<div class="stat-blk">'
            f'<div class="stat-num">{esc(key_stat)}</div>'
            f'<div class="stat-rule"></div>'
            f'</div>'
        )

    # Optional fallback: if no bullets, show hook text large on the right
    if not bs and hook_txt:
        right_content = f'''
      <div class="big-quote">
        <div class="bq-mark">"</div>
        <div class="bq-text">{hook_txt}</div>
      </div>'''
    else:
        right_content = f'''
      <div class="sec-lbl">{p["cat"][:14] or "KEY SIGNALS"} · SIGNALS</div>
      <div class="insights">{nums_html}</div>'''

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<style>
* {{box-sizing:border-box;margin:0;padding:0}}
html,body {{{body_css}}}
.card {{
  width:1200px;height:628px;
  font-family:-apple-system,'Segoe UI','Helvetica Neue',Arial,sans-serif;
  background:{p['bg']};
  display:flex;flex-direction:column;
  transform-origin:center center;flex-shrink:0;overflow:hidden;
}}

/* Accent stripe */
.stripe {{height:5px;flex-shrink:0;background:{p['stripe']};}}

.body {{flex:1;display:flex;overflow:hidden;}}

/* ── LEFT PANEL ── */
.left {{
  width:420px;flex-shrink:0;
  padding:30px 34px 24px;
  background:{p['left_bg']};
  border-right:1px solid {p['accent']}28;
  display:flex;flex-direction:column;
  position:relative;overflow:hidden;
}}
/* Blueprint dot grid */
.left::before {{
  content:'';position:absolute;inset:0;pointer-events:none;
  background-image:
    radial-gradient({p['grid']} 1px,transparent 1px);
  background-size:28px 28px;
  background-position:0 0;
}}
/* Corner accent: top-right glow */
.left::after {{
  content:'';position:absolute;top:-60px;right:-60px;
  width:200px;height:200px;
  background:radial-gradient({p['accent']}22,transparent 70%);
  pointer-events:none;
}}

.brand {{
  display:flex;align-items:center;gap:8px;
  margin-bottom:18px;position:relative;z-index:1;
}}
.brand-icon {{
  width:24px;height:24px;background:{p['accent']};border-radius:4px;
  display:flex;align-items:center;justify-content:center;
  font-family:Georgia,serif;font-style:italic;font-weight:900;
  font-size:12px;color:white;flex-shrink:0;
}}
.brand-lbl {{
  font-size:7.5px;font-weight:800;letter-spacing:2.5px;
  text-transform:uppercase;color:rgba(255,255,255,0.28);
}}
.cat {{
  font-size:8.5px;font-weight:800;letter-spacing:2.2px;
  text-transform:uppercase;color:{p['accent2']};
  margin-bottom:10px;position:relative;z-index:1;
}}
.title {{
  font-family:Georgia,'Times New Roman',serif;
  font-size:24px;font-weight:700;line-height:1.4;
  color:#FFFFFF;position:relative;z-index:1;
  overflow:hidden;
  display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;
  margin-bottom:2px;
}}
.spc {{flex:1;min-height:4px;}}
/* Big key stat */
.stat-blk {{
  margin:14px 0 0;position:relative;z-index:1;flex-shrink:0;
}}
.stat-num {{
  font-family:Georgia,'Times New Roman',serif;
  font-size:40px;font-weight:700;line-height:1;
  color:{p['accent2']};letter-spacing:-1px;
}}
.stat-rule {{
  height:2px;width:60px;margin-top:8px;
  background:linear-gradient(90deg,{p['accent']},transparent);
}}
/* Hook quote */
.hook-q {{
  font-size:11.5px;line-height:1.65;
  color:rgba(255,255,255,0.48);
  border-left:2px solid {p['accent']};padding-left:10px;
  margin:12px 0 0;position:relative;z-index:1;
  overflow:hidden;
  display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;
}}
.meta {{position:relative;z-index:1;margin-top:auto;padding-top:14px;}}
.meta-handle {{font-size:10.5px;font-weight:600;color:{p['accent']};}}
.meta-date {{font-size:9.5px;color:rgba(255,255,255,0.25);margin-top:2px;}}

/* ── RIGHT PANEL ── */
.right {{
  flex:1;padding:26px 34px 20px 28px;
  background:{p['bg']};
  display:flex;flex-direction:column;overflow:hidden;
}}
.sec-lbl {{
  font-size:7.5px;font-weight:800;letter-spacing:3.5px;
  text-transform:uppercase;color:rgba(255,255,255,0.2);
  padding-bottom:8px;
  border-bottom:1px solid rgba(255,255,255,0.06);
  margin-bottom:14px;flex-shrink:0;
}}
/* Numbered insights */
.insights {{display:flex;flex-direction:column;flex:1;overflow:hidden;gap:2px;}}
.ins-item {{margin-bottom:10px;}}
.ins-hdr {{display:flex;align-items:center;gap:10px;margin-bottom:5px;}}
.ins-num {{
  font-family:'Courier New',Consolas,monospace;
  font-size:32px;font-weight:700;color:{p['accent']};
  line-height:1;flex-shrink:0;letter-spacing:-1px;
}}
.ins-rule {{
  height:1px;flex:1;
  background:linear-gradient(90deg,{p['accent']}44,transparent);
}}
.ins-body {{
  font-size:13.5px;line-height:1.55;
  color:rgba(255,255,255,0.82);
  overflow:hidden;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;
}}
/* Takeaway */
.takeaway {{
  background:linear-gradient(135deg,{p['accent']} 0%,{p['accent']}99 100%);
  border-radius:7px;padding:11px 14px;
  margin:10px 0 8px;position:relative;overflow:hidden;flex-shrink:0;
}}
.takeaway::before {{
  content:'"';position:absolute;top:-20px;left:6px;
  font-size:72px;font-family:Georgia,serif;
  color:rgba(255,255,255,0.08);line-height:1;
}}
.tk-txt {{
  font-size:12px;font-weight:600;line-height:1.55;
  color:rgba(255,255,255,0.96);position:relative;
  overflow:hidden;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;
}}
/* Tags */
.tags {{display:flex;flex-wrap:wrap;gap:5px;flex-shrink:0;}}
.tc {{
  font-size:9px;font-weight:500;color:rgba(255,255,255,0.32);
  padding:3px 8px;border:1px solid rgba(255,255,255,0.08);
  border-radius:9px;background:rgba(255,255,255,0.03);
}}
/* Big quote fallback */
.big-quote {{
  flex:1;display:flex;flex-direction:column;
  justify-content:center;padding:10px 0;
}}
.bq-mark {{
  font-family:Georgia,serif;font-size:72px;
  color:{p['accent']};line-height:0.8;margin-bottom:10px;
}}
.bq-text {{
  font-family:Georgia,serif;font-size:22px;font-weight:700;
  line-height:1.5;color:rgba(255,255,255,0.9);
  overflow:hidden;
  display:-webkit-box;-webkit-line-clamp:5;-webkit-box-orient:vertical;
}}
</style>
</head>
<body>
<div class="card" id="card">
  <div class="stripe"></div>
  <div class="body">

    <div class="left">
      <div class="brand">
        <div class="brand-icon">in</div>
        <span class="brand-lbl">LinkedIn · AI Engineering</span>
      </div>
      <div class="cat">{p['cat']}</div>
      <div class="title">{title_txt}</div>
      {stat_html}
      {f'<div class="hook-q">{hook_txt}</div>' if hook_txt else ''}
      <div class="spc"></div>
      <div class="meta">
        <div class="meta-handle">linkedin.com/in/sairam356</div>
        <div class="meta-date">{date_label}</div>
      </div>
    </div>

    <div class="right">
      {right_content}
      {f'<div class="takeaway"><div class="tk-txt">{takeaway_txt}</div></div>' if takeaway_txt else ''}
      {f'<div class="tags">{tags_html}</div>' if tags_html else ''}
    </div>

  </div>
</div>
{fit_script}
</body>
</html>"""

def capture_infographic_png(date_str):
    """Render infographic to PNG via Chrome headless. Returns (bytes, None) or (None, error_str)."""
    chrome = find_chrome()
    if not chrome:
        return None, 'Chrome not found — install Google Chrome to enable PNG download'
    if not (POSTS_DIR / f'{date_str}.txt').exists():
        return None, 'Post file not found'

    tmp_dir = Path(tempfile.mkdtemp())
    try:
        png_file = tmp_dir / 'infographic.png'
        # Fetch from the running server using ?export=1 so no file:// URI issues
        url = f'http://localhost:{PORT}/api/image/{date_str}?export=1'
        cmd = [
            chrome,
            '--headless',
            '--disable-gpu',
            '--no-sandbox',
            '--disable-dev-shm-usage',
            '--no-first-run',
            '--disable-extensions',
            '--force-device-scale-factor=1',
            '--run-all-compositor-stages-before-draw',
            f'--screenshot={str(png_file)}',
            '--window-size=1200,628',
            '--hide-scrollbars',
            url,
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=25)
        if png_file.exists():
            return png_file.read_bytes(), None
        err = result.stderr.decode('utf-8', errors='ignore')[:300]
        return None, f'Chrome produced no output. stderr: {err or "(empty)"}'
    except subprocess.TimeoutExpired:
        return None, 'Chrome timed out after 25s'
    except Exception as e:
        return None, str(e)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def next_pending_topic():
    """Return the oldest queued topic, or None."""
    for t in load_topics():
        if t.get('status') == 'queued':
            return t
    return None

def mark_topic_used(topic_id):
    topics = load_topics()
    for t in topics:
        if t['id'] == topic_id:
            t['status'] = 'used'
            break
    save_topics(topics)


# ── HTTP HANDLER ─────────────────────────────────────────────────────────────

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_): pass

    def _json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(body)

    def _html(self):
        body = UI_FILE.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        n = int(self.headers.get('Content-Length', 0))
        return json.loads(self.rfile.read(n).decode('utf-8'))

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, DELETE')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path

        if path in ('/', '/index.html'):
            self._html()

        elif path == '/api/today':
            d = date.today().strftime('%Y-%m-%d')
            f = POSTS_DIR / f'{d}.txt'
            if f.exists():
                raw = f.read_text(encoding='utf-8')
                self._json({'date': d, 'topic': get_topic(raw),
                            'status': load_status().get(d, 'pending'), 'raw': raw})
            else:
                self._json({'error': 'No post today', 'date': d}, 404)

        elif path == '/api/posts':
            status = load_status()
            posts = []
            if POSTS_DIR.exists():
                for f in sorted(POSTS_DIR.glob('*.txt'), reverse=True):
                    if re.match(r'\d{4}-\d{2}-\d{2}$', f.stem):
                        raw = f.read_text(encoding='utf-8')
                        posts.append({'date': f.stem, 'topic': get_topic(raw),
                                      'status': status.get(f.stem, 'pending')})
            self._json(posts)

        elif path.startswith('/api/post/'):
            d = path.rstrip('/').split('/')[-1]
            if not re.match(r'\d{4}-\d{2}-\d{2}$', d):
                self._json({'error': 'Bad date'}, 400); return
            f = POSTS_DIR / f'{d}.txt'
            if f.exists():
                raw = f.read_text(encoding='utf-8')
                self._json({'date': d, 'topic': get_topic(raw),
                            'status': load_status().get(d, 'pending'), 'raw': raw})
            else:
                self._json({'error': 'Not found'}, 404)

        elif path.startswith('/api/image/'):
            d = path.rstrip('/').split('/')[-1]
            if not re.match(r'\d{4}-\d{2}-\d{2}$', d):
                self._json({'error': 'Bad date'}, 400); return
            f = POSTS_DIR / f'{d}.txt'
            if not f.exists():
                self._json({'error': 'Post not found'}, 404); return
            raw = f.read_text(encoding='utf-8')
            from datetime import datetime
            try:
                dt = datetime.strptime(d, '%Y-%m-%d')
                dl = dt.strftime('%B %d, %Y')
            except Exception:
                dl = d
            qs      = parse_qs(urlparse(self.path).query)
            export  = qs.get('export', ['0'])[0] == '1'
            html = generate_infographic_html(raw, dl, export_mode=export)
            body = html.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        elif path.startswith('/api/download/'):
            d = path.rstrip('/').split('/')[-1]
            if not re.match(r'\d{4}-\d{2}-\d{2}$', d):
                self._json({'error': 'Bad date'}, 400); return
            png_data, err = capture_infographic_png(d)
            if err:
                self._json({'error': err}, 500); return
            self.send_response(200)
            self.send_header('Content-Type', 'image/png')
            self.send_header('Content-Length', str(len(png_data)))
            self.send_header('Content-Disposition', f'attachment; filename="linkedin-{d}.png"')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(png_data)

        elif path == '/api/topics':
            self._json(load_topics())

        elif path == '/api/topics/next':
            t = next_pending_topic()
            self._json(t or {})

        else:
            self.send_response(404); self.end_headers()

    def do_POST(self):
        path = urlparse(self.path).path

        if path == '/api/status':
            body = self._read_body()
            s = load_status()
            s[body['date']] = body['status']
            save_status(s)
            self._json({'ok': True})

        elif path == '/api/topics':
            body = self._read_body()
            topic_text = (body.get('topic') or '').strip()
            if not topic_text:
                self._json({'error': 'Empty topic'}, 400); return
            new_topic = {
                'id': str(uuid.uuid4())[:8],
                'topic': topic_text,
                'added': date.today().strftime('%Y-%m-%d'),
                'status': 'queued'
            }
            topics = load_topics()
            topics.insert(0, new_topic)
            save_topics(topics)
            self._json(new_topic, 201)

        elif path.startswith('/api/topics/') and path.endswith('/used'):
            tid = path.split('/')[-2]
            mark_topic_used(tid)
            self._json({'ok': True})

        else:
            self.send_response(404); self.end_headers()

    def do_DELETE(self):
        path = urlparse(self.path).path
        if path.startswith('/api/topics/'):
            tid = path.rstrip('/').split('/')[-1]
            topics = [t for t in load_topics() if t['id'] != tid]
            save_topics(topics)
            self._json({'ok': True})
        else:
            self.send_response(404); self.end_headers()


def _open_browser():
    import time; time.sleep(1.2)
    webbrowser.open(f'http://localhost:{PORT}')


if __name__ == '__main__':
    POSTS_DIR.mkdir(parents=True, exist_ok=True)
    (BASE_DIR / 'ui').mkdir(exist_ok=True)

    srv = http.server.HTTPServer(('localhost', PORT), Handler)
    print('┌─────────────────────────────────────┐')
    print('│  LinkedIn Post Studio               │')
    print(f'│  http://localhost:{PORT}             │')
    print('│  Ctrl+C to stop                     │')
    print('└─────────────────────────────────────┘')

    threading.Thread(target=_open_browser, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\nStopped.')
