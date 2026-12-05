# Shared ADB component notices

This is a Linux ARM64 build of AOSP ADB 35.0.2 from nmeum/android-tools 35.0.2,
not a Google-distributed precompiled Platform Tools package. It is statically
linked with musl. No Android device key or identity is distributed.

Sources and exact build inputs are pinned by `sources.json` and
`build-packages-lock.json`. The accompanying source/relink archive is published
beside the runtime component. `adb-only-static.patch` only changes the build and
disables automatic USB/emulator discovery; callers must name a TCP endpoint.

The component incorporates AOSP (Apache 2.0), BoringSSL (its combined notices),
fmt and musl (MIT), protobuf (BSD 3-Clause), Brotli (MIT), LZ4 (BSD 2-Clause),
Zstandard (BSD 3-Clause), and zlib. Corresponding notices are in `licenses/`.
GCC runtime libraries are covered by GPLv3 with the GCC Runtime Library
Exception. libusb is LGPL 2.1; its sources and the non-libusb object files and
static archives needed to relink are included in the separate relink archive.
No relink or build files are needed on the vehicle.

UPX 5.2.1 (`upx --lzma`) is used only on the build host. UPX's special exception
permits distribution of packed executables under their original licenses; see
https://upx.github.io/upx-license.html. The vehicle does not require UPX.
