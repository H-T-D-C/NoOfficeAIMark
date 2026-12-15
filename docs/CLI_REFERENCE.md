# NoOfficeAIMark CLI リファレンス & 実践例文集

`noofficeaimark` コマンドの完全な構文、オプション仕様、プロファイル挙動、終了コード、およびユースケース別の実践例をまとめています。

---

## 目次

1. [基本構文と共通オプション](#1-基本構文と共通オプション)
2. [対象ファイルと自動スキップ規則](#2-対象ファイルと自動スキップ規則)
3. [`inspect` — メタデータ検査（非破壊）](#3-inspect--メタデータ検査非破壊)
4. [`clean` — メタデータ削除・正規化](#4-clean--メタデータ削除正規化)
5. [`verify` — クリーン状態の合否検証](#5-verify--クリーン状態の合否検証)
6. [3 つのプロファイル詳細比較](#6-3-つのプロファイル詳細比較)
7. [ユースケース別・実践コマンド集](#7-ユースケース別実践コマンド集)
8. [終了コード一覧](#8-終了コード一覧)
9. [JSON 出力スキーマ例](#9-json-出力スキーマ例)
10. [対象レイヤーとスコープ外の境界](#10-対象レイヤーとスコープ外の境界)

---

## 1. 基本構文と共通オプション

```bash
noofficeaimark [GLOBAL_OPTIONS] <COMMAND> [ARGS] [OPTIONS]
```

### グローバルオプション

| オプション | 短縮形 | 説明 |
| :--- | :--- | :--- |
| `--version` | `-V` | バージョン情報を表示して終了 |
| `--help` | | ヘルプを表示して終了 |

### サブコマンド一覧

| コマンド | 概要 | ファイル変更 |
| :--- | :--- | :---: |
| `inspect` | Layer 1〜5 のメタデータ・生成痕跡をスキャンして一覧表示 | なし（読取専用） |
| `clean` | 指定プロファイル・オプションに従い外科的に削除／正規化 | あり（`--dry-run` 除く） |
| `verify` | 指定プロファイル基準で残存痕跡が 0 件かを合否判定 | なし（読取専用） |
| `web` | ドラッグ＆ドロップ対応のローカル Web UI サーバーを起動 | ブラウザ上で処理・保存 |

---

## 2. 対象ファイルと自動スキップ規則

- **対応フォーマット**: `.docx`（Word）、`.xlsx`（Excel）、`.pptx`（PowerPoint）
- **ディレクトリ指定時の自動フィルタ**:
  - 対応拡張子（`.docx`, `.xlsx`, `.pptx`）のみを自動収集（大文字・小文字を区別しない）
  - Office の一時ロックファイル（`~$` で始まるファイル）は自動除外
- **安全スキップされるファイル（エラー終了せず警告付きでスキップ）**:
  - **パスワード暗号化済み OOXML**（OLE2 `EncryptedPackage`）→ `skipped_encrypted`
  - **デジタル署名済み OOXML**（`_xmlsignatures/` を含むファイル）→ `skipped_signed`（`inspect` / `verify` は `--allow-signed` 指定時のみ検査可）
  - **旧バイナリ形式（`.doc`, `.xls`, `.ppt`）や非 ZIP ファイル** → `skipped_unsupported`
- **セキュリティ拒否（終了コード `2`）**:
  - XXE（`<!DOCTYPE` / `<!ENTITY` 宣言）、Zip Slip（`..` や絶対パス）、ZIP Bomb（展開サイズ上限・異常圧縮比）を検知した場合は処理を即時中断します。

---

## 3. `inspect` — メタデータ検査（非破壊）

対象ファイルまたはディレクトリ内の Office ファイルを読み取り専用で解析し、Layer 1〜5 に存在するすべてのメタデータと AI／ツール生成シグネチャ、および可視キャプション警告（`ADVISORY`）を出力します。

### 構文

```bash
noofficeaimark inspect <TARGET> [OPTIONS]
```

### 引数・オプション

| 引数 / オプション | 短縮形 | 型 / 選択肢 | デフォルト | 説明 |
| :--- | :--- | :--- | :--- | :--- |
| `TARGET` | — | `PATH`（必須） | — | 検査対象の Office ファイルまたはディレクトリ |
| `--recursive` | `-r` | フラグ | `False` | ディレクトリ配下を再帰的に探索する |
| `--format` | `-f` | `table` \| `json` | `table` | 出力形式（コンソール表 または JSON） |
| `--ai-only` | — | フラグ | `False` | AI／ツール生成シグネチャと `ADVISORY` のみに絞って表示（`table` 形式時） |
| `--allow-signed` | — | フラグ | `False` | デジタル署名済みファイルもスキップせず検査する |
| `--fail-on-traces` | — | フラグ | `False` | 削除可能な AI／ツール生成痕跡が 1 件以上見つかった場合に終了コード `1` を返す |

### 基本例

```bash
# 単一ファイルを全項目検査
noofficeaimark inspect proposal.docx

# AI・生成ツール由来の痕跡と可視キャプション警告だけに絞って表示
noofficeaimark inspect deck.pptx --ai-only

# ディレクトリ配下を再帰検査し、JSON で出力
noofficeaimark inspect ./deliverables -r -f json

# CI や提出前チェックとして、痕跡があれば終了コード 1 で失敗させる
noofficeaimark inspect ./deliverables -r --fail-on-traces
```

---

## 4. `clean` — メタデータ削除・正規化

OOXML（ZIP + XML）および埋め込み画像バイナリ（PNG / JPEG / WebP / SVG）・埋め込み Office ファイル（`*/embeddings/*`）を外科的に編集し、本文・レイアウト・数式・グラフを保持したままメタデータと生成痕跡を除去します。

書き出しはすべて **一時ファイル経由の原子的置換（Atomic Write）** で行われ、デフォルトで処理直後に自動再検証（`--verify`）を実行します。

### 構文

```bash
noofficeaimark clean <TARGET> [OPTIONS]
```

### 引数・オプション一覧

#### 入出力・安全制御

| 引数 / オプション | 短縮形 | 型 / 選択肢 | デフォルト | 説明 |
| :--- | :--- | :--- | :--- | :--- |
| `TARGET` | — | `PATH`（必須） | — | 対象ファイルまたはディレクトリ |
| `--output` | `-o` | `PATH` | `<元名>_clean.<拡張子>` | 出力先ファイル（単一ファイル時）または出力先ディレクトリ（バッチ時）。`--in-place` と併用不可 |
| `--in-place` | `-i` | フラグ | `False` | 元ファイルを直接上書き置換する（変更 0 件の場合は元ファイルを更新しない） |
| `--backup` | `-b` | フラグ | `False` | 既存ファイルを上書きする前に `<ファイル名>.bak` を作成する |
| `--dry-run` | — | フラグ | `False` | ファイルを一切書き込まず、削除予定のアクションと検証結果のみ表示する |
| `--recursive` | `-r` | フラグ | `False` | ディレクトリ配下を再帰的に処理する（`-o` 指定時はサブディレクトリ構造を維持） |
| `--verify` / `--no-verify` | — | フラグ | `--verify` | クリーニング直後に自動で再スキャンし、残存 0 件を検証する |
| `--format` | `-f` | `table` \| `json` | `table` | 結果レポートの出力形式 |

#### プロファイルと正規化オプション

| オプション | 短縮形 | 型 / 選択肢 | デフォルト | 説明 |
| :--- | :--- | :--- | :--- | :--- |
| `--profile` | `-p` | `ai-traces` \| `strict` \| `normalize` | `ai-traces` | クリーニング強度プロファイル |
| `--author` | — | `STR` | `None` | `docProps/core.xml` の `dc:creator` 設定値（`--profile normalize` 時） |
| `--last-modified-by` | — | `STR` | `None` | `cp:lastModifiedBy` 設定値（未指定かつ `--author` 指定時は `--author` を適用） |
| `--created` | — | `STR` (W3CDTF) | `None` | `dcterms:created` の置換日時（例: `2026-12-01T09:00:00Z`） |
| `--modified` | — | `STR` (W3CDTF) | `None` | `dcterms:modified` の置換日時（例: `2026-12-02T14:30:00Z`） |
| `--app` | — | `STR` | `None` | `docProps/app.xml` の `<Application>` 設定値（例: `Microsoft Office Word`） |

#### 高度なクリーンオプション（Phase 3）

| オプション | 型 | デフォルト | 説明 |
| :--- | :--- | :--- | :--- |
| `--strip-comments` | フラグ | `False` | Word / Excel / PowerPoint のコメントパーツ・作成者リスト・Word 本文内のコメント範囲マーカーを完全削除 |
| `--accept-revisions` | フラグ | `False` | Word の変更履歴をすべて承諾（`<w:ins>`/`<w:moveTo>` は本文へ昇格、`<w:del>`/`<w:moveFrom>`・書式変更履歴 `*PrChange` は削除） |
| `--strip-forensic-ids` | フラグ | `False` | 編集セッション ID を一括除去（Word `w:rsid*`・`<w:rsids>`・`w14:docId`/`paraId`/`textId`、Excel `calcPr/@calcId`・`xr*:uid`、PowerPoint `p14:creationId`/`modId`） |
| `--strip-all-custom-xml` | フラグ | `False` | 標準 Office 名前空間（Bibliography 等）を含む全 `customXml/` パーツを強制削除（`--preserve-custom-xml-ns` 指定分は除く） |
| `--preserve-custom-xml-ns` | `STR`（複数指定可） | `[]` | `customXml/` で削除せず保護する名前空間プレフィックスを指定 |

---

## 5. `verify` — クリーン状態の合否検証

対象ファイルが指定プロファイル基準で「削除可能な残存痕跡 0 件」を満たしているかを検証します。CI パイプラインや Git フックでのゲート用途に適しています。

### 構文

```bash
noofficeaimark verify <TARGET> [OPTIONS]
```

### 引数・オプション

| 引数 / オプション | 短縮形 | 型 / 選択肢 | デフォルト | 説明 |
| :--- | :--- | :--- | :--- | :--- |
| `TARGET` | — | `PATH`（必須） | — | 検証対象の Office ファイルまたはディレクトリ |
| `--profile` | `-p` | `ai-traces` \| `strict` | `ai-traces` | 合否判定の基準プロファイル |
| `--recursive` | `-r` | フラグ | `False` | ディレクトリ配下を再帰検証 |
| `--allow-signed` | — | フラグ | `False` | デジタル署名済みファイルも検証対象に含める |
| `--format` | `-f` | `table` \| `json` | `table` | 出力形式 |

---

## 5.5 `web` — ローカル Web UI の起動

ブラウザからドラッグ＆ドロップで複数ファイルの検査・削除・再検証・単体／ZIP ダウンロードを行える完全ローカルサーバーを起動します（デフォルトは `127.0.0.1` にバインドし、外部通信は一切行いません）。

```bash
noofficeaimark web [OPTIONS]
```

| オプション | 型 | デフォルト | 説明 |
| :--- | :--- | :--- | :--- |
| `--host` | `STR` | `127.0.0.1` | リッスンするホストアドレス（ローカル専用運用のため `127.0.0.1` 推奨） |
| `--port` | `INT` | `8765` | リッスンするポート番号 |
| `--open` / `--no-open` | フラグ | `--no-open` | サーバー起動後に既定のブラウザで自動的に Web UI を開く |

```bash
# デフォルト (http://127.0.0.1:8765) で起動し、ブラウザを自動で開く
noofficeaimark web --open

# ポートを変更して起動
noofficeaimark web --port 9000 --open

# Windows の場合は start.bat のダブルクリック（または start.bat 9000）で初回セットアップ込み起動が可能
```

---

## 6. 3 つのプロファイル詳細比較

| 対象領域 | `ai-traces`（デフォルト） | `strict`（最大サニタイズ） | `normalize`（自然化） |
| :--- | :--- | :--- | :--- |
| **`docProps/core.xml`** | ツール名・固定日時（2013年等）・作成＝更新秒一致のみ削除。正当なタイトルや人名は維持 | 全プロパティ子要素をクリア | `ai-traces` 除去後、`--author` / `--created` / `--modified` 等を設定 |
| **`docProps/app.xml`** | ツール名を含む `Application`（＋対の `AppVersion`）・`Company` 等を削除 | メタデータ系要素をすべて削除（ページ数・シート名構成は維持） | `ai-traces` 除去後、`--app` を設定 |
| **`docProps/custom.xml`** | AI／ツール一致プロパティのみ削除（空になればパート削除） | パートごと完全削除 | `ai-traces` と同じ |
| **`docProps/thumbnail.*`** | サムネイル内の AI 画像メタデータのみ無劣化除去 | サムネイル自体を削除 | `ai-traces` と同じ |
| **C2PA (`META-INF/*.c2pa`)** | 完全削除 | 完全削除 | 完全削除 |
| **`customXml/*`** | AI／ツールシグネチャを含むパートのみ削除 | 標準 Office 名前空間以外を削除（`--preserve-custom-xml-ns` は保護） | `ai-traces` と同じ |
| **テーマ名・XML コメント・プロンプト Alt Text** | すべて正規化／削除 | すべて正規化／削除 | すべて正規化／削除 |
| **コメント・変更履歴著者** | ツール名（`Claude` 等）のみ `Author` へ匿名化 | すべての著者名を `Author` へ匿名化（※`--strip-comments` で削除可） | `ai-traces` と同じ |
| **既知テンプレート ID** | `w:rsidRoot=00B47730`, `w14:docId=24062061`, `calcId=124519` を削除 | 同左（`--strip-forensic-ids` で全 ID 除去可） | 同左 |
| **埋め込み画像 (`*/media/*`)** | C2PA（`caBX`/`APP11`/`C2PA`）と AI キーワード含むチャンクのみ無劣化除去 | EXIF / XMP / IPTC / C2PA / テキストチャンクをすべて無劣化除去（ICC 色プロファイルは維持） | `ai-traces` と同じ |
| **埋め込み Office (`*/embeddings/*`)** | 同じプロファイル・オプションで再帰クリーニング | 同左 | 同左 |
| **ZIP コンテナヘッダ** | Unix フラグ・Extra Fields・テンプレート固定日時・ZIP コメントを正規化 | 上記に加え全エントリ日時を統一日時へ正規化 | `ai-traces` に加え `--modified`/`--created` に同期 |

---

## 7. ユースケース別・実践コマンド集

### 例 1: まずは中身を確認する（非破壊）

```bash
noofficeaimark inspect report.docx
```

### 例 2: 元ファイルを残して安全にクリーニング（デフォルト出力）

`report_clean.docx` が同じフォルダに作成され、自動で再検証されます。

```bash
noofficeaimark clean report.docx
```

### 例 3: 出力ファイル名を明示してクリーニング

```bash
noofficeaimark clean draft.pptx -o final_presentation.pptx
```

### 例 4: 書き込む前にドライランで変更予定を確認

```bash
noofficeaimark clean report.docx --profile strict --strip-comments --dry-run
```

### 例 5: バックアップ（`.bak`）を取りつつ元ファイルを直接上書き

```bash
noofficeaimark clean report.docx --in-place --backup
```

### 例 6: 社外提出・公開前のフルサニタイズ（最強構成）

すべてのプロパティ・個人情報・画像 EXIF/C2PA・コメント・変更履歴・フォレンジック編集 ID を一掃します。

```bash
noofficeaimark clean proposal.docx -o proposal_public.docx \
  --profile strict \
  --strip-comments \
  --accept-revisions \
  --strip-forensic-ids
```

### 例 7: 社内規約に合わせた自然なメタデータへ整形（`normalize`）

```bash
noofficeaimark clean quarterly.xlsx -o quarterly_final.xlsx \
  --profile normalize \
  --author "Yamada Taro" \
  --last-modified-by "Yamada Taro" \
  --created "2026-12-10T09:00:00Z" \
  --modified "2026-12-14T17:30:00Z" \
  --app "Microsoft Excel"
```

### 例 8: フォルダ内の資料をサブディレクトリ構造ごと一括クリーニング

```bash
noofficeaimark clean ./raw_docs -o ./clean_docs --recursive --profile ai-traces
```

### 例 9: 社内ツールの独自 `customXml` だけを保護して `strict` 実行

```bash
noofficeaimark clean contract.docx -o contract_clean.docx \
  --profile strict \
  --preserve-custom-xml-ns "https://corp.example.com/dms" \
  --preserve-custom-xml-ns "https://corp.example.com/approval"
```

### 例 10: 標準 Bibliography を含め `customXml` を完全に空にする

```bash
noofficeaimark clean memo.docx -o memo_clean.docx --strip-all-custom-xml
```

### 例 11: 監査ログ用に JSON レポートを保存し `jq` で集計する

```bash
noofficeaimark inspect ./docs -r -f json > audit_before.json
jq '.summary' audit_before.json

noofficeaimark clean ./docs -o ./cleaned -r -f json > clean_report.json
jq '.files[] | {file: .source_path, actions: .summary.actions_count, verified: .summary.verified}' clean_report.json
```

### 例 12: CI / Git `pre-commit` フックでの自動チェック

```bash
# 提出用ディレクトリに AI/ツール生成痕跡が残っていれば終了コード 1 でブロック
noofficeaimark verify ./release_docs --recursive --profile ai-traces
```

---

## 8. 終了コード一覧

| 終了コード | `inspect` | `clean` | `verify` |
| :---: | :--- | :--- | :--- |
| **`0`** | 正常完了（`--fail-on-traces` 指定時は痕跡 0 件） | 正常完了かつ自動検証 PASS | すべての対象ファイルが PASS |
| **`1`** | `--fail-on-traces` 指定時に削除可能な AI／ツール痕跡を検出 | `--verify` で残存痕跡を検出 | 1 件以上のファイルが FAIL（またはスキップ） |
| **`2`** | ファイル読込失敗・セキュリティ違反（XXE/Zip Slip/ZIP Bomb）・引数不正 | 同左（`--in-place` と `--output` の同時指定など） | 同左 |

---

## 9. JSON 出力スキーマ例

### `inspect --format json`

```json
{
  "summary": {
    "files_scanned": 1,
    "files_ok": 1,
    "files_with_ai_traces": 1,
    "total_findings": 8,
    "total_ai_tool_signals": 6,
    "total_advisories": 0
  },
  "files": [
    {
      "path": "sample.docx",
      "office_type": "docx",
      "status": "ok",
      "message": null,
      "summary": {
        "total_findings": 8,
        "ai_tool_signals": 6,
        "removable": 8,
        "advisories": 0,
        "clean_ai_traces": false
      },
      "findings": [
        {
          "layer": "layer1_doc_props",
          "location": "docProps/core.xml",
          "field": "dc:creator",
          "value": "python-docx",
          "reason": "Known generator signature matched (python-docx)",
          "severity": "high",
          "ai_tool_signal": true,
          "removable": true,
          "nested_in": null
        }
      ]
    }
  ]
}
```

### `clean --format json`

```json
{
  "summary": {
    "files_processed": 1,
    "files_ok": 1,
    "files_modified": 1,
    "total_actions": 6,
    "total_advisories": 0,
    "all_verified": true
  },
  "files": [
    {
      "source_path": "sample.docx",
      "output_path": "sample_clean.docx",
      "office_type": "docx",
      "profile": "ai-traces",
      "status": "ok",
      "dry_run": false,
      "message": null,
      "backup_path": null,
      "summary": {
        "actions_count": 6,
        "advisories_count": 0,
        "modified": true,
        "verified": true,
        "remaining_traces": 0
      },
      "actions": [
        {
          "layer": "layer1_doc_props",
          "location": "docProps/core.xml",
          "field": "dc:creator",
          "action": "removed",
          "before": "python-docx",
          "after": "",
          "nested_in": null
        }
      ],
      "advisories": []
    }
  ]
}
```

---

## 10. 対象レイヤーとスコープ外の境界

### 自動削除の対象（Layer 1〜5）
- **Layer 1 (`docProps/`)**: `core.xml`, `app.xml`, `custom.xml`, `thumbnail.*`
- **Layer 2 (来歴・拡張)**: `META-INF/content_credential.c2pa`, `customXml/*`（ホワイトリスト対応）
- **Layer 3 (内部 XML)**: テーマ名（`"ChatGPT"` 等）、XML コメント、プロンプト様 Alt Text、コメント／変更履歴著者（または完全削除／承諾）、編集セッション ID（`w:rsid*`, `w14:docId`/`paraId`, `calcPr/@calcId`, `xr*:uid`, `p14:creationId`/`modId`）
- **Layer 4 (埋め込みメディア＆オブジェクト)**: PNG (`caBX`, `tEXt`, `iTXt`, `zTXt`, `eXIf`, `tIME`)、JPEG (`APP11` C2PA, `APP1` EXIF/XMP, `APP13` IPTC, `COM`)、WebP (`C2PA`, `JUMB`, `XMP `, `EXIF`)、SVG (`<metadata>`, XML コメント) の**無劣化除去**、および `*/embeddings/*.docx|xlsx|pptx` への**再帰処理**
- **Layer 5 (ZIP コンテナ)**: `create_system` (Unix→DOS)、Unix Extra Fields（UID/GID 等）、テンプレート固定タイムスタンプ、ZIP アーカイブコメント

### スコープ外（自動削除しないもの）
- **本文・スライド・発表者ノート上の可視テキスト**（例: `"AI-generated image"` キャプション）→ 誤削除防止のため `ADVISORY` として箇所を通知するのみ
- **画像ピクセル内の不可視電子透かし**（SynthID / Microsoft Responsible AI ピクセル透かし等）
- **LLM 出力テキストの統計的透かし・文体特徴**
