# Standalone ARM64 ADB component

This builds AOSP ADB 35.0.2 from nmeum's fixed source archive, with protobuf
21.12 and static musl linking. It does not install a loader or libraries in the
vehicle's global `/lib`. USB scanning and emulator-port scanning are disabled;
the upstream standalone build already uses its mDNS stub. Explicit TCP
connections, shell, SYNC and APK installation are preserved.

`sources.json` and `build-packages-lock.json` pin the inputs by SHA-256. The
builder is Alpine Linux 3.22.8 ARM64, created from the rootfs archive pinned in
`builder.json`; it does not depend on a mutable Docker image tag. `prepare.py` downloads host-side inputs;
`build-linux.sh` builds them inside an isolated ARM64 container or VM. Only the
runtime package from `package.py` belongs on the vehicle.

## Build

```sh
python3 adb-component/prepare.py --output build/adb-inputs
# Inside an Alpine ARM64 builder, mount:
# build/adb-inputs/inputs -> /inputs (read only)
# build/adb-inputs/packages -> /packages (read only)
# a fresh writable directory -> /output
# and provide /work as a writable scratch directory.
sh /recipe/build-linux.sh
python3 adb-component/package.py \
  --binary build/adb-output/adb-static --output build/adb-release
```

The CI workflow runs exactly these steps and then executes the UPX-packed
binary in a chroot containing no libc or loader. Publishing is a separate,
explicit workflow input and creates an immutable **prerelease**, with
`latest=false` in the public `icas3-agl-root` repository. Publishing uses this public repository’s built-in `GITHUB_TOKEN`; no extra
secret is required. PR verification has read-only repository permissions. Main BetterMEB and plugin packages do not contain the component.

`package.py` requires UPX 5.2.1, runs `upx --lzma` and `upx -t`, and generates
per-file hashes only after packing. The archive contains only regular files;
`COMPONENT.json` has build identity, not its own recursive file hash. The
external component lock hashes every archived file, including COMPONENT and
licenses. An installed cached component is never recompressed.

## Licensing and relinking

The runtime package includes `THIRD_PARTY_NOTICES.md` and `licenses/`. A source
and recipe bundle plus `adb-relink.tar.gz` are published beside each binary
release. The source bundle contains the exact upstream ADB/libusb source,
protobuf source, local build patch, recipe and package lock. It also includes
the original static binary to allow `upx -d` comparison without affecting the
vehicle's copy.

For libusb relinking, unpack the relink archive so `build/` is `/work/build`,
`usr-local-lib/` supplies `/usr/local/lib`, and `usr-lib/` supplies the pinned
compression archives in `/usr/lib` in the same Alpine builder. Unpack the ADB
source at `/src` and replace/rebuild `vendor/libandroid_tools_libusb.a` with your
modified LGPL libusb. Remove only the copied `/work/build/vendor/adb` output and
run the `vendor/adb` link command from `build.ninja` (or force that target with
Ninja). Non-libusb object files, build graph and required static archives are
provided; no device key is included. The GCC standard libraries carry the GCC
Runtime Library Exception.

## Validation already performed

On 2026-12-05 the static binary (4,528,872 bytes) compressed to 1,594,872 bytes
with UPX 5.2.1. In a fresh ARM64 Linux VM, a chroot with **no `/lib` at all**
successfully ran version, a Unix-socket foreground server, connection to a
read-only Android 12/API31 emulator, shell, real APK install and PackageManager
version readback. Client auto-spawn and server self-execution also passed.
These results establish VM interoperability; ICAS3 2995 and real-car acceptance
remain separate required checks.

The integrated BetterMEB check also passed under **Cortex-A53 TCG and Linux
4.14.112**: Web tool import/connect/APK upload/install/readback, the real plugin
RPC installer, plugin stop without stopping the shared server, and offline cache
reuse. Evidence: `ev_bfb5e09fc534681f7ab8a1d72e8754971b41066c40f641d0933afcde61131742`.
This older-kernel VM is still not the ICAS3 4.14.137 vehicle userspace.

The published `adb-component-35.0.2-r1` artifacts live in the public
`vw-id-headunit-lab/icas3-agl-root` repository and are immutable. Its source
archive preserves the exact original build recipe and inputs. Later additions
to CI such as the pinned rootfs Docker builder extend reproducibility without
replacing those assets; a changed runtime requires a new component revision.

## Immutable publication and interrupted-upload recovery

The publication helper checks every required runtime, checksum, source and
relink asset against GitHub's SHA-256 and byte length. New releases stay draft
until all required assets are uploaded and verified. Rerunning an interrupted
release only uploads missing files when all existing bytes match the same local
build; different bytes fail, and `--clobber` is never used. A complete published
version is verified using its original checksum and preserved. If a CI rebuild
has different UPX bytes, the helper explicitly reports that mismatch instead of
claiming reproduction or replacing the original. Use a new revision to publish
different bytes. `identity.py` resolves the revision once for all archive and CI
artifact names; publication and version-bump tests run before compilation.
