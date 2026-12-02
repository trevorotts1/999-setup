"""Skill 75 v2.9.220: a picture saved under a retry name is found by EVERY reader.

Live defect (a client box, 2026-12-02): a burst of Agnes picture refusals
(HTTP 429 rate_limit_exceeded) left the agent unable to retry the same picture,
so it ran it under made-up keys (``segment-1-end-r2``); the readers looked for
the plain name only and the picture, already paid for, was made again or the
clip was held. Now ``keyframe-seg-N-ROLE`` is found first, then the highest
``-rN`` retry name (``keyframe-seg-...`` or ``segment-...`` stem), by the one
finder every reader shares.

Run: python3 scripts/core/intake_preflight/test_agnes_retry_names_r3.py
"""
import os as _s75o, sys as _s75s; _s75s.path.insert(0, _s75o.path.join(_s75o.path.dirname(_s75o.path.abspath(__file__)), "..", "isolation_guard")); import s75_isolation as _s75i; _s75i.arm_process(); _s75s.path.pop(0)  # noqa: E402,F401  (Skill 75 test isolation: one shared entry)
import json
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from test_factory_method_agnes import (  # noqa: E402
    make_run, next_env, method)

PNG = b"\x89PNG\r\n\x1a\nretry-picture"
JPG = b"\xff\xd8\xff\xe0 retry-picture"


def _seg(run, n=2):
    d = Path(run) / "generation" / "segments" / ("segment-%d" % n)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _fresh(tmp, stage="video-generation"):
    return make_run(Path(tmp), stage, agnes="yes", method=method(),
                    storyboard="approved" if stage == "video-generation" else None,
                    progress={"clips_total": 3, "clips_done": 0, "in_flight": 0,
                              "waiting_reason": None})


def _all_readers(run, n, role):
    import factory as FA
    from agnes_dispatch import agnes_dispatch as AD
    from frame_support import approved_frames as AF
    return {"factory": Path(FA._agnes_frame_path(run, n, role)).name,
            "approved_frames": Path(AF.segment_path(run, n, role)).name,
            "frame_picture_path": Path(AD.frame_picture_path(run, n, role)).name}


def test_the_plain_name_wins_over_every_retry_name():
    with tempfile.TemporaryDirectory(prefix="agnes-r3-") as tmp:
        seg = _seg(tmp)
        for name in ("keyframe-seg-2-end-r2.png", "keyframe-seg-2-end-r3.png",
                     "segment-2-end-r9.png", "keyframe-seg-2-end.png"):
            (seg / name).write_bytes(PNG)
        for who, name in _all_readers(tmp, 2, "end").items():
            assert name == "keyframe-seg-2-end.png", (who, name)


def test_the_highest_retry_number_wins_when_there_is_no_plain_name():
    with tempfile.TemporaryDirectory(prefix="agnes-r3-") as tmp:
        seg = _seg(tmp)
        for name in ("keyframe-seg-2-end-r2.png", "keyframe-seg-2-end-r10.jpg",
                     "segment-2-end-r3.png"):
            (seg / name).write_bytes(PNG)
        for who, name in _all_readers(tmp, 2, "end").items():
            assert name == "keyframe-seg-2-end-r10.jpg", (who, name)   # 10 beats 3 and 2


def test_the_segment_stem_retry_name_an_agent_invented_is_found():
    with tempfile.TemporaryDirectory(prefix="agnes-r3-") as tmp:
        seg = _seg(tmp)
        (seg / "segment-2-end-r2.png").write_bytes(PNG)
        for who, name in _all_readers(tmp, 2, "end").items():
            assert name == "segment-2-end-r2.png", (who, name)


def test_a_retry_name_is_only_that_segment_and_that_role():
    with tempfile.TemporaryDirectory(prefix="agnes-r3-") as tmp:
        seg = _seg(tmp)
        (seg / "keyframe-seg-2-start-r2.png").write_bytes(PNG)       # other role
        _seg(tmp, 3)
        (_seg(tmp, 3) / "keyframe-seg-3-end-r2.png").write_bytes(PNG)  # other segment
        for who, name in _all_readers(tmp, 2, "end").items():
            assert name == "keyframe-seg-2-end.png", (who, name)      # the missing name
        assert not (seg / "keyframe-seg-2-end.png").exists()


def test_an_empty_retry_file_is_not_a_picture():
    with tempfile.TemporaryDirectory(prefix="agnes-r3-") as tmp:
        seg = _seg(tmp)
        (seg / "keyframe-seg-2-end-r2.png").write_bytes(b"")
        (seg / "keyframe-seg-2-end-r1.png").write_bytes(PNG)
        for who, name in _all_readers(tmp, 2, "end").items():
            assert name == "keyframe-seg-2-end-r1.png", (who, name)


def test_a_picture_under_a_retry_name_is_not_made_again():
    with tempfile.TemporaryDirectory(prefix="agnes-r3-") as tmp:
        run = _fresh(tmp, "image-keyframes")
        seg = _seg(run, 1)
        (seg / "keyframe-seg-1-start-r2.png").write_bytes(PNG)
        (seg / "segment-1-end-r2.jpg").write_bytes(JPG)
        proc, doc = next_env(run)
        jobs = doc["data"]["agnes"]["keyframe_jobs"]
        assert proc.returncode == 0, doc
        assert [(j["segment"], j["role"]) for j in jobs] == [
            (2, "start"), (2, "end"), (3, "start"), (3, "end")], jobs


def test_frame_urls_uploads_the_retry_named_picture_under_the_plain_key():
    from agnes_dispatch import agnes_dispatch as AD
    with tempfile.TemporaryDirectory(prefix="agnes-r3-") as tmp:
        run = _fresh(tmp)
        seg = _seg(run, 2)
        # the approved start picture stays; the end picture was made under -r2
        end = seg / "keyframe-seg-2-end.png"
        data = end.read_bytes()
        end.unlink()
        (seg / "keyframe-seg-2-end-r2.png").write_bytes(data)
        sent = []
        out = AD.publish_frame_urls(
            run, 2, uploader=lambda p: sent.append(Path(p).name) or "https://x.invalid/" + Path(p).name)
        assert out.get("outcome") == "ok", out
        assert sent == ["keyframe-seg-2-start.png", "keyframe-seg-2-end-r2.png"], sent
        book = json.loads((run / "control" / "agnes-frame-urls.json").read_text())
        assert book["keyframe-seg-2-end"].endswith("keyframe-seg-2-end-r2.png")  # the plain key


def test_the_approved_binding_hashes_the_retry_named_picture():
    from frame_support import approved_frames as AF
    with tempfile.TemporaryDirectory(prefix="agnes-r3-") as tmp:
        run = _fresh(tmp)
        seg = _seg(run, 2)
        start = seg / "keyframe-seg-2-start.png"
        data = start.read_bytes()
        start.rename(seg / "keyframe-seg-2-start-r2.png")
        assert AF.refusal(run, 2) is None            # same approved bytes, retry name
        (seg / "keyframe-seg-2-start-r2.png").write_bytes(b"not the approved picture")
        refused = AF.refusal(run, 2)
        assert refused and refused["role"] == "start", refused
        assert data != b"not the approved picture"


def test_the_docs_say_wait_and_retry_the_same_key_with_a_new_attempt_id():
    skill = HERE.parent.parent.parent
    docs = {"SKILL.md": (skill / "SKILL.md").read_text(encoding="utf-8"),
            "references/stage-runbook.md":
                (skill / "references" / "stage-runbook.md").read_text(encoding="utf-8"),
            "stage_commands.json (agnes-keyframes produces)":
                json.loads((HERE / "stage_commands.json").read_text(encoding="utf-8"))
                ["agnes-keyframes"]["produces"]}
    for name, text in docs.items():
        low = " ".join(text.lower().split())
        assert "same logical key" in low, name
        assert "new attempt id" in low or "new `--attempt-id`" in low, name
        assert "never invent a new logical key" in low, name
        assert "does not use up a try" in low or "never uses up a try" in low \
            or "not use up a try" in low, name


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main(["-q", "-p", "no:cacheprovider", __file__]))
