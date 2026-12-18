FROM python:3.12-alpine3.24@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89 AS build
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PORT=10000
WORKDIR /app
RUN apk --no-cache upgrade && apk add --no-cache font-dejavu libstdc++ tzdata && addgroup -g 10001 kpsorder && adduser -D -H -u 10001 -G kpsorder kpsorder
COPY runtime/alternative.lock ./requirements.lock
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.lock \
    && python -m pip uninstall --yes pip \
    && rm -rf /usr/local/lib/python3.12/ensurepip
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
    rm -f /rootfs/bin/sh /rootfs/bin/busybox /rootfs/usr/bin/ssl_client && mkdir -p /rootfs/tmp && chmod 1777 /rootfs/tmp && \
    mkdir -p /rootfs/usr/share/fonts/truetype/dejavu && find /usr/share/fonts -name 'DejaVu*.ttf' -exec cp {} /rootfs/usr/share/fonts/truetype/dejavu/ \;
FROM scratch AS runtime
COPY --from=build /rootfs/ /
COPY --from=build --chown=10001:10001 /app/ /app/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=10000 PATH=/usr/local/bin:/usr/bin:/bin
WORKDIR /app
USER 10001:10001
RUN ["/usr/local/bin/python", "-c", "import ssl,fastapi,psycopg,PIL,cryptography,uvloop,reportlab,zoneinfo; assert ssl.create_default_context().cert_store_stats()['x509_ca']>0; zoneinfo.ZoneInfo('Asia/Riyadh')"]
EXPOSE 10000
CMD ["/usr/local/bin/python", "/usr/local/bin/kps-order-start.py"]
