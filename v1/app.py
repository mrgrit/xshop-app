#!/usr/bin/env python3
"""xShop 앱 v1.

경로: /(상품 목록), /health, /login, /logout, /upload, /uploads/<파일>, /static/<파일>.
설정: 환경 변수 DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD(systemd가 /etc/xshop/app.env에서 넣는다).
상태: 상품은 DB, 로그인 세션은 이 프로세스의 메모리, 올린 그림은 이 서버의 디스크(/srv/xshop/uploads).
표준 라이브러리와 PyMySQL(Ubuntu 패키지 python3-pymysql)만 쓴다.
"""
import html
import http.cookies
import os
import re
import secrets
import socket
import threading
import urllib.parse
from email.parser import BytesParser
from email.policy import default as email_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pymysql

VERSION = 'v1'
HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, 'static')
UPLOADS = os.environ.get('XSHOP_UPLOADS', '/srv/xshop/uploads')
PORT = int(os.environ.get('XSHOP_PORT', '80'))
SERVER = socket.gethostname()
USERS = {'test': 'xshop-test'}          # 시험 계정(README)
SESSIONS = {}                           # 세션 ID → 사용자 이름. 서버 메모리에만 둔다
SESSIONS_LOCK = threading.Lock()
MAX_UPLOAD = 5 * 1024 * 1024
TYPES = {'.css': 'text/css; charset=utf-8', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
         '.gif': 'image/gif', '.webp': 'image/webp', '.svg': 'image/svg+xml'}
IMAGE = re.compile(r'\.(png|jpe?g|gif|webp)$', re.I)
# 스타일은 페이지 안에 넣는다. 페이지마다 요청이 하나여야 로드 밸런서의 라운드 로빈으로 새로 고칠 때마다 서버가 바뀐다
with open(os.path.join(STATIC, 'style.css'), encoding='utf-8') as _css:
    STYLE = _css.read()


def connect():
    return pymysql.connect(host=os.environ['DB_HOST'], port=int(os.environ.get('DB_PORT', '3306')),
                           user=os.environ['DB_USER'], password=os.environ['DB_PASSWORD'],
                           database=os.environ['DB_NAME'], charset='utf8mb4', connect_timeout=5, read_timeout=10)


def products():
    with connect() as db, db.cursor() as cur:
        cur.execute('SELECT id, name, price FROM products ORDER BY id')
        return cur.fetchall()


def page(title, body, user=None):
    who = (f'<span>{html.escape(user)} 로그인됨</span> <a href="/logout">로그아웃</a>' if user
           else '<a href="/login">로그인</a>')
    return f'''<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>{html.escape(title)} - xShop</title>
<link rel="icon" href="data:,"><style>{STYLE}</style></head>
<body><header><a class="brand" href="/">xShop</a><span class="server">서버 {html.escape(SERVER)}</span>
<nav><a href="/">상품</a> <a href="/upload">그림 올리기</a> {who}</nav></header>
<main><h1>{html.escape(title)}</h1>{body}</main>
<footer>xShop {VERSION} · 응답한 서버 {html.escape(SERVER)}</footer></body></html>'''


class Handler(BaseHTTPRequestHandler):
    server_version = 'xshop/' + VERSION

    def user(self):
        jar = http.cookies.SimpleCookie(self.headers.get('Cookie', ''))
        sid = jar['xshop_session'].value if 'xshop_session' in jar else None
        with SESSIONS_LOCK:
            return SESSIONS.get(sid) if sid else None

    def send(self, code, body, kind='text/html; charset=utf-8', headers=()):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('X-Served-By', SERVER)
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)

    def redirect(self, where, headers=()):
        self.send(303, '', headers=[('Location', where), *headers])

    def file(self, folder, name):
        path = os.path.realpath(os.path.join(folder, name))
        if not path.startswith(os.path.realpath(folder) + os.sep) or not os.path.isfile(path):
            return self.send(404, page('찾을 수 없음', '<p>없는 파일입니다.</p>', self.user()))
        with open(path, 'rb') as f:
            self.send(200, f.read(), TYPES.get(os.path.splitext(path)[1].lower(), 'application/octet-stream'))

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == '/health':
            return self.send(200, 'ok\n', 'text/plain; charset=utf-8')
        if path == '/':
            return self.home()
        if path == '/login':
            return self.send(200, page('로그인', LOGIN_FORM.format(note=''), self.user()))
        if path == '/logout':
            jar = http.cookies.SimpleCookie(self.headers.get('Cookie', ''))
            if 'xshop_session' in jar:
                with SESSIONS_LOCK:
                    SESSIONS.pop(jar['xshop_session'].value, None)
            return self.redirect('/', [('Set-Cookie', 'xshop_session=; Path=/; Max-Age=0')])
        if path == '/upload':
            return self.uploads_page()
        if path.startswith('/static/'):
            return self.file(STATIC, path[len('/static/'):])
        if path.startswith('/uploads/'):
            return self.file(UPLOADS, path[len('/uploads/'):])
        self.send(404, page('찾을 수 없음', '<p>없는 경로입니다.</p>', self.user()))

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        size = int(self.headers.get('Content-Length') or 0)
        if size > MAX_UPLOAD:
            return self.send(413, page('너무 큼', '<p>5 MB까지 올릴 수 있습니다.</p>', self.user()))
        body = self.rfile.read(size)
        if path == '/login':
            form = urllib.parse.parse_qs(body.decode('utf-8', 'replace'))
            name, password = form.get('username', [''])[0], form.get('password', [''])[0]
            if USERS.get(name) != password:
                note = '<p class="error">사용자 이름이나 암호가 틀렸습니다.</p>'
                return self.send(401, page('로그인', LOGIN_FORM.format(note=note)))
            sid = secrets.token_urlsafe(24)
            with SESSIONS_LOCK:
                SESSIONS[sid] = name
            return self.redirect('/', [('Set-Cookie', f'xshop_session={sid}; Path=/; HttpOnly; SameSite=Lax')])
        if path == '/upload':
            return self.upload(body)
        self.send(404, page('찾을 수 없음', '<p>없는 경로입니다.</p>', self.user()))

    def home(self):
        try:
            rows = products()
        except Exception as problem:   # DB에 닿지 않으면 500으로 알린다
            self.log_message('DB error: %s', problem)
            return self.send(500, page('상품', '<p class="error">DB에서 상품을 읽지 못했습니다.</p>', self.user()))
        items = ''.join(f'<tr><td>{i}</td><td>{html.escape(n)}</td><td class="price">{p:,}원</td></tr>' for i, n, p in rows)
        body = f'<table><thead><tr><th>번호</th><th>상품</th><th>가격</th></tr></thead><tbody>{items}</tbody></table>'
        self.send(200, page('상품 목록', body, self.user()))

    def uploads_page(self, note=''):
        names = sorted(n for n in os.listdir(UPLOADS) if IMAGE.search(n)) if os.path.isdir(UPLOADS) else []
        listed = ''.join(f'<li><a href="/uploads/{urllib.parse.quote(n)}">{html.escape(n)}</a></li>' for n in names)
        body = (f'{note}<form method="post" enctype="multipart/form-data"><input type="file" name="image" accept="image/*"> '
                f'<button>올리기</button></form><h2>이 서버에 있는 그림</h2><ul>{listed or "<li>없음</li>"}</ul>')
        self.send(200, page('그림 올리기', body, self.user()))

    def upload(self, body):
        head = f'Content-Type: {self.headers.get("Content-Type", "")}\r\n\r\n'.encode()
        message = BytesParser(policy=email_policy).parsebytes(head + body)
        part = next((p for p in message.iter_parts() if p.get_param('name', header='content-disposition') == 'image'), None) \
            if message.is_multipart() else None
        original = os.path.basename(part.get_filename() or '') if part else ''
        if not part or not IMAGE.search(original):
            return self.uploads_page('<p class="error">png, jpg, gif, webp 그림 파일을 고릅니다.</p>')
        safe = re.sub(r'[^A-Za-z0-9._-]', '_', original)
        os.makedirs(UPLOADS, exist_ok=True)
        with open(os.path.join(UPLOADS, f'{secrets.token_hex(4)}-{safe}'), 'wb') as f:
            f.write(part.get_payload(decode=True) or b'')
        self.redirect('/upload')


LOGIN_FORM = '''{note}<form method="post" class="login">
<label>사용자 이름 <input name="username" autocomplete="username"></label>
<label>암호 <input name="password" type="password" autocomplete="current-password"></label>
<button>로그인</button></form>'''


if __name__ == '__main__':
    ThreadingHTTPServer(('', PORT), Handler).serve_forever()
