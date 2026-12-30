# Failure and load scenarios

Run against the stack that `scripts/stack_native.sh` starts without Docker. Each scenario prints `ok` / `FAIL`
lines and writes `$CHAOS_OUT/<scenario>.json`; the exit code is non-zero if a check fails. Results of the
22 and 23 Dec 2026 runs are in `docs/e2e/results/`.

```bash
# 1. a stack with room for 60 demo sign-ins and one proxy hop (each simulated farmer sends its own X-Forwarded-For)
export OTP_DEMO_NUMBERS=$(python3 -c "print(','.join(str(9999900001+i) for i in range(60)))") TRUST_PROXY=1
KEEP=1 bash scripts/stack_native.sh --no-smoke        # prints the out dir; SKIP_BUILD=1 reuses an earlier build

# 2. point the scenarios at it
D=out/native/<timestamp>                              # the out dir printed above
. <(grep -E '^PID_' $D/stack.env)
export PID_API=$PID_api PID_ML=$PID_ml PID_WEB=$PID_web STACK_ENV=$PWD/$D/stack.env CHAOS_OUT=$PWD/out/chaos
cd scripts/chaos

FARMERS=30 node farmers.cjs        # load: 30 farmers at once, retrying on 429 busy like the page does
node bad_uploads.cjs               # hostile and broken input: every case a clean 4xx, no 5xx, memory bounded
node backend_restart.cjs           # SIGTERM then kill -9 of the API under traffic; sessions must survive
node ui_chaos.cjs ml-kill          # the reader dies with a card in flight; the page must say so and recover by itself
node ui_chaos.cjs ml-slow          # 30 s slow, then never answers (about 3 min: it waits out the page's 120 s limit)
node ui_chaos.cjs api-restart      # the API dies while a farmer is signed in
node late_answers.cjs              # a slow answer from an earlier sign-in must not touch the current one

node soak.cjs                      # one hour of steady traffic; what grows, what gets slower (see below)

# 3. stop the stack
cd ../..; bash scripts/stack_native.sh --down $D/stack.env
```

The database outage stops a Postgres server, so it needs one of its own, never the shared one:

```bash
pg_createcluster 16 chaos --port 5544 --start && su postgres -c "psql -p 5544 -c \"ALTER USER postgres PASSWORD 'postgres'\""
export PG_ADMIN_URL=postgres://postgres:postgres@127.0.0.1:5544/postgres PG_CLUSTER=chaos
# start the stack as in step 1 and set the variables of step 2, then:
node db_outage.cjs                 # the API answers 503, keeps running, and reconnects by itself
node ui_chaos.cjs db-outage        # the same, seen from the page
pg_dropcluster --stop 16 chaos     # after stopping the stack
```

`svc.sh start api` reads `OTP_DEMO_NUMBERS` and `TRUST_PROXY` from your shell: keep the exports of step 1 in place.

## The one-hour soak

`soak.cjs` is best run against the production containers, as root (the open files of a container's process can only be
counted by root). Put 40 or more numbers in `OTP_DEMO_NUMBERS` and a `METRICS_TOKEN` in `prod.env`, start the stack, then:

```bash
C=$(docker compose --env-file prod.env -f docker-compose.prod.yml ps -q db)
for s in api ml web db; do
  export PID_${s^^}=$(docker inspect -f '{{.State.Pid}}' "$(docker compose --env-file prod.env -f docker-compose.prod.yml ps -q $s)")
done
export API_URL=http://localhost:3000 ML_URL=http://localhost:8000 BASE_URL=http://localhost:3001
export METRICS_TOKEN=$(sed -n 's/^METRICS_TOKEN=//p' prod.env) SOAK_PSQL="docker exec $C psql -U agrimate -d agrimate -Atc"
(cd scripts/chaos && node soak.cjs)     # SOAK_MINUTES=60 SOAK_FARMERS=40 SOAK_READERS=2 SOAK_CARDS=<folder of .jpg>
```

- Give `SOAK_CARDS` photos of many sizes. The OCR runtime keeps memory for every picture shape it has seen, so five sample
  cards end the warm-up too early to be like real use. `agrimate synth --out <folder> --n 24` draws cards.
- Below about 20 minutes the reader is still warming up and its memory check fails for that reason alone.
- It uses each number's hourly allowance of sign-in codes: start on a fresh database, or wait an hour between runs.
