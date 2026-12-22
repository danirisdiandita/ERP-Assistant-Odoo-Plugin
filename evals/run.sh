#!/usr/bin/env bash
# Score the assistant on the tasks in tasks.py. See README.md.
#
#   evals/run.sh --fake                                    prove the runner and the scorers, no AI
#   ANTHROPIC_API_KEY=... evals/run.sh --provider anthropic --model claude-opus-5-5
#   evals/run.sh ... --tasks undo,refuse --jobs 2          only some tasks, two at a time
set -euo pipefail

root=$(git rev-parse --show-toplevel)
main=$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")
run="erp_eval_$$"
mkdir -p "$root/evals/results"
output="$root/evals/results/$(date +%Y%m%d-%H%M%S).json"

compose() { docker compose -f "$main/docker-compose.yml" "$@"; }

cleanup() {
    docker rm -f "$run" >/dev/null 2>&1 || true
    for db in $(compose exec -T db psql -qAt -U odoo -d postgres \
        -c "select datname from pg_database where datname ~ '^${run}(_|\$)'"); do
        compose exec -T db psql -q -U odoo -d postgres -c "drop database if exists $db with (force)" >/dev/null
    done
    compose exec -T odoo sh -c "rm -rf /var/lib/odoo/filestore/$run /var/lib/odoo/filestore/${run}_*"
    [[ -s $output ]] || rm -f "$output"
}
trap cleanup EXIT

keys=()
for key in ANTHROPIC_API_KEY OPENAI_API_KEY OPENROUTER_API_KEY; do
    if [[ " $* " == *" --fake "* ]]; then
        keys+=(-e "$key=")
    elif [[ -n ${!key:-} ]]; then
        keys+=(-e "$key") # Otherwise the key in the main checkout's .env applies.
    fi
done

status=0
compose run --rm -T --no-deps --name "$run" "${keys[@]}" -v "$root:/mnt/repo:ro" \
    odoo python3 -B /mnt/repo/evals/runner.py --run "$run" "$@" >"$output" || status=$?
[[ ! -s $output ]] || echo "Details: $output" >&2
exit "$status"
