# NoOfficeAIMark

AI（ChatGPT / Claude / Gemini / Copilot 等）やプログラム用ライブラリ（`python-docx`, `openpyxl`, `XlsxWriter`, `python-pptx`, `PptxGenJS`, `docx` 等）で生成された Office ファイル（`.docx`, `.xlsx`, `.pptx`）に残存するメタデータ・生成痕跡を、**本文やレイアウトを一切壊さずに検出（Inspect）・外科的削除（Clean）・再検証（Verify）**する完全ローカル実行ツールです。

---

## 主な特徴

- **非破壊・外科的編集（Surgical OOXML Editing）**: 高レベルライブラリでの開き直しを避け、ZIP + XML レベルで対象メタデータのみを書き換え・除去します。表・数式・条件付き書式・グラフ・ヘッダー／フッター・書式をそのまま保持し、`[Content_Types].xml` と `*.rels` の参照整合性を自動維持します。
- **全 5 層の網羅的な検出・削除**:
  - **Layer 1 (`docProps/`)**: `core.xml`（`openpyxl` の局所名前空間問題にも対応）、`app.xml`、`custom.xml`、`thumbnail.*`
  - **Layer 2 (来歴・拡張)**: `META-INF/content_credential.c2pa`（C2PA 2.2〜2.5）、ホワイトリスト対応の `customXml/`
  - **Layer 3 (内部 XML)**: テーマ名（`"ChatGPT"` 等）、XML コメント、プロンプト様 Alt Text、コメント／変更履歴の匿名化・完全削除・変更履歴承諾、フォレンジック ID（`w:rsid*`, `w14:docId`, `calcPr/@calcId="124519"`, `xr:uid`, `p14:creationId`/`modId`）
  - **Layer 4 (埋め込みメディア＆オブジェクト)**: PNG / JPEG / WebP / SVG の EXIF・XMP・IPTC・C2PA チャンクを**再圧縮なし・画質完全無劣化**で除去（ICC プロファイル維持）。PowerPoint グラフ内の埋め込み `.xlsx` 等も**再帰的にクリーニング**
  - **Layer 5 (ZIP コンテナ)**: Unix `create_system` フラグ、UID/GID Extra Fields、固定テンプレート日時、ZIP アーカイブコメントの正規化
- **セキュリティ & 安全性重視**: XXE 対策、ZIP Bomb / Zip Slip 対策、暗号化／デジタル署名済みファイルの安全スキップ、一時ファイル経由の原子的書き出し（Atomic Write）、および本文中の可視 AI キャプション（`"AI-generated image"` 等）は誤削除せず `ADVISORY` として通知します。

---

## 実装状況

- ✅ **Phase 1**: Layer 1〜5 網羅スキャナー & `inspect` CLI
- ✅ **Phase 2**: 外科的 OOXML クリーニング・無劣化画像/C2PA 除去・埋め込み再帰処理・`clean` / `verify` CLI
- ✅ **Phase 3**: コメント完全削除・Word 変更履歴承諾・全フォレンジック ID 除去・`customXml` ホワイトリスト制御・複雑ドキュメント非破壊回帰テスト
- ✅ **Phase 4**: ローカル Web UI（ドラッグ＆ドロップ一括検査・削除・再検証・単体／ZIP ダウンロード）

---

## クイックスタート

### 1. Windows で簡単に起動する（推奨）

リポジトリの直下にある **`start.bat`** をダブルクリックするだけで、初回セットアップ（`.venv` 作成・依存インストール）からローカル Web UI の起動・ブラウザ自動オープンまで完結します（Python 3.12+ または `uv` が必要）。

```bat
REM 通常起動 (http://127.0.0.1:8765)
start.bat

REM ポート番号を変更して起動する場合
start.bat 9000
```

### 2. 手動セットアップ（macOS / Linux / Windows CLI）

```bash
uv venv
source .venv/bin/activate
uv pip install -e .
```

### 3. ローカル Web UI をコマンドから起動する

```bash
noofficeaimark web --open
# ブラウザで http://127.0.0.1:8765 が自動で開きます（完全ローカル処理・外部送信なし）
```

### 4. CLI の基本コマンド

```bash
# 1) 検査（非破壊：どの層に何の痕跡があるか確認）
noofficeaimark inspect report.docx --ai-only

# 2) クリーニング（report_clean.docx を生成し、自動で残存 0 件を検証）
noofficeaimark clean report.docx

# 3) 社外提出前の最大サニタイズ（コメント削除・変更履歴承諾・フォレンジック ID 除去込み）
noofficeaimark clean report.docx -o report_public.docx \
  --profile strict \
  --strip-comments \
  --accept-revisions \
  --strip-forensic-ids

# 4) クリーン状態の合否検証（CI / フック向け：残存ありなら終了コード 1）
noofficeaimark verify report_public.docx --profile strict
```

---

## ドキュメント

- **[docs/CLI_REFERENCE.md](./docs/CLI_REFERENCE.md)** — 全コマンド構文・全オプション一覧・3 プロファイル詳細比較・ユースケース別 12 の実践例文・終了コード・JSON スキーマ
- **[PLAN.md](./PLAN.md)** — AI／プログラム生成 Office ファイルのメタデータ調査レポートおよび全体開発計画書

