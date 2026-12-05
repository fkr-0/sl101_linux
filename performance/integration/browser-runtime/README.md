# WPE + SL101 GPU runtime composition

This is a nondeployable integration gate, not a production installer. NuraLoumi owns the WPE producer and source patches; SL101 owns the platform runtime, media selection, and device acceptance.

## Pinned inputs

- NuraLoumi integration source: e835811daf075b0d336271d4fcc1cad1faa5ce49.
- Required source profile SHA256: ee4ed16018a75f214d312172a0f9e58a97b430334f91a17ee8258734628d8e43 (depth=1, live=0, JIT=0; media enabled).
- Platform 0098 manifest: e51d53bbfafd6fbf3d0c56806e18efc1afe20c707bcbb6d34a9126e2cd2a6f2d. Sealed platform archive SHA256 4eaad3a9d2de52e292257e2eeb078efe8b57d9b8a54d63464cf02ad4bb6c42f7. Includes the preceding compiler/RGBA fixes, L8 POT pitch correction, joined GstGL, P1 and HLS components.
- Dependency lock SHA256 966d8c7a4cae6e54e3e2e7c05a74422d98d522ef99f9a373b70db91198cdae1d; ordinary libraries only, historical base byte-pinned, not a new independent package provenance attestation.

## Compose the new native producer artifact

Run in the platform worktree. Supply verified local input paths and the independently recorded producer archive SHA256. The platform path is the extracted sealed platform root containing candidate.sha256 and root/. The output must not exist.

    python3 -B performance/integration/browser-runtime/compose.py compose \
      --platform "$PLATFORM" --wpe "$WPE_ARCHIVE" --wpe-sha "$WPE_SHA" \
      --wpe-source e835811daf075b0d336271d4fcc1cad1faa5ce49 \
      --profile-sha ee4ed16018a75f214d312172a0f9e58a97b430334f91a17ee8258734628d8e43 \
      --base "$BASE" --base-lock performance/integration/browser-runtime/dependency-base-lock.json \
      --base-lock-sha 966d8c7a4cae6e54e3e2e7c05a74422d98d522ef99f9a373b70db91198cdae1d \
      --output "$OUTPUT"

Verify the returned manifest digest independently with compose.py verify --output "$OUTPUT" --manifest-sha "$MANIFEST_SHA". New dependencies or package/profile drift require an explicit reviewed lock revision, never an ambient fallback. Historical control mode accepts only the pinned older artifact and cannot certify the new source.

## Offline host acceptance

The existing host-test.sh runs inside the pinned ARMv7 Docker image, using a private chroot, no display, no physical DRM nodes, no network. Use a fresh result directory and the exact private action clip (hash enforced in script). Run on a host with ARM emulation support; no compiling on the device.

    docker run --rm --pull=never --platform linux/arm/v7 --network none \
      --read-only --cap-drop ALL --cap-add SYS_CHROOT --cap-add MKNOD --cap-add DAC_OVERRIDE \
      --security-opt no-new-privileges --pids-limit 128 --memory 1g \
      --tmpfs /candidate/tmp:rw,exec,size=128m --tmpfs /candidate/dev:rw,size=4m \
      -v "$OUTPUT/root:/candidate:ro" -v "$CLIP:/action.mp4:ro" \
      -v "$RESULTS:/results:rw" -v "$PWD/performance/integration/browser-runtime/host-test.sh:/test.sh:ro" \
      --entrypoint /bin/sh sha256:326c0b033e39a97a1e72cc0d7a70889373f6fc9dbd76edc185522c406322dd85 /test.sh

## Executed historical control

Older WPE binary source 5ea882d4fa5f18a22ee4836782cb9073533b34dc, archive 387668ae3bd247bba6bb152186473d04aed2afa212a320e0ad52d54103614929. Joined 207 files / 230187353 unique bytes. Loader checks for browser core, WPE child processes, injected bundle, WPE library, GstGL, EGL and GBM backend passed. Explicit plugin factory checks and matched offline decoding passed. Both arms produced 718 video and 1292 audio records with identical checksums and PTS. P1 logged 718 explicit copies, zero wraps with checksumsink; this path does not negotiate compatible metadata. No zero-copy or speed claim.

Final composition manifest cab6439a8605e01da65cb66f3fc9b727f3ac3399d647e05d1a30ab957511127f, identical file inventory to executed host-test manifest cf518d3361c480c0ea3d00ad75ef2d94bd1141df2369894ff06e08fba09cca73. Private archive tmp/browser-runtime-20261205/historical-runtime.tar.zst SHA256 df90c3bbf82c3bf57ff97e749794bdcfa0bde2730b463cdb494ed68cb38848ba; archive compared to source tree. Host logs in same ignored directory. Video receipt SHA256 732657af3abf5c9143b1869c3a0e6c1b2c0a0c8856814f8d974f44dcb59cb691; audio 596e69f46386b961b61e91e4dfac542a591b1c81dd5f4213e1a3ab34a31bf9be. Composer tests: 14/14.

## Remaining acceptance gates

1. Produce the exact new native WPE artifact; do not relabel the historical control.
2. Recompose and verify byte lock; repeat host checks, prove browser startup, sandbox, dlopen/resources/fonts/TLS closure in isolation.
3. With existing exclusive hardware lock and preflight/rollback guards, run private matched CPU/GPU A/V controls and independent browser pixel oracle. Instrument metadata-bearing wrap/fallback and actual GL upload, frame count/PTS, CPU and wall time, drops, faults and thermals. No precision downgrade, no frame skip, no JIT/CABAC VDE. Keep CPU fallback if GPU does not win.
4. Independent release review before any production promotion. Composition manifest always records unqualified and deployment forbidden.
