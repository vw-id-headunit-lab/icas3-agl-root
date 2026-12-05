#!/bin/sh
# Run inside the pinned Alpine ARM64 builder. Inputs are downloaded and verified
# by prepare.py; this script never connects to a device or downloads code.
set -eu
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
export SOURCE_DATE_EPOCH=1724371200
cd /work
apk add --force-non-repository --allow-untrusted --no-network /packages/*.apk
mkdir /src /protobuf
tar -xJf /inputs/android-tools-35.0.2.tar.xz -C /src --strip-components=1
tar -xzf /inputs/protobuf-21.12.tar.gz -C /protobuf --strip-components=1
patch -d /src -p1 < /inputs/adb-only-static.patch
cmake -S /protobuf/cmake -B /protobuf/build -G Ninja \
  -DCMAKE_BUILD_TYPE=MinSizeRel -Dprotobuf_BUILD_TESTS=OFF \
  -Dprotobuf_BUILD_SHARED_LIBS=OFF -DCMAKE_INSTALL_PREFIX=/usr/local
cmake --build /protobuf/build -j4
cmake --install /protobuf/build
# PkgConfig imported targets must resolve archives rather than .so links.
for p in /usr/lib/libbrotli*.so /usr/lib/liblz4.so /usr/lib/libzstd.so /usr/lib/libz.so; do
  [ ! -e "$p" ] || mv "$p" "$p.dynamic"
done
cmake -S /src -B /work/build -G Ninja \
  -DCMAKE_BUILD_TYPE=MinSizeRel -DANDROID_TOOLS_PATCH_VENDOR=OFF \
  -DANDROID_TOOLS_USE_BUNDLED_FMT=ON -DANDROID_TOOLS_USE_BUNDLED_LIBUSB=ON \
  -DANDROID_TOOLS_LIBUSB_ENABLE_UDEV=OFF \
  -DCMAKE_EXE_LINKER_FLAGS='-static -Wl,--gc-sections' \
  -DCMAKE_C_FLAGS='-ffunction-sections -fdata-sections' \
  -DCMAKE_CXX_FLAGS='-ffunction-sections -fdata-sections' \
  -DProtobuf_USE_STATIC_LIBS=ON -DCMAKE_FIND_LIBRARY_SUFFIXES=.a \
  -DCMAKE_PREFIX_PATH=/usr/local
cmake --build /work/build --target adb -j4
cp /work/build/vendor/adb /output/adb-static
strip /output/adb-static
/output/adb-static version
# LGPL relinking materials are separate from the vehicle runtime archive.
mkdir -p /work/relink/build /work/relink/usr-local-lib /work/relink/usr-lib
cp -a /work/build/. /work/relink/build/
cp /usr/local/lib/*.a /work/relink/usr-local-lib/
cp /usr/lib/libbrotli*.a /usr/lib/liblz4.a /usr/lib/libzstd.a /usr/lib/libz.a /work/relink/usr-lib/
cp /src/vendor/libusb/COPYING /work/relink/LIBUSB-COPYING
tar -czf /output/adb-relink.tar.gz -C /work/relink .
