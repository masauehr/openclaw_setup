#!/usr/bin/env python3
"""OpenClaw の cron（muse-glimmer-1.5 が生成した気象・経済まとめ）を Haiku で簡単に評価する。

流れ:
  1. `openclaw cron runs <id> --json` から、各ジョブの直近の実行結果（summary）を取る
  2. Claude Code CLI（サブスク経由）の Haiku に「OK / 要注意 / NG」と一行の理由を出させる
  3. A: ログ（~/.openclaw/cron_eval/log.jsonl）に残す
     B: Slack の DM に一行で通知する（Bluesky 通知と同じ宛先 ~/.config/bsky/slack_to）

muse の出力そのものは変えない（評価のみ）。同じ runId は二重に評価しない。
Haiku は最新の事実を知らないので、見るのは「内部矛盾・日付・書式・根拠のない断定」だけ。

使い方:
  python3 scripts/cron_eval.py              # 今日の実行を評価してログ＋Slack通知
  python3 scripts/cron_eval.py --no-slack   # 通知なし（ログのみ）
  python3 scripts/cron_eval.py --force      # 評価済みの runId も再評価
環境変数: EVAL_MODEL（既定 claude-haiku-5-5）
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

JST = timezone(timedelta(hours=9))
EVAL_MODEL = os.environ.get("EVAL_MODEL", "claude-haiku-5-5")
CLAUDE_BIN = str(Path.home() / ".local" / "bin" / "claude")
LOG_DIR = Path.home() / ".openclaw" / "cron_eval"
LOG_FILE = LOG_DIR / "log.jsonl"
# 評価する cron ジョブ名 → 評価時の観点
TARGETS = {
    "weather-jp-am": "気象・防災情報のまとめ。警報・注意報・台風・津波・地震・各地の見通し・観測値。",
    "econ-jp-am": "経済情報のまとめ。日経平均・TOPIX・為替・経済指標・注目イベント。",
}

PROMPT = """あなたはニュースまとめの校閲担当です。以下は、ローカルLLM（muse-glimmer-1.5）が自動生成した「{name}」の出力です（生成時刻: {when}）。
内容の種類: {kind}

次の観点だけで、簡単に評価してください（あなたは最新の事実を確認できないので、事実の真偽そのものは判定しない）。
1. 数字・日付・固有名詞の内部矛盾（同じ指標が文中で別の値になっている、前後関係が合わない等）
2. 日付・時刻のずれ（生成時刻と矛盾する「今日」「前日」など）
3. 書式の崩れ・途中切れ・同じ内容の重複
4. 根拠が示されていない断定や、極端に不自然な値

前提（重要）:
- 現在は2026年12月。制度・用語・数値があなたの知識に無くても、それだけを理由に指摘しない（例: 気象庁は2026年5月に警報の新体系を始め、「危険警報」などの区分が実在する）。
- 指摘するのは、出力の文中だけで確認できる矛盾・不整合に限る。

判定の基準:
- OK = 問題なし、または些細な点のみ
- 要注意 = 気になる点があるが、文中の矛盾とまでは言えない（根拠が書かれていない断定、極端な値、説明不足など）
- NG = 同じ指標・件数の数値が文中で明確に食い違う、生成時刻より未来の確定値を「確定」として書いている、途中で切れている・書式が崩れている、のいずれか

出力は次のJSONのみ（説明・コードフェンスなし）:
{{"verdict": "OK|要注意|NG", "reason": "60字以内の日本語で一行", "issues": ["具体的な指摘（無ければ空配列）"]}}

--- 出力ここから ---
{summary}
--- 出力ここまで ---
"""


def sh_json(cmd):
    """openclaw の JSON 出力を取る（前に警告行が付くことがあるので最初の { か [ から読む）。"""
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    t = r.stdout
    starts = [i for i in (t.find("{"), t.find("[")) if i >= 0]
    if not starts:
        raise RuntimeError(f"JSON が取れません: {' '.join(cmd)}")
    return json.loads(t[min(starts):])


def latest_run(job_id: str):
    d = sh_json(["openclaw", "cron", "runs", job_id, "--json"])
    runs = d.get("entries") or d.get("runs") or (d if isinstance(d, list) else [])
    return runs[0] if runs else None


def evaluated_ids() -> set:
    if not LOG_FILE.exists():
        return set()
    ids = set()
    for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
        try:
            ids.add(json.loads(line).get("runId"))
        except ValueError:
            pass
    return ids


def call_haiku(prompt: str) -> dict:
    env = os.environ.copy()
    # サブスク（Claude Code CLI）で動かす。API 課金経路に流れないようにする
    for k in ("ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY"):
        env.pop(k, None)
    r = subprocess.run(
        [CLAUDE_BIN, "-p", "--model", EVAL_MODEL, "--tools", "", "--max-budget-usd", "0.5"],
        input=prompt, capture_output=True, text=True, timeout=300, env=env,
    )
    if r.returncode != 0:
        raise RuntimeError(f"claude CLI 失敗: {(r.stderr or r.stdout)[:200]}")
    text = r.stdout.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    out = json.loads(text[text.find("{"): text.rfind("}") + 1])
    if out.get("verdict") not in ("OK", "要注意", "NG"):
        raise RuntimeError(f"verdict が不正: {out.get('verdict')}")
    return out


def notify_slack(text: str) -> bool:
    """Slack DM へ一行通知（宛先は ~/.config/bsky/slack_to。Bluesky 通知と同じ仕組み）。"""
    to = os.environ.get("BSKY_NOTIFY_TO", "").strip()
    f = Path.home() / ".config" / "bsky" / "slack_to"
    if not to and f.exists():
        to = f.read_text().strip()
    if not to:
        print("Slack通知先が未設定のためスキップ", file=sys.stderr)
        return False
    exe = shutil.which("openclaw") or "/opt/homebrew/bin/openclaw"
    r = subprocess.run([exe, "message", "send", "--channel", "slack", "--target", to, "-m", text[:3000]],
                       capture_output=True, text=True, timeout=90)
    if r.returncode != 0:
        print("Slack通知に失敗:", (r.stderr or r.stdout).strip()[:200], file=sys.stderr)
    return r.returncode == 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-slack", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    today = datetime.now(JST).strftime("%Y-%m-%d")
    jobs = sh_json(["openclaw", "cron", "list", "--json"])
    jobs = jobs.get("jobs", jobs) if isinstance(jobs, dict) else jobs
    done = set() if args.force else evaluated_ids()
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    lines, rc = [], 0

    for j in jobs:
        name = j.get("name")
        if name not in TARGETS:
            continue
        run = latest_run(j["id"])
        if not run or run.get("status") != "ok":
            print(f"{name}: 評価対象の成功した実行なし")
            continue
        if not str(run.get("runAtIso", "")).startswith(today):
            print(f"{name}: 今日の実行ではない（{run.get('runAtIso')}）")
            continue
        if run.get("runId") in done:
            print(f"{name}: 評価済み（{run.get('runId')}）")
            continue
        summary = str(run.get("summary") or "").strip()
        if not summary:
            print(f"{name}: summary が空")
            continue
        try:
            res = call_haiku(PROMPT.format(name=name, when=run.get("runAtIso"), kind=TARGETS[name], summary=summary))
        except Exception as e:  # noqa: BLE001  評価の失敗で本体は止めない
            print(f"{name}: 評価に失敗: {e}", file=sys.stderr)
            rc = 1
            continue
        rec = {
            "ts": datetime.now(JST).isoformat(timespec="seconds"), "job": name, "runId": run.get("runId"),
            "runAt": run.get("runAtIso"), "gen_model": run.get("model"), "gen_provider": run.get("provider"),
            "gen_sec": round((run.get("durationMs") or 0) / 1000, 1), "eval_model": EVAL_MODEL,
            "verdict": res["verdict"], "reason": res.get("reason", ""), "issues": res.get("issues", []),
        }
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        mark = {"OK": "✅", "要注意": "⚠️", "NG": "❌"}[res["verdict"]]
        lines.append(f"{mark} {name}（{run.get('model')}）: {res['verdict']} — {res.get('reason', '')}")
        print(lines[-1])

    if lines and not args.no_slack:
        notify_slack("【cron評価・Haiku】\n" + "\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main())
