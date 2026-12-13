import hashlib

from esaa.file_effects import ARTIFACT_DIR, persist_artifact, plan_artifact
from esaa.review_evidence import artifact_matches


def test_binary(tmp_path):
    digest = hashlib.sha256(b"abc").hexdigest()
    blobs = tmp_path / ARTIFACT_DIR / "blobs"
    blobs.mkdir(parents=True)
    blob = blobs / digest
    blob.write_bytes(b"abc")
    effect, payload = plan_artifact(
        dict(path="src/a.bin", encoding="binary", after_sha256=digest, bytes=3), ""
    )
    persist_artifact(tmp_path, payload)
    assert artifact_matches(tmp_path, effect)
    assert not artifact_matches(tmp_path, dict(effect, path="src/b.bin"))
    blob.write_bytes(b"def")
    assert not artifact_matches(tmp_path, effect)
