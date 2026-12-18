#!/usr/bin/env bash
set -euo pipefail
target=${1:?test directory}
mkdir -p "$target"
docker run --rm -i -v "$target:/out" python:3.12-alpine3.24@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89 sh -eu <<'BUILD'
apk add --no-cache build-base cmake py3-pybind11-dev curl nodejs icu-data-full
curl --fail --retry 3 -Lo src.tgz https://files.pythonhosted.org/packages/d9/f2/b781bf6119abe665069777e3c0f154752cf924fe8a55fca027243abbc555/zxing_cpp-2.3.0.tar.gz
echo '3babedb67a4c15c9de2c2b4c42d70af83a6c85780c1b2d9803ac64c6ae69f14e  src.tgz' | sha256sum -c -
tar xzf src.tgz
cmake -S zxing_cpp-2.3.0 -B obj -DZXING_DEPENDENCIES=LOCAL -DPython3_EXECUTABLE=/usr/local/bin/python -DCMAKE_BUILD_TYPE=Release -DCMAKE_INTERPROCEDURAL_OPTIMIZATION=OFF
cmake --build obj -j 3 --target zxingcpp
cp obj/zxingcpp*.so /out/
cat >/tmp/native.lock <<'LOCK'
greenlet==3.5.6 --hash=sha256:3dbb4596a6a4e5d47121a33ff20533a81e60f302d9e67b69909a8bc21a43f0a7
rpds-py==2026.9.1 --hash=sha256:46d80bc76b51a6c24f9944368c28d38b8bcbcea1da4f2f8d3ebc31a67e8c6ec6
yappi==1.7.6 --hash=sha256:62cbb47dffca45b906d52a3c8f02e508f67d657275fb9d897e1e736fe5afe25f
LOCK
python -m pip install --target /tmp/native --only-binary=:all: --require-hashes --no-deps -r /tmp/native.lock
cp -R /tmp/native/. /out/
mkdir -p /out/node-libs
cp /usr/bin/node /out/node
mkdir -p /out/icu
find /usr/share/icu /usr/lib -name 'icudt*.dat' -exec cp -L {} /out/icu/ \;
test -s "$(find /out/icu -name 'icudt*.dat' | head -1)"
ldd /usr/bin/node | awk '/=> \/usr\/lib\//{print $3}' | while read -r lib; do
  case "$lib" in
    */libstdc++.*|*/libgcc_s.*|*/libz.*|*/libcrypto.*|*/libssl.*|*/liblzma.*|*/libffi.*|*/libexpat.*|*/libbz2.*) continue ;;
  esac
  cp -L "$lib" /out/node-libs/
done
PYTHONPATH=/out python -c 'import greenlet, rpds, yappi, zxingcpp; assert zxingcpp.read_barcode'
BUILD
