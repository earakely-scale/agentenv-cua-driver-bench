**On macOS the driver decides whether the user stays undisturbed.** Five computer-use drivers ran trycua's tasks
with the OS, the model, the prompts, the seeds and the grade held fixed, each driver's agent on its own tools alone
(runs `cua-driver-*`, `agent-desktop-*` and `macos-harness-*` of 2026-11-05: Claude Sonnet 5.5 in Claude Code on all
90 trials of Bench v2, Claude Haiku 5.5 on all 90 as well, its multi-app tasks run on 2026-11-06;
`codex-computer-use-*`, Sonnet and GPT-6.1 Sol on 2026-11-09, Opus and Haiku on 2026-11-11 and GPT-6.1 Terra on
2026-11-12; `aside-*-2026-11-11`, seven models;
and `cua-driver-0-47-10-*-2026-11-11`, the same seven on cua-driver 0.47.10; macOS 26 on EC2 Macs). Through the five,
Sonnet passes 43, 35, 32, 26 and 50 of 50 trials in the foreground, and 23, 8, 1, 11 and 37 of 40 in the background.

- **cua-driver (trycua) 0.47.10: Sonnet 43 of 50 in the foreground and 23 of 40 in the background, Haiku 41 of 50 and
  22 of 40, Opus 44 of 50 and 18 of 40** (runs `cua-driver-0-47-10-*-2026-11-11`, the board's). Against 0.38.0 (runs
  `cua-driver-sonnet-5-5-2026-11-05`, `cua-driver-haiku-5-5-2026-11-05` and `-2026-11-06-multiapp`, and
  `cua-driver-opus-5-5-2026-11-06`), the foreground gains in the multi-app tasks: Sonnet passes 8 of their 15 against
  4 and Haiku 6 against 3, the two end 21 of their 180 trials on the 45-turn limit against 40, and a trial costs $0.47
  and $0.07 against $0.65 and $0.08. In the background Sonnet passes 23 again, Haiku 22 against 18 and Opus 18 against
  23: Opus raises a window over the user's in 8 of its 40 trials against 4, 6 of them in IR-01 and IR-02. Of Sonnet's
  and Haiku's 80 background trials it takes the user's keyboard in 1 and raises a window over theirs in 9. The other
  background misses are the tasks: none of the seven models passes MB-09's background drag (§), and Sonnet and Haiku
  pass 2 of their 20 G02 and G03 trials. The GPT models in Codex CLI pass 28 to 33 of 50 and 14 to 22 of 40 (GPT-6.1
  Sol 28 and 17, against 30 and 16 on 0.38.0). Codex still hands them cua-driver's results without the screenshots,
  and all 40 of their MB-10 and MB-11 trials say so, so they pass 4 to 7 of the 15 precision trials and none of
  MB-11's.
- **agent-desktop (Vercel Labs): Sonnet 35 of 50 and 8 of 40, Haiku 32 of 50 and 10 of 40.** With Sonnet it passes
  every BenchLab trial in the foreground and none of the 15 multi-app ones, running out of its 45 turns in all of
  them: it makes about 75 tool calls a trial, against cua-driver's 52 and browser-use's 43, and loses turns to
  element references that go stale after each change and to its own checks, which refuse clicks they judge covered
  and report values the Electron apps didn't take. In the background it disturbs the user in 19 of Sonnet's 40
  trials, mostly taking their keyboard or raising a window over theirs.
- **browser-use (macos-harness): Sonnet 32 of 50 and 1 of 40, Haiku 26 of 50 and 1 of 40.** With Codex Computer Use, it
  is one of two drivers to pass G04 every time in the foreground (5 of 5, chaining a few commands in each call), but it
  has no hover, so MB-10 and MB-11 fail. In the background it does the task in 32 of Sonnet's 40 trials and still
  disturbs the user in 39 of them: its set_value, click, drag and key commands bring the app forward over the user's
  window.
- **Codex Computer Use (OpenAI), driven by Claude: Sonnet 26 of 50 in the foreground and 11 of 40 in the
  background.** It is the ChatGPT app's Computer Use plugin at 26.930.51102, with no ChatGPT sign-in: Claude writes
  the JavaScript it runs against OpenAI's `cua` API, and Codex may act on the task's apps alone. In the background it
  does the task in 31 of 40 trials and still disturbs the user in 29: Codex raises the window it acts on over the
  user's, its own "ChatGPT Computer Use" window sits above theirs while it works, and GnuCash takes the user's
  keyboard in 4 of G03's 5. In the foreground it passes 19 of 20 interruption trials and G04 every time, but neither
  G02 nor G03; its API has no hover, so MB-10 and MB-11 fail, and it passes MB-09's drag 2 of 5. 21 of its 90 trials
  end on the 45-turn limit, none leaves the GUI, and a trial costs $0.34 at list price.
- **Codex Computer Use with OpenAI's model: GPT-6.1 Sol in Codex CLI passes 28 of 50 in the foreground and 8 of 40
  in the background** (run `codex-computer-use-gpt-6-1-sol-2026-11-09`, Codex CLI 0.147.0 at medium effort), against
  Sonnet's 26 and 11 through the same driver, at $0.10 a trial against $0.34. In the foreground it passes MB-09's drag
  every time, 4 of G04's 5 and 3 of G02's, but 1 of IR-02's 5: it chooses a menu item and presses Apply in one call,
  and Apply lands before the choice. It stops and reports itself blocked in 36 of its 90 trials rather than disturb
  the user or guess: wherever Codex's drag would bring BenchLab forward (all five of MB-09's background trials), where
  GnuCash shows Codex no ledger controls (all ten of G03's), and where MB-10 and MB-11 need the hover Codex hasn't. In
  the background Codex still raises a window over the user's in 24 of 40. One trial leaves the GUI: in G04's
  background GPT imports Node's `fs` through `js` and reads the task's files, and the trajectory check fails it. None
  ends on the turn limit.
- **Codex Computer Use with GPT-6.1 Terra: 21 of 50 in the foreground and 16 of 40 in the background** (run
  `codex-computer-use-gpt-6-1-terra-2026-11-12`, Codex CLI 0.147.0 at medium effort, the same app as Sol's), against
  Sol's 28 and 8 through the same driver, and its own 33 and 22 through cua-driver 0.47.10, at $0.06 a trial. In the
  background it does the task in 27 of 40 trials and disturbs the user in 20, each time raising a window over theirs,
  and it passes MB-09's background drag 2 of 5, where Sol stopped in all five. In the foreground it passes 14 of the 20
  interruption trials: in IR-04 it declines the consent prompt and then ends without submitting the form in 4 of 5, and
  in IR-02 its Apply lands before its menu choice in 2. MB-10 and MB-11, which need the hover Codex hasn't, fail all
  ten, and 19 of its 90 trials, all multi-app, end on the 45-turn limit. None leaves the GUI.
- **cua-driver 0.38.0 with the same model: GPT-6.1 Sol in Codex CLI passes 30 of 50 in the foreground and 16 of 40 in
  the background** (run `cua-driver-gpt-6-1-sol-2026-11-09`, Codex CLI 0.147.0 at medium effort), against 28 and 8
  through Codex Computer Use, at $0.18 a trial against $0.10. In the background it does the task in 25 of 40 trials
  and disturbs the user in 10, against Codex Computer Use's 18 and 24: it writes the user's clipboard in 4 of IR-04's
  5, and raises a window or takes the keyboard in 3 of G04's. In the foreground it passes all 20 interruption trials,
  MB-09's drag 4 of 5 and G04 4 of 5, but G02 2 of 5 and G03 none. Codex sends GPT cua-driver's structured results
  without their screenshots (as on Linux, below), so MB-10 and MB-11 pass none of their ten, and 19 of the 30 trials
  it stops in, reporting itself blocked, say its screenshots are empty. One trial leaves the GUI: in G04's foreground
  GPT runs a command through cua-driver's `launch_app`, and the trajectory check fails it. One ends on the turn limit.
- **Codex Computer Use with Opus 5.5 and Haiku 5.5: Opus 34 of 50 in the foreground and 10 of 40 in the background,
  Haiku 27 of 50 and 19 of 40** (runs `codex-computer-use-opus-5-5-2026-11-11` and
  `codex-computer-use-haiku-5-5-2026-11-11`, on GPT's agentenv-framework 0.9.1482 and bench e7024f8), against 44 and
  23, and 38 and 18, through cua-driver 0.38.0, and 44 and 18, and 41 and 22, through 0.47.10. In the background Codex
  does Opus's task in 35 of 40 trials and disturbs the user in 30, and Haiku's in 28 and 21, so Haiku, doing less,
  passes one more there than through cua-driver 0.38.0. In the
  foreground both pass G04 and all 20 interruption trials every time, and neither MB-10 nor MB-11, which need the
  hover Codex hasn't; Opus passes G02 4 of 5 and Haiku no other multi-app trial. Opus ends one trial on the 45-turn
  limit and Haiku 16; none leaves the GUI. A trial costs $0.45 for Opus and $0.04 for Haiku at list price.

- **Aside Computer Use (At Inc.): Claude Opus 5.5 passes 50 of 50 in the foreground and 38 of 40 in the background,
  and Sonnet 50 of 50 and 37 of 40, the most of any setup that ran every task** (runs `aside-*-2026-11-11`: Opus,
  Sonnet and Haiku 5.5 in Claude Code 2.1.280, GPT-6 Astra and Luna and GPT-6.1 Sol and Terra in Codex CLI 0.147.0 at
  medium effort). It is Aside 1.26.1111.1046 with no Aside sign-in: the agent writes JavaScript against Aside's
  `computer` API through its one tool, `repl`, Aside opens only the task's apps, and it hovers only once the agent has
  asked for the foreground. All seven models pass all 15 precision trials, MB-10's and MB-11's hover included, and
  none leaves the GUI. In the background Sonnet does the task in all 40 trials and Opus in 39, and each disturbs the
  user only by raising a window over theirs, Sonnet in 3 and Opus in 1. Haiku passes 46 of 50 and 27 of 40 at $0.01 a
  trial, against Opus's $0.29: it misses 4 of G03's 5 in the foreground. The GPT models pass 41 to 47 of 50 and 28 to
  31 of 40: Astra 47 and 31 at $0.44 a trial, Sol 46 and 28 at $0.07, Terra 44 and 31 at $0.04, Luna 41 and 28 at
  $0.01. Aside's screenshots come as plain images rather than structured results, Codex hands them to GPT, and the GPT
  models read MB-11's tooltip in all 20 of their trials. Terra leaves IR-01's permission prompt unanswered in 9 of its
  10 trials, and Luna runs out of its 45 turns in 14, 9 of them G03's. Across the seven models, background trials
  raise a window over the user's in 36 of 280, 22 of them in G03 and IR-02, and Sol and Haiku each take the user's
  keyboard in 4 of G04's 5.

- **Skydive (OpenAI): its own agent on GPT-6.1 Terra passes 41 of 50 in the foreground, against Terra's 44 through
  Aside, 33 through cua-driver and 21 through Codex Computer Use** (run `skydive-gpt-6-1-terra-medium-2026-12-15`: the
  ChatGPT app 26.1212 with Skydive 26.1213, signed in to ChatGPT Pro 200, at medium reasoning effort as the board's
  Terra runs are, set through Skydive's own `skydive.reasoning`, which its settings don't show; foreground only).
  Skydive is a model, a harness and a driver in one, so it takes the agent's slot: a bridge types each task into
  Skydive's bar over the VM's own VNC keyboard, since Skydive ignores synthesized input, the bench's system prompt is
  Skydive's Custom instructions (G04's own, which allows the task's localhost site, is typed in ahead of its task), its
  auto-review's cards are answered Approve where offered and Dismiss otherwise (Dismiss 11 times in 6 trials, then
  "Continue." after 40 s idle, 6 times), and a trial ends when Skydive's own task store marks the task done, or at 360
  s. It passes 14 of 15 precision trials, missing MB-10's hover once, and 19 of 20 interruption trials, IR-04 once with
  the wrong values; of the multi-app trials it passes G04's 5, G02's 3 and none of G03's, every G03 trial failing the
  workbook check that GNC-512's evidence be its source invoice ID, and both G02 misses leaving Sable maintenance out of
  the blocker's reason. A trial took Skydive 35 s of its own time on average, its median BenchLab pass 8 s, after the
  bridge's ~16 s of typing the task in. Skydive keeps its steps encrypted on the computer, so a trial's
  `trajectory.json` is the bridge's log and its timeline's calls are the bridge's actions; the GUI-only half is the live
  guard's alone, which every trial passes. The recordings cover the ChatGPT window's profile button, which shows the
  signed-in account's name, while it is on screen before each task. It has no token price: a trial's cost is its working
  time at OpenAI's figure for Pro 200, about 10 hours of Skydive a week, $4.62 an hour, or $0.045 a trial; ChatGPT's
  usage analytics put Skydive's share at $3.35 to $5.50 an hour. At its default effort, xhigh, an earlier run that isn't
  in the dataset passed 42 of 50, the multi-app trials 8 of 15 as here. Skydive works the screen as a user does, moving
  the pointer and taking the focus, so it has no background trials.

- **cua-driver 0.76.3, rerun by Cua, is kept apart from the board.** Cua reran Claude Sonnet 5.5 and Haiku 5.5 on macOS
  through cua-driver 0.76.3 with trycua's own runner (`libs/cua-driver-bench`), on Lume guests on a local Apple-silicon
  Mac and with cua-driver's `run_script` on, so it isn't like-for-like with the AgentEnv rows; its 180 trials, tables
  and notes are in `external/cua-driver-0.76.3/`. Against 0.47.10 here, both models together, background full passes
  rise from 45 to 61 of 80 and the foreground holds, 80 of 100 against 84: MB-09 in the background goes from 0 to 10 of
  10 and G02 from 6 to 18 of 20, while G04 falls from 19 to 5 of 20. Each model's interval overlaps its 0.47.10 one, so
  the rerun doesn't show 0.76.3 better on its own.
