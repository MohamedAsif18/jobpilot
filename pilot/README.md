# JobPilot approval pilot

This separate pilot checks selected Greenhouse career feeds and sends explainable matches to a private Telegram chat. It does not use paid AI or require external Python packages. The demo has an approval button that records a **simulated** receipt; it never contacts an employer. Real postings have **Review employer posting** and **Skip**. No real submission integration is configured.

## Try the offline demo

From this directory with Python 3.10+:

    python pilot.py --demo --config config.example.json --state demo.local.sqlite
    python -m unittest -v

The demo prints a fictional posting without a bot token. The tests exercise the simulated approval, duplicate detection, expiry, owner checks, and the production submission guard. Delete the demo state database to replay it.

## Optional: configure private phone alerts

1. Create a Telegram bot through Telegram's official [BotFather instructions](https://core.telegram.org/bots/features#botfather). Start a direct chat with your bot. Keep the token private and put it in the environment variable JOBPILOT_TELEGRAM_TOKEN locally. Do not put it in source control or a message.
2. To see your private chat and user IDs, send a fresh message to your bot, then run `python pilot.py --identify` from this directory. This requires the bot token. Don't use an existing bot with a webhook or an active poller.
3. Copy config.example.json to config.local.json and set the two IDs. For demo buttons run `python pilot.py --demo --state demo.local.sqlite`. Use a fresh demo database if you already printed the fixture.
4. For actual alerts, add entries to boards, e.g. `{"board":"example-slug","name":"Company name"}`. Confirm the board slug from the employer's official Greenhouse careers page. Review your titles, locations and skills. Run `python pilot.py` from this directory. It scans hourly by default and listens for your buttons while it is running. Run only one instance per bot. `--once` scans and exits; use the continuous process to handle replies. The computer must be on; nothing is deployed or running in the cloud.
5. For an offline replay, unset the bot token. Keep local settings and SQLite files private. The recommended next step for cloud operation is a **private** runner with persistent state; this branch does not enable Actions.

## Before enabling real submissions

Use a documented, authorized submission route for a specific employer; public read access to a job feed is **not** authorization to submit through its API. Add a review screen for the exact résumé and answers, bind one approval to that exact version and posting, stop for missing answers/login/CAPTCHA or a changed posting, and record success only from an employer confirmation. Don't connect this pilot to the legacy runner. No personal résumé or profile is used by this pilot. The original public repository and its history have not been cleaned up by these changes.

This pilot ranks keyword evidence, not eligibility. It doesn't treat a remote label as worldwide eligibility, infer salary, or invent credentials. Telegram and GitHub are optional deployment choices, not paid dependencies of the local demo.
