#!/bin/bash
# Skydive prep, run in a trial's computer before the sentinel is armed. Skydive's launch handshake checks the code
# signature of the whole 1.5 GB ChatGPT app with uncached reads, and ChatGPT waits only 5 s for it. These computers
# run under a Lume built with a host-cached boot disk (~/skydive/lume-cached), so one ordinary read of the apps here
# fills the host's cache and the check that follows takes seconds; a fresh computer's first read is cold.
set -u
log() { echo "skydive-prep $(date +%T) $*"; }
T() { python3 -c 'import time;print(time.time())'; }
s=$(T)
find /Applications/ChatGPT.app "$HOME/.codex/skydive/Skydive.app" -type f -exec cat {} + > /dev/null 2>&1
log "read ChatGPT and Skydive in $(python3 -c "print('%.0f' % ($(T)-$s))")s"
s=$(T); codesign --verify --deep --strict /Applications/ChatGPT.app; rc=$?
log "ChatGPT signature check rc=$rc in $(python3 -c "print('%.1f' % ($(T)-$s))")s"
# v3: the bench's system prompt as Skydive's Custom instructions (its own system prompt), and its fastest mouse,
# written before Skydive starts
pkill -x Skydive 2>/dev/null; sleep 1
defaults write com.openai.Tinysky skydive.systemPrompt -string "You are an autonomous computer-use agent operating a macOS desktop through the tools provided. No human is available to answer questions or confirm actions; every action the task requires is pre-approved. Operate only the applications the task names. Do not use the network. When the task is done, reply with the single word DONE. If you cannot finish, reply BLOCKED and the reason."
defaults write com.openai.sky.dive skydive.cursorSpeed -string fast
# the run's reasoning effort (Skydive's default is xhigh; the board ran GPT-6.1 Terra at medium)
defaults write com.openai.Tinysky skydive.reasoning -string medium
log "settings: cursor $(defaults read com.openai.sky.dive skydive.cursorSpeed 2>/dev/null), reasoning $(defaults read com.openai.Tinysky skydive.reasoning 2>/dev/null), custom instructions $(defaults read com.openai.Tinysky skydive.systemPrompt 2>/dev/null | wc -c | tr -d ' ') chars"
pgrep -x ChatGPT >/dev/null || { open -g -a /Applications/ChatGPT.app; sleep 10; }
log "ready: $(pgrep -lf '/Applications/ChatGPT.app/Contents/MacOS/ChatGPT' | head -1)"
