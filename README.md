# NoOfficeAIMark

AI（ChatGPT / Claude / Gemini / Copilot 等）やプログラム用ライブラリ（`python-docx`, `openpyxl`, `python-pptx`, `PptxGenJS`, `docx` 等）によって生成された Office ファイル（`.docx`, `.xlsx`, `.pptx`）に残存するメタデータ・生成痕跡を**検出（Inspect）・外科的削除（Clean）・再検証（Verify）**するローカル実行ツールです。

詳細な調査結果と開発計画は [PLAN.md](./PLAN.md) を参照してください。

## 実装状況
- ✅ **Phase 1**: Layer 1〜5 網羅スキャナー & `inspect` CLI
- ✅ **Phase 2**: 外科的 OOXML クリーニング・無劣化画像/C2PA 除去・埋め込み再帰処理・`clean` / `verify` CLI
- ✅ **Phase 3**: コメント完全削除・Word 変更履歴承諾・全フォレンジック ID（`w:rsid*`/`calcId`/`xr:uid`/`p14:creationId`）除去・`customXml` ホワイトリスト制御・複雑ドキュメント非破壊回帰テスト
- 🚧 **Phase 4**: ローカル Web UI（ドラッグ＆ドロップ対応）

## セットアップ

```bash
uv venv
source .venv/bin/activate
uv pip install -e ".[dev]"
```

## 使い方

```bash
# 1. 検査（非破壊・Layer 1〜5 をスキャン）
noofficeaimark inspect sample.docx
noofficeaimark inspect ./docs --recursive --format json --ai-only

# 2. クリーニング（別ファイルへ出力 + 自動再検証）
noofficeaimark clean sample.docx -o sample_clean.docx

# 3. 強サニタイズ（strict）＋コメント削除・変更履歴承諾・全フォレンジック ID 除去
noofficeaimark clean sample.docx -o sample_strict.docx \
  --profile strict \
  --strip-comments \
  --accept-revisions \
  --strip-forensic-ids

# 4. 独自 customXml 名前空間を保護しつつバッチ処理（バックアップ付き上書き）
noofficeaimark clean ./docs --recursive --in-place --backup \
  --profile strict \
  --preserve-custom-xml-ns "https://corp.example.com/schema"

# 5. 正規化（normalize）プロファイルで指定作成者・日時を設定
noofficeaimark clean sample.docx --profile normalize \
  --author "Taro Yamada" \
  --created "2026-12-01T09:00:00Z" \
  --modified "2026-12-02T14:30:00Z" \
  --app "Microsoft Office Word"

# 6. クリーン状態の合否検証（CI/フック向け：痕跡残存時は終了コード 1）
noofficeaimark verify sample_clean.docx --profile ai-traces
```

## テスト実行

```bash
pytest
```
