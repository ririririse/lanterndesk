# LanternDesk
[Open the interactive report](https://ririririse.github.io/lanterndesk/) · [Try synthetic data](https://ririririse.github.io/lanterndesk/demo/report.html)

A maintenance agent for short stretches of time. Choose how many tasks you can take on. See why each issue made the cut and the next step to take. Expand the deferred queue to review the rest.

## Hack-mas 2026 run
On December 28 UTC, a Fly.io Sprite ran all 26 tests and read 25 public records from superfly/flyctl through a Sprites Custom API connector. Two issues passed the filters. The public page is a static snapshot of that run, so visitors cannot wake the Sprite or trigger API requests. The larger sample is explicitly synthetic.

## How it works
The agent checks repository visibility, discards pull requests and closed items, and ranks the remainder from labels, reproduction detail and age. Similar titles are flagged for human review. It never posts to GitHub. Deterministic Python, no runtime LLM. ChatGPT generated the design, code, tests and fixtures.

## Run locally (Python 3.10+)
    python3 -m unittest
    python3 lanterndesk.py --fixture fixture.json --now 2026-12-27T12:00:00Z --out demo

Open demo/report.html. No dependencies or account needed.

## Reproduce on Sprites 2
Set up a Sprites Custom API connector named lanterndesk-public-issues-1229 for https://api.github.com with custom header X-GitHub-Api-Version set to 2022-11-28. This is a public API version, not a secret. No GitHub account credential is used. Restrict the connector to the lanterndesk Sprite prefix and allow only /repos/superfly/flyctl and /repos/superfly/flyctl/issues. On that Sprite run:

    python3 lanterndesk.py --repo superfly/flyctl --out live

The agent uses sprite-env connectors list to locate that specific gateway and fails closed if missing. Read live/report.html. Results change as the repository evolves. The published snapshot adds a navigation link to the sample. Data source: https://github.com/superfly/flyctl/issues
