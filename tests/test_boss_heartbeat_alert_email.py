"""boss-heartbeat-alert sends EMAIL to support@blackceo.com (not Telegram)."""
import os, subprocess, stat, textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "boss-heartbeat-alert"


def run(tmp_path, extra_env, helper_rc=0, stale=True):
    state = tmp_path / "state"
    state.mkdir()
    (state / "boss-heartbeat").write_text(
        "- `BOSSCYCLE-CLEAN` 2020-01-01T00:00:00Z\n" if stale else
        "- `BOSSCYCLE-CLEAN` 2999-01-01T00:00:00Z\n")
    out = tmp_path / "out.txt"
    helper = tmp_path / "helper.py"
    helper.write_text(textwrap.dedent(f"""\
        import sys
        open({str(out)!r}, "a").write(" ".join(sys.argv[1:]) + "\\n" + sys.stdin.read())
        sys.exit({helper_rc})
        """))
    openclaw = tmp_path / "openclaw"
    openclaw.write_text("#!/bin/sh\necho CALLED >> %s\n" % (tmp_path / "tg.txt"))
    openclaw.chmod(openclaw.stat().st_mode | stat.S_IXUSR)
    env = dict(os.environ, HOME=str(tmp_path), BOSS_ALERT_STATE_DIR=str(state),
               BOSS_ALERT_LEDGER=str(tmp_path / "none.md"), BOSS_ALERT_MAIL_HELPER=str(helper),
               BOSS_ALERT_BOX_NAME="testbox", BOSS_ALERT_RETRY_SLEEP_UNIT="0",
               OPENCLAW_BIN=str(openclaw), **extra_env)
    r = subprocess.run(["bash", str(TOOL)], env=env, capture_output=True, text=True)
    return r, out, state, tmp_path / "tg.txt"


def test_stale_boss_emails_support_with_heartbeat_subject(tmp_path):
    r, out, state, tg = run(tmp_path, {})
    assert r.returncode == 0, r.stderr
    sent = out.read_text()
    assert "--to support@blackceo.com" in sent
    assert "--from support@blackceo.com" in sent
    assert "--subject OpenClaw Heartbeat Alert - testbox" in sent
    assert "Repair Request" not in sent
    assert "BOSS HEARTBEAT ALERT" in sent
    assert not tg.exists(), "must not call the Telegram gateway"
    assert (state / "boss-heartbeat-alert.state").exists()


def test_send_failure_exits_2_and_does_not_arm_cooldown(tmp_path):
    r, out, state, tg = run(tmp_path, {}, helper_rc=1)
    assert r.returncode == 2
    assert not (state / "boss-heartbeat-alert.state").exists()
    assert "ALERT SEND FAILED" in (state / "boss-heartbeat-alert.log").read_text()


def test_healthy_boss_sends_nothing(tmp_path):
    r, out, state, tg = run(tmp_path, {}, stale=False)
    assert r.returncode == 0
    assert not out.exists()


def test_test_mode_never_emails_support(tmp_path):
    r, out, state, tg = run(tmp_path, {"BOSS_ALERT_TEST_MODE": "1"})
    assert r.returncode == 0
    assert not out.exists()
    r2_dir = tmp_path / "b"
    r2_dir.mkdir()
    r2, out2, _, _ = run(r2_dir, {"BOSS_ALERT_TEST_MODE": "1", "BOSS_ALERT_TEST_SINK_EMAIL": "sink@example.test"})
    assert "--to sink@example.test" in out2.read_text()
    assert "support@blackceo.com" not in out2.read_text().split("\n")[0].replace("--from support@blackceo.com", "")


def test_dry_run_does_not_send_or_arm(tmp_path):
    r, out, state, tg = run(tmp_path, {"BOSS_ALERT_DRY_RUN": "1"})
    assert r.returncode == 0
    assert not out.exists()
    assert not (state / "boss-heartbeat-alert.state").exists()
