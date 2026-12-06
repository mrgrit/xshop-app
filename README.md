# xShop 앱

xOC Range 클라우드 과정 교재의 가상 쇼핑몰 xShop의 웹 앱이다. 교재의 시작 템플릿 사용자 데이터가 웹 서버 인스턴스(Ubuntu 24.04)에서 이 패키지를 내려받아 설치한다.

## 내려받기

릴리스의 `xshop-app.tar.gz`를 쓴다. 버전마다 주소가 고정된다.

```
curl -fsSL https://github.com/mrgrit/xshop-app/releases/download/v1.0.0/xshop-app.tar.gz -o /tmp/xshop-app.tar.gz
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

## 묶기

```
python build.py
```

`dist/xshop-app.tar.gz`가 생긴다. 압축을 풀면 최상위에 `install.sh`와 `app.py`가 있다.

## 이용 조건

Copyright (c) mrgrit. 교재 실습에서 내려받아 설치하는 용도로 공개한다. 그 밖의 사용과 재배포는 저작자의 허락이 필요하다.
