# OpenClaw セルフホスト運用マニュアル

このMacに **OpenClaw**（セルフホスト型 AI アシスタント・ゲートウェイ）を導入し、
Slack から会話でき、気象・経済・AI の定期ダイジェストを Slack DM に自動配信する構成。

- 導入作業の詳細ログ: `~/projects/openclaw_setup/`（README / INSTALL / CONFIG / CHANNELS / PROGRESS / TROUBLESHOOTING）
  GitHub: <https://github.com/masauehr/openclaw_setup>（public）
- OpenClaw 公式: <https://openclaw.ai/> / <https://docs.openclaw.ai/>
- 導入日: 2026-08-29 / このマニュアル初版: 2026-08-30

---

## 全体像

```
Slack（ワークスペース openclaw-test）
   │  Socket Mode（xapp- / xoxb-）
   ▼
OpenClaw Gateway  ── launchd: ai.openclaw.gateway
   127.0.0.1:18789 / token auth / mode=local
   ├─ 対話モデル : ollama/qwen3.6:35b-mlx（ローカル・無料）  ← Ollama http://localhost:11434
   ├─ cron モデル : anthropic/claude-sonnet-5（Claude Pro サブスク、setup-token）
   └─ web_search : SearXNG  ── launchd: local.searxng
                     127.0.0.1:18899（自己ホスト・キー不要・上限なし）
```

- **すべて Mac 起動中のみ稼働**（スリープすると停止）。常用するなら `caffeinate` 等でスリープ抑止。

---

## コンポーネントとパス

### OpenClaw 本体

| 項目 | 値 |
|---|---|
| インストール | npm グローバル `openclaw@2026.7.1-2`（`/opt/homebrew/lib/node_modules/openclaw` → `/opt/homebrew/bin/openclaw`） |
| 設定ファイル | `~/.openclaw/openclaw.json`（`gateway.auth.token` は平文。共有禁止） |
| ワークスペース | `~/.openclaw/workspace/`（`SOUL.md` 等。git 管理下） |
| state DB | `~/.openclaw/state/openclaw.sqlite` |
| launchd | `~/Library/LaunchAgents/ai.openclaw.gateway.plist`（Label `ai.openclaw.gateway`、RunAtLoad/KeepAlive） |
| ログ | `~/Library/Logs/openclaw/gateway.log` |
| Gateway | `http://127.0.0.1:18789/`（ダッシュボード。`openclaw dashboard` でトークン付きURL） |

### エージェント（人格）

- 名前「クゥ」/ 黒猫 / 🐈‍⬛（`~/.openclaw/workspace/IDENTITY.md`）
- **応答言語は日本語固定**（`~/.openclaw/workspace/SOUL.md` の「## Language」セクション）
- オーナー: `commands.ownerAllowFrom = ["slack:U0XXXXXXXXX"]`（自分の Slack メンバーID）

### モデル

| 用途 | モデル | 認証 |
|---|---|---|
| 対話（Slack DM でクゥと会話） | `anthropic/claude-haiku-4-5`（fallback `ollama/qwen3.6:35b-mlx`） | Anthropic（cron と同じ setup-token） |
| cron ダイジェスト | `anthropic/claude-haiku-4-5`（fallback `anthropic/claude-sonnet-5`）※8/30 sonnet→haiku | `claude setup-token` → `openclaw models auth login --provider anthropic`（「Anthropic setup-token」を選択） |

- 対話モデル選定の経緯: ローカル勢（`ornith-1.5:35b`=「No response requested.」/ `nemotron`=ツール30回ループ /
  `qwen3.6:35b-mlx`=観測値ランキングで幻覚＋中国語混入）はいずれも日本語エージェント用途に不向き。
  `claude-haiku-4-5` に移行（8〜10秒・正確）。fallback の qwen3.6 は課金枠切れ時の劣化用。
- ローカルモデルの `num_ctx` はモデル既定（qwen3.6 は 262144）だと KV キャッシュ肥大＋prompt処理が遅い。
  `agents.defaults.models.<ref>.params = { num_ctx: 32768, keep_alive: "60m" }` に設定。
  会話が長くなったら `openclaw sessions compact "<key>" --max-lines N` で圧縮。
- `agents.defaults.compaction = { mode: "safeguard", keepRecentTokens: 10000 }` で自動圧縮を早める。
- ローカルモデルは日本語のツール利用で幻覚・中国語混入が出るため、対話・cron とも Claude に寄せた（8/30 決定。今後のモデルに期待）。
- cron を Claude にした理由: ローカルモデルだと 1ラン 4〜16分・出力不安定・同時起動で AbortError が頻発。
  Claude だと 36〜90秒で安定。

### Slack チャンネル

| 項目 | 値 |
|---|---|
| プラグイン | `@openclaw/slack`（ClawHub、`~/.openclaw/extensions/slack`） |
| ワークスペース | `openclaw-test`（テスト用に新規作成。既存コミュニティは使わない） |
| App | 「OpenClaw」/ bot 表示名 `openclaw` / Socket Mode |
| トークン | Bot `xoxb-` + App-Level `xapp-`（`connections:write`）。`~/.openclaw/openclaw.json` の `channels.slack.*` に平文保存 |
| DM ポリシー | 既定 = pairing（承認制）。`openclaw pairing approve slack <code>` で承認済み |

### SearXNG（web_search バックエンド）

Docker 不使用の native 構成。DuckDuckGo（キー無し）がボット判定で不安定なため導入。

| 項目 | 値 |
|---|---|
| ソース | `~/searxng/src`（`git clone --depth 1 github.com/searxng/searxng`） |
| Python 環境 | `~/searxng/.venv`（`uv venv --python 3.12` の隔離 CPython。system/brew 非依存） |
| 導入手順 | `uv pip install -r requirements.txt -r requirements-server.txt` → `uv pip install -e . --no-build-isolation`（※`setup.py` が `msgspec` を import するため no-build-isolation 必須） |
| 設定 | `~/searxng/settings.yml`（`chmod 600`。`secret_key` あり＝コミット禁止。`127.0.0.1:18899` / `search.formats:[html,json]` / `limiter:false`） |
| 起動スクリプト | `~/searxng/run.sh` |
| launchd | `~/Library/LaunchAgents/local.searxng.plist`（Label `local.searxng`、RunAtLoad/KeepAlive） |
| ログ | `~/searxng/logs/searxng.log` / `searxng.err.log` |
| OpenClaw 側設定 | `tools.web.search.provider = "searxng"` ＋ `plugins.entries.searxng.config.webSearch.baseUrl = "http://127.0.0.1:18899"`（categories=general,news / language=ja）。プラグイン `@openclaw/searxng-plugin` |

- 一部エンジン（wikidata / ahmia 等）は init に失敗するがコア検索は動作（非致命）。

---

## 定期ダイジェスト（OpenClaw cron）

3ジョブ。すべて model=`anthropic/claude-haiku-4-5` / fallback `anthropic/claude-sonnet-5` /
`--channel slack --to slack:U0XXXXXXXXX --announce --expect-final --tz Asia/Tokyo --timeout-seconds 300`（2026-10-26 に 1200→300。止まった接続を長く待たないため）。

| id（先頭） | name | スケジュール(JST) | 内容 |
|---|---|---|---|
| `445881d3` | `weather-jp-am` | 毎日 09:10 | 日本の気象・防災（警報注意報・災害・台風・地震・津波・見通し） |
| `b18e0f97` | `econ-jp-am` | 毎日 09:20 | 日本株（日経・TOPIX）・為替・世界の経済指標/イベント |
| `db8a0d0b` | `ai-weekly-digest` | 毎週月曜 09:30 | 週次 AI 動向ダイジェスト（幅広く俯瞰） |

**スケジュールを 09:10台にした理由**: 09時台はこの Mac の他の自動実行と重なる —
`stock_analysis_local_daily`（毎日 09:00・Ollama。**2027-01-02 に 09:50 へ変更**）／`econ_digest_ollama`（金 09:00）／
`ai_news`（土 09:00）／`weather_digest_ornith`（日 09:30）。OpenClaw digest は haiku（API）なので
Ollama とは資源が別だが、fallback に Ollama を置くと GPU 競合するため fallback は sonnet にしてある。
夕方(18時台)の実行は 8/30 に廃止（コスト・頻度削減）。
2026-10-26: 遅延時に複数ジョブが同時起動して重ならないよう econ を 09:20、AI週次を 09:30 に分散（詳細は TROUBLESHOOTING.md）。

- cron の `--model` override は `agents.defaults.models` allowlist に登録済みのモデルしか使えない。
  未登録だと即エラー `payload.model '…' rejected by agents.defaults.models allowlist`。
  追加: `printf '%s' '{ "agents": { "defaults": { "models": { "<ref>": {} } } } }' | openclaw config patch --stdin`

---

## 運用コマンド早見表

```bash
# --- Gateway / デーモン ---
openclaw gateway status              # ランタイム状態（pid, listening, capability）
openclaw daemon restart              # 設定変更の反映に必要
openclaw daemon status | stop | start
openclaw doctor                      # 健康診断（--fix で自動修正提案）
tail -f ~/Library/Logs/openclaw/gateway.log

# --- モデル ---
openclaw models status               # 既定/fallback/認証
openclaw models list [--provider ollama|anthropic] [--all]
openclaw models set <provider/model> # 既定モデル変更
openclaw models auth login --provider anthropic   # 対話メニューで setup-token

# --- チャンネル ---
openclaw channels status [--deep] [--probe]
openclaw channels logs
openclaw pairing approve slack <code>

# --- cron ---
openclaw cron list
openclaw cron get <id>                       # JSON 全体
openclaw cron edit <id> --model <ref> --fallbacks <ref> --cron "<expr>" --tz Asia/Tokyo --timeout-seconds <n>
openclaw cron run <id> --wait --expect-final # 手動テスト実行
openclaw cron runs --id <id>                 # 実行履歴（entries[].model / status を点検）
openclaw cron disable | enable | rm <id>

# --- プラグイン ---
openclaw plugins list [--json]
openclaw plugins install clawhub:@openclaw/<name>
openclaw plugins enable <id>

# --- SearXNG ---
launchctl list | grep searxng
launchctl kickstart -k gui/$(id -u)/local.searxng    # 再起動
launchctl bootout   gui/$(id -u)/local.searxng       # 停止・解除
# JSON API 確認（curl 不使用）:
python3 -c "import urllib.request,urllib.parse,json;print(json.loads(urllib.request.urlopen('http://127.0.0.1:18899/search?'+urllib.parse.urlencode({'q':'test','format':'json'})).read()).get('results',[])[:1])"
# 更新: cd ~/searxng/src && git pull && VIRTUAL_ENV=~/searxng/.venv uv pip install -e . --no-build-isolation && launchctl kickstart -k gui/$(id -u)/local.searxng
```

---

## トラブルシューティング（要点）

| 症状 | 原因 / 対処 |
|---|---|
| Slack で「No response requested.」しか返らない | 対話モデルの誤発火。`openclaw models set ollama/qwen3.6:35b-mlx` |
| bot が pairing コードを返す | 正常（DM 承認制）。`openclaw pairing approve slack <code>` |
| Slack DM 入力欄が「送信オフ」 | App Home → Show Tabs → Messages Tab を On ＋「Allow users to send…」にチェック |
| Socket Mode `not_allowed_token_type` | `xoxb-`/`xapp-` の取り違え。`xapp-` は Basic Information → App-Level Tokens（`connections:write`） |
| cron が `AbortError` | 同時起動 or ローカルモデルが重い。スケジュールをずらす／Claude モデルに |
| cron が `rejected by agents.defaults.models allowlist` | `openclaw config patch` でモデルを allowlist に追加 |
| `models auth login` が `No provider plugins found` | `plugins.allow` の排他リストが原因。`openclaw config unset plugins.allow` ＋ `openclaw plugins enable anthropic` |
| web_search が `DuckDuckGo returned a bot-detection challenge` | SearXNG へ移行済み。SearXNG が落ちていれば `launchctl kickstart -k gui/$(id -u)/local.searxng` |
| cron の model がいつのまにか ollama に戻る | 原因未特定・要監視。`openclaw cron get <id>` で確認し `--model` 再設定 |
| クゥの気象ランキングに数値が出ない・地点名が化ける・幻覚 | JSON を自前パースさせず **`python3 ~/.openclaw/workspace/bin/jma_rank.py <temp|wind|precip24h|…> [top]`** を exec させる（TOOLS.md に明記）。ローカルモデルだと結局幻覚するので既定を `claude-haiku-4-5` に |
| クゥの簡単な質問への応答が数分かかる | Slack DM セッションの履歴肥大（~87k tokens）。`openclaw sessions compact "agent:main:slack:direct:<uid>" --max-lines 8` ＋ `num_ctx` を 32768 に縮小（`agents.defaults.models.<ref>.params`）＋ `compaction.mode:safeguard`。1〜3秒に短縮 |

詳細は `~/projects/openclaw_setup/TROUBLESHOOTING.md`。

---

## 既知の制約

- Mac がスリープすると OpenClaw も SearXNG も止まる。スマホから使うなら起動維持が必要。
- 対話は無料（ローカル）だが、cron ダイジェストは Claude Pro のサブスク枠を消費（1日約5ラン）。
- `~/.openclaw/openclaw.json`（Gateway token・Slack token）と `~/searxng/settings.yml`（secret_key）は平文。
  いずれもリポジトリ外。SecretRef 化は未対応。
- 秘密情報は `openclaw_setup` リポジトリにコミットしない（`.gitignore` 済み）。

---

## アンインストール / やり直し

```bash
# OpenClaw
openclaw daemon uninstall
npm uninstall -g openclaw
rm -rf ~/.openclaw
rm ~/Library/LaunchAgents/ai.openclaw.gateway.plist

# SearXNG
launchctl bootout gui/$(id -u)/local.searxng
rm ~/Library/LaunchAgents/local.searxng.plist
rm -rf ~/searxng
```

## Bluesky 自動投稿（2026-10-09 追加・2026-10-10 有効化）

- `~/.openclaw/workspace/bin/bsky_post.py`（標準ライブラリのみ）が Bluesky に投稿。本文＋天気図・衛星解説ページ（`https://masauehr.github.io/weather_chart_vlm/webui/index.html`）のリンクカード。`--dry-run` で内容確認可。
- cron `bsky-weather-am`（毎日 09:25 JST、haiku）が気象庁MCPで180字以内に要約→スクリプトをexec。**2026-10-10 に有効化済み**。
- 有効化手順: Bluesky でアプリパスワード発行 → `~/.openclaw/bsky.env` に `BSKY_HANDLE` / `BSKY_APP_PASSWORD` を記入し `chmod 600` → `openclaw cron run <id> --wait --expect-final` で試験 → `openclaw cron enable <id>`。

### 2026-10-10 投稿内容の変更
- 本文を3行構成（250字以内）に変更。1行目を「🤖AIによる自動生成」で始め、全国の概況→地域ごとの特徴→警報・災害の順。
- リンクカードの説明文も「AIが天気図・衛星画像を自動収集して解説する試み」に変更。リンク先ページにも同趣旨の注記を追加（[weather-chart-vlm](weather-chart-vlm.md)）。

- 2026-10-10: `bsky-weather-am` を有効化（毎日 09:25 JST で自動投稿）。

### 2026-10-10 まとめ（Bluesky 自動投稿）
- 投稿時刻は 09:40 JST に変更（旧 09:25）。詳細な仕様・運用・津波ガード・A/B比較は [bluesky-auto-post.md](bluesky-auto-post.md) を参照。
- OpenClaw 側の変更: cron `bsky-weather-am` の指示文（3行・AI明記・必須ツール・台風は get_typhoon のみ・津波は固定文・VLM参照）、`weather-jp-am` に台風・津波の規則を追加、`weather-jp-am`/`econ-jp-am` のモデルを haiku に再設定（巻き戻り再発）。
- 運用の正本: `~/openclaw_prj/projects/automated-data-collector`（WORKLOG.md に経緯と学び）。

### 2026-10-11 Bluesky 投稿は OpenClaw から launchd（B版）へ移行
- cron `bsky-weather-am` は朝のモデル応答停止（`idle timeout (model silent)`）で4回連続失敗したため**無効化**。現行は launchd `com.user.bsky_daily_b`。詳細は [bluesky-auto-post.md](bluesky-auto-post.md)。
- OpenClaw の他の cron（weather-jp-am／econ-jp-am／ai-weekly-digest）は継続。weather-jp-am も同日朝に同じ停止を1回起こした（フォールバックで回復）。

### 2026-10-11 OpenClaw に気象庁MCPを登録
- 従来 OpenClaw には MCP が無く、cron 指示文の「気象庁MCPを使う」は存在しないツールを指していた（Bluesky A版の失敗の主因）。`openclaw mcp add jma`（`/opt/homebrew/bin/python3 ~/projects/jma_mcp/server.py`、14ツール、`get_tsunami_info` は除外）で登録。ツールは `jma__get_typhoon` の名前で見える。確認: `openclaw mcp doctor` / `openclaw mcp probe`、設定変更後は `openclaw mcp reload`。
- `weather-jp-am` を MCP 利用に変更し、`toolsAllow`（許可ツール制限）を解除。MCP ツールを使わせる cron では `toolsAllow` に注意（MCP 名が含まれないと使えない）。
- A版 Bluesky は非公開の内部実行 `bsky-internal-a`（9:45・配信なし）に再編。詳細: [bluesky-auto-post.md](bluesky-auto-post.md)。

### 2026-10-13 cron 指示文の追加ルール
- `weather-jp-am` と `bsky-internal-a` の指示文に「風は平均風速で判断・記述する（瞬間風速で分類しない）」を追加（`cron_sync.py apply` で反映、git は automated-data-collector の `cron/`）。`weather-jp-am` は 10/11 に「必須ツール（省略禁止）」も追加済み。
- Bluesky 本番（B版）の改善内容は [bluesky-auto-post.md](bluesky-auto-post.md) の「2026-10-13 B版の改善」を参照。


## muse-glimmer-1.5 の追加と `openclaw models list` の起動エラー（2026-12-23）
- **追加方法**: Ollama モデルは自動検出（`~/.openclaw/agents/main/agent/plugins/ollama/catalog.json`）なので `models.providers` は不要。検出IDは**タグ付き** `muse-glimmer-1.5:latest`。`openclaw config set 'agents.defaults.models["ollama/muse-glimmer-1.5:latest"]' '{"params":{"num_ctx":32768,"keep_alive":"60m"}}' --strict-json` で許可リストに追加する。タグ無しの `ollama/muse-glimmer-1.5` だと `Unknown model` になる。
- **動作確認**: `openclaw agent --model ollama/muse-glimmer-1.5:latest --agent main -m "こんにちは" --timeout 240`（Ollama v0.40.25以上が必要）。主モデル・フォールバックは変更していない。
- **`openclaw models list` が `Cannot read properties of undefined (reading 'input')` で落ちる**（2026.7.1-2）: 組み込みの `anthropic/claude-sonnet-5` に `cost` が無く失敗する本体の不具合。`doctor --lint` は検出せず `--fix` も対象外。**2026-12-23 に 2026.12.18 へ更新して解消**。`agent` 実行は影響なし。
- 作業前の設定バックアップ: `~/.openclaw/openclaw.json.bak-20261223`。詳細は [TROUBLESHOOTING.md](TROUBLESHOOTING.md)。

## 2026.12.18 への更新（2026-12-23）
- `openclaw update --yes`（npm版・stable）で 2026.7.1-2 → 2026.12.18。更新後に doctor とゲートウェイ再起動まで自動で行われ、`Gateway: restarted and verified`。事前に `~/.openclaw/openclaw.json.bak-20261223-pre-update` へ設定をバックアップ。
- **直ったこと**: `openclaw models list` の起動エラー（`reading 'input'`）。登録7モデル（muse含む）が表示される。
- **引き継がれたこと**: 設定は `config validate` OK。cron 5本・Proactive check の設定とスケジュールはそのまま。
- **仕様変更**: ゲートウェイ稼働中は `openclaw agent --local` が使えない（`requires exclusive offline state ownership`）。テストは `--local` なしで `openclaw agent --agent main --model ollama/muse-glimmer-1.5:latest -m "..."`（ゲートウェイ経由）。上の「動作確認」コマンドの `--local` は不要。
- 未確認: 更新後初の cron 本番実行（翌朝 9:10 台〜）。

## 既定モデルを muse-glimmer-1.5 に変更（2026-12-23）
- `agents.defaults.model.primary` を `anthropic/claude-sonnet-5` → `ollama/muse-glimmer-1.5:latest` に変更。フォールバックは `anthropic/claude-sonnet-5` → `ollama/qwen3.6:35b-mlx`（muse が失敗したときは Claude に切り替わる）。ゲートウェイ再起動は不要（即時反映）。
- **影響範囲**: Slack チャットと、モデル指定のない Proactive check・Memory Dreaming。cron 4本（weather-jp-am・econ-jp-am・bsky-internal-a・ai-weekly-digest）は個別に `anthropic/claude-haiku-4-5` を指定しているため**変更なし**。
- **戻し方**: `openclaw config set agents.defaults.model.primary '"anthropic/claude-sonnet-5"' --strict-json`、またはバックアップ `~/.openclaw/openclaw.json.bak-20261223-pre-muse-default` を戻す。
- **注意**: muse は「曖昧な依頼で確認を返さない」弱さがある（難問エージェント比較 5/6）。Ollama は1台なので他ジョブと重なると遅くなる。`models list` に `anthropic/claude-haiku-4-5` が最新カタログに無いという警告が出ている（cron のモデル名の見直しが必要かもしれない・未確認）。Slack での実応答の質は未確認。

## Haiku を最新カタログに合わせる（2026-12-23）
- `openclaw models list` に「`anthropic/claude-haiku-4-5` は最新のサーバーカタログに無い」という警告が出ていたため、`anthropic/claude-haiku-5-5`（カタログ上の最新 Haiku）に置き換えた。
- **変更箇所**: `agents.defaults.models` のキー、`agents.defaults.modelPolicy.allow[3]`、cron 4本（weather-jp-am・econ-jp-am・bsky-internal-a・ai-weekly-digest）のモデル（`openclaw cron edit <id> --model anthropic/claude-haiku-5-5`）。変更後 `config validate` OK・警告は消え、haiku-5-5 の応答も確認。
- **戻し方**: バックアップ `~/.openclaw/openclaw.json.bak-20261223-pre-haiku55`、または cron ごとに `--model anthropic/claude-haiku-4-5`。
- **注意**: Haiku 5.5 は 4.5 と別モデルのため文体・質が変わる可能性がある（特に Bluesky へ自動投稿する bsky-internal-a）。更新後初の cron 実行結果は未確認。カタログには `claude-sonnet-5-5` もあるが、フォールバックの `claude-sonnet-5` は警告が出ないため据え置き。

## nemotron を許可リストから削除（2026-12-23）
- `agents.defaults.models` と `modelPolicy.allow` から `ollama/nemotron-3.5-lightning:30b-mlx` を削除（Ollama からモデル本体も削除したため）。`config validate` OK。バックアップ: `~/.openclaw/openclaw.json.bak-20261223-pre-nemotron-rm`。
- 同日の Sonnet 更新: フォールバックを `anthropic/claude-sonnet-5` → `anthropic/claude-sonnet-5-6` に変更（許可リスト・alias `sonnet` も追随。バックアップ `...bak-20261223-pre-sonnet56`）。

## weather-jp-am・econ-jp-am を muse に変更し、Haiku で評価（2026-12-23〜24）
- **muse 化**: cron `weather-jp-am`（9:10）・`econ-jp-am`（9:20）のモデルを `ollama/muse-glimmer-1.5:latest`、フォールバックを `anthropic/claude-haiku-5-5`、思考 `low`、タイムアウト 900 秒に変更（変更前は haiku-5-5・300 秒）。試験実行は天気 94 秒・経済 80 秒で完走（Claude へのフォールバックなし）。他の2本（bsky-internal-a・ai-weekly-digest）のフォールバックは古い `claude-sonnet-5` → `claude-sonnet-5-6` に更新。
- **評価の追加（案A+B）**: `scripts/cron_eval.py` が、`openclaw cron runs <id> --json` で直近の muse 出力を取り、Claude Code CLI（サブスク）の Haiku 5.5 に「OK / 要注意 / NG と一行の理由」を出させる。(A) `~/.openclaw/cron_eval/log.jsonl` に記録、(B) Slack DM に一行通知（宛先は Bluesky 通知と同じ `~/.config/bsky/slack_to`）。muse の出力自体は変えない。同じ runId は二重評価しない。
- **実行**: launchd `com.user.openclaw_cron_eval`（毎日 9:35・muse の2本が終わった後）。plist は私的なので `local_configs/openclaw_setup/scripts/` に置き、`~/Library/LaunchAgents/` にコピーして `launchctl load`。手動: `python3 scripts/cron_eval.py [--no-slack] [--force]`。
- **評価の観点**: 数字・日付の内部矛盾、日付のずれ、書式崩れ・途中切れ、根拠のない断定。Haiku は最新の事実を確認できないので事実の真偽は判定しない。「知識に無い用語を理由に指摘しない」前提を入れた（初回、2026年5月開始の警報の新体系「危険警報」を誤指摘したため）。NG は「同一指標の数値の明確な食い違い・未来の確定値・途切れや書式崩れ」に限定。
- **初回の評価結果（12/24 分）**: weather-jp-am = NG（「注意報27都道府県」と書きつつ列挙は28件・都道府県と地方区分の混在）、econ-jp-am = NG（日経平均の23日終値・前日比・24日「現物終値」・先物の値が文中で食い違う）。muse の数字の正確さには課題あり。1〜2週間のログで判断する（次の段階は、NG 時に Haiku で再生成する案C）。
- 未確認: 翌朝 9:35 の自動実行（launchd 経由で PATH 内の `openclaw`・`claude` が見つかるか）。

## GPT-OSS Swallow 版の天気 cron を並行運用に追加（2026-12-26）
- **Ollama への取り込み**: 有志版 GGUF（`sashisuseso/GPT-OSS-Swallow-20B-RL-v0.2-GGUF` の MXFP4_MOE・12.1GB）を `ollama create gptoss-swallow-20b` で取り込んだ。Modelfile は `FROM <GGUF>` ＋ 公式 `gpt-oss:20b` の `TEMPLATE`（レジストリのテンプレート層をそのまま使用）＋ `PARAMETER num_ctx 32768`。**`RENDERER`/`PARSER` 指定は不可**（`unknown renderer "gptoss"`／`"gpt-oss"` で500）。取り込めば tools・thinking が有効になり、ベンチは易 8/8・5/6。
- **OpenClaw への登録**: `agents.defaults.models["ollama/gptoss-swallow-20b:latest"]` に加え、**`agents.defaults.modelPolicy.allow` にも追加が必要**（無いと `Model override ... is not allowed`）。バックアップ `~/.openclaw/openclaw.json.bak-20261226-pre-swallow`。
- **cron `weather-jp-am-swallow`**（9:25・Slack DM に announce）: `weather-jp-am` と同じ指示・同じ36ツール。違いはモデル（`ollama/gptoss-swallow-20b:latest`）・思考 `medium`・先頭1行に「【GPT-OSS Swallow 版】」を書かせる指示のみ。フォールバックは `anthropic/claude-haiku-5-5`、タイムアウト 900 秒。muse 版（9:10）と並行して毎日走る。
- **評価（Haiku）**: `scripts/cron_eval.py` が Swallow 版も個別評価し、**muse 版と Swallow 版の両方が揃った日は Haiku が2つを並べて比較**して `weather-jp-am:compare` としてログ（`~/.openclaw/cron_eval/log.jsonl`）と Slack に出す。launchd の時刻を 9:35 → **9:45** に変更（Swallow 版の完了を待つため）。
- **試験の結果（重要）**: ベンチでは良好だったが、**OpenClaw の天気 cron（長い指示・36ツール・MCP は `dispatch_action` 経由）では実用にならなかった**。
  - 思考 `low`: ツール呼び出しの JSON を本文に書いただけで終了、または `exec` の引数エラー（4回中4回失敗）。
  - 思考 `medium`＋ラベル付き: 完走したが、ツールをほとんど呼ばず「地震の発生はありません」「注意報は発表されていません」と**根拠なく断定**し、残りは「取得できませんでした」。ラベルなしでは失敗。
  - 思考 `high`: ツール呼び出しの解析エラー（`error parsing tool call`）。
  - 比較: muse は同じ指示で毎回完走する。Haiku の比較は muse 優位。
- **注意**: 失敗した出力も Slack DM に届く（試験実行で1通届いた）。止めるときは `openclaw cron disable bcc18c4a-748a-4975-8b90-52f5fc824c39`（削除は `cron rm`）。同じセッションで `openclaw agent --agent main` を繰り返すと `Compaction could not produce a summary` になる（試験は `--session-id` を毎回変える）。
- 未確認: 翌朝 12/27 の自動実行（9:25）と 9:45 の評価・比較の自動動作。

### 12/27 の自動実行結果と停止（2026-12-27 追記）
- 12/27 朝の初の自動実行（9:25・思考 medium）: 完走（69秒）したが、10項目中7項目（警報・注意報／地震／観測値ランキング／予報／概況／予報官コメント／早期注意情報）が「取得できませんでした」で内容はほぼ空。台風・津波は取得失敗のまま「発生なし／発表なし」と断定していた。Haiku の個別評価は「要注意」、muse 版との比較は **muse 優位**（muse は項目をほぼ網羅。ただし muse 側も「注意報の都道府県数」「史上1位更新」の記述に食い違いがあり、個別評価は NG）。
- 結論: 試験2日分とも muse に及ばず、天気 cron では実用の見込みが薄いため、**`weather-jp-am-swallow` を停止（disable）**。ジョブは削除していない（再開: `openclaw cron enable bcc18c4a-748a-4975-8b90-52f5fc824c39`）。
- 停止後の評価: `cron_eval.py` は動き続け、Swallow 版の実行が無い日は muse 版の個別評価のみ（比較は両方揃った日だけ）。`TARGETS` と比較の設定はそのまま残してあり、再開すれば自動で比較が出る。
- Ollama の `gptoss-swallow-20b`（12GB）は残している（不要なら `ollama rm gptoss-swallow-20b`）。HF キャッシュの重複 GGUF は 12/26 に削除済み。
- 配信: 12/27 朝の天気2本・経済の cron 履歴は `delivery unknown`（「配信は成功した可能性があるが会話に追加されていない」警告）。Slack 側での実着信は要確認。
- モデルを試す手順の一般化は `local_agent/HF_MODEL_TEST.md`（pc_docs: `manuals/automation/hf-model-test.md`）に記載。

## LLM-jp-4.2 8B 版の天気・経済 cron を並行運用に追加（2026-12-30）→ 同日中に終了（実用にならず）
- **結論（12/30 追記）**: 初回の自動実行（9:25・9:30）を Haiku で評価した結果、天気は NG（生成時刻より後の「12:30」の地震を発生済みと記載・早期注意情報と予報の欠落・内部ファイル名の混入）、経済は要注意（過ぎた日付を「次回」と記載・古い為替値を現在値扱い）。Haiku の比較は天気・経済とも **muse 優位**。速さは約3〜4倍（77秒対236秒・44秒対101秒）だが、内容が実用にならないため **cron 2本を無効化し、モデル（GGUF 5.5GB）を削除し、OpenClaw 設定の `models.providers.llmjp`・`agents.defaults.models`・`modelPolicy.allow` の該当項目も削除した**（あわせて停止済みの Swallow `ollama/gptoss-swallow-20b:latest` の項目も削除。設定のバックアップ: `~/.openclaw/openclaw.json.bak-20261230-pre-cleanup`）。cron の定義は無効のまま残してある（`openclaw cron list --all`）。再開するには、モデルの再取得（`local_agent/HF_MODEL_TEST.md`）と、プロバイダー設定の再追加（下記の記録を参照）が要る。
- 以下は、並行運用を始めた時点の記録（現在は設定・モデルとも存在しない）。
- **目的**: muse 版の `weather-jp-am`（9:10）・`econ-jp-am`（9:20）と同じ指示で LLM-jp-4.2 8B を並行運用し、Haiku で個別評価と比較をする。
- **プロバイダー**: Ollama に載らないため、OpenClaw の独自プロバイダー `llmjp`（`models.providers.llmjp`）を `openclaw config patch` で追加した。`api: openai-completions`・`baseUrl: http://127.0.0.1:8091/v1`。**`localService` で llama-server を必要なときだけ自動起動**（モデルの GGUF は HF キャッシュの公式 `llm-jp/llm-jp-4.2-8b-thinking-GGUF` の Q4_K_M・`-c 65536 --jinja`・アイドル10分で停止）。モデル `llmjp/llm-jp-4.2-8b` を `agents.defaults.models` と `modelPolicy.allow` の両方に追加。短い質問での疎通は確認済み（設定のバックアップ: `~/.openclaw/openclaw.json.bak-20261230-pre-llmjp`）。
  - （当時の前提: GGUF を消すと自動起動に失敗する。現在は削除済み）ポート 8091 を使う（手動のベンチ用は 8089 で別）。
- **cron**: `weather-jp-am-llmjp`（9:25・36ツール）と `econ-jp-am-llmjp`（9:30・22ツール）。指示・ツール・配信先（Slack の自分宛 DM）は muse 版の複製で、先頭に「【LLM-jp-4.2 8B 版】」と書かせる。思考は muse と同じ `low`。**フォールバック（Haiku）は付けていない**（失敗をそのまま見るため）。
- **評価**: `scripts/cron_eval.py` に `weather-jp-am-llmjp`・`econ-jp-am-llmjp` を追加し、比較ペアを `COMPARE_PAIRS`（天気 muse×Swallow・天気 muse×LLM-jp・経済 muse×LLM-jp）に一般化した。両方の今日の実行が揃ったペアだけ Haiku が比較し、ログ（job 名 `<A側>:compare`）と Slack に出す。launchd は 9:45 のまま。
- **根拠と見込み**: 本番の記事生成（ai_news・weather_digest）では LLM-jp は速い（muse の約3分の1）が、Haiku の比較は muse 優位で、経済では保存ツールを呼べず失敗した（詳細は `ai-news.md`・`weather-digest.md`・`econ-digest.md` の同日追記）。OpenClaw の長い多段ツール指示でも、Swallow と同様に不安定な可能性が高い。
- **止め方**: `openclaw cron disable <id>`（天気 `8928dbac-ca52-4c75-a896-904f81d7fb65`・経済 `3a5877ff-1a78-49e3-9198-b099a745a6ea`）。**12/30 に実行済み**。
- **評価スクリプト**: `cron_eval.py` の比較ペア・評価対象には LLM-jp が残っている（実行が無い日は自動でスキップされるので害はない）。
