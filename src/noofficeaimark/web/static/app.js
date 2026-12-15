/* NoOfficeAIMark Local Web UI Client */

(() => {
  "use strict";

  const PROFILE_DESCRIPTIONS = {
    "ai-traces":
      "AI や生成ライブラリ固有の痕跡のみを狙い撃ちで除去し、正当なタイトルや人名は保持します。",
    strict:
      "標準プロパティ・サムネイル・埋め込み画像の EXIF/C2PA・著者情報まで最大限にサニタイズします。",
    normalize:
      "AI やツール痕跡を除去したうえで、指定した作成者名・日時・アプリ名へ自然に整形します。",
  };

  const LAYER_LABELS = {
    layer1_doc_props: "Layer 1 (docProps)",
    layer2_provenance: "Layer 2 (来歴・拡張)",
    layer3_internal_xml: "Layer 3 (内部 XML)",
    layer4_embedded_media: "Layer 4 (埋め込み画像)",
    layer4_embedded_office: "Layer 4 (埋め込み Office)",
    layer5_zip_container: "Layer 5 (ZIP コンテナ)",
  };

  const state = {
    files: [],
    inspectData: null,
    cleanData: null,
    activeJobId: null,
    selectedFileIndex: 0,
    activeView: "inspect", // "inspect" | "clean"
    aiOnly: false,
  };

  // DOM references
  const topbar = document.getElementById("topbar");
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("fileInput");
  const fileListWrap = document.getElementById("fileListWrap");
  const fileList = document.getElementById("fileList");
  const clearAllBtn = document.getElementById("clearAllBtn");
  const profileRadios = document.querySelectorAll('input[name="profile"]');
  const profileDesc = document.getElementById("profileDesc");
  const normalizeFields = document.getElementById("normalizeFields");
  const cleanBtn = document.getElementById("cleanBtn");
  const statusMessage = document.getElementById("statusMessage");

  const emptyStage = document.getElementById("emptyStage");
  const resultsContent = document.getElementById("resultsContent");
  const summaryMetrics = document.getElementById("summaryMetrics");
  const summaryDownloads = document.getElementById("summaryDownloads");
  const fileTabs = document.getElementById("fileTabs");
  const tabInspect = document.getElementById("tabInspect");
  const tabClean = document.getElementById("tabClean");
  const aiOnlyWrap = document.getElementById("aiOnlyWrap");
  const filterAiOnly = document.getElementById("filterAiOnly");
  const singleDownloadLink = document.getElementById("singleDownloadLink");
  const advisoryBanner = document.getElementById("advisoryBanner");
  const tableHead = document.getElementById("tableHead");
  const tableBody = document.getElementById("tableBody");

  const THEME_STORAGE_KEY = "noofficeaimark.theme";
  const colorSchemeMedia = window.matchMedia
    ? window.matchMedia("(prefers-color-scheme: dark)")
    : null;
  const themeRadios = document.querySelectorAll('input[name="themePref"]');

  function resolveTheme(pref) {
    if (pref === "light" || pref === "dark") return pref;
    return colorSchemeMedia && colorSchemeMedia.matches ? "dark" : "light";
  }

  function applyTheme(pref, { persist = false } = {}) {
    const valid = pref === "light" || pref === "dark" || pref === "system" ? pref : "system";
    const resolved = resolveTheme(valid);
    document.documentElement.dataset.themePref = valid;
    document.documentElement.dataset.theme = resolved;

    themeRadios.forEach((radio) => {
      radio.checked = radio.value === valid;
    });

    if (persist) {
      try {
        localStorage.setItem(THEME_STORAGE_KEY, valid);
      } catch {
        // Ignore storage errors in restricted contexts
      }
    }
  }

  // Sync UI toggle with initial preference applied by head script
  applyTheme(document.documentElement.dataset.themePref || "system");

  themeRadios.forEach((radio) => {
    radio.addEventListener("change", () => {
      if (radio.checked) {
        applyTheme(radio.value, { persist: true });
      }
    });
  });

  if (colorSchemeMedia) {
    const handleOsThemeChange = () => {
      if ((document.documentElement.dataset.themePref || "system") === "system") {
        applyTheme("system");
      }
    };
    if (typeof colorSchemeMedia.addEventListener === "function") {
      colorSchemeMedia.addEventListener("change", handleOsThemeChange);
    } else if (typeof colorSchemeMedia.addListener === "function") {
      colorSchemeMedia.addListener(handleOsThemeChange);
    }
  }

  // Header scroll separation
  window.addEventListener(
    "scroll",
    () => {
      topbar.classList.toggle("is-scrolled", window.scrollY > 4);
    },
    { passive: true }
  );

  function formatBytes(bytes) {
    if (bytes == null) return "";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function getSelectedProfile() {
    const checked = document.querySelector('input[name="profile"]:checked');
    return checked ? checked.value : "ai-traces";
  }

  function setStatus(text, isError = false) {
    statusMessage.textContent = text;
    statusMessage.classList.toggle("is-error", isError);
  }

  async function releasePreviousJob() {
    if (!state.activeJobId) return;
    const jobId = state.activeJobId;
    state.activeJobId = null;
    try {
      await fetch(`/api/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" });
    } catch {
      // Best-effort cleanup
    }
  }

  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str == null ? "" : String(str);
    return div.innerHTML;
  }

  // Profile switch
  profileRadios.forEach((radio) => {
    radio.addEventListener("change", () => {
      const val = getSelectedProfile();
      profileDesc.textContent = PROFILE_DESCRIPTIONS[val] || "";
      normalizeFields.hidden = val !== "normalize";
    });
  });

  // Dropzone events
  dropzone.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" || ev.key === " ") {
      ev.preventDefault();
      fileInput.click();
    }
  });

  ["dragenter", "dragover"].forEach((evt) => {
    dropzone.addEventListener(evt, (ev) => {
      ev.preventDefault();
      dropzone.classList.add("is-dragover");
    });
  });

  ["dragleave", "drop"].forEach((evt) => {
    dropzone.addEventListener(evt, (ev) => {
      ev.preventDefault();
      dropzone.classList.remove("is-dragover");
    });
  });

  dropzone.addEventListener("drop", (ev) => {
    const dropped = Array.from(ev.dataTransfer?.files || []);
    if (dropped.length > 0) {
      addFiles(dropped);
    }
  });

  fileInput.addEventListener("change", () => {
    const picked = Array.from(fileInput.files || []);
    fileInput.value = "";
    if (picked.length > 0) {
      addFiles(picked);
    }
  });

  clearAllBtn.addEventListener("click", async () => {
    await releasePreviousJob();
    state.files = [];
    state.inspectData = null;
    state.cleanData = null;
    state.selectedFileIndex = 0;
    state.activeView = "inspect";
    setStatus("");
    renderAll();
  });

  tabInspect.addEventListener("click", () => {
    state.activeView = "inspect";
    renderResults();
  });

  tabClean.addEventListener("click", () => {
    if (!state.cleanData) return;
    state.activeView = "clean";
    renderResults();
  });

  filterAiOnly.addEventListener("change", () => {
    state.aiOnly = filterAiOnly.checked;
    renderResults();
  });

  cleanBtn.addEventListener("click", () => {
    runClean();
  });

  async function addFiles(newFiles) {
    await releasePreviousJob();
    const existingKeys = new Set(state.files.map((f) => `${f.name}:${f.size}:${f.lastModified}`));
    for (const file of newFiles) {
      const key = `${file.name}:${file.size}:${file.lastModified}`;
      if (!existingKeys.has(key)) {
        state.files.push(file);
        existingKeys.add(key);
      }
    }
    state.cleanData = null;
    state.activeView = "inspect";
    state.selectedFileIndex = Math.min(state.selectedFileIndex, Math.max(0, state.files.length - 1));
    renderFileList();
    await runInspect();
  }

  async function removeFileAt(index) {
    await releasePreviousJob();
    state.files.splice(index, 1);
    state.cleanData = null;
    state.activeView = "inspect";
    if (state.files.length === 0) {
      state.inspectData = null;
      state.selectedFileIndex = 0;
      setStatus("");
      renderAll();
      return;
    }
    state.selectedFileIndex = Math.min(state.selectedFileIndex, state.files.length - 1);
    renderFileList();
    await runInspect();
  }

  async function runInspect() {
    if (state.files.length === 0) return;
    setStatus("メタデータを検査中...");
    cleanBtn.disabled = true;

    const form = new FormData();
    for (const file of state.files) {
      form.append("files", file, file.name);
    }

    try {
      const res = await fetch("/api/inspect", { method: "POST", body: form });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || "検査に失敗しました。");
      }
      state.inspectData = await res.json();
      setStatus("検査完了");
    } catch (err) {
      setStatus(err.message || "検査エラーが発生しました。", true);
    } finally {
      cleanBtn.disabled = state.files.length === 0;
      renderAll();
    }
  }

  async function runClean() {
    if (state.files.length === 0) return;
    await releasePreviousJob();
    setStatus("メタデータを削除して再検証中...");
    cleanBtn.disabled = true;

    const form = new FormData();
    for (const file of state.files) {
      form.append("files", file, file.name);
    }

    const profile = getSelectedProfile();
    form.append("profile", profile);
    if (profile === "normalize") {
      form.append("author", document.getElementById("optAuthor").value);
      form.append("last_modified_by", document.getElementById("optLastModifiedBy").value);
      form.append("created", document.getElementById("optCreated").value);
      form.append("modified", document.getElementById("optModified").value);
      form.append("application", document.getElementById("optApp").value);
    }
    form.append("strip_comments", String(document.getElementById("optStripComments").checked));
    form.append("accept_revisions", String(document.getElementById("optAcceptRevisions").checked));
    form.append("strip_forensic_ids", String(document.getElementById("optStripForensicIds").checked));
    form.append(
      "strip_all_custom_xml",
      String(document.getElementById("optStripAllCustomXml").checked)
    );
    form.append("preserve_custom_xml_ns", document.getElementById("optPreserveNs").value);

    try {
      const res = await fetch("/api/clean", { method: "POST", body: form });
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || "クリーニングに失敗しました。");
      }
      state.cleanData = await res.json();
      state.activeJobId = state.cleanData.job_id || null;
      state.activeView = "clean";
      const sum = state.cleanData.summary;
      setStatus(
        sum.all_verified
          ? `完了: ${sum.total_actions} 件を処理し、再検証をパスしました。`
          : `完了: ${sum.total_actions} 件を処理しました (一部検証要確認)。`
      );
    } catch (err) {
      setStatus(err.message || "クリーニングエラーが発生しました。", true);
    } finally {
      cleanBtn.disabled = state.files.length === 0;
      renderAll();
    }
  }

  function renderFileList() {
    const hasFiles = state.files.length > 0;
    fileListWrap.hidden = !hasFiles;
    clearAllBtn.hidden = !hasFiles;
    cleanBtn.disabled = !hasFiles;

    fileList.innerHTML = "";
    state.files.forEach((file, idx) => {
      const li = document.createElement("li");
      li.className = "file-item";

      const info = document.createElement("div");
      info.className = "file-item-info";

      const nameEl = document.createElement("span");
      nameEl.className = "file-item-name";
      nameEl.textContent = file.name;

      const metaEl = document.createElement("span");
      metaEl.className = "file-item-meta";
      let statusSuffix = formatBytes(file.size);
      if (state.inspectData?.files?.[idx]) {
        const r = state.inspectData.files[idx];
        if (r.status === "ok") {
          statusSuffix += ` / AI・ツール痕跡 ${r.summary.ai_tool_signals} 件`;
        } else {
          statusSuffix += ` / ${r.status}`;
        }
      }
      metaEl.textContent = statusSuffix;

      info.appendChild(nameEl);
      info.appendChild(metaEl);

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "file-remove-btn";
      removeBtn.textContent = "削除";
      removeBtn.addEventListener("click", () => removeFileAt(idx));

      li.appendChild(info);
      li.appendChild(removeBtn);
      fileList.appendChild(li);
    });
  }

  function renderSummary() {
    summaryMetrics.innerHTML = "";
    summaryDownloads.innerHTML = "";

    const addMetric = (label, value, cls = "") => {
      const div = document.createElement("div");
      div.className = "metric-pair";
      div.innerHTML = `<span class="metric-label">${escapeHtml(label)}</span><span class="metric-value ${cls}">${escapeHtml(value)}</span>`;
      summaryMetrics.appendChild(div);
    };

    if (state.cleanData && state.activeView === "clean") {
      const s = state.cleanData.summary;
      addMetric("処理ファイル", `${s.files_ok} / ${s.files_processed}`);
      addMetric("削除アクション", `${s.total_actions} 件`);
      addMetric(
        "自動再検証",
        s.all_verified ? "PASS (残存 0 件)" : "要確認",
        s.all_verified ? "is-pass" : "is-alert"
      );
      if (state.cleanData.zip_download_url) {
        const zipLink = document.createElement("a");
        zipLink.className = "download-link";
        zipLink.href = state.cleanData.zip_download_url;
        zipLink.download = "noofficeaimark_cleaned.zip";
        zipLink.textContent = "すべてまとめて ZIP 保存";
        summaryDownloads.appendChild(zipLink);
      }
    } else if (state.inspectData) {
      const s = state.inspectData.summary;
      addMetric("検査ファイル", `${s.files_ok} / ${s.files_scanned}`);
      addMetric(
        "AI・ツール痕跡",
        `${s.total_ai_tool_signals} 件`,
        s.total_ai_tool_signals > 0 ? "is-alert" : "is-pass"
      );
      addMetric("全検出項目", `${s.total_findings} 件`);
      if (s.total_advisories > 0) {
        addMetric("警告 (Advisory)", `${s.total_advisories} 件`);
      }
    }
  }

  function renderFileTabs() {
    const count = state.files.length;
    if (count <= 1) {
      fileTabs.hidden = true;
      fileTabs.innerHTML = "";
      return;
    }
    fileTabs.hidden = false;
    fileTabs.innerHTML = "";
    state.files.forEach((f, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "file-tab" + (idx === state.selectedFileIndex ? " is-active" : "");
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", String(idx === state.selectedFileIndex));
      btn.textContent = f.name;
      btn.addEventListener("click", () => {
        state.selectedFileIndex = idx;
        renderResults();
      });
      fileTabs.appendChild(btn);
    });
  }

  function renderResults() {
    const hasData = Boolean(state.inspectData || state.cleanData);
    emptyStage.hidden = hasData;
    resultsContent.hidden = !hasData;
    if (!hasData) return;

    tabClean.disabled = !state.cleanData;
    tabInspect.classList.toggle("is-active", state.activeView === "inspect");
    tabInspect.setAttribute("aria-selected", String(state.activeView === "inspect"));
    tabClean.classList.toggle("is-active", state.activeView === "clean");
    tabClean.setAttribute("aria-selected", String(state.activeView === "clean"));
    aiOnlyWrap.hidden = state.activeView !== "inspect";

    renderSummary();
    renderFileTabs();

    const idx = state.selectedFileIndex;
    const cleanFileReport = state.cleanData?.files?.[idx] || null;
    if (cleanFileReport && cleanFileReport.download_url) {
      singleDownloadLink.hidden = false;
      singleDownloadLink.href = cleanFileReport.download_url;
      singleDownloadLink.download = cleanFileReport.cleaned_filename || "cleaned.docx";
      singleDownloadLink.textContent = `${cleanFileReport.cleaned_filename} を保存 (${formatBytes(cleanFileReport.cleaned_size)})`;
    } else {
      singleDownloadLink.hidden = true;
    }

    advisoryBanner.hidden = true;
    advisoryBanner.textContent = "";

    if (state.activeView === "clean" && cleanFileReport) {
      renderCleanTable(cleanFileReport);
    } else if (state.inspectData?.files?.[idx]) {
      renderInspectTable(state.inspectData.files[idx]);
    }
  }

  function renderInspectTable(report) {
    tableHead.innerHTML = `
      <tr>
        <th>レイヤー</th>
        <th>重要度</th>
        <th>格納場所</th>
        <th>フィールド</th>
        <th>検出値</th>
        <th>理由</th>
      </tr>
    `;
    tableBody.innerHTML = "";

    if (report.status !== "ok") {
      tableBody.innerHTML = `<tr><td colspan="6" class="empty-row">${escapeHtml(report.status)}: ${escapeHtml(report.message || "")}</td></tr>`;
      return;
    }

    const advisories = report.findings.filter((f) => f.severity === "advisory");
    if (advisories.length > 0) {
      advisoryBanner.hidden = false;
      advisoryBanner.textContent = `注意 (自動削除対象外): 本文またはノート内に可視キャプション ${advisories.length} 件を検出しました (${advisories.map((a) => `${a.location}: "${a.value}"`).join(", ")})。必要に応じて Office 上で手動編集してください。`;
    }

    const rows = state.aiOnly
      ? report.findings.filter((f) => f.ai_tool_signal || f.severity === "advisory")
      : report.findings;

    if (rows.length === 0) {
      tableBody.innerHTML = `<tr><td colspan="6" class="empty-row">該当する検出項目はありません。</td></tr>`;
      return;
    }

    for (const f of rows) {
      const tr = document.createElement("tr");
      const sevClass = `status-${f.severity}`;
      const loc = f.nested_in ? `${f.location} (nested: ${f.nested_in})` : f.location;
      tr.innerHTML = `
        <td>${escapeHtml(LAYER_LABELS[f.layer] || f.layer)}</td>
        <td><span class="status-cell ${sevClass}">${escapeHtml(f.severity)}</span></td>
        <td class="mono-cell">${escapeHtml(loc)}</td>
        <td class="mono-cell">${escapeHtml(f.field)}</td>
        <td class="mono-cell">${escapeHtml(f.value)}</td>
        <td>${escapeHtml(f.reason)}</td>
      `;
      tableBody.appendChild(tr);
    }
  }

  function renderCleanTable(report) {
    tableHead.innerHTML = `
      <tr>
        <th>レイヤー</th>
        <th>処理</th>
        <th>格納場所</th>
        <th>フィールド</th>
        <th>変更前 (Before)</th>
        <th>変更後 (After)</th>
      </tr>
    `;
    tableBody.innerHTML = "";

    if (report.status !== "ok") {
      tableBody.innerHTML = `<tr><td colspan="6" class="empty-row">${escapeHtml(report.status)}: ${escapeHtml(report.message || "")}</td></tr>`;
      return;
    }

    if (report.advisories && report.advisories.length > 0) {
      advisoryBanner.hidden = false;
      advisoryBanner.textContent = `注意 (自動削除対象外): 可視キャプション ${report.advisories.length} 件は本文保護のため保持しています (${report.advisories.map((a) => `${a.location}: "${a.value}"`).join(", ")})。`;
    }

    if (!report.actions || report.actions.length === 0) {
      tableBody.innerHTML = `<tr><td colspan="6" class="empty-row">すでにクリーンな状態のため、変更は不要でした。</td></tr>`;
      return;
    }

    for (const a of report.actions) {
      const tr = document.createElement("tr");
      const loc = a.nested_in ? `${a.location} (nested: ${a.nested_in})` : a.location;
      tr.innerHTML = `
        <td>${escapeHtml(LAYER_LABELS[a.layer] || a.layer)}</td>
        <td><span class="status-cell status-pass">${escapeHtml(a.action)}</span></td>
        <td class="mono-cell">${escapeHtml(loc)}</td>
        <td class="mono-cell">${escapeHtml(a.field)}</td>
        <td class="mono-cell">${escapeHtml(a.before)}</td>
        <td class="mono-cell">${escapeHtml(a.after || "(removed)")}</td>
      `;
      tableBody.appendChild(tr);
    }
  }

  function renderAll() {
    renderFileList();
    renderResults();
  }
})();
