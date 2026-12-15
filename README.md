# NoOfficeAIMark

AI（ChatGPT / Claude / Gemini / Copilot 等）やプログラム用ライブラリ（`python-docx`, `openpyxl`, `python-pptx`, `PptxGenJS`, `docx` 等）によって生成された Office ファイル（`.docx`, `.xlsx`, `.pptx`）に残存するメタデータ・生成痕跡を**検出（Inspect）・削除（Clean）・検証（Verify）**するローカル実行ツールです。

詳細な調査結果と開発計画は [PLAN.md](./PLAN.md) を参照してください。

## 現在の実装状況（Phase 1）
- ✅ **Layer 1〜5 網羅スキャナー & `inspect` CLI**（`.docx`, `.xlsx`, `.pptx` 対応）
  - Layer 1: `docProps/`（`core.xml`, `app.xml`, `custom.xml`, `thumbnail`）
  - Layer 2: `META-INF/content_credential.c2pa`（C2PA Content Credentials）、`customXml/`
  - Layer 3: テーマ名（`"ChatGPT"` 等）、XML コメント、画像 Alt Text、コメント・変更履歴著者、編集 ID（`rsid`/`calcId`）、可視キャプション警告
  - Layer 4: 埋め込み画像（PNG / JPEG / WebP / SVG の EXIF・XMP・IPTC・C2PA チャンク）、埋め込み Office ファイル（`*/embeddings/*`）の再帰スキャン
  - Layer 5: ZIP コンテナヘッダ（Unix フラグ・Extra Fields・固定タイムスタンプ・ZIP コメント）
  - セキュリティ検証: XXE 対策、ZIP Bomb / Zip Slip 対策、暗号化・デジタル署名済みファイル検知
- 🚧 Phase 2: `clean` / `verify` CLI 実装予定
- 🚧 Phase 4: ローカル Web UI 実装予定

## セットアップ

```bash
uv venv
source .venv/bin/activate
uv pip install -e ".[dev]"
```

## 使い方（Phase 1: `inspect`）

```bash
# 単一ファイルを検査（コンソール表出力）
noofficeaimark inspect sample.docx

# ディレクトリを再帰検査して JSON で出力
noofficeaimark inspect ./docs --recursive --format json
```

## テスト実行

```bash
pytest
```
