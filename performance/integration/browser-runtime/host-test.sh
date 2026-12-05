#!/bin/sh
# Runs only inside the pinned ARMv7 Docker image. No device or display access.
set -eu
R=/candidate
case "${1:-historical}" in
  historical) fixture_sha=ec860c4fcea314c0b79a89ba23a9f7645085b0082e512cd172718b69aa48bf53; video=718; audio=1292;;
  synthetic) fixture_sha=86972f81d219cb36aaefc801ee242cc75bc924c63bd336008090de33264bc149; video=48; audio=94;;
  *) exit 2;;
esac
test "$(sha256sum /action.mp4 | cut -d' ' -f1)" = "$fixture_sha"
cp /action.mp4 "$R/tmp/action.mp4"
mknod -m 666 "$R/dev/null" c 1 3
mknod -m 666 "$R/dev/urandom" c 1 9
run() {
    decoder=$1; enabled=$2; debug=$3; shift 3
    env -i QEMU_CPU=cortex-a9,neon=off,vfp-d32=off PATH=/usr/bin:/bin HOME=/tmp LC_ALL=C XDG_CACHE_HOME=/tmp \
      LD_LIBRARY_PATH=/opt/grate/lib:/usr/lib:/usr/lib/pulseaudio:/lib \
      GST_PLUGIN_SYSTEM_PATH_1_0="/usr/lib/gstreamer-1.0:/opt/profiles/$decoder:/opt/profiles/hls-pdt" \
      GST_PLUGIN_PATH_1_0= GST_PLUGIN_PATH= GST_REGISTRY_1_0="/tmp/registry-$decoder-$enabled" \
      GST_PLUGIN_SCANNER=/usr/libexec/gstreamer-1.0/gst-plugin-scanner GST_PLUGIN_SCANNER_1_0=/usr/libexec/gstreamer-1.0/gst-plugin-scanner \
      GST_GL_API=gles2 GST_GL_PLATFORM=egl GST_GL_WINDOW=wayland \
      LIBGL_DRIVERS_PATH=/opt/grate/lib GBM_BACKENDS_PATH=/opt/grate/lib/gbm MESA_LOADER_DRIVER_OVERRIDE=grate \
      NURA_AVDEC_DIRECT_RENDERING=0 NURA_AVDEC_INDEPENDENT_I420="$enabled" \
      GST_DEBUG_NO_COLOR=1 GST_DEBUG="$debug" \
      /usr/sbin/chroot "$R" /bin/sh -c 'exec "$@"' sh "$@"
}
# The chroot has no external libraries and no physical DRM nodes.
# Prove the loader closure for the browser, child processes, bundle and media pair.
for f in /usr/libexec/nuraloumi/browser/nurabrowser-core \
         /usr/libexec/nuraloumi/browser/libexec/WPEWebProcess \
         /usr/libexec/nuraloumi/browser/libexec/WPENetworkProcess \
         /usr/lib/wpe-webkit-2.0/injected-bundle/libWPEInjectedBundle.so \
         /usr/lib/libWPEWebKit-2.0.so.1 /usr/lib/gstreamer-1.0/libgstopengl.so \
         /opt/grate/lib/libEGL.so.1 /opt/grate/lib/gbm/dri_gbm.so; do
    tag=$(basename "$f")
    run libav-combined 1 0 /lib/ld-musl-armhf.so.1 --list "$f" > "/results/$tag.loader" 2>&1
    if grep -Ei 'not found|error loading|error relocating|libGLX|libOpenGL|libGLdispatch|libgallium-25\.1' "/results/$tag.loader"; then
        exit 1
    fi
done
grep -F '/opt/grate/lib/libgbm.so.1' /results/libWPEWebKit-2.0.so.1.loader
grep -F '/opt/grate/lib/libdrm.so.2' /results/libWPEWebKit-2.0.so.1.loader
grep -F '/usr/lib/libgstgl-1.0.so.0' /results/libWPEWebKit-2.0.so.1.loader
grep -F '/opt/grate/lib/libgallium-25.0.7.so' /results/libEGL.so.1.loader
echo BROWSER_AND_GRAPHICS_LOADER_PASS
# Negative control: ambient GStreamer/plugin settings must not influence the child.
export GST_PLUGIN_PATH_1_0=/injected GST_REGISTRY_1_0=/injected-registry LD_LIBRARY_PATH=/injected
for decoder in libav-control libav-combined; do
    enabled=0
    [ "$decoder" = libav-control ] || enabled=1
    run "$decoder" "$enabled" 0 gst-inspect-1.0 --version > "/results/$decoder.version"
    grep -F 'GStreamer 1.26.3' "/results/$decoder.version"
    for f in avdec_h264 avdec_aac hlsdemux qtdemux glupload glcolorconvert glimagesinkelement waylandsink pulsesink checksumsink; do
        run "$decoder" "$enabled" 0 gst-inspect-1.0 "$f" > "/results/$decoder.$f"
    done
    grep -F "/opt/profiles/$decoder/libgstlibav.so" "/results/$decoder.avdec_h264"
    grep -F '/opt/profiles/hls-pdt/libgsthls.so' "/results/$decoder.hlsdemux"
    grep -F '/usr/lib/gstreamer-1.0/libgstopengl.so' "/results/$decoder.glcolorconvert"
    # Same clip, no decimation, no non-reference skipping, no clock drops.
    run "$decoder" "$enabled" 'libav:6' gst-launch-1.0 -q filesrc location=/tmp/action.mp4 ! qtdemux ! h264parse ! avdec_h264 max-threads=2 skip-frame=0 ! video/x-raw,format=I420 ! checksumsink sync=false qos=false > "/results/$decoder.video" 2> "/results/$decoder.video.log"
    run "$decoder" "$enabled" 0 gst-launch-1.0 -q filesrc location=/tmp/action.mp4 ! qtdemux name=d d.audio_0 ! queue ! aacparse ! avdec_aac ! checksumsink sync=false qos=false > "/results/$decoder.audio" 2> "/results/$decoder.audio.log"
    test "$(wc -l < "/results/$decoder.video")" = "$video"
    test "$(wc -l < "/results/$decoder.audio")" = "$audio"
    printf '%s: video=%s audio=%s\n' "$decoder" "$video" "$audio"
    printf 'observed P1 logs: wrapped=%s explicit-copy=%s\n' "$(grep -c 'P1 wrapped' "/results/$decoder.video.log" || true)" "$(grep -c 'P1 explicit-copy' "/results/$decoder.video.log" || true)"
done
cmp /results/libav-control.video /results/libav-combined.video
cmp /results/libav-control.audio /results/libav-combined.audio
echo MATCHED_OFFLINE_DECODE_PTS_CHECKSUMS_PASS
echo HOST_LOADER_AND_MEDIA_ONLY_NOT_BROWSER_PIXELS
