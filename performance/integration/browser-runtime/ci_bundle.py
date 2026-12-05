#!/usr/bin/env python3
"""GitHub-hosted CI admission, composition and sealing. No device access."""
import argparse
import json
from pathlib import Path
import re
import shutil
import tarfile
import tempfile

import compose as c

REPO = "fkr-0/nuraloumi"
WORKFLOW = ".github/workflows/nurabrowser-wpe-musl-producer.yml"
HISTORICAL_RUN = 46558641057
DIAGNOSTIC_RUN = 47464892907
DIAGNOSTIC_BRANCH = "ci/presentation-boundary-20261205"
FOLLOWUP_BRANCH = "integration/w7-w8-presentation-ci-20261205"
INPUT_SHA = "6c1a81c04f1367ca3ab19f0b3c7610691fdef7709209f667a95e2351d60b12f2"
PUBLICATION_SHA = "f778bc896ef46f9c41cbc09f5ab7522841a1e2e90450f903f0bc42efd7fb75a0"
PROFILE_SHA = "ee4ed16018a75f214d312172a0f9e58a97b430334f91a17ee8258734628d8e43"
BASE_LOCK_SHA = "966d8c7a4cae6e54e3e2e7c05a74422d98d522ef99f9a373b70db91198cdae1d"
FIXTURE_SHA = "86972f81d219cb36aaefc801ee242cc75bc924c63bd336008090de33264bc149"
ASSET_URL = "https://github.com/fkr-0/sl101_linux/releases/download/ci-grate0098-inputs-v1/sl101-grate0098-ci-inputs.tar.gz"
RECIPE = Path(__file__).resolve().parent


def admit(run, run_id, historical=False, diagnostic=False, followup=False):
    c.require(sum((historical, diagnostic, followup)) <= 1, "conflicting admission modes")
    c.require(type(run_id) is int and run_id > 0 and run.get("id") == run_id,
              "producer run identity mismatch")
    c.require(run.get("path") == WORKFLOW and run.get("status") == "completed"
              and run.get("conclusion") == "success"
              and run.get("event") == "workflow_dispatch"
              and (run.get("head_repository") or {}).get("full_name") == REPO,
              "producer must be a successful trusted dispatch")
    source = run.get("head_sha", "")
    c.require(isinstance(source, str) and c.COMMIT.fullmatch(source), "invalid producer SHA")
    if historical:
        c.require(run_id == HISTORICAL_RUN and source == c.HISTORICAL_WPE,
                  "historical control must use exact recorded run")
    elif diagnostic:
        c.require(run_id == DIAGNOSTIC_RUN and source == c.DIAGNOSTIC_WPE
                  and run.get("head_branch") == DIAGNOSTIC_BRANCH,
                  "diagnostic control requires exact approved run, branch and source")
    elif followup:
        c.require(source == c.FOLLOWUP_WPE and run.get("head_branch") == FOLLOWUP_BRANCH,
                  "follow-up control requires exact approved branch and source")
    else:
        c.require(run.get("head_branch") == "main" and source != c.HISTORICAL_WPE,
                  "producer must be main, not historical control")
    return source


def extract_seed(archive, output):
    c.pin(archive, INPUT_SHA)
    c.require(not output.exists() and output.parent.is_dir(), "seed output already exists")
    c.pin(RECIPE / "dependency-base-lock.json", BASE_LOCK_SHA)
    base_lock = json.loads((RECIPE / "dependency-base-lock.json").read_text())
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        dest = Path(temp) / "seed"
        dest.mkdir()
        seen, files, total = set(), set(), 0
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar:
                name = c.safe_path(member.name.rstrip("/"))
                c.require(name not in seen and len(seen) < 512, "duplicate/oversized seed inventory")
                seen.add(name)
                c.require(name in {"base", "platform", "fixture.mp4", "publication.json"}
                          or name.startswith(("base/", "platform/")), "unexpected seed member")
                p = dest / name
                if member.isdir():
                    p.mkdir(parents=True, exist_ok=True)
                    continue
                c.require(member.isfile() and 0 <= member.size <= 160 * 1024**2,
                          "nonregular/oversized seed member")
                total += member.size
                c.require(total <= 256 * 1024**2, "seed size budget exceeded")
                p.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(member) as f, p.open("xb") as out:
                    shutil.copyfileobj(f, out)
                p.chmod(member.mode & 0o777)
                files.add(name)
        c.pin(dest / "publication.json", PUBLICATION_SHA)
        c.pin(dest / "fixture.mp4", FIXTURE_SHA)
        c.pin(dest / "platform/candidate.sha256", c.CI_PLATFORM_MANIFEST)
        platform = c.manifest_lines((dest / "platform/candidate.sha256").read_text(), "root/")
        base = {row["source"]: row for row in base_lock.values()}
        expected = {"publication.json", "fixture.mp4", "platform/candidate.sha256"}
        expected |= {"platform/root/" + name for name in platform}
        expected |= {"base/" + name for name in base}
        c.require(files == expected, "seed file inventory mismatch")
        for name, digest in platform.items():
            c.pin(dest / "platform/root" / name, digest)
        for name, row in base.items():
            p = dest / "base" / name
            c.pin(p, row["sha256"])
            c.require(p.stat().st_mode & 0o777 == row["mode"], "seed dependency mode drift")
        dest.rename(output)


def producer_archive(directory):
    archive = directory / "nurabrowser-wpe-musl-candidate.tar"
    sums = (directory / "SHA256SUMS.txt").read_text().splitlines()
    c.require(len(sums) == 1, "expected exactly one producer archive digest")
    match = re.fullmatch(r"([0-9a-f]{64}) [ *](?:/out/)?nurabrowser-wpe-musl-candidate\.tar", sums[0])
    c.require(match is not None, "malformed producer archive digest")
    digest = match.group(1)
    c.pin(archive, digest)
    return archive, digest


def assemble(args):
    source = admit(json.loads(args.run.read_text()), args.run_id, args.historical, args.diagnostic, args.followup)
    profile_sha = None if args.historical else (c.FOLLOWUP_PROFILE if args.followup else
                                                c.DIAGNOSTIC_PROFILE if args.diagnostic else PROFILE_SHA)
    archive, digest = producer_archive(args.wpe)
    extract_seed(args.seed, args.inputs)
    c.compose(argparse.Namespace(
        output=args.output, platform=args.inputs / "platform", base=args.inputs / "base",
        base_lock=RECIPE / "dependency-base-lock.json", base_lock_sha=BASE_LOCK_SHA,
        wpe=archive, wpe_sha=digest, wpe_source=source,
        profile_sha=profile_sha, historical_control=args.historical))
    manifest = c.sha(args.output / "manifest.json")
    c.verify(argparse.Namespace(output=args.output, manifest_sha=manifest))
    args.receipt.write_text(json.dumps({
        "schema": "sl101-ci-composition-v1", "producer_run": args.run_id,
        "source_sha": source, "profile_sha256": profile_sha,
        "presentation_diagnostic": args.diagnostic,
        "media_followup_diagnostic": args.followup,
        "wpe_archive_sha256": digest, "seed_archive_sha256": INPUT_SHA,
        "platform_manifest_sha256": c.CI_PLATFORM_MANIFEST,
        "manifest_sha256": manifest, "historical_control": args.historical,
        "deployment_allowed": False}, sort_keys=True, indent=2) + "\n")


def finalize(args):
    receipt = json.loads(args.receipt.read_text())
    c.require(receipt["schema"] == "sl101-ci-composition-v1"
              and receipt["deployment_allowed"] is False
              and receipt["seed_archive_sha256"] == INPUT_SHA, "invalid composition receipt")
    c.verify(argparse.Namespace(output=args.output, manifest_sha=receipt["manifest_sha256"]))
    manifest = json.loads((args.output / "manifest.json").read_text())
    c.require(manifest["historical_control"] == receipt["historical_control"]
              and manifest["wpe"]["source"] == receipt["source_sha"]
              and manifest["wpe"]["archive_sha256"] == receipt["wpe_archive_sha256"]
              and manifest["platform_manifest_sha256"] == c.CI_PLATFORM_MANIFEST,
              "composition receipt mismatch")
    diagnostic = receipt.get("presentation_diagnostic", False)
    followup = receipt.get("media_followup_diagnostic", False)
    historical = receipt["historical_control"]
    c.require(all(type(mode) is bool for mode in (historical, diagnostic, followup))
              and sum((historical, diagnostic, followup)) <= 1
              and receipt["profile_sha256"] == (None if historical else
                  c.FOLLOWUP_PROFILE if followup else c.DIAGNOSTIC_PROFILE if diagnostic else PROFILE_SHA)
              and receipt["profile_sha256"] == manifest["wpe"]["profile_sha256"]
              and (not diagnostic or (receipt["producer_run"] == DIAGNOSTIC_RUN
                  and receipt["source_sha"] == c.DIAGNOSTIC_WPE))
              and (not followup or (type(receipt["producer_run"]) is int and receipt["producer_run"] > 0
                  and receipt["source_sha"] == c.FOLLOWUP_WPE)), "diagnostic/profile receipt mismatch")
    log = (args.results / "run.log").read_text().splitlines()
    for marker in ("BROWSER_AND_GRAPHICS_LOADER_PASS", "MATCHED_OFFLINE_DECODE_PTS_CHECKSUMS_PASS",
                   "HOST_LOADER_AND_MEDIA_ONLY_NOT_BROWSER_PIXELS"):
        c.require(log.count(marker) == 1, "missing or ambiguous host result: " + marker)
    checksums = {}
    for kind, count in (("video", 48), ("audio", 94)):
        a, b = [args.results / f"{profile}.{kind}" for profile in ("libav-control", "libav-combined")]
        c.require(len(a.read_bytes().splitlines()) == count
                  and len(b.read_bytes().splitlines()) == count
                  and c.sha(a) == c.sha(b), "decoder result mismatch")
        checksums[kind] = {"records": count, "sha256": c.sha(a)}
    receipt.update({"host_acceptance": "PASS", "fixture_sha256": FIXTURE_SHA,
                    "matched_records": checksums, "host_log_sha256": c.sha(args.results / "run.log"),
                    "physical_gpu_qualified": False, "runtime_qualification": "UNQUALIFIED"})
    args.receipt.write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
    print("HOST_ACCEPTANCE_PASS_NOT_DEPLOYABLE")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="op", required=True)
    for name in ("admit", "assemble"):
        p = subs.add_parser(name)
        p.add_argument("--run", type=Path, required=True)
        p.add_argument("--run-id", type=int, required=True)
        p.add_argument("--historical", action="store_true")
        p.add_argument("--diagnostic", action="store_true")
        p.add_argument("--followup", action="store_true", help="explicit approved W7/W8 diagnostic producer")
        if name == "assemble":
            for arg in ("seed", "inputs", "wpe", "output", "receipt"):
                p.add_argument("--" + arg, type=Path, required=True)
    f = subs.add_parser("finalize")
    for arg in ("output", "receipt", "results"):
        f.add_argument("--" + arg, type=Path, required=True)
    args = parser.parse_args()
    if args.op == "admit":
        print(admit(json.loads(args.run.read_text()), args.run_id, args.historical, args.diagnostic, args.followup))
    elif args.op == "assemble":
        assemble(args)
    else:
        finalize(args)


if __name__ == "__main__":
    main()
