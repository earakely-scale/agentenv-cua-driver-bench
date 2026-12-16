# Skydive on the bench

OpenAI's Skydive (in the ChatGPT app for macOS) is a model, a harness and a driver in one, with no API, so it runs in
the agent's slot of a task: `deploy_human_agent` points at this bridge's A2A server, and the bridge drives Skydive on the
trial's computer.

- `skydive_bridge.py serve --port 8799`: the A2A server. A task's warm-up step (`__skydive_warmup__`) opens Skydive's
  bar; its task step types the task into the bar over the VM's own VNC keyboard (Skydive ignores synthesized input),
  answers Skydive's review cards (Approve, else Dismiss, then "Continue." after 40 s idle, at most twice), and ends when
  Skydive's own task store (`~/Library/Application Support/com.openai.sky.dive/Tasks/*/primary.sqlite3`) marks the task
  done, or at 360 s, when it presses Stop. Every step is logged to `$SKYDIVE_LOGS/bridge/<time>-<task>/events.jsonl`.
- `skydive_prep.sh`: run once in each trial's computer over `lume ssh` before the sentinel is armed: warms the host's
  cache with the apps (Skydive checks ChatGPT's 1.5 GB signature within ChatGPT's 5 s handshake), and writes Skydive's
  Custom instructions (`com.openai.Tinysky skydive.systemPrompt`, the bench's `system_prompt.txt`), its reasoning
  effort (`skydive.reasoning`, medium; its default is xhigh) and its mouse speed (fast).
- `../dataset/export_skydive.py`: a run's trials as the dataset's trial folders. Skydive keeps its steps encrypted, so a
  trial's `trajectory.json` is the bridge's log and its cost is its working time at an hourly share of Pro 200.

The computers are `artifacts/macos-26-skydive` (`local:skydive-base`: macOS 26 with the ChatGPT app signed in and
Skydive onboarded) under the `desktop-*-macos-skydive` envs, on a Lume built with a host-cached boot disk; the tasks are
`tasks/macos-skydive-*`.
