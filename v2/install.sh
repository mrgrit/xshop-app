#!/bin/bash
# xShop 앱 v2 설치. 사용자 데이터가 apt-get update 뒤 root로 실행한다. 앱을 시작하지는 않는다(systemctl enable --now xshop).
# v1과 달리 표는 앱이 시작할 때 만든다(schema.sql). 사용자 데이터에서 mysql로 넣지 않아도 된다.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
# DB 접속 라이브러리, Secrets Manager·Parameter Store를 읽을 AWS SDK
DEBIAN_FRONTEND=noninteractive apt-get install -y python3-pymysql python3-boto3
# 앱을 실행할 시스템 사용자
id xshop >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin xshop
# 올린 그림을 둘 디렉터리
install -d -o xshop -g xshop /srv/xshop/uploads
# systemd 유닛
install -m 644 "$HERE/xshop.service" /etc/systemd/system/xshop.service
systemctl daemon-reload
