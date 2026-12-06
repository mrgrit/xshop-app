# xShop 앱

xOC Range 클라우드 과정 교재의 가상 쇼핑몰 xShop의 웹 앱이다. 교재의 시작 템플릿 사용자 데이터가 웹 서버 인스턴스(Ubuntu 24.04)에서 이 패키지를 내려받아 설치한다.

## 내려받기

릴리스의 `xshop-app.tar.gz`를 쓴다. 버전마다 주소가 고정된다.

| 버전 | 쓰는 곳 | 주소 |
|---|---|---|
| v1.0.0 | A 팩 「클라우드 기초」 12장 | `https://github.com/mrgrit/xshop-app/releases/download/v1.0.0/xshop-app.tar.gz` |
| v2.0.0 | B 팩 「웹 서비스 아키텍처 심화」 | `https://github.com/mrgrit/xshop-app/releases/download/v2.0.0/xshop-app.tar.gz` |

```
curl -fsSL https://github.com/mrgrit/xshop-app/releases/download/v2.0.0/xshop-app.tar.gz -o /tmp/xshop-app.tar.gz
```

## v1이 하는 일

| 경로 | 동작 | 상태를 두는 곳 |
|---|---|---|
| `/` | DB의 `products` 표를 읽어 상품 목록을 보인다. 화면 위와 아래에 응답한 서버의 호스트 이름을 적는다. DB에 닿지 않으면 500 | DB |
| `/health` | 200과 `ok`. DB를 확인하지 않는다 | 없음 |
| `/login`, `/logout` | 시험 계정 `test` / 암호 `xshop-test`로 로그인한다. 세션 ID를 쿠키 `xshop_session`에 준다 | 서버 메모리 |
| `/upload` | png·jpg·gif·webp 그림을 5 MB까지 올리고, 이 서버에 있는 그림 목록을 보인다. `/uploads/<파일>`로 내려준다 | 서버 디스크 `/srv/xshop/uploads` |
| `/static/<파일>` | 스타일 시트 | 패키지 |

모든 응답에 `X-Served-By: <호스트 이름>` 헤더가 붙는다.

## 패키지 안

| 파일 | 내용 |
|---|---|
| `install.sh` | `python3-pymysql` 설치, 시스템 사용자 `xshop`, `/srv/xshop/uploads`, systemd 유닛 설치. 앱을 시작하지 않는다 |
| `xshop.service` | 서비스 `xshop`. `/etc/xshop/app.env`를 환경 변수로 읽고 사용자 `xshop`으로 포트 80에서 실행한다 |
| `app.py` | 앱. 표준 라이브러리와 PyMySQL만 쓴다 |
| `schema.sql` | `products` 표와 기본 상품 다섯 개. 여러 번 실행해도 결과가 같다 |
| `static/style.css` | 화면 스타일 |

설정 키(`/etc/xshop/app.env`): `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`. 선택: `XSHOP_PORT`(기본 80), `XSHOP_UPLOADS`(기본 `/srv/xshop/uploads`).

설치 순서(교재의 사용자 데이터와 같다):

```
mkdir -p /opt/xshop
tar -xzf /tmp/xshop-app.tar.gz -C /opt/xshop
/opt/xshop/install.sh
# /etc/xshop/app.env 작성 뒤
mysql -h "$DB_HOST" -u "$DB_USER" -p"$DB_PASSWORD" "$DB_NAME" < /opt/xshop/schema.sql
systemctl enable --now xshop
```

## v2가 더한 것

v1의 경로와 동작은 모두 그대로다. 소스는 `v2/`에 있다.

| 기능 | 내용 |
|---|---|
| 설정 출처 | 환경 변수 → Secrets Manager 비밀(`XSHOP_SECRET_ID`, JSON `username`·`password`·`host`·`port`·`dbname`) → Parameter Store 경로(`XSHOP_PARAM_PATH`) 순서로 읽고 뒤의 것이 덮는다. 시작할 때 읽고, DB가 암호 오류(1045)를 내면 다시 읽는다(30초에 한 번까지). `/about`이 값마다 출처와 비밀·파라미터 버전을 보인다(암호는 숨김) |
| 읽기·쓰기 분리 | 상품 목록은 `db-read-host`(없으면 `db-host`), 주문 쓰기와 내 주문 읽기는 `db-host`. 응답 헤더 `X-DB-Read`가 읽은 DB 주소 |
| 재연결 | 요청마다 새로 연결한다(풀 없음). `/health/db`는 쓰기 DB에 `SELECT 1`을 보내 200 또는 503 |
| 세션 저장소 | `session-store`가 `cache`이고 `cache-host`가 있으면 세션을 캐시(Valkey/Redis, 키 `xshop:session:<ID>`, 8시간)에 둔다. 아니면 서버 메모리 |
| 상품 목록 캐시 | `catalog-ttl`(초)이 0보다 크고 캐시가 있으면 캐시 우선 읽기(키 `xshop:catalog`). 헤더 `X-Cache: HIT`/`MISS`/`OFF` |
| 정적 자산 주소 | `static-base-url`이 있으면 스타일과 로고를 그 주소의 `/static/`에서 받는다. 없으면 v1처럼 스타일을 페이지 안에 넣는다 |
| 주문 | 로그인하면 상품마다 주문 단추. `POST /order` → 쓰기 DB의 `orders` 표, `/orders`가 내 주문 20개 |
| 표 만들기 | 앱이 시작할 때 쓰기 DB에 `schema.sql`을 실행한다(DB가 준비될 때까지 10초 간격으로 다시 시도). 사용자 데이터에서 `mysql`로 넣지 않아도 된다 |

Parameter Store 키(경로 아래 이름): `db-host`, `db-read-host`, `db-name`, `cache-host`, `cache-port`, `session-store`, `catalog-ttl`, `static-base-url`. 다른 이름은 무시한다. 같은 값을 환경 변수 `DB_HOST`, `DB_READ_HOST`, `DB_NAME`, `CACHE_HOST`, `CACHE_PORT`, `SESSION_STORE`, `CATALOG_TTL`, `STATIC_BASE_URL`로도 줄 수 있다.

AWS API는 Ubuntu 패키지 `python3-boto3`로 부르고 인스턴스 역할의 임시 자격 증명을 쓴다. 엔드포인트는 `AWS_ENDPOINT_URL`, 없으면 인스턴스 메타데이터 `/xoc/endpoint`(실습 클라우드만 응답한다), 둘 다 없으면 실제 AWS. 역할에는 그 비밀의 `secretsmanager:GetSecretValue`와 그 경로의 `ssm:GetParametersByPath`가 있어야 한다.

v2 설치 순서:

```
mkdir -p /opt/xshop /etc/xshop
tar -xzf /tmp/xshop-app.tar.gz -C /opt/xshop
/opt/xshop/install.sh
printf 'XSHOP_SECRET_ID=xshop/db
XSHOP_PARAM_PATH=/xshop/prod
' > /etc/xshop/app.env
systemctl enable --now xshop
```

## 묶기

```
python build.py        # v1 → dist/xshop-app.tar.gz
python build.py v2     # v2 → dist/xshop-app-v2.tar.gz (릴리스에는 xshop-app.tar.gz 이름으로 올린다)
```

압축을 풀면 최상위에 `install.sh`와 `app.py`가 있다.

## 이용 조건

Copyright (c) mrgrit. 교재 실습에서 내려받아 설치하는 용도로 공개한다. 그 밖의 사용과 재배포는 저작자의 허락이 필요하다.
