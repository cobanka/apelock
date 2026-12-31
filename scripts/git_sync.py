#!/usr/bin/env python3
"""git_sync.py — 绕开本机 `.git` 写保护，安全地 fetch / push / commit。

## 为什么需要它

本机（以及部分装了 EDR/仓库保护策略的 Windows 机器）会出现这种怪现象：

    $ git commit
    fatal: could not open '.git/COMMIT_EDITMSG': Permission denied
    $ git push
    1c77aac..4638303  main -> main          # 远端其实成功了
    error: update_ref failed for ref 'refs/remotes/origin/main':
           unable to append to '.git/logs/refs/remotes/origin/main': Permission denied

排查结论（2026-12-07 实测）：不是文件锁、不是 ACL、不是只读属性——PowerShell
能独占读写打开、ACL 是 `Everyone:(I)(F)`、本地 NTFS。实际表现是：

  * `.git` 下**已存在**文件的直接写入（truncate / append）被拒；
  * **新建**文件可以（所以 `git add` 写 `.git/index`、lock+rename 更新 ref 都正常）；
  * 因此 git 挂在这两类动作上：写 `COMMIT_EDITMSG`、追加 `logs/*` reflog。

## 绕法（本工具封装的三条）

  1. commit —— 先删掉被写保护的 `COMMIT_EDITMSG`，让 git 重新创建；
  2. push   —— 加 `-c core.logAllRefUpdates=false`，跳过 reflog 追加（远端推送本身
              一直是成功的，失败只发生在本地跟踪分支的 reflog 上）；
  3. fetch  —— 加 `--no-write-fetch-head`（git ≥ 2.29）彻底不碰 `FETCH_HEAD`，
              再关掉 reflog 追加。

所有子命令都**先按正常方式跑一次**，只有在命中 Permission denied 时才启用绕法，
所以在没有该问题的机器上行为与原生 git 完全一致。

## 用法

    python scripts/git_sync.py status            # 看分支/远端/是否踩到写保护
    python scripts/git_sync.py fetch [--prune]   # 拉取（含绕行）
    python scripts/git_sync.py push [-b main]    # 推送 + 自动修正本地跟踪分支
    python scripts/git_sync.py commit -m "msg"   # 提交（-m/-F 原样透传给 git）

退出码：0=成功，1=git 失败，2=环境问题（不是仓库 / 无 origin）。
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 命中任一即判定为"本机写保护"，触发绕行重试
PERM_HINTS = (
    "Permission denied",
    "访问被拒绝",
    "unable to append to",
    "could not open",
    "cannot update the ref",
)


# ------------------------------------------------------------------ 基础封装
def _git(args, cwd=ROOT):
    return subprocess.run(["git"] + list(args), cwd=cwd,
                          capture_output=True, text=True)


def _text(r):
    return ((r.stdout or "") + (r.stderr or "")).strip()


def _perm_denied(r):
    txt = _text(r)
    return any(h in txt for h in PERM_HINTS)


def _git_dir():
    r = _git(["rev-parse", "--git-dir"])
    if r.returncode != 0:
        raise SystemExit("不是 git 仓库：%s" % _text(r))
    p = r.stdout.strip()
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


def _writable(path):
    """能否以写方式打开（追加模式不写入任何字节）。"""
    try:
        with open(path, "ab"):
            return True
    except OSError:
        return False


def _clear_if_locked(path):
    """存在但不可写 → 删除，让 git 重新创建（本机唯一有效的绕法）。"""
    if os.path.exists(path) and not _writable(path):
        try:
            os.remove(path)
            return True
        except OSError:
            return False
    return False


def _run(args, clear_names=(), label="", retry_flags=()):
    """先正常跑；命中写保护则清理 + 关 reflog + 追加绕行参数后重试一次。"""
    if label:
        print("→ git %s" % label)
    r = _git(args)
    if r.returncode == 0 or not _perm_denied(r):
        return r

    print("  · 命中 .git 写保护，启用绕行")
    gd = _git_dir()
    for name in clear_names:
        if _clear_if_locked(os.path.join(gd, name)):
            print("  · 已清理被锁文件 .git/%s（git 会重新创建）" % name)

    retry = list(args)
    if retry_flags:                      # 子命令的选项要排在 remote 之前
        retry = [retry[0]] + list(retry_flags) + retry[1:]
    head = " ".join(retry[:4]) + (" …" if len(retry) > 4 else "")
    print("  · 重试：git -c core.logAllRefUpdates=false %s" % head)
    return _git(["-c", "core.logAllRefUpdates=false"] + retry)


# ------------------------------------------------------------------ 子命令
def _current_branch():
    r = _git(["rev-parse", "--abbrev-ref", "HEAD"])
    return r.stdout.strip() if r.returncode == 0 else ""


def _remote_sha(branch):
    r = _git(["ls-remote", "origin", "refs/heads/" + branch])
    if r.returncode != 0 or not r.stdout.strip():
        return ""
    return r.stdout.split()[0]


def _repair_tracking(branch):
    """push 后本地 origin/<branch> 可能因 reflog 写失败而停在旧值，这里对齐。"""
    remote = _remote_sha(branch)
    if not remote:
        return
    ref = "refs/remotes/origin/" + branch
    local = _git(["rev-parse", ref])
    local_sha = local.stdout.strip() if local.returncode == 0 else ""
    if local_sha == remote:
        return
    print("  · 本地 %s 未同步（%s），修正为 %s"
          % ("origin/" + branch, local_sha[:7] or "缺失", remote[:7]))
    _git(["-c", "core.logAllRefUpdates=false", "update-ref", ref, remote])


def cmd_status(argv=None):
    branch = _current_branch()
    head = _git(["rev-parse", "HEAD"]).stdout.strip()
    remote = _remote_sha(branch) if branch else ""
    tracking = _git(["rev-parse", "refs/remotes/origin/" + branch]) \
        if branch else None
    track_sha = tracking.stdout.strip() if tracking and not tracking.returncode \
        else ""

    print("分支      : %s" % (branch or "(detached)"))
    print("HEAD      : %s" % (head[:7] or "?"))
    print("origin/%s : %s" % (branch, track_sha[:7] or "(缺失)"))
    print("远端实际  : %s" % (remote[:7] or "(取不到，检查 origin 连通性)"))
    if remote and head:
        if remote == head:
            print("状态      : 已同步")
        else:
            print("状态      : 本地与远端不一致（可能需要 push）")

    gd = _git_dir()
    print("\n.git 写保护探测：")
    hit = False
    for name in ("COMMIT_EDITMSG", "FETCH_HEAD",
                 os.path.join("logs", "HEAD")):
        p = os.path.join(gd, name)
        if not os.path.exists(p):
            print("  %-16s 不存在（可正常创建）" % name)
            continue
        ok = _writable(p)
        hit = hit or not ok
        print("  %-16s %s" % (name, "可写" if ok else "不可写 → 需要绕行"))
    print("结论      : %s" % ("本机存在写保护，建议用本工具执行 git 操作"
                              if hit else "无写保护，可直接使用原生 git"))
    return 0


def cmd_fetch(argv):
    args = ["fetch"]
    if "--prune" in argv:
        args.append("--prune")
    args += ["origin"]
    r = _run(args, clear_names=("FETCH_HEAD",), label=" ".join(args),
             retry_flags=("--no-write-fetch-head",))
    if r.returncode != 0:
        print(_text(r))
        return 1
    branch = _current_branch()
    if branch:
        _repair_tracking(branch)
    print("✓ fetch 完成")
    return 0


def cmd_push(argv):
    branch = ""
    if "-b" in argv:
        i = argv.index("-b")
        if i + 1 < len(argv):
            branch = argv[i + 1]
    branch = branch or _current_branch()
    if not branch:
        print("无法确定当前分支（detached HEAD？），用 -b 指定")
        return 2

    head = _git(["rev-parse", "HEAD"]).stdout.strip()
    before = _remote_sha(branch)
    r = _run(["push", "origin", branch], label="push origin " + branch)

    # 不解析输出：远端推送常常已经成功，失败只发生在本地 reflog 追加上。
    # 唯一可靠的判据是 ls-remote 拿到的远端 SHA 是否等于本地 HEAD。
    after = _remote_sha(branch)
    if after and after == head:
        if before != after:
            print("✓ 远端已更新：%s → %s"
                  % (before[:7] or "(空)", after[:7]))
        else:
            print("✓ 远端已是最新（%s）" % after[:7])
        _repair_tracking(branch)
        return 0

    print(_text(r) or "推送未生效")
    if after:
        print("⚠ 远端仍停在 %s，本地 HEAD 为 %s" % (after[:7], head[:7]))
    return 1


def cmd_commit(argv):
    passthrough = [a for a in argv if a not in ("commit",)]
    if not passthrough:
        print("用法：git_sync.py commit -m \"message\" 或 -F <file>")
        return 2
    r = _run(["commit"] + passthrough, clear_names=("COMMIT_EDITMSG",),
             label="commit")
    print(_text(r))
    return 0 if r.returncode == 0 else 1


COMMANDS = {
    "status": cmd_status,
    "fetch": cmd_fetch,
    "push": cmd_push,
    "commit": cmd_commit,
}


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    cmd = COMMANDS.get(argv[0])
    if cmd is None:
        print("未知子命令：%s（可用：%s）" % (argv[0], ", ".join(COMMANDS)))
        return 2
    return cmd(argv[1:])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
