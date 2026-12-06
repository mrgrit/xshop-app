#!/usr/bin/env python3
"""xShop 앱 v2. v1의 경로와 동작을 모두 갖고, B 팩이 요구하는 설정·상태 분리를 더했다.

경로: /(상품 목록, 읽기 DB), /health, /health/db, /about(설정 출처), /login, /logout,
      /order(POST, 주문 쓰기), /orders(내 주문, 쓰기 DB에서 읽음), /upload, /uploads/<파일>, /static/<파일>.

설정은 세 곳에서 읽고, 뒤에 오는 것이 앞의 것을 덮는다.
  1. 환경 변수(systemd가 /etc/xshop/app.env에서 넣는다). v1과 같은 DB_HOST 등.
  2. XSHOP_SECRET_ID가 있으면 Secrets Manager의 그 비밀(JSON: username, password, host, port, dbname).
  3. XSHOP_PARAM_PATH가 있으면 Parameter Store의 그 경로 아래 값(db-host, db-read-host, db-name,
     cache-host, cache-port, session-store, catalog-ttl, static-base-url).
2와 3은 시작할 때 읽고, DB가 암호 오류(1045)를 돌려주면 다시 읽는다(30초에 한 번까지). 역할의 임시 자격 증명을
쓰는 boto3(Ubuntu 패키지 python3-boto3)로 읽는다. 엔드포인트는 AWS_ENDPOINT_URL, 없으면 인스턴스 메타데이터
/xoc/endpoint(실습 클라우드)를 쓴다. 실제 AWS에서는 둘 다 없고 boto3 기본값을 쓴다.

상태: 상품·주문은 DB. 로그인 세션은 session-store가 cache면 캐시(Valkey/Redis), 아니면 이 프로세스의 메모리.
상품 목록은 catalog-ttl(초)이 0보다 크고 캐시가 있으면 캐시 우선 읽기. 올린 그림은 XSHOP_UPLOADS 디렉터리.
"""
import html
import http.cookies
import json
import os
import re
import secrets
import socket
import threading
import time
import urllib.parse
import urllib.request
from email.parser import BytesParser
from email.policy import default as email_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pymysql

VERSION = 'v2'
HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, 'static')
UPLOADS = os.environ.get('XSHOP_UPLOADS', '/srv/xshop/uploads')
PORT = int(os.environ.get('XSHOP_PORT', '80'))
SERVER = socket.gethostname()
USERS = {'test': 'xshop-test'}          # 시험 계정(README)
SESSION_TTL = 8 * 3600                  # 캐시에 둔 세션의 수명(초)
MAX_UPLOAD = 5 * 1024 * 1024
TYPES = {'.css': 'text/css; charset=utf-8', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
         '.gif': 'image/gif', '.webp': 'image/webp', '.svg': 'image/svg+xml'}
IMAGE = re.compile(r'\.(png|jpe?g|gif|webp)$', re.I)
with open(os.path.join(STATIC, 'style.css'), encoding='utf-8') as _css:
    STYLE = _css.read()
METADATA = 'http://169.254.169.254'


# -- 설정 -------------------------------------------------------------------------------------------

PARAMS = {'db-host': 'DB_HOST', 'db-read-host': 'DB_READ_HOST', 'db-name': 'DB_NAME', 'cache-host': 'CACHE_HOST',
          'cache-port': 'CACHE_PORT', 'session-store': 'SESSION_STORE', 'catalog-ttl': 'CATALOG_TTL',
          'static-base-url': 'STATIC_BASE_URL'}
SECRET_KEYS = {'username': 'DB_USER', 'password': 'DB_PASSWORD', 'host': 'DB_HOST', 'port': 'DB_PORT',
               'dbname': 'DB_NAME'}
DEFAULTS = {'DB_PORT': '3306', 'DB_NAME': 'xshop', 'CACHE_PORT': '6379', 'SESSION_STORE': 'server',
            'CATALOG_TTL': '0', 'STATIC_BASE_URL': ''}


class Config:
    """설정 값과 그 출처. 값은 문자열이고, 출처는 /about에 보인다(암호는 보이지 않는다)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.values, self.source, self.errors = {}, {}, []
        self.loaded_at = 0.0
        self.load()

    def load(self):
        values, source, errors = {}, {}, []
        for key, value in DEFAULTS.items():
            values[key], source[key] = value, '기본값'
        for key in set(DEFAULTS) | set(PARAMS.values()) | set(SECRET_KEYS.values()):
            if os.environ.get(key):
                values[key], source[key] = os.environ[key], '환경 변수'
        secret_id, path = os.environ.get('XSHOP_SECRET_ID'), os.environ.get('XSHOP_PARAM_PATH')
        if secret_id or path:
            try:
                session = aws_session()
                if secret_id:
                    reply = session.client('secretsmanager').get_secret_value(SecretId=secret_id)
                    data = json.loads(reply['SecretString'])
                    for name, key in SECRET_KEYS.items():
                        if data.get(name) not in (None, ''):
                            values[key] = str(data[name])
                            source[key] = f'Secrets Manager {secret_id} (버전 {reply.get("VersionId", "?")[:8]})'
                if path:
                    prefix = path if path.endswith('/') else path + '/'
                    pages = session.client('ssm').get_paginator('get_parameters_by_path')
                    for page_ in pages.paginate(Path=prefix, Recursive=False):
                        for item in page_['Parameters']:
                            name = item['Name'][len(prefix):]
                            if name in PARAMS:
                                values[PARAMS[name]] = item['Value']
                                source[PARAMS[name]] = f'Parameter Store {item["Name"]} (버전 {item.get("Version", "?")})'
            except Exception as problem:   # 읽지 못하면 앞 단계의 값으로 계속한다
                errors.append(f'{type(problem).__name__}: {problem}')
        with self.lock:
            self.values, self.source, self.errors, self.loaded_at = values, source, errors, time.time()

    def reload_if_stale(self, seconds=30):
        if time.time() - self.loaded_at >= seconds:
            self.load()
            return True
        return False

    def get(self, key, default=None):
        with self.lock:
            return self.values.get(key, default)


def metadata(path):
    token = urllib.request.urlopen(urllib.request.Request(
        METADATA + '/latest/api/token', method='PUT', headers={'X-aws-ec2-metadata-token-ttl-seconds': '300'}),
        timeout=2).read().decode()
    return urllib.request.urlopen(urllib.request.Request(
        METADATA + path, headers={'X-aws-ec2-metadata-token': token}), timeout=2).read().decode().strip()


def aws_session():
    import boto3   # Secrets Manager나 Parameter Store를 쓸 때만 필요하다
    region = os.environ.get('AWS_REGION') or os.environ.get('AWS_DEFAULT_REGION')
    if not region:
        region = metadata('/latest/meta-data/placement/region')
    if not os.environ.get('AWS_ENDPOINT_URL'):
        try:
            endpoint = metadata('/xoc/endpoint')   # 실습 클라우드만 응답한다
            if endpoint:
                os.environ['AWS_ENDPOINT_URL'] = endpoint
        except Exception:
            pass
    return boto3.session.Session(region_name=region)


CONFIG = Config()


# -- DB ---------------------------------------------------------------------------------------------
# 요청마다 새로 연결한다. 그래서 Multi-AZ 장애 조치 뒤에도 다음 요청은 엔드포인트 이름을 다시 풀어 새 주소로 간다.

def connect(read=False):
    host = (CONFIG.get('DB_READ_HOST') if read else None) or CONFIG.get('DB_HOST')
    try:
        return _connect(host), host
    except pymysql.err.OperationalError as problem:
        if problem.args and problem.args[0] == 1045 and CONFIG.reload_if_stale():   # 암호가 바뀌었으면 다시 읽는다
            host = (CONFIG.get('DB_READ_HOST') if read else None) or CONFIG.get('DB_HOST')
            return _connect(host), host
        raise


def _connect(host):
    return pymysql.connect(host=host, port=int(CONFIG.get('DB_PORT')), user=CONFIG.get('DB_USER'),
                           password=CONFIG.get('DB_PASSWORD'), database=CONFIG.get('DB_NAME'), charset='utf8mb4',
                           connect_timeout=5, read_timeout=10, write_timeout=10, autocommit=True)


def apply_schema():
    """쓰기 DB에 표와 기본 상품을 만든다. 여러 번 실행해도 결과가 같다. DB가 준비될 때까지 다시 시도한다."""
    with open(os.path.join(HERE, 'schema.sql'), encoding='utf-8') as f:
        statements = [s.strip() for s in re.sub(r'--[^\n]*', '', f.read()).split(';') if s.strip()]
    for attempt in range(60):
        try:
            db, _ = connect()
            with db, db.cursor() as cur:
                for statement in statements:
                    cur.execute(statement)
            return
        except Exception as problem:
            print(f'schema: {problem} (다시 시도 {attempt + 1})', flush=True)
            time.sleep(10)


# -- 캐시 -------------------------------------------------------------------------------------------
# Valkey/Redis의 RESP 프로토콜로 GET, SET EX, DEL만 쓴다. 명령마다 새로 연결한다.

def cache_on():
    return bool(CONFIG.get('CACHE_HOST'))


def cache_call(*args):
    sock = socket.create_connection((CONFIG.get('CACHE_HOST'), int(CONFIG.get('CACHE_PORT'))), timeout=2)
    with sock, sock.makefile('rb') as reply:
        out = b'*%d\r\n' % len(args)
        for arg in args:
            data = arg if isinstance(arg, bytes) else str(arg).encode()
            out += b'$%d\r\n%s\r\n' % (len(data), data)
        sock.sendall(out)
        line = reply.readline()
        kind, rest = line[:1], line[1:].rstrip(b'\r\n')
        if kind == b'-':
            raise RuntimeError(rest.decode())
        if kind == b'$':
            size = int(rest)
            return None if size < 0 else reply.read(size + 2)[:-2]
        if kind == b':':
            return int(rest)
        return rest.decode()


# -- 세션 -------------------------------------------------------------------------------------------

LOCAL_SESSIONS, LOCAL_LOCK = {}, threading.Lock()


def session_store():
    return 'cache' if CONFIG.get('SESSION_STORE') == 'cache' and cache_on() else 'server'


def session_get(sid):
    if not sid:
        return None
    if session_store() == 'cache':
        value = cache_call('GET', f'xshop:session:{sid}')
        return value.decode() if value else None
    with LOCAL_LOCK:
        return LOCAL_SESSIONS.get(sid)


def session_put(sid, name):
    if session_store() == 'cache':
        cache_call('SET', f'xshop:session:{sid}', name, 'EX', SESSION_TTL)
    else:
        with LOCAL_LOCK:
            LOCAL_SESSIONS[sid] = name


def session_drop(sid):
    if session_store() == 'cache':
        cache_call('DEL', f'xshop:session:{sid}')
    else:
        with LOCAL_LOCK:
            LOCAL_SESSIONS.pop(sid, None)


# -- 상품과 주문 ------------------------------------------------------------------------------------

CATALOG_KEY = 'xshop:catalog'


def products():
    """(상품 목록, 캐시 표시 HIT/MISS/OFF, 읽은 DB 주소). catalog-ttl이 0보다 크고 캐시가 있으면 캐시 우선 읽기."""
    ttl = int(CONFIG.get('CATALOG_TTL') or 0)
    use_cache = ttl > 0 and cache_on()
    if use_cache:
        try:
            cached = cache_call('GET', CATALOG_KEY)
            if cached:
                return [tuple(r) for r in json.loads(cached)], 'HIT', '-'
        except Exception as problem:   # 캐시가 없어도 DB로 응답한다
            print(f'cache: {problem}', flush=True)
    db, host = connect(read=True)
    with db, db.cursor() as cur:
        cur.execute('SELECT id, name, price FROM products ORDER BY id')
        rows = cur.fetchall()
    if use_cache:
        try:
            cache_call('SET', CATALOG_KEY, json.dumps(rows), 'EX', ttl)
        except Exception as problem:
            print(f'cache: {problem}', flush=True)
    return rows, ('MISS' if use_cache else 'OFF'), host


def place_order(user, product_id):
    db, _ = connect()
    with db, db.cursor() as cur:
        cur.execute('INSERT INTO orders (username, product_id) VALUES (%s, %s)', (user, product_id))


def my_orders(user):
    """방금 넣은 주문이 보여야 하므로 쓰기 DB에서 읽는다(복제본은 늦을 수 있다)."""
    db, host = connect()
    with db, db.cursor() as cur:
        cur.execute('SELECT o.id, p.name, o.created_at FROM orders o JOIN products p ON p.id = o.product_id '
                    'WHERE o.username = %s ORDER BY o.id DESC LIMIT 20', (user,))
        return cur.fetchall(), host


# -- 화면 -------------------------------------------------------------------------------------------

def page(title, body, user=None):
    who = (f'<span>{html.escape(user)} 로그인됨</span> <a href="/orders">내 주문</a> <a href="/logout">로그아웃</a>'
           if user else '<a href="/login">로그인</a>')
    base = CONFIG.get('STATIC_BASE_URL') or ''
    # 기준 주소가 없으면 v1처럼 스타일을 페이지 안에 넣는다(요청 하나). 있으면 그 주소에서 스타일과 로고를 받는다
    style = (f'<link rel="stylesheet" href="{html.escape(base.rstrip("/"))}/static/style.css">' if base
             else f'<style>{STYLE}</style>')
    logo = f'<img class="logo" src="{html.escape(base.rstrip("/"))}/static/logo.svg" alt="">' if base else ''
    return f'''<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>{html.escape(title)} - xShop</title>
<link rel="icon" href="data:,">{style}</head>
<body><header><a class="brand" href="/">{logo}xShop</a><span class="server">서버 {html.escape(SERVER)}</span>
<nav><a href="/">상품</a> <a href="/upload">그림 올리기</a> {who}</nav></header>
<main><h1>{html.escape(title)}</h1>{body}</main>
<footer>xShop {VERSION} · 응답한 서버 {html.escape(SERVER)}</footer></body></html>'''


class Handler(BaseHTTPRequestHandler):
    server_version = 'xshop/' + VERSION

    def sid(self):
        jar = http.cookies.SimpleCookie(self.headers.get('Cookie', ''))
        return jar['xshop_session'].value if 'xshop_session' in jar else None

    def user(self):
        try:
            return session_get(self.sid())
        except Exception as problem:   # 세션 저장소에 닿지 않으면 로그인하지 않은 것으로 본다
            self.log_message('session store error: %s', problem)
            return None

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
            self.send(200, f.read(), TYPES.get(os.path.splitext(path)[1].lower(), 'application/octet-stream'),
                      [('Cache-Control', 'public, max-age=300')] if folder == STATIC else ())

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == '/health':
            return self.send(200, 'ok\n', 'text/plain; charset=utf-8')
        if path == '/health/db':
            return self.health_db()
        if path == '/about':
            return self.about()
        if path == '/':
            return self.home()
        if path == '/login':
            return self.send(200, page('로그인', LOGIN_FORM.format(note=''), self.user()))
        if path == '/logout':
            try:
                session_drop(self.sid()) if self.sid() else None
            except Exception as problem:
                self.log_message('session store error: %s', problem)
            return self.redirect('/', [('Set-Cookie', 'xshop_session=; Path=/; Max-Age=0')])
        if path == '/orders':
            return self.orders()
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
            try:
                session_put(sid, name)
            except Exception as problem:
                self.log_message('session store error: %s', problem)
                return self.send(503, page('로그인', '<p class="error">세션 저장소에 닿지 않습니다.</p>'))
            return self.redirect('/', [('Set-Cookie', f'xshop_session={sid}; Path=/; HttpOnly; SameSite=Lax')])
        if path == '/order':
            return self.order(body)
        if path == '/upload':
            return self.upload(body)
        self.send(404, page('찾을 수 없음', '<p>없는 경로입니다.</p>', self.user()))

    def health_db(self):
        try:
            db, host = connect()
            with db, db.cursor() as cur:
                cur.execute('SELECT 1')
            return self.send(200, f'ok {host}\n', 'text/plain; charset=utf-8')
        except Exception as problem:
            return self.send(503, f'db error: {problem}\n', 'text/plain; charset=utf-8')

    def about(self):
        lines = [f'version {VERSION}', f'server {SERVER}', f'session-store {session_store()}']
        with CONFIG.lock:
            for key in sorted(CONFIG.values):
                shown = '(숨김)' if key == 'DB_PASSWORD' else CONFIG.values[key]
                lines.append(f'{key}={shown}  ← {CONFIG.source.get(key, "?")}')
            lines += [f'error {e}' for e in CONFIG.errors]
            lines.append('loaded ' + time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(CONFIG.loaded_at)))
        self.send(200, '\n'.join(lines) + '\n', 'text/plain; charset=utf-8')

    def home(self):
        user = self.user()
        try:
            rows, cache, host = products()
        except Exception as problem:   # DB에 닿지 않으면 500으로 알린다
            self.log_message('DB error: %s', problem)
            return self.send(500, page('상품', '<p class="error">DB에서 상품을 읽지 못했습니다.</p>', user))
        order = ('<td><form method="post" action="/order"><input type="hidden" name="product" value="{i}">'
                 '<button>주문</button></form></td>') if user else ''
        items = ''.join(f'<tr><td>{i}</td><td>{html.escape(n)}</td><td class="price">{p:,}원</td>{order.format(i=i)}</tr>'
                        for i, n, p in rows)
        head = '<th>번호</th><th>상품</th><th>가격</th>' + ('<th></th>' if user else '')
        body = f'<table><thead><tr>{head}</tr></thead><tbody>{items}</tbody></table>'
        self.send(200, page('상품 목록', body, user), headers=[('X-Cache', cache), ('X-DB-Read', host)])

    def order(self, body):
        user = self.user()
        if not user:
            return self.redirect('/login')
        form = urllib.parse.parse_qs(body.decode('utf-8', 'replace'))
        try:
            place_order(user, int(form.get('product', ['0'])[0]))
        except Exception as problem:
            self.log_message('DB error: %s', problem)
            return self.send(500, page('주문', '<p class="error">주문을 저장하지 못했습니다.</p>', user))
        self.redirect('/orders')

    def orders(self):
        user = self.user()
        if not user:
            return self.redirect('/login')
        try:
            rows, host = my_orders(user)
        except Exception as problem:
            self.log_message('DB error: %s', problem)
            return self.send(500, page('내 주문', '<p class="error">주문을 읽지 못했습니다.</p>', user))
        items = ''.join(f'<tr><td>{i}</td><td>{html.escape(n)}</td><td>{t:%Y-%m-%d %H:%M:%S}</td></tr>' for i, n, t in rows)
        body = (f'<table><thead><tr><th>주문 번호</th><th>상품</th><th>시각(UTC)</th></tr></thead>'
                f'<tbody>{items or "<tr><td colspan=3>없음</td></tr>"}</tbody></table>')
        self.send(200, page('내 주문', body, user), headers=[('X-DB-Read', host)])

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
    for problem in CONFIG.errors:
        print(f'config: {problem}', flush=True)
    threading.Thread(target=apply_schema, daemon=True).start()
    ThreadingHTTPServer(('', PORT), Handler).serve_forever()
