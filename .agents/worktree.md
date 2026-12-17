# Worktree workflow

Every feature, bug fix or chore is done in a temporary, disposable git worktree.
The main checkout is never edited directly.

## Branches

| Branch | Role |
|---|---|
| `local` | Integration branch. All finished work is merged here. The main checkout stays on it. |
| `main`, `17.0`, ... | Published branches. Only the user updates them and pushes. |
| `feat/<slug>`, `fix/<slug>`, `chore/<slug>` | One short-lived branch per task, living in its worktree. |

## Steps

```bash
cd /home/dani/Services/wicara/odoo-development   # the main checkout

# 1. Make sure `local` exists (create it from main the first time)
git show-ref --verify --quiet refs/heads/local || git branch local main
git switch local

# 2. Create a disposable worktree for the task, branched from `local`
git worktree add -b feat/<slug> ../odoo-development.worktrees/feat-<slug> local
cd ../odoo-development.worktrees/feat-<slug>

# 3. Work and commit there. Run the tests against the worktree's addons:
docker compose -f ../../odoo-development/docker-compose.yml run --rm \
  -v "$PWD/addons:/mnt/extra-addons" odoo \
  odoo -d dev -u erp_assistant,erp_assistant_account \
  --test-enable --test-tags /erp_assistant,/erp_assistant_account --stop-after-init

# 4. When done, merge into `local` from the main checkout
cd /home/dani/Services/wicara/odoo-development
git switch local
git merge --no-ff feat/<slug>
#    On conflicts: resolve every file, rerun the tests, then `git commit`.
#    Never leave `local` mid-merge or with failing tests.

# 5. Delete the worktree and its branch
git worktree remove ../odoo-development.worktrees/feat-<slug>
git branch -d feat/<slug>
```

## Rules

- **One task, one worktree.** Don't mix unrelated changes in one branch.
- **Worktrees live outside the repo**, in `../odoo-development.worktrees/`, so Docker
  and git never see them inside the main checkout.
- **Worktrees are disposable.** Once the branch is merged into `local`, remove the
  worktree and delete the branch. `git worktree list` should only show the main
  checkout when no task is in progress.
- **Conflicts are part of the task.** Whoever merges resolves them and reruns the tests.
- **Never push.** Pushing to `origin` (any branch) is always done manually by the
  user. Agents stop after merging into `local` and report what is ready.
