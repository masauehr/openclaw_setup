# OpenClaw トラブルシューティング

作成: 2026-08-29
遭遇した問題と対処をここに追記する（新しいものを上に）。

---

## 想定される詰まりどころ（事前メモ）

### Node のバージョンが要件未満 / 複数入っている

- `which -a node` で Homebrew 版と nvm 版のどちらが使われているか確認。
- nvm 側が古い場合: `nvm install --lts && nvm alias default lts/*`
- Homebrew 版更新: `brew upgrade node`
- OpenClaw が要求: 22.22.3+ / 24.15+ / 25.9+

### npm の postinstall スクリプトがブロックされる

- 新しい npm は依存パッケージの install スクリプトを既定で実行しない。
- `npm install -g openclaw@latest --allow-scripts=openclaw` を使う（npm 11.16+ / 12+）。
- npm 自体が古い（このMacは 11.12.1）: `npm install -g npm@latest` で更新。

### `curl … | bash` を実行したくない

- スクリプトをファイルに落として中身を確認してから実行（INSTALL.md 方法A の注記参照）。

### `openclaw: command not found`（インストール後）

- グローバル bin が PATH に入っているか: `npm bin -g` / `npm prefix -g`。
- Homebrew node なら通常 `/opt/homebrew/bin` に symlink される。`hash -r` でシェルのキャッシュ更新。

### ポート 18789 が使えない

- `lsof -i :18789` で占有プロセス確認。
- 設定でポート変更（`~/.openclaw/openclaw.json`、キー名は公式 configuration 参照）。

### Gateway が起動しない / status が unhealthy

- `openclaw gateway status` の出力全文を控える。
- ログ（`~/.openclaw/logs/` 想定）を確認。
- モデルプロバイダの APIキー未設定・無効の可能性 → `openclaw onboard` をやり直す。

### モデル呼び出しが失敗する

- Anthropic API キー（`~/.anthropic_env`）は**残高不足で使用不可**。API を選ばない。
- ローカル Ollama を使う場合は `ollama ps` でサーバー稼働を確認。

### デーモンが再起動後に上がらない（macOS launchd）

- `launchctl list | grep -i openclaw` でロード状態確認。
- plist を `launchctl bootout` → `launchctl bootstrap` し直す。
- ネットワーク未確立で失敗するなら起動遅延を入れる（他プロジェクトの launchd 対策と同様）。

---

## 実際に遭遇した問題

### 2026-08-29 — onboard の `--auth-choice anthropic-cli` が「Claude CLI auth が必要」で失敗

- 症状: `openclaw onboard --auth-choice anthropic-cli` が
  `requires Claude CLI auth on this host. Run claude auth login first` で終了。
- 原因: macOS の Claude Code は認証をキーチェーン保管し `~/.claude/.credentials.json` を作らない。
  openclaw はそのファイルを見るため未認証と判定する。`claude auth status` は loggedIn:true。
- 対処: 今回は `--auth-choice skip` で onboard を通し、モデルは後から Ollama を手動設定。
  Anthropic を使う場合は `claude setup-token` で `sk-ant-oat01-…` を発行し
  `openclaw models auth login --provider anthropic --method setup-token`。
- 補足: `--auth-choice claude-cli` は非推奨エイリアス（→ `anthropic-cli`）。

### 2026-08-29 — `--auth-choice ollama` が既定モデル gemma4 を無条件ダウンロード

- 症状: onboard が `Downloading gemma4...` で数分停止（partial 9.6GB まで進行）。
- 原因: quickstart の Ollama フローは既存ローカルモデルを見ず、ハードコードの `gemma4` を pull する。
- 対処: onboard を中断（`kill`）→ `~/.ollama/models/blobs/*<digest>*-partial*` を削除
  → `--auth-choice skip` で onboard → `openclaw models set ollama/<既存モデル>`。

### 2026-08-29 — Slack Socket Mode が `not_allowed_token_type` で接続失敗

- 症状: gateway ログに
  `socket-mode: Failed to retrieve a new WSS URL (error: not_allowed_token_type)` と
  `slack auth.test failed at boot (auth.test returned no user_id)` が繰り返し。bot が無反応。
- 原因: `openclaw channels add` に渡した bot/app トークンの取り違え or app-level token が
  `xapp-`（`connections:write`）でなかった。
- 対処: OAuth & Permissions の `xoxb-` と Basic Information → App-Level Tokens の `xapp-`
  （`connections:write` 付き）を取り直し、`openclaw channels add --channel slack --bot-token … --app-token …`
  で再登録 → `openclaw daemon restart`。ログに `slack socket mode connected` が出れば OK。
- 補足: `openclaw config get channels.slack.botToken` は値を `__OPENCLAW_REDACTED__` にするので、
  先頭確認は `grep -oE '"(botToken|appToken)": *"[A-Za-z]+-' ~/.openclaw/openclaw.json`。

### 2026-08-29 — bot が「access not configured / pairing code」を返す

- 症状: DM で話しかけると本文の代わりにペアリングコードと承認コマンドを返す。
- 原因: **正常動作**。DM アクセスポリシー既定 = pairing（承認制）。
- 対処: host で `openclaw pairing approve slack <code>`。あわせて
  `openclaw config set commands.ownerAllowFrom '["slack:U0XXXXXXXXX"]'` → `openclaw daemon restart`。

### 2026-08-29 — Slack App の DM 入力欄が「このアプリへのメッセージ送信はオフ」

- 原因: App の Messages Tab 未有効化。
- 対処: api.slack.com → App → Features → App Home → Show Tabs で **Messages Tab = On**、
  「Allow users to send Slash commands and messages from the messages tab」にチェック。
  もしくはチャンネルに `/invite @openclaw` して `@openclaw …` で使う。

### 2026-08-29 — エージェントに指示したのに定期処理が動いていない

- 症状: Slack でオーナーが「ダイジェストを定期実行して」と指示、クゥは「設定します」と返答。
  だが `openclaw cron list` が 0 件。
- 原因: ローカルモデル `ornith-1.5:35b` が宣言だけして cron ツールを実行しない
  （小型ローカルモデルにありがちな narrate-without-executing）。
- 対処: `openclaw cron add` で人間が直接登録。恒久対策は capable なモデル（Anthropic 等）に切替。
- 確認: `openclaw cron list` / `openclaw cron runs --id <id>` / `openclaw cron run <id> --wait --expect-final`。

### 2026-08-29 — cron ダイジェストで Web 検索が使えない（`web_search 無効`）

- 症状: cron 実行結果に「web_search: 無効（プロバイダー未設定）」。静的 fetch だけで内容が薄い。
- 原因: `openclaw onboard --skip-search` で検索プロバイダ未設定。
- 対処: 同梱の `duckduckgo` プラグイン（キー不要）を有効化。
  `openclaw config set plugins.allow '["slack","duckduckgo"]'`（allow を設定済みなので列挙が必要）
  → `openclaw plugins enable duckduckgo` → `openclaw daemon restart`。
  単体 `openclaw agent … -m "…web検索して…"` で結果が返れば有効。
- 補足: `plugins.allow` を一度でも設定すると allowlist が排他になり、stock プラグインも明記が要る。

### 2026-08-29 — cron エージェントジョブが 10 分でタイムアウト（status: error）

- 症状: `openclaw cron run <id> --wait --wait-timeout 10m` が `status: error` / `durationMs: 600067`。
- 原因: ローカルモデル + Web 検索多用で 1 ラン 10 分超。ジョブ既定 timeout 600s を超過。
- 対処: `openclaw cron edit <id> --timeout-seconds 1200`。根本的には高速なモデルへ。

### 2026-08-29 — cron ジョブ2本が同時刻起動で `AbortError: agent run aborted`

- 症状: `0 9,18 * * *` の weather / econ が同じ分に起動し、両方 `AbortError`（各6分前後で中断）。
- 原因: 1台の Ollama で 22GB モデルを2本同時推論しようとして詰まる。
- 対処: スケジュールをずらす（`openclaw cron edit <id> --cron "5 9,18 * * *" --tz Asia/Tokyo`）。
  根本的にはクラウドモデル（Anthropic）へ切替。

### 2026-08-29 — `openclaw models auth login` が `No provider plugins found`

- 症状: `openclaw models auth login --provider anthropic` が
  `Error: No provider plugins found. Install one via 'openclaw plugins install'.`
- 原因: 過去に `openclaw config set plugins.allow '["slack","duckduckgo"]'` で作った**排他 allowlist**が、
  stock の `@openclaw/anthropic-provider` まで無効化していた。
- 対処: `openclaw config unset plugins.allow`（排他リスト自体をやめる）＋ `openclaw plugins enable anthropic`
  → `openclaw daemon restart`。
- 補足: `--method setup-token` は無効名。`openclaw models auth login --provider anthropic` を**引数なし**で
  実行し、対話メニューで「Anthropic setup-token」を選ぶ。

### 2026-08-29 — cron が即エラー `payload.model '…' rejected by agents.defaults.models allowlist`

- 症状: `openclaw cron edit <id> --model anthropic/claude-sonnet-5` 後、実行が1秒で error。
- 原因: cron の `--model` override は `agents.defaults.models`（設定内のモデル allowlist）に
  載っているモデルしか使えない。onboard 後は Ollama 2つだけが登録されていた。
- 対処:
  ```
  printf '%s' '{ "agents": { "defaults": { "models": { "anthropic/claude-sonnet-5": {}, "anthropic/claude-haiku-4-5": {} } } } }' \
    | openclaw config patch --stdin
  openclaw daemon restart
  ```

### 2026-08-30 — cron の web_search が「no web search provider is selected」

- 症状: cron 実行の diagnostics に
  `web_search tool requested in toolsAllow but no web search provider is selected`。
  digest は出るが web_search 由来の鮮度が落ちる。
- 原因: `duckduckgo` プラグインが `loaded` でも、`tools.web.search.provider` の**明示選択**が別途必要。
  キー無しプロバイダは「available API keys からの自動検出」に引っかからない。
- 対処:
  ```
  printf '%s' '{ "tools": { "web": { "search": { "enabled": true, "provider": "duckduckgo" } } } }' | openclaw config patch --stdin
  openclaw daemon restart
  ```
  確認: `openclaw config get tools.web.search` → `{enabled:true, provider:"duckduckgo"}`

### 2026-08-30 — cron ジョブの model override がいつの間にか既定(ollama)へ巻き戻る

- 症状: `--model anthropic/claude-sonnet-5` を設定した weather ジョブが、翌朝の定時実行で
  `ollama/ornith-1.5:35b` で走っていた（同時に設定した econ/AI は保持）。
- 原因: 未特定。daemon restart 単体では再現せず。要監視。
- 対処/確認:
  ```
  openclaw cron get <id> | grep -A2 '"payload"'      # payload.model を確認
  openclaw cron edit <id> --model anthropic/claude-sonnet-5 --fallbacks anthropic/claude-haiku-4-5
  ```
  定時実行のたびに `openclaw cron runs --id <id>` の `entries[].model` を点検するのが安全。

### 2026-08-30 — Slack でクゥに質問すると「No response requested.」しか返らない

- 症状: DM で普通に質問しても本文が「No response requested.」だけ。前ターンで `stop=aborted` も。
- 原因: 対話既定の `ollama/ornith-1.5:35b` が、返信不要の定型句を出力したり中断する
  （小型ローカルモデルがエージェント・プロトコル＝「話すべきでないとき黙る」等を誤発火）。
- 対処: 既定モデルを替える。テストの結果 `ollama/qwen3.6:35b-mlx` が最良
  （`nemotron-3.5-lightning:30b-mlx` はツールを30回ループして空応答になった）。
  `openclaw models set ollama/qwen3.6:35b-mlx` → `openclaw daemon restart`。

### 2026-08-30 — web_search が「DuckDuckGo returned a bot-detection challenge.」

- 症状: `web_search` ツールが毎回
  `{"status":"error","tool":"web_search","error":"DuckDuckGo returned a bot-detection challenge."}`。
  エージェントが検索を諦めて `web_fetch`/`exec` を乱発しループ or 空応答。
- 原因: DuckDuckGo 側のボット判定。短時間に多数の自動検索を投げると発火（テスト連打が引き金）。
  キー無し DDG は負荷で不安定で、恒久運用には向かない。
- 対処（恒久策・いずれか）:
  - 検索 API キー: Brave Search API（新規は実質有料化）/ Tavily（無料枠 1,000/月）等を入れて
    `tools.web.search.provider` をそれに変更
  - **自己ホスト SearXNG**（採用。CONFIG.md「Web 検索」節）。キー不要・上限なし
  - ダイジェストのプロンプトを「検索」→「固定 URL（JMA/アメダス/Yahoo）を web_fetch」に書き換え
  - `jma-mcp` を認証設定（気象は検索不要になる）
- 一時対処: 数時間〜1日で DDG 判定は解除されることが多い（恒久策にならない）。
- **2026-08-30 対応済み**: SearXNG を `127.0.0.1:18899` に立て `provider=searxng` に変更。
  econ ダイジェストが 16 分 error → 40 秒 ok に改善。

### 2026-08-30 — クゥの「降水量ランキング」に数値(mm)が出ない／地点名が化ける

- 症状: Slack で降水量ランキングを頼むと「大量の雨」「（佐貫）」等の空欄・幻覚、地点名に中国語漢字混入。
  「jma-mcp 経由」と称するが実際は未接続。
- 原因: (1) JMA の「最新の気象データ」ランキングページは **JS 描画で生 HTML に数値が無い** のにスクレイプ、
  (2) `jma-mcp-render` MCP は未認証なのに使ったことにする、(3) 取れないので幻覚で埋める。
- 対処: ランキングは **アメダス map JSON を自前集計** する。
  `latest_time.txt` → `amedas/data/map/{YYYYMMDDHHMMSS}.json`（`precipitation1h/3h/24h` 等）→
  `amedas/const/amedastable.json` の `kjName` で地点名 → 降順ソート。
  `~/.openclaw/workspace/TOOLS.md` に「JMA データ取得のルール」として明記済み（HTMLスクレイプ禁止・偽MCP禁止）。
- 検証: 2026-08-30 17:50 の24h降水量 → 勝山 328.0mm / 美山 302.5mm / 春江 282.0mm（福井の大雨）を正しく取得。

### 2026-08-30 — Slack でクゥへの簡単な質問に数分かかる／タイムアウトする

- 症状: 「今日は何日？」レベルの質問に 3 分以上（タイムアウト）。
- 原因: Slack DM セッション（`agent:main:slack:direct:…`）の履歴が **~87,000 トークン**に肥大
  （2日分のテスト＋気象/経済ダイジェストの配信テキストが蓄積）。毎ターン全履歴をローカルモデルで
  再プロンプト処理 → prompt processing だけで 50 秒超。さらに ollama がモデル既定の
  `num_ctx=262144` で読み込み、KV キャッシュが巨大。keep_alive 5 分で毎回コールドロード。
- 対処:
  1. セッション圧縮: `openclaw sessions compact "agent:main:slack:direct:<uid>" --max-lines 8`
     （旧トランスクリプトは `.jsonl.bak.<ts>` に退避。269KB → 6KB に）
  2. `openclaw config patch` で
     `agents.defaults.models."ollama/qwen3.6:35b-mlx".params = { num_ctx: 32768, keep_alive: "60m" }`
     （fallback の qwen3.8 も同様）
  3. `agents.defaults.compaction = { mode: "safeguard", keepRecentTokens: 10000 }`（自動圧縮を早める）
  4. `openclaw sessions cleanup`（不要なテストセッションを整理）
- 結果: 簡単な質問が **1〜3 秒**に短縮。
- 再発防止: num_ctx を絞ったことで自動圧縮が早く効く。ダイジェストの配信先を DM から別チャンネルに
  分ければセッション汚染をさらに減らせる（未対応）。

### 2026-10-26 — cron ダイジェストが 10 分前後で abort（AbortError: agent run aborted）

- 症状: weather-jp-am / econ-jp-am / ai-weekly-digest が 09:12〜09:35 に error。実行が 10 分以上続いたあと
  `AbortError: agent run aborted`。前日 10/25 朝も `LLM idle timeout (60s)` で全モデル失敗（同日中に再実行で成功）。
- 原因: `api.anthropic.com` へのリクエスト後、応答ストリームが無進捗のまま停止
  （`stalled session ... activeWorkKind=model_call lastProgress=model_call:stream_progress`）。
  モデル呼び出しに `timeoutMs=undefined`、ジョブ timeout も 1200 秒と長く、止まった接続を待ち続け、最後に
  stuck session 検知が強制 abort。ゲートウェイは 10/5 から 20 日以上起動したままで、スリープ復帰後などに
  接続が滞留した可能性が高い（確定ではない）。認証は正常（bsky-internal-a は同時間帯に成功、手動実行も成功）。
- 対処:
  1. 3 ジョブを手動再実行（`openclaw cron run <id>`）→ いずれも 20〜46 秒で ok・Slack 配信済み。
  2. `openclaw gateway restart` で古いプロセスを入れ替え。
  3. 3 ジョブに `openclaw cron edit <id> --timeout-seconds 300`（失敗時は cron の error backoff で自動再試行）。
  4. 実行時刻を分散: econ 09:13→09:20、ai-weekly 月曜 09:16→09:30（weather 09:10・bsky 09:45 は据え置き）。
- 再発防止: 上記 3・4。失敗は従来どおり Slack に投稿されるため failure-alert の追加は不要。
  効果確認は 10/27 09:10 の実行から。再発したらログ `/tmp/openclaw/openclaw-YYYY-MM-DD.log` の
  `stalled session` / `model-fetch` を確認。

### （テンプレ）YYYY-MM-DD — 症状の1行要約

- 症状:
- 原因:
- 対処:
- 再発防止:

## muse-glimmer-1.5 の追加と `openclaw models list` の起動エラー（2026-12-23）
- **追加方法**: Ollama モデルは自動検出（`~/.openclaw/agents/main/agent/plugins/ollama/catalog.json`）なので `models.providers` は不要。検出IDは**タグ付き** `muse-glimmer-1.5:latest`。`openclaw config set 'agents.defaults.models["ollama/muse-glimmer-1.5:latest"]' '{"params":{"num_ctx":32768,"keep_alive":"60m"}}' --strict-json` で許可リストに追加する。タグ無しの `ollama/muse-glimmer-1.5` だと `Unknown model` になる。
- **動作確認**: `openclaw agent --model ollama/muse-glimmer-1.5:latest --agent main -m "こんにちは" --timeout 240`（Ollama v0.40.25以上が必要）。
- **`openclaw models list` が `Cannot read properties of undefined (reading 'input')` で落ちる**（2026.7.1-2）: 組み込みの `anthropic/claude-sonnet-5` に `cost` が無く `applyAnthropicSonnet5Cost` が失敗する本体の不具合。`openclaw doctor --lint` は検出せず、`--fix` も対象外（未使用スキルの無効化のみ）。**2026-12-23 に 2026.12.18 へ更新して解消**。`agent` 実行は影響なし。
- 作業前の設定バックアップ: `~/.openclaw/openclaw.json.bak-20261223`。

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
