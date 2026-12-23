# What a person can do: the three ways of working

One word first: **Same** as OpenClaw, **Different**, or **Not there**. What is used in its place is in the same cell.
This is the honest picture; a test fails when the skill's own text promises more than this table.

| What a person can do | OpenClaw | claude-nine, paired | claude-nine by itself |
| --- | --- | --- | --- |
| Start a campaign from one sentence | Same | Same | Same: `campaign.start` through the composition (`cli.py start` makes the one account first) |
| Propose and confirm audiences | Same | Same | Same: `audiences.propose`, then `audiences.decide`, with the gap named under this table |
| Pages by Skill 71 with design system 2 and the look | Same | Same, once D17 has brought Skill 71 level | Same. The looking is done by a claude-nine reviewer whose model comes through 9Router, after the sight test, and a passing look receipt is kept on the page revision. If no model there can see pictures, the look is blocked and says so |
| Two versions of every audience page, and Convert & Flow's own split test | Same | Same | Different: `page.build_version_b` builds the second version and `test.register` registers the test, but `split.start` is refused, because the engine does not yet keep the page's own funnel step (its id and its name), which Skill 6 needs. In its place the person starts the split by hand in Convert & Flow, and the engine does not count that test |
| Plan and check the page set | Same | Same | Same: `pages.plan` builds the default page and every confirmed group's page in two versions, with one test planned for each, and `pages.check_set` checks the set, with the gap named under this table |
| Match an ad to its page | Same | Same | Same: `ads.match_page` writes the page brief from the ad's own promise and offer |
| Plan Search ads | Same | Same | Same: `ads.plan_search` writes the Google Search plan, and nothing is sent |
| The chooser: one address that sends each visitor to the right page | Same | Same | Same: `chooser.build` writes the script, and `page.install` puts it on the page |
| The one-question quiz | Same | Same | Same: `quiz.build` makes it from the page plan, then `quiz.install` and `quiz.publish` put it in Convert & Flow through Skill 6, with the same settings and the same yes as a page |
| Decide a test | Same | Same | Different: `pages.plan` registers one test for each group (`test.register`), but `test.decide` stops half way on such a test, because the engine cannot file a result under the name `pages.plan` gives it. In its place the person reads both versions' numbers in Convert & Flow and decides |
| Finish a campaign | Same | Same | Different: `split.finish`, `finish.end` and `finish.promote` are here, with the test named by `cli.py do --target-file` for the last two, but all three are refused for a test that has not started, and `split.start` is refused here. In its place the person ends the split by hand in Convert & Flow |
| Install the snapshot | Same | Same | Different: loaded by hand in Convert & Flow. `snapshot.plan` says what is missing, with the account named by `cli.py do --target-file`. `snapshot.install` is refused, because Skill 44's write gate takes no yes typed at this terminal |
| Ads by Skill 48 and one paid picture job | Same | Same | Same: Skill 48 and its picture helpers are bundled (F57); no render and no charge until each helper is verified |
| Fields, tags and workflows through `caf` | Same | Same | Different: `caf` is installed with 999 (N01), but the engine's own writes of fields, tags and workflows are refused and done by hand in Convert & Flow, because Skill 44's write gate takes no yes typed at this terminal |
| Saying yes | Same: in Command Center or in chat, one record | Same: in Command Center or in chat, one record | Different: typed by the person at their own terminal (N02). This is weaker than a signed-in owner in Command Center, and the skill says so |
| The board | Same: campaign cards from the first step | Same: the same cards, marked "Run from: claude-nine" | Not there. Said once (F57-A5) |
| Seeing the campaign | Same: the campaign view in Command Center | Same: the campaign view in Command Center | Different: "show my campaign" in the terminal, and one plain page file (N02) |
| The daily count, alerts and the weekly report on a clock | Same: Command Center's job | Same: Command Center's job | Different: the machine's own scheduler, only on the person's yes and only while the machine is on (N03). Otherwise "checks run when you ask" |
| Work orders to department agents | Same | Not there: claude-nine does the step itself | Not there: the person or claude-nine does each step |
| "Let me drive" | Same: chat and the campaign view | Same: chat and the campaign view | Different: chat only, with the honest sentence about the app (F57-A3) |
| The app (phase two) | Not there: not built yet | Not there: not built yet | Not there: not built yet |

The claude-nine by itself column is true of the installed copy: its engine is the F60 composition, brought
by `pack.py engine`, and it answers the same 70 live commands as OpenClaw
(`tests/ultimate-funnel-ai/F57/test_parity_commands.py`). Every row that still differs says how in plain
words.

One gap is the same in all three ways. The agent's door speaks as the agent, and the engine takes the facts of
the offer (`offer.answer`) and the choice of groups (`audiences.decide`) only from the owner. Until a door
carries the owner's own word, both are refused, and `audiences.propose`, `ads.match_page`, `pages.plan` and the quiz wait with
them, because they need the confirmed offer.
