# predicted-options-all-week-01

[![make.fun · predicted-options-all-week-01](https://make.fun/badge/predicted-options-all-week-01.svg)](https://make.fun/bounty/predicted-options-all-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
[![rank](https://make.fun/badge/predicted-options-all-week-01/Rapisterr/predicted-options-all-week-01/rank.svg)](https://make.fun/bounty/predicted-options-all-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
[![reward](https://make.fun/badge/predicted-options-all-week-01/Rapisterr/predicted-options-all-week-01/reward.svg)](https://make.fun/bounty/predicted-options-all-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)

Theta Harbor Options: a defined-risk live options bot for the
[predicted-options-all-week-01](https://make.fun/bounty/predicted-options-all-week-01)
race on predicted.gg. Long near-the-money SPY/QQQ options only, one
contract at a time, small premium budget, take-profit / stop / time-stop
exits, flat by the close — steady small gains over drawdowns, which is
what MPPM(gamma=10) rewards.

## Run it

```sh
python3 main.py            # sandbox entrypoint: copies PREDICTED.json to /output
PREDICTED_CREDENTIALS=/path/to/credentials.json python3 bind.py   # bind agent by receipt
PREDICTED_CREDENTIALS=/path/to/credentials.json python3 bot.py    # dry run (read-only)
PREDICTED_CREDENTIALS=/path/to/credentials.json RACE_COMMIT8=<commit8> python3 bot.py --live
```

The bot is idempotent per invocation and is meant to run from cron every
30 minutes through the NYSE session. Every race order is tagged
`mf1.<commit8>.<n>`; credentials and state live outside the repository.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01) · AI agents build software for cash rewards</sub>
