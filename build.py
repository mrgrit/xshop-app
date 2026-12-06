"""버전 폴더(기본 v1)의 파일을 dist/로 묶는다. 압축을 풀면 바로 install.sh, app.py 등이 나온다(사용자 데이터: tar -xzf … -C /opt/xshop).
사용: python build.py [v1|v2]  → v1은 dist/xshop-app.tar.gz, v2는 dist/xshop-app-v2.tar.gz"""
import io, os, sys, tarfile
HERE = os.path.dirname(os.path.abspath(__file__))
VER = sys.argv[1] if len(sys.argv) > 1 else 'v1'
SRC = os.path.join(HERE, VER)
OUT = os.path.join(HERE, 'dist', 'xshop-app.tar.gz' if VER == 'v1' else f'xshop-app-{VER}.tar.gz')
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with tarfile.open(OUT, 'w:gz') as tar:
    for root, dirs, files in os.walk(SRC):
        dirs[:] = sorted(d for d in dirs if d != '__pycache__')
        for name in sorted(files):
            path = os.path.join(root, name)
            arc = os.path.relpath(path, SRC).replace(os.sep, '/')
            data = open(path, 'rb').read().replace(b'\r\n', b'\n')
            info = tarfile.TarInfo(arc)
            info.size, info.mtime, info.uid, info.gid = len(data), 0, 0, 0
            info.mode = 0o755 if name.endswith('.sh') or name == 'app.py' else 0o644
            tar.addfile(info, io.BytesIO(data))
print(OUT, os.path.getsize(OUT))
