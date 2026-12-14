/**
 * 挂到 AI PhotoComparer 页面：在「导出报告」旁加「上传到报告板」。
 * 用法：先设 window.PCB_BOARD_BASE = "http://报告板IP:8000"，再引入本脚本。
 * 不修改对方业务逻辑，只读当前任务 + IndexedDB/blob 原图并 POST 到报告板。
 *
 * 接口：POST /api/comparisons
 *   - payload: JSON 元数据
 *   - files: 本屏原图
 *   - pdf: （可选）前端生成的报告 PDF；也可样张传完后单独
 *           POST /api/tasks/{source_task_id}/pdf
 *
 * 若页面提供 window.PCB_REPORT_PDF = async (task) => Blob|File|null，
 * 则全部屏上传完后会把该 PDF 挂到任务上，供 PhotoHub 预览/下载。
 */
(() => {
  const BOARD = (window.PCB_BOARD_BASE || "").replace(/\/$/, "");
  if (!BOARD) {
    console.warn("[PCB] 请先设置 window.PCB_BOARD_BASE");
    return;
  }
  if (document.getElementById("btnPushBoard")) return;

  const SCORE_KEYS = [
    "exp",
    "sharp",
    "wb",
    "dr",
    "shad",
    "opt",
    "sat",
    "light",
    "overall",
  ];

  function activeTask() {
    try {
      const pack = JSON.parse(localStorage.getItem("photo-compare-tasks-v4") || "null");
      if (!pack || !Array.isArray(pack.tasks)) return null;
      return (
        pack.tasks.find((t) => t.id === pack.activeId) || pack.tasks[0] || null
      );
    } catch (_) {
      return null;
    }
  }

  function pickScores(p) {
    const s = Object.assign({}, p.rel || {}, p.d || {}, p.f || {});
    if (p.total != null) s.overall = p.total;
    if (p.f && p.f.overall != null) s.overall = p.f.overall;
    if (p.manual) {
      SCORE_KEYS.forEach((k) => {
        if (typeof p.manual[k] === "number") s[k] = p.manual[k];
      });
    }
    const o = {};
    SCORE_KEYS.forEach((k) => {
      if (typeof s[k] === "number") o[k] = s[k];
    });
    return o;
  }

  async function blobFromPhoto(p) {
    if (!p || !p.url || String(p.url).startsWith("data:image/svg")) return null;
    const resp = await fetch(p.url);
    if (!resp.ok) return null;
    return await resp.blob();
  }

  function maxScreens(task) {
    return Math.max(0, ...(task.devices || []).map((d) => (d.photos || []).length));
  }

  async function pushTask() {
    const task = activeTask();
    if (!task) {
      alert("没有当前任务");
      return;
    }
    const devices = task.devices || [];
    if (!devices.length) {
      alert("任务里没有品牌");
      return;
    }
    const n = maxScreens(task);
    if (!n) {
      alert("没有可上传的照片");
      return;
    }
    const taskId =
      String(task.id || task.name || "pc-task")
        .replace(/[^\w\u4e00-\u9fff-]+/g, "-")
        .slice(0, 64) || "pc-task";
    const mode = task.mode === "baseline" ? "baseline" : "arena";
    const titleBase = (task.name || "未命名任务").trim();

    const btn = document.getElementById("btnPushBoard");
    if (btn) btn.disabled = true;
    try {
      for (let i = 0; i < n; i++) {
        if (btn) btn.textContent = "上传 " + (i + 1) + "/" + n;
        const samples = [];
        const files = [];
        for (let bi = 0; bi < devices.length; bi++) {
          const d = devices[bi];
          const p = (d.photos || [])[i];
          if (!p) continue;
          const blob = await blobFromPhoto(p);
          if (!blob) continue;
          const fname = p.fileName || d.brand + "-" + (i + 1) + ".jpg";
          samples.push({
            vendor: d.brand || "未命名",
            role: d.role || "rival",
            platform: d.platform || "",
            cameraPixel: d.cameraPixel || "",
            ispPixel: d.ispPixel || "",
            lensVendor: d.lensVendor || "",
            lensShape: d.lensShape || "",
            image_index: files.length,
            file_name: fname,
            scores: pickScores(p),
            comment: "",
          });
          files.push({ name: fname, blob });
        }
        if (!samples.length) continue;
        const payload = {
          title: titleBase + " · 第" + (i + 1) + "屏",
          scene: "",
          lighting: "",
          environment: "",
          notes: "由 PhotoComparer 上传",
          source: "photocomparer",
          source_task_id: taskId,
          screen_index: i,
          mode,
          ai_summary: "",
          samples,
        };
        const fd = new FormData();
        fd.append("payload", JSON.stringify(payload));
        files.forEach((f) => fd.append("files", f.blob, f.name));
        const resp = await fetch(BOARD + "/api/comparisons", {
          method: "POST",
          body: fd,
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          throw new Error(
            typeof data.detail === "string"
              ? data.detail
              : JSON.stringify(data.detail || data) || resp.statusText
          );
        }
      }

      // 可选：前端生成 PDF 后挂到任务（后台只存/展示，不再自行生成）
      let pdfBlob = null;
      if (typeof window.PCB_REPORT_PDF === "function") {
        if (btn) btn.textContent = "上传报告 PDF…";
        pdfBlob = await window.PCB_REPORT_PDF(task);
      }
      if (pdfBlob) {
        const pdfFd = new FormData();
        const pdfName =
          (pdfBlob && pdfBlob.name) ||
          (titleBase || "report").replace(/[^\w\u4e00-\u9fff.-]+/g, "_") + ".pdf";
        pdfFd.append("pdf", pdfBlob, pdfName);
        const pdfResp = await fetch(
          BOARD + "/api/tasks/" + encodeURIComponent(taskId) + "/pdf",
          { method: "POST", body: pdfFd }
        );
        const pdfData = await pdfResp.json().catch(() => ({}));
        if (!pdfResp.ok) {
          throw new Error(
            typeof pdfData.detail === "string"
              ? pdfData.detail
              : JSON.stringify(pdfData.detail || pdfData) || pdfResp.statusText
          );
        }
      }

      const hubUrl = BOARD + "/tasks/" + encodeURIComponent(taskId);
      alert(
        "已上传到报告板" +
          (pdfBlob ? "（含 PDF）" : "（未带 PDF，可稍后 POST /api/tasks/{id}/pdf）") +
          "\n" +
          hubUrl
      );
      // 同页跳转，避免每次上传都堆新标签
      location.assign(hubUrl);
    } catch (err) {
      console.error(err);
      alert("上传失败：" + (err && err.message ? err.message : err));
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "上传到报告板";
      }
    }
  }

  function mount() {
    const exportBtn = document.getElementById("btnExport");
    const host = exportBtn && exportBtn.parentElement;
    if (!host) {
      setTimeout(mount, 500);
      return;
    }
    const btn = document.createElement("button");
    btn.id = "btnPushBoard";
    btn.type = "button";
    btn.className = "btn btn-primary btn-sm";
    btn.textContent = "上传到报告板";
    btn.title = "把当前任务原图+分数推送到画质对比报告板";
    btn.addEventListener("click", pushTask);
    if (exportBtn.nextSibling) host.insertBefore(btn, exportBtn.nextSibling);
    else host.appendChild(btn);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount);
  } else {
    mount();
  }
})();
