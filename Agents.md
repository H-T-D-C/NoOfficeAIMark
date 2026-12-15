# Agents.md — 開発・運用メモ（`dev` ブランチ専用）

本ファイルは開発者および AI エージェント向けの作業メモです。**`dev` ブランチのみで保持**し、`main` ブランチには含めません。

---

## 1. ブランチ運用ルール

- **通常開発・テスト**: すべての実装・テスト・スキル管理は **`dev` ブランチ** で完結させる。
- **`main` ブランチの構成方針**:
  - `main` には **動作に必要な最低限のスクリプトとエンドユーザー向けドキュメントのみ** を配置する。
  - `main` に含めるもの: `src/`, `docs/`, `README.md`, `PLAN.md`, `LICENSE`, `pyproject.toml`, `start.bat`, `.gitattributes`, `.gitignore`
  - **`dev` のみで保持し `main` には含めないもの**:
    - `Agents.md`（本ファイル）
    - `.agents/`（エージェント用スキル群）
    - `tests/`（自動テスト・フィクスチャ生成器）
- **`dev` → `main` 反映手順（一区切りついたとき）**:
  - `main` を `dev` へ逆マージしてはならない（`tests/` や `.agents/` が消えるため）。
  - `dev` から `main` へ反映する際は、以下のように開発専用ファイルを除外した状態で `main` へ取り込む:

```bash
git checkout main
# dev からランタイム・ドキュメントのみを同期してマージ履歴を残す場合
git merge --no-commit --no-ff dev || true
git rm -rf --ignore-unmatch .agents tests Agents.md
git checkout dev -- src docs README.md PLAN.md LICENSE pyproject.toml start.bat .gitattributes .gitignore
git commit -m "release: sync phase X from dev (runtime and docs only)"
git push origin main
git checkout dev
```

---

## 2. 開発環境・テスト・品質チェック

```bash
# 仮想環境作成 & 開発依存インストール
uv venv
source .venv/bin/activate
uv pip install -e ".[dev]"

# 全テスト実行
pytest

# リンター & フォーマット確認
ruff check src tests
ruff format --check src tests
```

---

## 3. アーキテクチャ & 技術的落とし穴メモ

1. **高レベルライブラリで開き直さない**:
   - `python-docx` / `openpyxl` / `python-pptx` で読み込んで保存すると非対応パーツ破損やライブラリ固有メタデータの再混入が起きるため、必ず `src/noofficeaimark/opc/package.py`（`OpcPackage`）経由の外科的 ZIP + XML 編集を行う。
2. **`openpyxl` の局所名前空間問題**:
   - `openpyxl` は `xmlns:dc` を `<dc:creator>` 要素に局所宣言することがある。`handlers/doc_props.py` の `_rebuild_core_root_with_canonical_ns()` でルート要素へ名前空間を正規化してから編集すること。
3. **OPC 参照整合性の維持**:
   - パート削除は必ず `OpcPackage.remove_part()` を使い、`[Content_Types].xml` の `<Override>`、全 `*.rels` の `<Relationship>`、および付属 `.rels` を同期削除する。書き出し前に `validate_opc_integrity()` でダングリング参照ゼロを保証する。
4. **実測で判明したライブラリ固有フォレンジック ID**:
   - `python-docx`: `word/settings.xml` に `w:rsidRoot="00B47730"`、`w14:docId="24062061"`
   - `openpyxl` / `XlsxWriter`: `xl/workbook.xml` に `calcPr/@calcId="124519"`（`fullCalcOnLoad="1"` は維持したまま `calcId` 属性のみ除去）
   - PowerPoint `p14`/`a16` 名前空間: `http://schemas.microsoft.com/office/powerpoint/2010/main` / `http://schemas.microsoft.com/office/drawing/2014/main`
5. **画像の完全無劣化ストリップ**:
   - `handlers/media.py` では Pillow 再エンコードを禁止し、PNG チャンク / JPEG セグメント（`SOS` 以降は生コピー・`APP2` ICC プロファイルは維持）/ WebP RIFF チャンク（`VP8X` フラグ＆サイズ再計算）をバイナリ直接除去する。
6. **べき等性 & `--preserve-custom-xml-ns` 整合性**:
   - 2 回目の `clean` 実行で `actions == []`・バイト一致を維持する。
   - `clean` で保護指定した `preserve_custom_xml_namespaces` は自動 `verify` にも必ず引き渡す。
7. **スコープ外（自動削除禁止）**:
   - 本文・スライド・発表者ノート内の可視キャプション（`"AI-generated image"` 等）は自動削除せず `Severity.ADVISORY`（`removable=False`）として報告する。
   - 暗号化（OLE2 `EncryptedPackage`）・デジタル署名済み（`_xmlsignatures/`）は破壊防止のためデフォルトで安全スキップ。

---

## 4. Phase 4（ローカル Web UI）開発メモ

- **デザインスキル必読**: Phase 4 のフロントエンド設計・実装に着手する前に、必ず `.agents/skills/gemini-frontend-design/SKILL.md` を読み込み、その全チェックリストを遵守すること。
  - ユーティリティツールとしてマーケティング調のヒーローバナーは置かず、開いた直後に操作できるライブワークスペース（ドラッグ＆ドロップ領域＋検査／クリーニング操作）で構成する。
  - ベージュ＋テラコッタやダークスレート＋ネオン紫のテンプレ配色を避け、文書の透明性・検証ツールにふさわしい意図的なカラーシステムを設計する。
  - 最大 2 フォントファミリー・本文最大 3 段階サイズ（密集テーブル時のみ 4 段階）・`tabular-nums`・sentence case・13px 未満禁止。
  - 装飾的な eyebrow・非インタラクティブなバッジ／チップ・入れ子カード・ボタンの壁を避け、プロファイル／オプション選択には segmented toggle・スイッチ・チェックボックスを使用する。
  - 完了前にデスクトップ表示および `390x844` モバイル表示を実際にレンダリング確認する。
- **バックエンド方針**: `FastAPI` + `uvicorn` で `127.0.0.1` ローカルバインドし、既存の `noofficeaimark.pipeline`（`inspect_bytes` / `clean_bytes` / `verify_bytes`）を直接呼び出す（外部通信なし）。
