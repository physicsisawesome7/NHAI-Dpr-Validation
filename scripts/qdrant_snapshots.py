"""Export and restore Qdrant collection snapshots for hackathon submission & setup.

Usage:
    # Export both default collections (KB + project) to snapshots/
    .\\.venv\\Scripts\\python.exe -m scripts.qdrant_snapshots export

    # Restore snapshots from snapshots/ into running Qdrant (127.0.0.1:6333)
    .\\.venv\\Scripts\\python.exe -m scripts.qdrant_snapshots restore
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
from typing import Any

import httpx

DEFAULT_QDRANT_URL = os.environ.get("QDRANT_KB_URL", "http://127.0.0.1:6333").rstrip("/")
DEFAULT_COLLECTIONS = ["dpr_proj_dpr_2", "nh753b_reference_docling_v1"]
ROOT_DIR = Path(__file__).resolve().parents[1]
SNAPSHOTS_DIR = ROOT_DIR / "snapshots"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def export_snapshots(
    qdrant_url: str,
    collections: list[str],
    out_dir: Path,
    reuse_existing: bool = True,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "qdrant_url": qdrant_url,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "collections": {},
    }

    with httpx.Client(timeout=httpx.Timeout(1800.0, connect=10.0)) as client:
        for col in collections:
            info_resp = client.get(f"{qdrant_url}/collections/{col}")
            info_resp.raise_for_status()
            points_count = info_resp.json()["result"].get("points_count", 0)

            existing = client.get(f"{qdrant_url}/collections/{col}/snapshots").json().get("result", [])
            snap_name = None
            created_fresh = False
            if reuse_existing and existing:
                snap_name = existing[-1]["name"]
                print(f"[export] reusing existing Qdrant snapshot for {col}: {snap_name}")
            else:
                before_names = {s["name"] for s in existing}
                snap_resp = client.post(f"{qdrant_url}/collections/{col}/snapshots", params={"wait": "false"})
                snap_resp.raise_for_status()
                import time

                deadline = time.time() + 1800.0
                while time.time() < deadline:
                    cur = client.get(f"{qdrant_url}/collections/{col}/snapshots").json().get("result", [])
                    fresh = [s for s in cur if s["name"] not in before_names]
                    if fresh:
                        snap_name = fresh[-1]["name"]
                        created_fresh = True
                        break
                    time.sleep(3.0)
                if not snap_name:
                    raise TimeoutError(f"Timed out waiting for snapshot creation on {col}")

            dest = out_dir / f"{col}.snapshot"
            try:
                with client.stream("GET", f"{qdrant_url}/collections/{col}/snapshots/{snap_name}") as dl:
                    dl.raise_for_status()
                    with dest.open("wb") as f:
                        for chunk in dl.iter_bytes(chunk_size=1024 * 1024):
                            f.write(chunk)
            finally:
                if created_fresh:
                    try:
                        client.delete(f"{qdrant_url}/collections/{col}/snapshots/{snap_name}")
                    except Exception:
                        pass

            size_bytes = dest.stat().st_size
            digest = _sha256_file(dest)
            manifest["collections"][col] = {
                "filename": dest.name,
                "points_count": points_count,
                "size_bytes": size_bytes,
                "size_mb": round(size_bytes / (1024 * 1024), 2),
                "sha256": digest,
            }
            print(f"[export] {col} -> {dest.name} ({points_count} pts, {size_bytes / (1024 * 1024):.2f} MB)")

    manifest_path = out_dir / "snapshot_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def restore_snapshots(
    qdrant_url: str,
    collections: list[str],
    in_dir: Path,
    target_map: dict[str, str] | None = None,
) -> dict[str, Any]:
    results: dict[str, Any] = {}
    with httpx.Client(timeout=httpx.Timeout(1800.0, connect=10.0)) as client:
        for src_col in collections:
            snap_path = in_dir / f"{src_col}.snapshot"
            if not snap_path.exists():
                raise FileNotFoundError(f"Snapshot file not found: {snap_path}")
            target_col = (target_map or {}).get(src_col, src_col)

            with snap_path.open("rb") as f:
                up = client.post(
                    f"{qdrant_url}/collections/{target_col}/snapshots/upload",
                    params={"priority": "snapshot"},
                    files={"snapshot": (snap_path.name, f, "application/octet-stream")},
                )
            up.raise_for_status()

            info = client.get(f"{qdrant_url}/collections/{target_col}")
            info.raise_for_status()
            res = info.json()["result"]
            results[target_col] = {
                "status": res.get("status"),
                "points_count": res.get("points_count", 0),
                "source_snapshot": snap_path.name,
            }
            print(f"[restore] {snap_path.name} -> {target_col} (status={res.get('status')}, pts={res.get('points_count')})")
    return results


def repack_clean_snapshots(
    qdrant_url: str,
    collections: list[str],
    out_dir: Path,
    staging_port: int = 16333,
) -> dict[str, Any]:
    """Copy collections into a fresh Linux-volume Qdrant container and export clean, compact snapshots."""
    out_dir.mkdir(parents=True, exist_ok=True)
    name = "nhai-qdrant-repack-tmp"
    subprocess.run(["docker", "rm", "-f", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    subprocess.run(
        ["docker", "run", "-d", "--rm", "--name", name, "-p", f"{staging_port}:6333", "qdrant/qdrant:latest"],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    dst_url = f"http://127.0.0.1:{staging_port}"
    try:
        manifest: dict[str, Any] = {
            "qdrant_url": qdrant_url,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "collections": {},
        }
        with httpx.Client(timeout=httpx.Timeout(300.0, connect=10.0)) as client:
            for _ in range(30):
                try:
                    if client.get(f"{dst_url}/collections").status_code == 200:
                        break
                except Exception:
                    pass
                time.sleep(0.5)

            for col in collections:
                info = client.get(f"{qdrant_url}/collections/{col}").json()["result"]
                params = info["config"]["params"]
                create_body: dict[str, Any] = {}
                if params.get("vectors"):
                    create_body["vectors"] = params["vectors"]
                if params.get("sparse_vectors"):
                    create_body["sparse_vectors"] = params["sparse_vectors"]
                if params.get("on_disk_payload") is not None:
                    create_body["on_disk_payload"] = params["on_disk_payload"]

                client.delete(f"{dst_url}/collections/{col}")
                client.put(f"{dst_url}/collections/{col}", json=create_body).raise_for_status()
                for fname, fmeta in (info.get("payload_schema") or {}).items():
                    dt = fmeta.get("data_type")
                    if dt:
                        client.put(
                            f"{dst_url}/collections/{col}/index",
                            json={"field_name": fname, "field_schema": dt},
                        ).raise_for_status()

                offset = None
                while True:
                    sc_body: dict[str, Any] = {"limit": 250, "with_payload": True, "with_vector": True}
                    if offset is not None:
                        sc_body["offset"] = offset
                    sc = client.post(f"{qdrant_url}/collections/{col}/points/scroll", json=sc_body)
                    sc.raise_for_status()
                    res = sc.json()["result"]
                    pts = res.get("points") or []
                    if not pts:
                        break
                    client.put(f"{dst_url}/collections/{col}/points", params={"wait": "true"}, json={"points": pts}).raise_for_status()
                    offset = res.get("next_page_offset")
                    if offset is None:
                        break

                for _ in range(60):
                    st = client.get(f"{dst_url}/collections/{col}").json()["result"]
                    if st["status"] == "green":
                        break
                    time.sleep(0.5)
                pts_cnt = st["points_count"]

                snap = client.post(f"{dst_url}/collections/{col}/snapshots").json()["result"]["name"]
                dest = out_dir / f"{col}.snapshot"
                with client.stream("GET", f"{dst_url}/collections/{col}/snapshots/{snap}") as dl:
                    dl.raise_for_status()
                    with dest.open("wb") as f:
                        for chunk in dl.iter_bytes(chunk_size=1024 * 1024):
                            f.write(chunk)
                size_bytes = dest.stat().st_size
                manifest["collections"][col] = {
                    "filename": dest.name,
                    "points_count": pts_cnt,
                    "size_bytes": size_bytes,
                    "size_mb": round(size_bytes / (1024 * 1024), 2),
                    "sha256": _sha256_file(dest),
                }
                print(f"[repack] {col} -> {dest.name} ({pts_cnt} pts, {size_bytes / (1024 * 1024):.2f} MB)")

        (out_dir / "snapshot_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return manifest
    finally:
        subprocess.run(["docker", "stop", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Export or restore Qdrant snapshots for NHAI DPR Validation.")
    parser.add_argument("action", choices=["export", "restore", "repack"], help="Export, restore, or cleanly repack snapshots.")
    parser.add_argument("--url", default=DEFAULT_QDRANT_URL, help=f"Qdrant URL (default: {DEFAULT_QDRANT_URL})")
    parser.add_argument(
        "--collections",
        nargs="+",
        default=DEFAULT_COLLECTIONS,
        help=f"Collections to process (default: {' '.join(DEFAULT_COLLECTIONS)})",
    )
    parser.add_argument("--dir", default=str(SNAPSHOTS_DIR), help=f"Snapshot directory (default: {SNAPSHOTS_DIR})")
    args = parser.parse_args()

    snap_dir = Path(args.dir)
    if args.action == "export":
        export_snapshots(args.url.rstrip("/"), args.collections, snap_dir)
    elif args.action == "repack":
        repack_clean_snapshots(args.url.rstrip("/"), args.collections, snap_dir)
    else:
        restore_snapshots(args.url.rstrip("/"), args.collections, snap_dir)


if __name__ == "__main__":
    main()
