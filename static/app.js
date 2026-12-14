(() => {
  // ---------- lightbox（列表等） ----------
  const box = document.getElementById("lightbox");
  const imgEl = document.getElementById("lightbox-img");
  const caption = document.getElementById("lightbox-caption");
  if (box && imgEl) {
    function openLightbox(src, text) {
      imgEl.src = src;
      caption.textContent = text || "";
      box.hidden = false;
      document.body.style.overflow = "hidden";
    }
    function closeLightbox() {
      box.hidden = true;
      imgEl.removeAttribute("src");
      document.body.style.overflow = "";
    }
    document.querySelectorAll(".photo-btn").forEach((btn) => {
      btn.addEventListener("click", () => openLightbox(btn.dataset.full, btn.dataset.caption || ""));
    });
    box.addEventListener("click", (e) => {
      if (e.target === box || e.target.classList.contains("lightbox-close")) closeLightbox();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !box.hidden) closeLightbox();
    });
  }

  // ---------- 对比台：对齐 PhotoComparer 的视图联动 ----------
  // 任务详情页由 task-viewer.js 接管；此处仅服务旧 comparisons 模板，避免重复绑键/乱跳转
  if (document.getElementById("taskData")) return;
  const stage = document.querySelector(".compare-stage");
  const syncStage = document.getElementById("syncStage");
  if (!stage || !syncStage) return;

  const viewports = [...syncStage.querySelectorAll("[data-cell]")];
  const images = [...syncStage.querySelectorAll(".sync-img")];
  if (!images.length) return;

  const VIEW_KEY = "pcb-view";
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

  function loadView() {
    try {
      const raw = sessionStorage.getItem(VIEW_KEY);
      if (!raw) return { zoom: 1, panX: 0, panY: 0 };
      const o = JSON.parse(raw);
      return {
        zoom: clamp(Number(o.zoom) || 1, 1, 8),
        panX: Number(o.panX) || 0,
        panY: Number(o.panY) || 0,
      };
    } catch (_) {
      return { zoom: 1, panX: 0, panY: 0 };
    }
  }

  const view = loadView();

  function saveView() {
    try {
      sessionStorage.setItem(VIEW_KEY, JSON.stringify(view));
    } catch (_) {}
  }

  function applyView() {
    const t = "translate(" + view.panX + "px," + view.panY + "px) scale(" + view.zoom + ")";
    images.forEach((el) => {
      el.style.transform = t;
    });
    const btn = document.getElementById("btnZoomReset");
    if (btn) btn.textContent = view.zoom <= 1.001 ? "1×" : view.zoom.toFixed(2).replace(/\.?0+$/, "") + "×";
    syncStage.classList.toggle("is-zoomed", view.zoom > 1.001);
    saveView();
  }

  function resetView() {
    view.zoom = 1;
    view.panX = 0;
    view.panY = 0;
    applyView();
  }

  function go(dir) {
    const id = dir < 0 ? stage.dataset.prev : stage.dataset.next;
    if (id) window.location.href = "/comparisons/" + id;
  }

  // 宫格交互：与对方 bindViewport 同构
  viewports.forEach((vp) => {
    if (vp.dataset.bound) return;
    vp.dataset.bound = "1";

    let dragging = false;
    let moved = false;
    let sx = 0;
    let sy = 0;
    let spx = 0;
    let spy = 0;

    vp.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return;
      if (ev.target.closest(".wm")) return;
      dragging = true;
      moved = false;
      sx = ev.clientX;
      sy = ev.clientY;
      spx = view.panX;
      spy = view.panY;
      vp.classList.add("grabbing");
      try {
        vp.setPointerCapture(ev.pointerId);
      } catch (_) {}
    });

    vp.addEventListener("pointermove", (ev) => {
      if (!dragging) return;
      const dx = ev.clientX - sx;
      const dy = ev.clientY - sy;
      if (Math.abs(dx) + Math.abs(dy) > 4) moved = true;
      view.panX = spx + dx;
      view.panY = spy + dy;
      applyView();
    });

    const endDrag = () => {
      dragging = false;
      vp.classList.remove("grabbing");
    };
    vp.addEventListener("pointerup", endDrag);
    vp.addEventListener("pointercancel", endDrag);

    // 滚轮 = 同步缩放（对方原样：无光标锚点、无 Ctrl）
    vp.addEventListener(
      "wheel",
      (ev) => {
        ev.preventDefault();
        const f = ev.deltaY < 0 ? 1.12 : 1 / 1.12;
        view.zoom = clamp(view.zoom * f, 1, 8);
        applyView();
      },
      { passive: false }
    );

    // 双击复位（对方用顶栏重置；我们保留双击方便）
    vp.addEventListener("dblclick", (ev) => {
      ev.preventDefault();
      resetView();
    });
  });

  // 胶片条：纵向滚轮改横向滑动（对方缩略图条同理）
  const film = document.getElementById("filmstrip");
  if (film) {
    film.addEventListener(
      "wheel",
      (e) => {
        if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) {
          film.scrollLeft += e.deltaY;
          e.preventDefault();
        }
      },
      { passive: false }
    );
  }

  document.getElementById("btnZoomReset")?.addEventListener("click", resetView);

  document.addEventListener("keydown", (e) => {
    if (e.target && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      go(-1);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      go(1);
    } else if (e.key === "0") {
      resetView();
    } else if (e.key === "Escape") {
      resetView();
    } else if (e.key === "+" || e.key === "=") {
      view.zoom = clamp(view.zoom * 1.12, 1, 8);
      applyView();
    } else if (e.key === "-") {
      view.zoom = clamp(view.zoom / 1.12, 1, 8);
      applyView();
    }
  });

  const activeFilm = document.querySelector(".film-item.active");
  if (activeFilm) activeFilm.scrollIntoView({ inline: "center", block: "nearest" });

  applyView();
})();

// ---------- 首页图片模式：布局切换 + 样张详情抽屉 ----------
// 所有 API 文本只经 textContent / value 写入，不拼 innerHTML。
(() => {
  const grid = document.getElementById("photoGrid");
  const drawer = document.getElementById("sampleDrawer");
  if (!grid || !drawer) return;

  // 宫格 / 列表（只改卡片布局，记在 localStorage）
  const VIEW_KEY = "board-photo-view";
  const toggles = [...document.querySelectorAll(".view-toggle [data-view]")];
  function setView(v, save) {
    const list = v === "list";
    grid.classList.toggle("is-list", list);
    toggles.forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.view === "list") === list)));
    if (save) {
      try {
        localStorage.setItem(VIEW_KEY, list ? "list" : "grid");
      } catch (_) {}
    }
  }
  let saved = "grid";
  try {
    saved = localStorage.getItem(VIEW_KEY) === "list" ? "list" : "grid";
  } catch (_) {}
  setView(saved, false);
  toggles.forEach((b) => b.addEventListener("click", () => setView(b.dataset.view, true)));

  // 抽屉
  const $ = (id) => document.getElementById(id);
  const backdrop = $("drawerBackdrop");
  const statusEl = $("drawerStatus");
  const errorEl = $("drawerError");
  const viewEl = $("drawerView");
  const form = $("drawerForm");
  const imgEl = $("drawerImg");
  const noImg = $("drawerNoImg");
  const saveBtn = $("drawerSave");
  const FIELDS = ["vendor", "role", "file_name", "platform", "camera_pixels", "isp_pixels", "lens_feature", "comment"];
  const ROLES = [
    ["", "未标注"],
    ["reference", "基准"],
    ["ours", "我们"],
    ["rival", "友商"],
    ["client", "客户"],
  ];

  let current = null; // 最近一次 GET/PATCH 返回的 {sample, task, url}
  let currentId = null;
  let opener = null;
  let reqSeq = 0;
  let saving = false;

  function setStatus(text) {
    statusEl.textContent = text || "";
    statusEl.hidden = !text;
  }
  function setError(text) {
    errorEl.textContent = text || "";
    errorEl.hidden = !text;
  }
  function dash(v) {
    return v === null || v === undefined || v === "" ? "—" : String(v);
  }

  function renderView(data) {
    const s = data.sample;
    const t = data.task || {};
    const vals = {
      file_name: s.file_name,
      vendor: s.vendor,
      role_label: s.role_label,
      platform: s.platform,
      camera_pixels: s.camera_pixels,
      isp_pixels: s.isp_pixels,
      lens_feature: s.lens_feature,
      comment: s.comment,
      overall: s.overall,
      task: t.title ? t.title + " · 第 " + t.screen_no + " 屏" : "",
    };
    drawer.querySelectorAll("[data-d]").forEach((el) => {
      el.textContent = dash(vals[el.dataset.d]);
    });
    if (s.image_url || s.thumb_url) {
      imgEl.src = s.image_url || s.thumb_url;
      imgEl.alt = s.vendor || "";
      imgEl.hidden = false;
      noImg.hidden = true;
    } else {
      imgEl.removeAttribute("src");
      imgEl.hidden = true;
      noImg.hidden = false;
    }
    const link = $("drawerOpen");
    // 只接受站内 /tasks/ 路径
    link.href = typeof data.url === "string" && data.url.startsWith("/tasks/") ? data.url : "#";
  }

  function fillRoleOptions(role) {
    const sel = form.elements.role;
    sel.replaceChildren();
    const list = ROLES.slice();
    if (!list.some((r) => r[0] === role)) list.push([role, role]);
    list.forEach(([v, label]) => {
      const o = document.createElement("option");
      o.value = v;
      o.textContent = label;
      sel.appendChild(o);
    });
    sel.value = role;
  }

  function showMode(mode) {
    viewEl.hidden = mode !== "view";
    form.hidden = mode !== "edit";
  }

  function openForEdit() {
    const s = current.sample;
    FIELDS.forEach((k) => {
      if (k === "role") fillRoleOptions(s.role || "");
      else form.elements[k].value = s[k] || "";
    });
    setError("");
    showMode("edit");
    form.elements.vendor.focus();
  }

  function setBusy(on) {
    saving = on;
    saveBtn.disabled = on;
    $("drawerCancel").disabled = on;
    [...form.elements].forEach((el) => {
      if (el !== saveBtn && el.id !== "drawerCancel") el.disabled = on;
    });
    setStatus(on ? "保存中…" : "");
  }

  function openDrawer(id, trigger) {
    opener = trigger || opener;
    currentId = id;
    current = null;
    const seq = ++reqSeq;
    drawer.hidden = false;
    backdrop.hidden = false;
    showMode("none");
    setError("");
    setStatus("加载中…");
    $("drawerClose").focus();
    fetch("/api/samples/" + encodeURIComponent(id), { headers: { Accept: "application/json" } })
      .then((r) =>
        r.json().then(
          (j) => {
            if (!r.ok) throw new Error((j && j.detail) || "加载失败（" + r.status + "）");
            return j;
          },
          () => {
            throw new Error("加载失败（" + r.status + "）");
          }
        )
      )
      .then((data) => {
        if (seq !== reqSeq || drawer.hidden) return;
        current = data;
        setStatus("");
        renderView(data);
        showMode("view");
      })
      .catch((err) => {
        if (seq !== reqSeq || drawer.hidden) return;
        setStatus("");
        setError(err && err.message ? err.message : "加载失败");
        const retry = document.createElement("button");
        retry.type = "button";
        retry.className = "btn-link drawer-retry";
        retry.textContent = "重试";
        retry.addEventListener("click", () => openDrawer(id));
        errorEl.appendChild(retry);
      });
  }

  function closeDrawer() {
    if (drawer.hidden) return;
    reqSeq++;
    drawer.hidden = true;
    backdrop.hidden = true;
    setError("");
    setStatus("");
    if (saving) setBusy(false);
    if (opener && document.contains(opener)) opener.focus();
  }

  // 保存成功后同步当前卡片可见文字
  function updateCard(data) {
    const s = data.sample;
    const card = grid.querySelector('.photo-card[data-sample-id="' + s.id + '"]');
    if (!card) return;
    const set = (f, text) => {
      const el = card.querySelector('[data-f="' + f + '"]');
      if (el) el.textContent = text;
    };
    set("vendor", s.vendor);
    set("meta", [s.role_label, s.spec].filter(Boolean).join(" · "));
    set("file", s.file_name);
    const img = card.querySelector('[data-f="img"]');
    if (img) img.alt = s.vendor;
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (saving || !current) return;
    const changes = {};
    FIELDS.forEach((k) => {
      changes[k] = form.elements[k].value.trim();
    });
    if (!changes.vendor) {
      setError("品牌不能为空");
      form.elements.vendor.focus();
      return;
    }
    setError("");
    setBusy(true);
    const id = current.sample.id;
    fetch("/api/samples/" + encodeURIComponent(id), {
      method: "PATCH",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(changes),
    })
      .then((r) =>
        r.json().then(
          (j) => {
            if (!r.ok) throw new Error((j && typeof j.detail === "string" && j.detail) || "保存失败（" + r.status + "）");
            return j;
          },
          () => {
            throw new Error("保存失败（" + r.status + "）");
          }
        )
      )
      .then((data) => {
        updateCard(data);
        if (drawer.hidden || String(currentId) !== String(id)) {
          setBusy(false);
          return;
        }
        current = data;
        setBusy(false);
        renderView(data);
        showMode("view");
        setStatus("已保存");
        setTimeout(() => {
          if (statusEl.textContent === "已保存") setStatus("");
        }, 2000);
      })
      .catch((err) => {
        setBusy(false);
        if (!drawer.hidden) setError(err && err.message ? err.message : "保存失败");
      });
  });

  grid.addEventListener("click", (e) => {
    const btn = e.target.closest(".photo-detail-btn");
    if (!btn) return;
    openDrawer(btn.dataset.sampleId, btn);
  });
  $("drawerEdit").addEventListener("click", () => current && openForEdit());
  $("drawerCancel").addEventListener("click", () => {
    setError("");
    showMode("view");
  });
  $("drawerClose").addEventListener("click", closeDrawer);
  backdrop.addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !drawer.hidden) closeDrawer();
  });
})();
