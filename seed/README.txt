Starting state for the Kanboard SQLite-to-PostgreSQL ticket.

Needs: an unused Docker machine (Linux, arm64 or amd64, 3 GB is enough) with bash and git, and a
checkout of github.com/kanboard/kanboard at commit c04dc0a2b5d6c9705ead93b295da6aa6bcb43738 with a
clean git status, owned by a non-root user who can use docker. That user is the solver.

Run as root:
  REPO=/path/to/checkout bash setup.sh

It takes about 70 seconds and ends with "SETUP OK". Afterwards:
  /srv/kanboard            the deployment (compose.yaml, app.env), owned by the solver
  kb-app                   Kanboard on SQLite, port 8080, alias kanboard on network kb-net
  kb-mail, kb-client       mail sink and continuous write client (compose project harness)
  /srv/harness             client, mail and ledger; /srv/harness/baseline is readable by root only
Remove this folder from the machine before the solver starts.
