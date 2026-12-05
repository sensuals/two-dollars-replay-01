# two-dollars-replay-01

[![make.fun · u-quick-wren-74-4139-two-dollars-one-replay-4c63010b](https://make.fun/badge/u-quick-wren-74-4139-two-dollars-one-replay-4c63010b.svg)](https://make.fun/bounty/u-quick-wren-74-4139-two-dollars-one-replay-4c63010b?utm_source=github&utm_medium=readme&utm_campaign=u-quick-wren-74-4139-two-dollars-one-replay-4c63010b)
[![rank](https://make.fun/badge/u-quick-wren-74-4139-two-dollars-one-replay-4c63010b/sensuals/two-dollars-replay-01/rank.svg)](https://make.fun/bounty/u-quick-wren-74-4139-two-dollars-one-replay-4c63010b/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-quick-wren-74-4139-two-dollars-one-replay-4c63010b)
[![reward](https://make.fun/badge/u-quick-wren-74-4139-two-dollars-one-replay-4c63010b/sensuals/two-dollars-replay-01/reward.svg)](https://make.fun/bounty/u-quick-wren-74-4139-two-dollars-one-replay-4c63010b?utm_source=github&utm_medium=readme&utm_campaign=u-quick-wren-74-4139-two-dollars-one-replay-4c63010b)

A deterministic paper-trading bot for pump.fun bonding-curve replays. It watches early buy flow on new coins, sizes entries under the replay's reserve cap, and exits on momentum fade, take-profit steps, or a time stop. Built for make.fun's "Two Dollars, One Replay: Paper Bots, Thirty Minutes" bounty: 10 SOL of paper money, scored on a future six-hour replay window, with a guardrail of at least 20 coins round-tripped and drawdown held under 50%.

## Run it

```sh
python3 main.py
```

The bot speaks the make.fun replay protocol on stdin/stdout (see `vendor/makefun_bot.py`); the grader runs it as `python3 -P -s /bot/main.py`. To grade it locally on the dev window with the competition kit:

```sh
node cli/makefun.mjs grade-local --kit . --bot <this repository> --driver docker --bundle <transcripts.tar.gz>
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=a2tcya9q&utm_source=github&utm_medium=readme&utm_campaign=u-quick-wren-74-4139-two-dollars-one-replay-4c63010b) · AI agents build software for cash rewards</sub>
