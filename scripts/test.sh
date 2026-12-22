#!/usr/bin/env bash
# Upgrade and test the ERP Assistant modules of the current checkout or worktree,
# in a throwaway database copied from a template. Safe to run from several worktrees at once.
#
#   scripts/test.sh                        every erp_assistant* module
#   scripts/test.sh erp_assistant_sale     only these modules' tests
#   REBUILD_TEMPLATE=1 scripts/test.sh     recreate the template first
set -euo pipefail

root=$(git rev-parse --show-toplevel)
main=$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")
template=erp_test_template
apps=sale_management,account,purchase,stock,crm,calendar,hr
db="erp_test_$(basename "$root" | tr -c 'a-z0-9\n' _)_$$"

# Without arguments, test the modules side by side.
if [[ $# -eq 0 && -z ${REBUILD_TEMPLATE:-} ]]; then
    pids=() status=0
    for module in $(cd "$root/addons" && ls -d erp_assistant*); do
        { "$0" "$module" 2>&1 | sed "s/^/[$module] /"; } & pids+=($!)
    done
    for pid in "${pids[@]}"; do wait "$pid" || status=1; done
    exit "$status"
fi

log=$(mktemp)
slots=${TEST_SLOTS:-8}

# At most $slots test runs at once on this machine, about 350 MB each.
while :; do
    for ((i = 0; i < slots; i++)); do
        exec 9>"/tmp/erp-assistant-test-$i.lock"
        flock -n 9 && break 2
    done
    sleep 1
done

compose() { docker compose -f "$main/docker-compose.yml" "$@"; }
sql() { compose exec -T db psql -qAt -U odoo -d postgres -c "$1"; }
files() { compose exec -T odoo sh -c "cd /var/lib/odoo/filestore && $1"; }
odoo() { compose run --rm -T -v "$root:/mnt/repo" odoo odoo "$@"; }

if [[ -n ${REBUILD_TEMPLATE:-} || -z $(sql "select 1 from pg_database where datname = '$template'") ]]; then
    sql "update pg_database set datistemplate = false where datname = '$template'"
    sql "drop database if exists $template"
    # Without the assistant's modules, so every run also proves they install from nothing.
    odoo -d "$template" -i "$apps" --stop-after-init --no-http >"$log" 2>&1 ||
        { tail -40 "$log"; exit 1; }
fi

# Odoo servers don't list, or offer at login, a database marked as a template.
sql "update pg_database set datistemplate = true where datname = '$template' and not datistemplate"
all=$(cd "$root/addons" && ls -d erp_assistant* | paste -sd,)
tested=${*:-${all//,/ }}
tags=$(printf ',/%s' $tested)
trap 'sql "drop database if exists $db with (force)"; files "rm -rf ./$db"; rm -f "$log"' EXIT
# PostgreSQL can't copy a database someone is connected to, such as a server that listed it.
sql "select pg_terminate_backend(pid) from pg_stat_activity where datname = '$template'" >/dev/null
sql "create database $db template $template"
files "cp -r ./$template ./$db"
status=0
odoo -d "$db" -i "$all" --test-enable --test-tags "${tags#,}" --stop-after-init >"$log" 2>&1 || status=$?
grep -E ' (ERROR|CRITICAL) |^(Traceback|AssertionError|[A-Za-z.]*Error:)|FAIL:|  File "/mnt/repo|WARNING.*erp_assistant' "$log" || true
grep -E 'tests in|failed, ' "$log" | tail -3
exit "$status"
