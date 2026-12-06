"""v1/의 파일을 dist/xshop-app.tar.gz로 묶는다. 압축을 풀면 바로 install.sh, app.py 등이 나온다(사용자 데이터: tar -xzf … -C /opt/xshop)."""
import io, os, tarfile
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, 'v1')
OUT = os.path.join(HERE, 'dist', 'xshop-app.tar.gz')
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
