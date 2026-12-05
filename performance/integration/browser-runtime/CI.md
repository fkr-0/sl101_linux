# Hosted browser composition (CI-only)

NuraLoumi's optional workflow adapter consumes the exact successful trusted main-branch WebKit producer run. It checks out this platform recipe at a fixed commit. The generic application build is independent of SL101; no platform dependencies enter the WebKit producer.

The immutable seed asset `ci-grate0098-inputs-v1/sl101-grate0098-ci-inputs.tar.gz` is a CI input, not a software release or a device image. SHA256: `6c1a81c04f1367ca3ab19f0b3c7610691fdef7709209f667a95e2351d60b12f2`. Contains only the sealed platform ELF set, 25 individually locked additional ELF dependencies and an original synthetic H264/AAC test clip. No device filesystem, private recording or build logs. Original manifest `e51d53bbfafd6fbf3d0c56806e18efc1afe20c707bcbb6d34a9126e2cd2a6f2d`; derivative manifest `8e7181339cd6a0d24d00603d40903cf881a956531894987ac77fedded26bffff`. One nonallocated libdrm debug string is redacted; all ELF program segments remain identical. The redaction receipt and complete inventory are inside the seed. Archive identity is pinned in `ci_bundle.py` independently of the download endpoint.

The accepted source profile is `ee4ed16018a75f214d312172a0f9e58a97b430334f91a17ee8258734628d8e43`: depth on, live seeking and JIT off. A changed profile or ABI requires a deliberate lock update. Normal admission rejects PR runs, failed runs, foreign repos, non-main branches and historical artifacts. An explicit historical control accepts only run 46558641057 and never emits a combined candidate archive.

Local rehearsal of the exact seed and historical WPE archive: 207 files, 230187353 unique bytes. All browser/child-process/graphics ELF loader checks and factory checks passed with the ARMv7 Alpine Docker image; 48 video and 94 audio checksum/PTS records matched across both decoder profiles. This is not a GPU execution or browser pixel proof. `test_ci_bundle.py` exercises foreign/failed run rejection, historical source separation, wrong seed and wrong producer hash. Physical sandbox, resources, pixels, performance and release review remain outstanding. Neither the seed nor resulting CI artifacts may be installed on a tablet as production.

Source provenance: the seed uses the recorded Grate 25.0.7 candidate patch sequence 0082, 0094, 0095, 0096, 0097 followed by its corrective 0098 (not the rejected 0097-only runtime), GStreamer 1.26.3-r0, FFmpeg 6.1.2-r2, P1 and HLS candidate patches. Upstream projects: Mesa/Grate, libdrm, GStreamer, FFmpeg, Alpine Linux v3.22; upstream source and package licenses remain applicable. The seed does not attest a complete independent historical source rebuild or redistribution/license review. Do not treat this CI input as a general release.

### W7/W8 follow-up observation profile

The separately reviewed W7/W8 producer projection is pinned to source
`5bc130fae9fc5f5358de225e8d82da368962b045` on
`ci/w7-w8-presentation-roi-20261205`, with the exact ten-line
profile SHA256 `3d41f728f75945a5e147edbc7ca66857c594743309a840a760a61eef1c065081`.
It includes 0001, 0004, the newer DMA-BUF identity 0005, and observation-only
0006/0007, with live seeking and JIT disabled. Existing eight-line
presentation and seven-line baseline profiles remain distinct. The
follow-up is **manual-only** until its exact producer run exists: supply
the chosen successful run ID and the explicit `--followup` flag. Admission
requires the trusted workflow, repository, dispatch event, run ID, branch,
source and exact selected profile/patch bytes. It rejects mixed modes,
incomplete runs, other source revisions and downgraded or reordered patches.
A different final producer commit or branch requires a new reviewed pin.
The platform seed is unchanged and the output remains diagnostic,
UNQUALIFIED and nondeployable. No physical GPU qualification is inferred.

The previous W7/W8 projection is superseded by the ROI attachment-identity and storage-extent correction. Its older source and profile are rejected.
