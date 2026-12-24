# What a person can do: the three ways of working

One word first: **Same** as OpenClaw, **Different**, or **Not there**. What is used in its place is in the same cell.
This is the honest picture; a test fails when the skill's own text promises more than this table.

| What a person can do | OpenClaw | claude-nine, paired | claude-nine by itself |
| --- | --- | --- | --- |
| Start a campaign from one sentence | Same | Same | Same: `campaign.start` through the composition (`cli.py start` makes the one account first) |
| Propose and confirm audiences | Same | Same | Same: `audiences.propose`, then `audiences.decide` on the person's typed yes |
| Pages by Skill 71 with design system 2 and the look | Same | Same, once D17 has brought Skill 71 level | Same. The looking is done by a claude-nine reviewer whose model comes through 9Router, after the sight test, and a passing look receipt is kept on the page revision. If no model there can see pictures, the look is blocked and says so |
| Two versions of every audience page, and Convert & Flow's own split test | Same | Same | Same: `page.build_version_b` builds the second version and `test.register` registers the test. Once the person has published the page by hand, `split.start` puts version B beside version A and splits the visitors evenly, on the person's typed yes |
| Plan and check the page set | Same | Same | Same: `pages.plan` builds the default page and every confirmed group's page in two versions, with one test planned for each, and `pages.check_set` checks the set. The visitor question is left off, as named under this table |
| Match an ad to its page | Same | Same | Same: `ads.match_page` writes the page brief from the ad's own promise and offer, and `pages.plan` takes it |
| Plan Search ads | Same | Same | Same: `ads.plan_search` writes the Google Search plan, and nothing is sent |
| The chooser: one address that sends each visitor to the right page | Same | Same | Same: `chooser.build` writes the script, and `page.install` puts it on the page |
| The one-question quiz | Same | Same | Same: `quiz.build` makes it from the page plan, then `quiz.install` and `quiz.publish` put it in Convert & Flow through Skill 6, with the same settings and the same yes as a page |
| Decide a test | Same | Same | Different: `pages.plan` registers one test for each group (`test.register`), `test.give_numbers` keeps the two lines of Convert & Flow's Stats tab on the person's typed yes, and `test.decide` says when version A stays. When version B is ahead it answers "wait", because it also checks the quality of the sign-ups, and those are not counted while the form's fields are made by hand. In its place the person judges version B in Convert & Flow |
| Finish a campaign | Same | Same | Different: `split.finish`, `finish.end` and `finish.promote` are here, with the test named by `cli.py do --target-file` for the last two. A test whose decision keeps version A is finished: the person ends the split by hand in Convert & Flow, and `finish.promote` reads the live page and closes the test. Version B is not made the page here, because no decision for it is reached (the row above). In its place the person does that by hand too |
| Lift the lock that a failed put-back leaves on a page | Same | Same | Same: `page.unlock`, after the live page was read and settled |
| The review of a drafted follow-up | Same | Same | Different: the follow-up is made and switched on by hand in Convert & Flow, because Skill 44's write gate takes no yes typed at this terminal, so `follow_up.review` has no draft to keep a review for and is refused |
| The whole funnel, stage by stage | Same: the CEO agent starts it and each department marks its stage | Different: claude-nine is not the CEO agent, so it does the steps one by one | Different: `full_funnel.start` is refused, because only the CEO agent may start it and there is none here, so `full_funnel.mark` has no stage to mark. In its place claude-nine does the steps one by one |
| Install the snapshot | Same | Same | Different: loaded by hand in Convert & Flow. `snapshot.plan` says what is missing, with the account named by `cli.py do --target-file`. `snapshot.install` is refused, because Skill 44's write gate takes no yes typed at this terminal |
| Ads by Skill 48 and one paid picture job | Same | Same | Same: the person picks the ads (`ads.choose`), and a finished picture is put on its ad (`picture.make`). Skill 48 and its picture helpers are bundled (F57); no render and no charge until each helper is verified |
| Fields, tags and workflows through `caf` | Same | Same | Different: `caf` is installed with 999 (N01), but the engine's own writes of fields, tags and workflows are refused and done by hand in Convert & Flow, because Skill 44's write gate takes no yes typed at this terminal |
| Saying yes | Same: in Command Center or in chat, one record | Same: in Command Center or in chat, one record | Different: typed by the person at their own terminal (N02). This is weaker than a signed-in owner in Command Center, and the skill says so |
| The board | Same: campaign cards from the first step | Same: the same cards, marked "Run from: claude-nine" | Not there. Said once (F57-A5) |
| Seeing the campaign | Same: the campaign view in Command Center | Same: the campaign view in Command Center | Different: "show my campaign" in the terminal, and one plain page file (N02) |
| The daily count, alerts and the weekly report on a clock | Same: Command Center's job | Same: Command Center's job | Different: the machine's own scheduler, only on the person's yes and only while the machine is on (N03). Otherwise "checks run when you ask" |
| Work orders to department agents | Same | Not there: claude-nine does the step itself | Not there: the person or claude-nine does each step |
| "Let me drive" | Same: chat and the campaign view | Same: chat and the campaign view | Different: chat only, with the honest sentence about the app (F57-A3) |
| The app (phase two) | Same: once Funnel Studio is turned on for the company, its campaign commands go to the app. Until then the work is done in chat | Different: once Funnel Studio is turned on for the company, claude-nine opens it, hands it a page to build and says what it finished, through Command Center (`studio/README.md`). Until then the work is done in chat | Not there: claude-nine reaches Funnel Studio only through Command Center, and there is none here. It says the app is not turned on and does the work in chat |

The claude-nine by itself column is true of the installed copy: its engine is the F60 composition, brought
by `pack.py engine`, and it answers the same 75 live commands as OpenClaw
(`tests/ultimate-funnel-ai/F57/test_parity_commands.py`). Every row that still differs says how in plain
words.

Five decisions are the owner's alone in all three ways: the facts of the offer (`offer.answer`), the choice of
groups (`audiences.decide`), the choice of ads (`ads.choose`), the two lines of a test's numbers (`test.give_numbers`) and keeping a way of working
(`recipe.keep`). The agent sends the command, nothing is saved, and the owner is shown the exact words, whole, up to
2,500 characters. After the owner's yes the same command is sent again with that yes and is done once.

## What does not work yet, in all three ways

- **The visitor question on a page.** Skill 71's conversion check takes the question's own links for a second action,
  so `pages.plan` leaves the question off and says so. The page set is whole without it.
- **Some ads need a person's review.** `ads.propose` refuses an offer that fits no single playbook, and one about housing, jobs
  or money. No command gives that review yet.
- **The first live publish is by hand.** After the owner's yes, `page.publish` gives the exact clicks. Send it again once the
  page is live, and the engine reads the address itself and records it.
