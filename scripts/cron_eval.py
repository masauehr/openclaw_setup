#!/usr/bin/env python3
"""OpenClaw の cron（muse-glimmer-1.5 / GPT-OSS Swallow / LLM-jp-4.2 が生成した気象・経済まとめ）を Haiku で簡単に評価する。

流れ:
  1. `openclaw cron runs <id> --json` から、各ジョブの直近の実行結果（summary）を取る
  2. Claude Code CLI（サブスク経由）の Haiku に「OK / 要注意 / NG」と一行の理由を出させる
  3. A: ログ（~/.openclaw/cron_eval/log.jsonl）に残す
     B: Slack の DM に一行で通知する（Bluesky 通知と同じ宛先 ~/.config/bsky/slack_to）

生成の出力そのものは変えない（評価のみ）。同じ runId は二重に評価しない。
天気は muse 版（weather-jp-am）と GPT-OSS Swallow 版（weather-jp-am-swallow）を並行運用しており、
両方の今日の実行が揃ったときは、個別評価に加えて Haiku が2つを並べて比較する（job 名 <A側のジョブ名>:compare、ペアは COMPARE_PAIRS）。
【2026-12-30】LLM-jp-4.2 8B 版（weather-jp-am-llmjp / econ-jp-am-llmjp）を追加し、天気・経済とも muse と比較する。Swallow 版は停止中。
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
    "weather-jp-am-swallow": "気象・防災情報のまとめ（weather-jp-am と同じ指示の GPT-OSS Swallow 版）。警報・注意報・台風・津波・地震・各地の見通し・観測値。",
    "weather-jp-am-llmjp": "気象・防災情報のまとめ（weather-jp-am と同じ指示の LLM-jp-4.2 8B 版）。警報・注意報・台風・津波・地震・各地の見通し・観測値。",
    "econ-jp-am-llmjp": "経済情報のまとめ（econ-jp-am と同じ指示の LLM-jp-4.2 8B 版）。日経平均・TOPIX・為替・経済指標・注目イベント。",
}
# 並行運用の比較ペア（A=muse版, B=比較する版, 表示名）。両方の今日の実行が揃った日だけ比較する
COMPARE_PAIRS = [
    ("weather-jp-am", "weather-jp-am-swallow", "天気 muse×Swallow"),
    ("weather-jp-am", "weather-jp-am-llmjp", "天気 muse×LLM-jp"),
    ("econ-jp-am", "econ-jp-am-llmjp", "経済 muse×LLM-jp"),
]

PROMPT = """あなたはニュースまとめの校閲担当です。以下は、ローカルLLM（{gen_model}）が自動生成した「{name}」の出力です（生成時刻: {when}）。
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


COMPARE_PROMPT = """あなたはニュースまとめの校閲担当です。同じ指示から2つのローカルLLMが自動生成した、{field}のまとめを比較してください（生成時刻: {when}）。
A = {model_a}、B = {model_b}。

あなたは最新の事実を確認できないので、事実の真偽は判定しない。次の観点だけで比べる:
1. 数字・件数・日付の内部矛盾が少ないか
2. 必要な項目（{items}）を漏れなく書いているか
3. 書式の崩れ・途中切れ・重複が少ないか
4. 取得できなかった項目を正直に「取得できませんでした」と書き、根拠のない断定をしていないか

前提: 現在は2026年12月。制度・用語があなたの知識に無くても、それだけを理由に指摘しない。

出力は次のJSONのみ（説明・コードフェンスなし）:
{{"better": "A|B|同等", "reason": "80字以内の日本語で一行", "a_issues": ["Aの具体的な問題（無ければ空配列）"], "b_issues": ["Bの具体的な問題（無ければ空配列）"]}}

--- A ここから ---
{summary_a}
--- A ここまで ---

--- B ここから ---
{summary_b}
--- B ここまで ---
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


def call_haiku(prompt: str, verdicts=("OK", "要注意", "NG"), key="verdict") -> dict:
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
    if out.get(key) not in verdicts:
        raise RuntimeError(f"{key} が不正: {out.get(key)}")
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
    todays = {}  # 比較用: ジョブ名 -> 今日の成功した実行（summary あり）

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
        if str(run.get("summary") or "").strip():
            todays[name] = run  # 評価済みでも比較には使う
        if run.get("runId") in done:
            print(f"{name}: 評価済み（{run.get('runId')}）")
            continue
        summary = str(run.get("summary") or "").strip()
        if not summary:
            print(f"{name}: summary が空")
            continue
        try:
            res = call_haiku(PROMPT.format(name=name, when=run.get("runAtIso"), kind=TARGETS[name], summary=summary,
                                           gen_model=run.get("model") or "ローカルLLM"))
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

    # 並行運用の比較（両方の今日の実行が揃っていて、まだ比較していない場合のみ）
    for name_a, name_b, label_pair in COMPARE_PAIRS:
        ra, rb = todays.get(name_a), todays.get(name_b)
        if not (ra and rb):
            continue
        cid = f"{ra.get('runId')}+{rb.get('runId')}"
        if not args.force and cid in evaluated_ids():
            continue
        econ = name_a.startswith("econ")
        field = "日本の経済情報（株価・為替・経済指標・注目イベント）" if econ else "日本の気象・防災情報"
        items = "日経平均・TOPIX、為替、経済指標、今週の注目イベント" if econ else "警報・注意報、早期注意情報、予報、台風、津波、地震、観測ランキング"
        try:
            res = call_haiku(
                COMPARE_PROMPT.format(when=rb.get("runAtIso"), model_a=ra.get("model"), model_b=rb.get("model"),
                                      field=field, items=items,
                                      summary_a=str(ra.get("summary")).strip(), summary_b=str(rb.get("summary")).strip()),
                verdicts=("A", "B", "同等"), key="better")
            rec = {
                "ts": datetime.now(JST).isoformat(timespec="seconds"), "job": f"{name_a}:compare", "runId": cid,
                "pair": f"{name_a} vs {name_b}",
                "runAt": rb.get("runAtIso"), "model_a": ra.get("model"), "model_b": rb.get("model"),
                "eval_model": EVAL_MODEL, "better": res["better"], "reason": res.get("reason", ""),
                "a_issues": res.get("a_issues", []), "b_issues": res.get("b_issues", []),
            }
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            label = {"A": f"A（{ra.get('model')}）", "B": f"B（{rb.get('model')}）", "同等": "同等"}[res["better"]]
            lines.append(f"⚖️ {label_pair}の比較: 優位は {label} — {res.get('reason', '')}")
            print(lines[-1])
        except Exception as e:  # noqa: BLE001
            print(f"比較に失敗（{label_pair}）: {e}", file=sys.stderr)
            rc = 1

    if lines and not args.no_slack:
        notify_slack("【cron評価・Haiku】\n" + "\n".join(lines))
    return rc


if __name__ == "__main__":
    sys.exit(main())
