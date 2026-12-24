FROM python:3.12-alpine3.24@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89 AS build
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PORT=10000
WORKDIR /app
RUN apk --no-cache upgrade && apk add --no-cache font-dejavu libstdc++ tzdata && addgroup -g 10001 kpsorder && adduser -D -H -u 10001 -G kpsorder kpsorder
COPY requirements.lock ./requirements.lock
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.lock \
    && python -m pip uninstall --yes pip \
    && rm -rf /usr/local/lib/python3.12/ensurepip
# CVE-2026-137940: remove the optional ImageMath implementation before
# previews and before copying /usr/local into either final image.
# Keep the upstream package, metadata, version and audit inputs intact.
RUN python - <<'PY'
from pathlib import Path
import PIL
root = Path(PIL.__file__).resolve().parent
for module in [root/'ImageMath.py', *root.glob('_imagingmath*.so'),
               *root.glob('__pycache__/ImageMath.*.pyc')]:
    module.unlink(missing_ok=True)
PY
RUN python - <<'PY'
from importlib.util import find_spec
from io import BytesIO
from PIL import Image, ImageOps
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import ImageReader
for module in ('PIL._imagingmath', 'PIL.ImageMath'):
    if find_spec(module) is not None:
        raise RuntimeError('Unsafe optional image arithmetic module installed')
for fmt in ('JPEG','PNG','WEBP'):
    src=BytesIO()
    Image.new('RGB',(800,400),'white').save(src,format=fmt)
    src.seek(0)
    with Image.open(src) as image:
        thumb=ImageOps.exif_transpose(image)
        thumb.thumbnail((720,720),Image.Resampling.LANCZOS)
        if thumb.size!=(720,360):
            raise RuntimeError('Preview check failed')
        out=BytesIO()
        thumb.save(out,format='WEBP')
        pdf=BytesIO()
        canvas=Canvas(pdf)
        canvas.drawImage(ImageReader(thumb),0,0)
        canvas.save()
        if not out.getvalue() or not pdf.getvalue().startswith(b'%PDF-'):
            raise RuntimeError('Image/PDF check failed')
PY
COPY --chown=kpsorder:kpsorder app/ ./app/
COPY --chown=kpsorder:kpsorder migrations/ ./migrations/
COPY --chown=kpsorder:kpsorder data/ ./data/
COPY --chown=kpsorder:kpsorder public/ ./public/
RUN python -m app.image_previews
COPY --chown=kpsorder:kpsorder docs/metrics.md ./docs/metrics.md
COPY --chown=kpsorder:kpsorder tools/portable_backup.py ./tools/portable_backup.py
COPY --chown=kpsorder:kpsorder tools/central_activation_preflight.py tools/production_release_preflight.py ./tools/
COPY --chown=kpsorder:kpsorder tools/enbishan_workbook.py ./tools/enbishan_workbook.py
COPY --chown=kpsorder:kpsorder tools/windows-print-bridge/ ./tools/windows-print-bridge/


COPY tools/container_entrypoint.py /usr/local/bin/kps-order-start.py
RUN mkdir -p /rootfs/etc /rootfs/usr/local/share/kps && cp -a /etc/apk /rootfs/etc/ && \
    apk --root /rootfs --initdb --no-cache --no-scripts add musl alpine-release ca-certificates-bundle tzdata libstdc++ libgcc libssl3 libcrypto3 zlib libffi libbz2 xz-libs libexpat && \
    cp -a /usr/local/. /rootfs/usr/local/ && cp /etc/passwd /etc/group /rootfs/etc/ && \
    rm -f /rootfs/usr/local/lib/python3.12/lib-dynload/_sqlite3*.so && rm -f /rootfs/usr/local/lib/python3.12/lib-dynload/_curses*.so && rm -f /rootfs/usr/local/lib/python3.12/lib-dynload/readline*.so && rm -f /rootfs/usr/local/lib/python3.12/lib-dynload/_uuid*.so && rm -f /rootfs/usr/local/lib/python3.12/lib-dynload/_tkinter*.so && \
    mkdir -p /rootfs/tmp && chmod 1777 /rootfs/tmp && \
    mkdir -p /rootfs/usr/share/fonts/truetype/dejavu && find /usr/share/fonts -name 'DejaVu*.ttf' -exec cp {} /rootfs/usr/share/fonts/truetype/dejavu/ \;
FROM build AS candidate-build
RUN test ! -e /rootfs/bin/sh
RUN python - <<'PY'
import pathlib, ssl, json
root=pathlib.Path('/rootfs')
packages=[]
for block in (root/'lib/apk/db/installed').read_text().strip().split('\n\n'):
    data=dict(line.split(':',1) for line in block.splitlines() if line.startswith(('P:', 'V:')))
    packages.append({'package':data['P'],'version':data['V']})
assert {'musl','libssl3','libcrypto3'} <= {p["package"] for p in packages}
for p in root.rglob('*'):
    if not p.is_symlink() and p.is_file():
        p.chmod(p.stat().st_mode & ~0o6000)
manifest=dict(suite='alpine3.24',python='3.12',openssl=ssl.OPENSSL_VERSION,rollback_shell=(root/'bin/sh').is_symlink(),complete_packages=packages)
(root/'usr/local/share/kps/runtime-packages.json').write_text(json.dumps(manifest))
PY

FROM build AS rollback-build
RUN apk --root /rootfs --no-cache --no-scripts add busybox-binsh && test -L /rootfs/bin/sh && test -x /rootfs/bin/busybox
RUN python - <<'PY'
import pathlib, ssl, json
root=pathlib.Path('/rootfs')
packages=[]
for block in (root/'lib/apk/db/installed').read_text().strip().split('\n\n'):
    data=dict(line.split(':',1) for line in block.splitlines() if line.startswith(('P:', 'V:')))
    packages.append({'package':data['P'],'version':data['V']})
assert {'musl','libssl3','libcrypto3'} <= {p["package"] for p in packages}
for p in root.rglob('*'):
    if not p.is_symlink() and p.is_file():
        p.chmod(p.stat().st_mode & ~0o6000)
manifest=dict(suite='alpine3.24',python='3.12',openssl=ssl.OPENSSL_VERSION,rollback_shell=(root/'bin/sh').is_symlink(),complete_packages=packages)
(root/'usr/local/share/kps/runtime-packages.json').write_text(json.dumps(manifest))
PY

FROM scratch AS rollback
COPY --from=rollback-build /rootfs/ /
COPY --from=build --chown=10001:10001 /app/ /app/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=10000 PATH=/usr/local/bin:/usr/bin:/bin
WORKDIR /app
USER 10001:10001
RUN ["/usr/local/bin/python", "-c", "import ssl,fastapi,psycopg,PIL,cryptography,uvloop,reportlab,zoneinfo; assert ssl.create_default_context().cert_store_stats()['x509_ca']>0; zoneinfo.ZoneInfo('Asia/Riyadh')"]
RUN ["/usr/local/bin/python", "-c", "import importlib.util; assert all(importlib.util.find_spec(n) is None for n in ('PIL.ImageMath','PIL._imagingmath'))"]
EXPOSE 10000
CMD ["/bin/sh", "-c", "exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000} --workers 2 --timeout-keep-alive 15"]

FROM scratch AS runtime
COPY --from=candidate-build /rootfs/ /
COPY --from=build --chown=10001:10001 /app/ /app/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=10000 PATH=/usr/local/bin:/usr/bin:/bin
WORKDIR /app
USER 10001:10001
RUN ["/usr/local/bin/python", "-c", "import ssl,fastapi,psycopg,PIL,cryptography,uvloop,reportlab,zoneinfo; assert ssl.create_default_context().cert_store_stats()['x509_ca']>0; zoneinfo.ZoneInfo('Asia/Riyadh')"]
RUN ["/usr/local/bin/python", "-c", "import importlib.util; assert all(importlib.util.find_spec(n) is None for n in ('PIL.ImageMath','PIL._imagingmath'))"]
EXPOSE 10000
CMD ["/usr/local/bin/python", "/usr/local/bin/kps-order-start.py"]
