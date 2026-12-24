#!/usr/bin/env python3
"""U01: the Drama Studio pop-up is gone (R-POP-1, R-POP-2, R-POP-4, R-POP-6).

    python3 -m pytest .claude/skills/drama-studio/prove/test_ds_u01.py      # or run this file

Everything happens in a scratch home. "Opening a session" is done here the way Claude Code does it
for a plugin folder: arm the monitors in monitors/monitors.json that say "always", run the
SessionStart hooks in hooks/hooks.json, and read what lands on the first screen. The update is the
real scripts/auto-update-mac.sh against a scratch checkout. launchctl, crontab and ps are fakes on
PATH, so no timer and no process of the real account is ever read, stopped or unloaded. The
watchers it stops are real processes, started here from the scratch home.

Each rule is read by one finder, and each finder must also go red on a planted old piece.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

PY = sys.executable or "python3"
SKILL = pathlib.Path(__file__).resolve().parent.parent
REPO = SKILL.parents[2]
UPDATER = REPO / "scripts" / "auto-update-mac.sh"
IN_REPO = (REPO / "AGENT_INSTALL.md").is_file()      # an installed copy of the skill has no update script

ORDER = 'DRAMA_ORDER r_123 "Spring Sale"'
# Split so that a plain search of the installed skill for either text finds nothing, this file included.
ALWAYS = '"when": ' + '"always"'
NOTICE = "display " + "notification"
LABEL = "com.blackceo.drama-studio"
OLD_TIMERS = (LABEL + ".heartbeat", LABEL + ".option3", LABEL + ".option3.claude")
KEEPALIVE = LABEL + ".engine"         # the one new keep-alive (U15)
BRIDGE = LABEL + "-bridge"            # carries the orders from the mini app; kept (REA, A7)

# What the old version shipped.
OLD_MONITORS = ('[{"name": "drama-studio-option2", "description": "watcher", "command": '
                '"\\"${CLAUDE_PLUGIN_ROOT}\\"/studio_check.py --watch --every 120", %s}]\n' % ALWAYS)
OLD_HOOKS = ('{"hooks": {"SessionStart": [{"hooks": [{"command": '
             '"\\"${CLAUDE_PLUGIN_ROOT}\\"/studio_check.py --hook", "timeout": 10, "type": "command"}]}]}}\n')

FAKE_LAUNCHCTL = """#!/bin/sh
# print <domain/label> | bootout <domain/label> | list; a loaded job is a file in $FAKES/jobs
job="$FAKES/jobs/${2##*/}"
case "$1" in
  print) [ -f "$job" ] && cat "$job" || exit 113 ;;
  bootout) echo "$2" >> "$FAKES/bootout.log"; rm "$job" ;;
  list) ls "$FAKES/jobs" ;;
  *) exit 64 ;;
esac
"""
FAKE_CRONTAB = """#!/bin/sh
case "$1" in
  -l) cat "$FAKES/crontab" ;;
  -) cat > "$FAKES/crontab.new" && mv "$FAKES/crontab.new" "$FAKES/crontab"; echo write >> "$FAKES/crontab.log" ;;
  *) exit 64 ;;
esac
"""
FAKE_PS = """#!/bin/sh
[ "$1" = -xwwo ] || exit 0
while read -r pid args; do kill -0 "$pid" 2>/dev/null && echo "$pid $args"; done < "$FAKES/ps"
exit 0
"""
# setup-macos.sh --skills-only copies the bundle's files over the installed ones and deletes nothing.
FAKE_SETUP = """#!/bin/sh
[ "$*" = --skills-only ] || exit 9
src="$(cd "$(dirname "$0")/../../drama-studio" && pwd)"
for root in .claude .claude-nine; do cp -R "$src/." "$HOME/$root/skills/drama-studio/" || exit 1; done
"""


def write(path, text, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


def tree(root):
    """Every path under root with its bytes: two equal trees mean nothing was written."""
    return {str(p.relative_to(root)): p.read_bytes() if p.is_file() else None for p in root.rglob("*")}


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="ds-u01-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.home = self.tmp / "home"
        self.state = self.home / ".drama-studio"
        self.state.mkdir(parents=True)
        self.fakes = self.tmp / "fakes"
        (self.fakes / "jobs").mkdir(parents=True)
        for name, text in (("launchctl", FAKE_LAUNCHCTL), ("crontab", FAKE_CRONTAB), ("ps", FAKE_PS)):
            write(self.fakes / "bin" / name, text, 0o755)
        write(self.fakes / "ps", "")
        write(self.fakes / "crontab", "")
        self.env = {"HOME": str(self.home), "FAKES": str(self.fakes), "LANG": "en_US.UTF-8",
                    "TMPDIR": str(self.tmp), "PYTHONDONTWRITEBYTECODE": "1",
                    "PATH": "%s:%s:%s" % (self.fakes / "bin", os.path.dirname(PY), os.environ.get("PATH", "")),
                    # one waiting fake order on a computer that once chose Option 2: the loudest case
                    "DRAMA_STUDIO_FAKE": "1", "DRAMA_STUDIO_FAKE_LINE": ORDER, "DRAMA_STUDIO_OPTION": "2"}
        self.skills = [self.home / root / "skills" / "drama-studio" for root in (".claude", ".claude-nine")]
        for skill in self.skills:
            shutil.copytree(str(SKILL), str(skill), ignore=shutil.ignore_patterns("__pycache__"))
        self.started = []
        self.addCleanup(self.stop_all)

    def stop_all(self):
        for p in self.started:
            if p.poll() is None:
                p.kill()
            p.wait()

    # ------------------------------------------------------------ sessions
    def spawn(self, argv, ps_args):
        """A real process from the scratch home, and its line in the fake ps."""
        p = subprocess.Popen(argv, env=self.env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.started.append(p)
        with open(str(self.fakes / "ps"), "a", encoding="utf-8") as fh:
            fh.write("%d %s\n" % (p.pid, ps_args))
        return p

    def open_sessions(self):
        """One Claude Code and one claude-nine session. Returns (live watchers, first screen)."""
        watchers, screen = [], ""
        for skill in self.skills:
            env = dict(self.env, CLAUDE_PLUGIN_ROOT=str(skill))
            monitors = skill / "monitors" / "monitors.json"
            for m in json.loads(monitors.read_text(encoding="utf-8")) if monitors.is_file() else []:
                if m.get("when", "always") == "always":
                    args = m["command"].split("/studio_check.py ")[1]
                    script = str(skill / "studio_check.py")
                    watchers.append(self.spawn([PY, script] + args.split(), "%s %s %s" % ("python3", script, args)))
            hooks = json.loads((skill / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
            for group in hooks.get("SessionStart", []):
                for h in group["hooks"]:
                    screen += subprocess.run(["sh", "-c", h["command"]], env=env, capture_output=True, text=True,
                                             input='{"source": "startup", "session_id": "s1"}', timeout=60).stdout
        time.sleep(2)
        return [p for p in watchers if p.poll() is None], screen

    def install_old(self):
        for skill in self.skills:
            write(skill / "monitors" / "monitors.json", OLD_MONITORS)
            write(skill / "hooks" / "hooks.json", OLD_HOOKS)
        write(self.state / "state.json.tmp.4242", "{}")
        for label in OLD_TIMERS + (BRIDGE, KEEPALIVE):
            self.load_timer(label)
        script = self.skills[0] / "option3_runner.py"
        write(self.fakes / "crontab", "# my own jobs\n0 3 * * * /usr/local/bin/backup.sh\n"
              "*/2 * * * * python3 %s check\n" % script)

    def load_timer(self, label, running=False):
        plist = self.home / "Library" / "LaunchAgents" / (label + ".plist")
        write(plist, "<plist/>")
        write(self.fakes / "jobs" / label, "gui/501/%s = {\n\tpath = %s\n\tstate = %s\n%s}\n"
              % (label, plist, "running" if running else "not running", "\tpid = 77\n" if running else ""))

    # ------------------------------------------------------------ finders (empty = the rule holds)
    def always_on(self):
        """R-POP-1: files in the installed skill that arm something for every session."""
        return [str(p) for s in self.skills for p in s.rglob("*") if p.name == "monitors.json"
                or p.is_file() and ALWAYS in p.read_text(encoding="utf-8", errors="replace")]

    def leftovers(self):
        """R-POP-4 and R-POP-6: old pieces still on this computer."""
        found = ["folder " + str(s / "monitors") for s in self.skills if (s / "monitors").exists()]
        found += ["temp file " + p.name for p in self.state.glob("state.json.tmp.*")]
        found += ["notice in " + str(p) for s in self.skills for p in s.rglob("*")
                  if p.is_file() and NOTICE in p.read_text(encoding="utf-8", errors="replace")]
        listed = subprocess.run(["launchctl", "list"], env=self.env, capture_output=True, text=True).stdout
        found += ["timer " + n for n in listed.split() if "drama-studio" in n and n not in (KEEPALIVE, BRIDGE)]
        found += ["timer file " + p.name for p in (self.home / "Library" / "LaunchAgents").glob("*drama-studio*")
                  if p.stem not in (KEEPALIVE, BRIDGE)]
        cron = subprocess.run(["crontab", "-l"], env=self.env, capture_output=True, text=True).stdout
        found += ["crontab line " + line for line in cron.splitlines() if "drama-studio" in line]
        return found

    # ------------------------------------------------------------ the update
    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com"] + [str(a) for a in args],
                       check=True, capture_output=True,
                       env=dict(self.env, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null"))

    def make_checkout(self):
        """A 999 checkout one commit behind its origin; the new commit carries the skill under test."""
        self.origin, self.checkout = self.tmp / "origin", self.home / "999-setup"
        write(self.origin / "VERSION", "1.0.0\n")
        self.git("init", "-q", "-b", "main", self.origin)
        self.git("-C", self.origin, "add", "-A")
        self.git("-C", self.origin, "commit", "-qm", "old")
        self.git("clone", "-q", self.origin, self.checkout)
        skills = self.origin / ".claude" / "skills"
        shutil.copytree(str(SKILL), str(skills / "drama-studio"), ignore=shutil.ignore_patterns("__pycache__"))
        write(skills / "nine-router-setup" / "scripts" / "setup-macos.sh", FAKE_SETUP, 0o755)
        self.git("-C", self.origin, "add", "-A")
        self.git("-C", self.origin, "commit", "-qm", "new")

    def update(self, *args, script=UPDATER):
        env = dict(self.env, AUTO_UPDATE_UNAME="Darwin", OPENCLAW_UPDATE_LEASE=str(self.tmp / "lease"),
                   AUTO_UPDATE_LOCK_HELPER=str(REPO / "tests" / "fixtures" / "box-update-lock.sh"),
                   AUTO_UPDATE_LOCK_WAIT="0", BUL_AGENT_PULL_LOCKS="", BUL_MAINTENANCE_LOCKS="")
        p = subprocess.run(["bash", str(script), "--checkout", str(self.checkout)] + list(args), env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stdout.strip().splitlines()[-1]


class CleanInstall(Case):
    def test_no_watcher_starts_by_itself(self):
        """R-POP-1."""
        self.assertEqual(self.always_on(), [])
        self.assertEqual(self.open_sessions()[0], [])

        write(self.skills[1] / "monitors" / "monitors.json", OLD_MONITORS)       # planted
        self.assertEqual(len(self.always_on()), 1, "a planted monitors.json was not found")
        self.assertEqual(len(self.open_sessions()[0]), 1, "a planted monitors.json started no watcher")

    def test_a_new_session_prints_nothing(self):
        """R-POP-2, with one order waiting."""
        self.assertNotIn("Drama Studio", self.open_sessions()[1])

        write(self.skills[0] / "hooks" / "hooks.json", OLD_HOOKS)                # planted
        self.assertIn("Drama Studio", self.open_sessions()[1], "a planted hook printed nothing")

    def test_no_notice_and_no_timer_ships(self):
        """R-POP-6 on a clean install: nothing can send the notice, nothing can install its timer."""
        self.assertEqual(self.leftovers(), [])
        write(self.state / "state.json", json.dumps({"desktop_opt_in": True, "cached_line": ORDER}))
        before = tree(self.home)
        for script, arg in (("studio_check.py", "--desktop"), ("heartbeat.py", "install"), ("heartbeat.py", "beat")):
            p = subprocess.run([PY, str(self.skills[0] / script), arg], env=self.env, capture_output=True, timeout=60)
            self.assertEqual((p.returncode, p.stdout), (2, b""), (script, arg))
        self.assertEqual(tree(self.home), before)

        write(self.skills[0] / "planted.py", "# " + NOTICE)                      # planted
        self.assertEqual(len(self.leftovers()), 1, "a planted notice was not found")


@unittest.skipUnless(IN_REPO, "an installed copy of the skill has no update script beside it")
class Update(Case):
    def setUp(self):
        super().setUp()
        self.make_checkout()

    def test_the_update_cleans_an_old_install(self):
        """R-POP-4 and R-POP-6."""
        self.install_old()
        watchers, _screen = self.open_sessions()
        self.assertEqual(len(watchers), 2, "the old version started no watcher, so stopping it proves nothing")
        self.assertEqual(len(self.leftovers()), 2 + 1 + 3 + 3 + 1, self.leftovers())
        # The client's own things, a program that only talks about the watcher, and another copy's watcher.
        kept = {self.state / "machine.key": "fake", self.state / "state.json": '{"option": 2}',
                self.state / "option3-runs" / "run-1.json": "{}", self.home / "drama-runs" / "r_1" / "a.txt": "a"}
        for path, text in kept.items():
            write(path, text)
        sleeper = [PY, "-c", "import time; time.sleep(300)"]
        script = self.skills[0] / "studio_check.py"
        others = [self.spawn(sleeper, "/bin/zsh -c %s --watch --every 120" % script),
                  self.spawn(sleeper, "python3 /elsewhere/studio_check.py --watch --every 120")]

        last = self.update()
        self.assertIn("result=UPDATED", last)
        self.assertNotIn("not finished", last)
        self.assertEqual(self.leftovers(), [])
        for p in watchers:
            p.wait(timeout=10)                                                    # a live watcher raises here
        self.assertEqual([p.poll() for p in others], [None, None], "stopped a process that is no watcher")
        self.assertEqual({p: p.read_text(encoding="utf-8") for p in kept}, kept)
        self.assertEqual(sorted(os.listdir(str(self.fakes / "jobs"))), sorted([BRIDGE, KEEPALIVE]))
        self.assertEqual((self.fakes / "crontab").read_text(encoding="utf-8"),
                         "# my own jobs\n0 3 * * * /usr/local/bin/backup.sh\n")
        watchers, screen = self.open_sessions()
        self.assertEqual((watchers, screen), ([], ""), "the updated install still starts something")

        # Safe to run twice: the second run finds nothing and changes nothing.
        before = tree(self.home), tree(self.fakes)
        last = self.update()
        self.assertIn("result=CURRENT", last)
        self.assertNotIn("Drama Studio", last)
        self.assertEqual((tree(self.home), tree(self.fakes)), before)

        self.load_timer(OLD_TIMERS[0])                                            # planted
        self.assertEqual(len(self.leftovers()), 2, "a planted old timer was not found")

    def test_an_already_current_checkout_is_cleaned_too(self):
        """The run that delivers the clean-up is still the old script, so the next one must do it."""
        self.update()
        self.install_old()
        self.assertIn("result=CURRENT", self.update())
        self.assertEqual(self.leftovers(), [])

    def test_check_changes_nothing(self):
        self.update()
        self.install_old()
        before = tree(self.home), tree(self.fakes)
        self.update("--check")
        self.assertEqual((tree(self.home), tree(self.fakes)), before)

    def test_a_running_option_3_job_is_left_for_the_next_update(self):
        self.load_timer(OLD_TIMERS[1], running=True)
        self.assertIn("not finished", self.update())
        self.assertEqual(len(self.leftovers()), 2)
        self.load_timer(OLD_TIMERS[1])
        self.assertNotIn("not finished", self.update())
        self.assertEqual(self.leftovers(), [])

    def test_a_timer_loaded_from_another_home_is_never_unloaded(self):
        write(self.fakes / "jobs" / OLD_TIMERS[0], "\tpath = /elsewhere/Library/LaunchAgents/%s.plist\n" % OLD_TIMERS[0])
        self.update()
        self.assertFalse((self.fakes / "bootout.log").exists())

    def test_an_update_without_the_clean_up_is_caught(self):
        """Planted: the same update with the clean-up taken out leaves every old piece behind."""
        text = UPDATER.read_text(encoding="utf-8")
        self.assertEqual(text.count("\nclean_drama_studio\n"), 1)
        planted = self.tmp / "auto-update-mac.sh"
        write(planted, text.replace("\nclean_drama_studio\n", "\n"))
        self.install_old()
        before = self.leftovers()
        self.assertIn("result=UPDATED", self.update(script=planted))
        self.assertEqual(self.leftovers(), before)


if __name__ == "__main__":
    unittest.main()
