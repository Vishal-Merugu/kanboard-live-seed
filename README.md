# kanboard-live-seed

These files set up the starting state for a deployment exercise on
[Kanboard](https://github.com/kanboard/kanboard) at commit
`c04dc0a2b5d6c9705ead93b295da6aa6bcb43738`. The starting state is a live Kanboard
instance running on SQLite. A mail sink and a client that writes continuously run beside it.

## Requirements

- An unused Docker machine (Linux, arm64 or amd64, 3 GB is enough) with bash and git.
- A checkout of github.com/kanboard/kanboard at commit
  `c04dc0a2b5d6c9705ead93b295da6aa6bcb43738` with a clean git status.
- The checkout must be owned by a non-root user who can use docker. That user is the solver.
- The containers `kb-app`, `kb-client` and `kb-mail` must not exist yet, and neither may
  `/srv/kanboard` or `/srv/harness`.

## Setup

Run as root from the `seed` folder:

```sh
cd seed
REPO=/path/to/checkout bash setup.sh
```

Setup takes about 70 seconds and ends with `SETUP OK`. Afterwards the machine has:

| Item | What it is |
| --- | --- |
| `/srv/kanboard` | the deployment (`compose.yaml`, `app.env`), owned by the solver |
| `kb-app` | Kanboard on SQLite, port 8080, alias `kanboard` on network `kb-net` |
| `kb-mail`, `kb-client` | mail sink and continuous write client (compose project `harness`) |
| `/srv/harness` | client, mail and ledger; `/srv/harness/baseline` is readable by root only |

Remove this folder from the machine before the solver starts.

## Files

- `seed/setup.sh`: creates the starting state
- `seed/harness/seed.py`: seeds users, projects, tasks, comments, subtasks and files over the API
- `seed/harness/client.py`: continuous write client that records each write in a ledger
- `seed/harness/mailsink.py`: minimal SMTP sink that stores each message as an `.eml` file
- `seed/README.txt`: the original short notes
