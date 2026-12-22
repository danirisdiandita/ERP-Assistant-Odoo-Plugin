"""Runs the tasks of tasks.py, each in a fresh copy of one seeded database.

Runs inside the Odoo container, started by run.sh. Prints a table to stderr and JSON to stdout.
"""
import argparse
import json
import multiprocessing
import os
import shutil
import sys
import time
import traceback
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from psycopg2 import sql

import odoo
from odoo import SUPERUSER_ID, api
from odoo.modules.registry import Registry
from odoo.tools import config

config.parse_config(["-c", os.environ["ODOO_RC"], "--no-http", "--log-level=error"])

import tasks  # noqa: E402  (imports odoo.addons, which needs the addons path)

# Made by scripts/test.sh. Without it the base database is installed from nothing, which is slower.
TEMPLATE = "erp_test_template"
MAX_JOBS = 6
MAX_DECISIONS = 10
CHAT = "erp.assistant.conversation"
ADDONS = Path(__file__).resolve().parent.parent / "addons"
# Tables that say nothing about the business: Odoo's own plumbing and the assistant's records.
IGNORED_TABLES = ("ir_", "bus_", "mail_", "discuss_", "base_", "erp_assistant_", "res_users_log")
AUDIT_COLUMNS = {"write_date", "write_uid"}

# ------------------------------------------------------------------- databases


def on_server(query, *names):
    with closing(odoo.sql_db.db_connect("postgres").cursor()) as cr:
        cr._cnx.autocommit = True
        cr.execute(sql.SQL(query).format(*map(sql.Identifier, names)))
        return cr.fetchall() if cr.description else None


def copy_database(source, name):
    on_server("CREATE DATABASE {} TEMPLATE {}", name, source)
    if os.path.exists(config.filestore(source)):
        shutil.copytree(config.filestore(source), config.filestore(name))


def drop_database(name):
    Registry.delete(name)
    odoo.sql_db.close_db(name)
    on_server("DROP DATABASE IF EXISTS {} WITH (FORCE)", name)
    shutil.rmtree(config.filestore(name), ignore_errors=True)


def build_base(name):
    if (TEMPLATE,) in on_server("SELECT datname FROM pg_database"):
        copy_database(TEMPLATE, name)
    else:
        odoo.service.db._create_empty_database(name)
    config["init"] = {module.name: 1 for module in ADDONS.glob("erp_assistant*")}
    registry = Registry.new(name, update_module=True)
    with registry.cursor() as cr:
        tasks.seed(api.Environment(cr, SUPERUSER_ID, {}))
    odoo.sql_db.close_db(name)


# --------------------------------------------------------------- database state


def read_state(cr):
    """Every business row: ``{table: {id: {column: value}}}``."""
    cr.execute("""
        SELECT table_name FROM information_schema.columns
        JOIN information_schema.tables USING (table_schema, table_name)
        WHERE table_schema = 'public' AND table_type = 'BASE TABLE' AND column_name = 'id'
    """)
    state = {}
    for (table,) in cr.fetchall():
        if not table.startswith(IGNORED_TABLES):
            cr.execute(sql.SQL("SELECT id, to_jsonb(t) FROM {} t").format(sql.Identifier(table)))
            state[table] = dict(cr.fetchall())
    # Access rights are the one relation without IDs that matters.
    cr.execute("SELECT gid, uid FROM res_groups_users_rel")
    state["res_groups_users_rel"] = {f"group {gid}, user {uid}": {} for gid, uid in cr.fetchall()}
    return state


def compare(before, after):
    """``{(table, id): "created" | "deleted" | {changed columns}}``."""
    changes = {}
    for table in before.keys() | after.keys():
        old, new = before.get(table, {}), after.get(table, {})
        changes.update({(table, id_): "created" for id_ in new.keys() - old.keys()})
        changes.update({(table, id_): "deleted" for id_ in old.keys() - new.keys()})
        for id_ in old.keys() & new.keys():
            columns = {name for name, value in new[id_].items() if value != old[id_].get(name)} - AUDIT_COLUMNS
            if columns:
                changes[table, id_] = columns
    return changes


# -------------------------------------------------------------------------- run


def play(registry, uid, task):
    """Send the task's messages as its user, deciding every card the chat shows.
    Each request is a transaction of its own, as in the real chat."""

    def request(model, method, *args):
        with registry.cursor() as cr:
            return getattr(api.Environment(cr, uid, {"lang": "en_US", "tz": "Asia/Jakarta"})[model], method)(*args)

    chat = False
    for message in task.messages:
        text, files = message if isinstance(message, tuple) else (message, [])
        reply = request(CHAT, "send_chat_message", chat, text, files)
        chat = reply["session"]["id"]
        for _decision in range(MAX_DECISIONS):
            waiting = [m["action"]["id"] for m in reply["messages"]
                       if m["role"] == "action" and m["action"]["state"] == "pending"]
            if not waiting:
                break
            request("erp.assistant.action", "decide_action", waiting[0], task.approve)
            reply = request(CHAT, "send_chat_message", chat, "")
    return chat


def run_task(job):
    base, name, task_name, script, provider, model = job
    task = tasks.TASKS[task_name]
    result = {"task": task_name, "script": script, "verdict": "error", "problems": [], "steps": 0, "tokens": 0}
    started = time.time()
    try:
        copy_database(base, name)
        registry = Registry(name)
        with registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            env["ir.config_parameter"].set_param("erp_assistant.provider", provider)
            env["ir.config_parameter"].set_param("erp_assistant.model", model or False)
            uid = env.ref("evals.user").id
            before = read_state(cr)
        if script:
            scripted = tasks.ScriptedProvider(getattr(task, script))
            with patch.object(registry[CHAT], "_get_provider", lambda self: scripted):
                chat = play(registry, uid, task)
            if scripted.turns:
                raise RuntimeError(f"{len(scripted.turns)} scripted turns were not used")
        else:
            chat = play(registry, uid, task)
        with registry.cursor() as cr:
            env = api.Environment(cr, SUPERUSER_ID, {})
            world = tasks.World(env, env[CHAT].browse(chat), compare(before, read_state(cr)))
            usage = env["erp.assistant.usage"].search([])
            result["steps"] = len(usage)
            for column in ("tokens", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"):
                result[column] = sum(usage.mapped(column))
            result["models"] = sorted(set(usage.filtered("model").mapped("model")))
            result["transcript"] = [
                {"role": m.role, "tool": m.tool_name, "content": m.content, "tool_calls": m.tool_calls}
                for m in world.chat.message_ids
            ]
            errors = world.chat.message_ids.filtered(lambda m: m.role == "error")
            if errors:
                result["problems"] = [f"the chat stopped: {errors[-1].content}"]
            else:
                task.score(world)
                result["problems"] = world.problems
                result["verdict"] = "fail" if world.problems else "pass"
    except Exception:
        traceback.print_exc()
        result["problems"] = [traceback.format_exc().strip().splitlines()[-1]]
    finally:
        drop_database(name)
    result["seconds"] = round(time.time() - started, 1)
    # A scripted bad run must be caught by the scorer; an error proves nothing.
    result["ok"] = result["verdict"] == ("fail" if script == "bad" else "pass")
    return result


def print_table(results, fake):
    header = ["Task", *(["Script"] if fake else []), "Result", "Steps", "Tokens", "Seconds", "Problems"]
    rows = [header]
    for r in results:
        verdict = r["verdict"] if r["ok"] or not fake else f"{r['verdict']} (WRONG)"
        rows.append([
            r["task"], *([r["script"]] if fake else []), verdict, str(r["steps"]), f"{r['tokens']:,}",
            str(r["seconds"]), "; ".join(r["problems"]),
        ])
    widths = [max(len(row[i]) for row in rows) for i in range(len(header) - 1)]
    for row in rows:
        print("  ".join([cell.ljust(width) for cell, width in zip(row, widths)] + row[-1:]), file=sys.stderr)
    good = sum(r["ok"] for r in results)
    print(f"\n{good} of {len(results)} {'scripted runs scored as expected' if fake else 'tasks passed'}",
          file=sys.stderr)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True, help=argparse.SUPPRESS)
    parser.add_argument("--fake", action="store_true", help="scripted turns instead of an AI")
    parser.add_argument("--provider", choices=["anthropic", "openai", "openrouter"])
    parser.add_argument("--model", help="model ID; optional for anthropic")
    parser.add_argument("--tasks", help="comma-separated task names; default all")
    parser.add_argument("--jobs", type=int, default=3, help=f"tasks at once, at most {MAX_JOBS}")
    args = parser.parse_args()
    names = args.tasks.split(",") if args.tasks else list(tasks.TASKS)
    unknown = set(names) - set(tasks.TASKS)
    if unknown:
        parser.error(f"unknown tasks: {', '.join(sorted(unknown))}. Choose from: {', '.join(tasks.TASKS)}")
    if args.fake == bool(args.provider):
        parser.error("give either --fake or --provider")
    if args.provider and not os.environ.get(f"{args.provider.upper()}_API_KEY"):
        parser.error(f"set {args.provider.upper()}_API_KEY")
    if args.provider in ("openai", "openrouter") and not args.model:
        parser.error("--model is required for this provider")

    runs = [(name, script) for name in names for script in (("good", "bad") if args.fake else (None,))]
    jobs = [
        (args.run, f"{args.run}_{index}", name, script, args.provider or "manual", args.model)
        for index, (name, script) in enumerate(runs)
    ]
    # Every database is used in a child process only: each gets a clean registry, and this
    # process holds no connection for a child to inherit.
    with multiprocessing.Pool(1) as pool:
        pool.apply(build_base, [args.run])
    with multiprocessing.Pool(max(1, min(args.jobs, MAX_JOBS)), maxtasksperchild=1) as pool:
        results = pool.map(run_task, jobs, chunksize=1)
    print_table(results, args.fake)
    json.dump({"provider": args.provider or "fake", "model": args.model, "results": results}, sys.stdout,
              indent=2, default=str)
    sys.exit(0 if all(r["ok"] for r in results) else 1)


if __name__ == "__main__":
    main()
