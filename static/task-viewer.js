(() => {
  const taskEl = document.getElementById("taskData");
  const fieldsEl = document.getElementById("scoreFieldsData");
  if (!taskEl) return;

  const task = JSON.parse(taskEl.textContent);
  const SCORE_FIELDS = JSON.parse(fieldsEl.textContent);
  const screens = task.screens || [];
  if (!screens.length) return;

  const ROLE_COLOR = {
    reference: "#5fd0c4",
    ours: "#6c8cff",
    rival: "#ef9a4d",
    client: "#b98cf5",
  };

  const syncStage = document.getElementById("syncStage");
  const filmstrip = document.getElementById("filmstrip");
  const brandList = document.getElementById("brandList");
  const idxPill = document.getElementById("idxPill");
  const screenSummary = document.getElementById("screenSummary");
  const scoreTable = document.getElementById("scoreTable");
  const scoreWrap = document.getElementById("scoreWrap");

  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const VIEW_KEY = "pcb-view:" + task.task_key;
  const view = (() => {
    try {
      const o = JSON.parse(sessionStorage.getItem(VIEW_KEY) || "null");
      if (!o) return { zoom: 1, panX: 0, panY: 0 };
      return {
        zoom: clamp(Number(o.zoom) || 1, 1, 8),
        panX: Number(o.panX) || 0,
        panY: Number(o.panY) || 0,
      };
    } catch (_) {
      return { zoom: 1, panX: 0, panY: 0 };
    }
  })();

  let idx = 0;
  try {
    const q = new URLSearchParams(location.search).get("i");
    if (q != null) idx = clamp(parseInt(q, 10) || 0, 0, screens.length - 1);
  } catch (_) {}

  const media = (p) => (p ? "/media/" + p : "");
  const esc = (s) =>
    String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  const fmt = (v) => {
    if (v == null || v === "") return "—";
    if (typeof v === "number") return (Math.round(v * 10) / 10).toFixed(1);
    return String(v);
  };

  function saveView() {
    try {
      sessionStorage.setItem(VIEW_KEY, JSON.stringify(view));
    } catch (_) {}
  }

  function applyView() {
    const t =
      "translate(" + view.panX + "px," + view.panY + "px) scale(" + view.zoom + ")";
    syncStage.querySelectorAll(".sync-img").forEach((img) => {
      img.style.transform = t;
    });
    const btn = document.getElementById("btnZoomReset");
    if (btn) {
      btn.textContent =
        view.zoom <= 1.001
          ? "1×"
          : view.zoom.toFixed(2).replace(/\.?0+$/, "") + "×";
    }
    saveView();
  }

  function resetView() {
    view.zoom = 1;
    view.panX = 0;
    view.panY = 0;
    applyView();
  }

  function bindViewports() {
    syncStage.querySelectorAll("[data-cell]").forEach((vp) => {
      if (vp.dataset.bound) return;
      vp.dataset.bound = "1";
      let dragging = false,
        sx = 0,
        sy = 0,
        spx = 0,
        spy = 0;
      vp.addEventListener("pointerdown", (ev) => {
        if (ev.button !== 0) return;
        dragging = true;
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
        view.panX = spx + (ev.clientX - sx);
        view.panY = spy + (ev.clientY - sy);
        applyView();
      });
      const end = () => {
        dragging = false;
        vp.classList.remove("grabbing");
      };
      vp.addEventListener("pointerup", end);
      vp.addEventListener("pointercancel", end);
      vp.addEventListener(
        "wheel",
        (ev) => {
          ev.preventDefault();
          view.zoom = clamp(view.zoom * (ev.deltaY < 0 ? 1.12 : 1 / 1.12), 1, 8);
          applyView();
        },
        { passive: false }
      );
      vp.addEventListener("dblclick", (ev) => {
        ev.preventDefault();
        resetView();
      });
    });
  }

  function renderBrands(sc) {
    const samples = sc.samples || [];
    brandList.innerHTML = (task.brands || [])
      .map((b) => {
        const sample = samples.find((s) => s.vendor === b.vendor);
        const color = ROLE_COLOR[b.role] || "#8a94a9";
        return (
          '<div class="brand-row">' +
          '<div class="brand-main">' +
          '<span class="o-dot" style="background:' +
          color +
          '"></span>' +
          "<div><b>" +
          esc(b.vendor) +
          '</b><span class="role-chip" style="border-color:' +
          color +
          ";color:" +
          color +
          '">' +
          esc(b.role_label || b.role || "") +
          "</span>" +
          '<div class="muted spec">' +
          esc(
            b.spec ||
              [b.platform, b.camera_pixels, b.isp_pixels, b.lens_feature, b.chip_model, b.device]
                .filter(Boolean)
                .join(" · ")
          ) +
          "</div></div></div>" +
          '<em class="brand-ov">' +
          (sample ? fmt(sample.scores.overall) : "—") +
          "</em></div>"
        );
      })
      .join("");
  }

  function renderFilmstrip() {
    filmstrip.innerHTML = screens
      .map((sc, i) => {
        const thumbs = (sc.samples || [])
          .map((s) => {
            const src = media(s.thumb_path || s.image_path);
            return src
              ? '<img src="' + src + '" alt="">'
              : '<span class="film-ph">—</span>';
          })
          .join("");
        return (
          '<button type="button" class="film-item' +
          (i === idx ? " active" : "") +
          '" data-goi="' +
          i +
          '">' +
          '<span class="film-idx">' +
          (i + 1) +
          "</span>" +
          '<div class="film-thumbs">' +
          thumbs +
          "</div></button>"
        );
      })
      .join("");
    filmstrip.querySelectorAll("[data-goi]").forEach((el) => {
      el.addEventListener("click", () => setIndex(parseInt(el.dataset.goi, 10) || 0));
    });
    const active = filmstrip.querySelector(".film-item.active");
    if (active) active.scrollIntoView({ inline: "center", block: "nearest" });
  }

  let filmLock = false;
  filmstrip.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      if (filmLock) return;
      filmLock = true;
      setIndex(idx + (e.deltaY > 0 ? 1 : -1));
      setTimeout(() => {
        filmLock = false;
      }, 140);
    },
    { passive: false }
  );

  function renderScoreTable(sc) {
    if (!scoreTable) return;
    const samples = sc.samples || [];
    const rows = sc.score_rows || [];
    let html =
      "<thead><tr><th>指标</th>" +
      samples.map((s) => "<th>" + esc(s.vendor) + "</th>").join("") +
      "</tr></thead><tbody>";
    rows.forEach((row) => {
      html +=
        '<tr class="' +
        (row.key === "overall" ? "overall" : "") +
        '"><th>' +
        esc(row.label) +
        "</th>";
      (row.score_values || []).forEach((v) => {
        const best = row.best != null && v != null && Number(v) === Number(row.best);
        html += '<td class="' + (best ? "best" : "") + '">' + fmt(v) + "</td>";
      });
      html += "</tr>";
    });
    scoreTable.innerHTML = html + "</tbody>";
  }

  function renderStage(sc) {
    const samples = sc.samples || [];
    const dims = SCORE_FIELDS.filter((f) => f.key !== "overall");
    syncStage.style.gridTemplateColumns =
      "repeat(" + Math.max(1, samples.length) + ", minmax(0, 1fr))";

    syncStage.innerHTML = samples
      .map((s) => {
        // 对比台主图必须用 uploads 原图，禁止 thumb / 压缩预览
        const src = media(s.image_path);
        const color = ROLE_COLOR[s.role] || "#8a94a9";
        const dimHtml = dims
          .map(
            (f) =>
              "<span><i>" +
              esc(f.short || f.label) +
              "</i><b>" +
              fmt(s.scores[f.key]) +
              "</b></span>"
          )
          .join("");
        const spec = [
          s.platform || s.chip_model,
          s.camera_pixels,
          s.isp_pixels || s.firmware,
          s.lens_feature || s.device,
          s.file_name,
          s.resolution,
          s.file_size,
        ]
          .filter(Boolean)
          .join(" · ");
        return (
          '<article class="sync-cell">' +
          '<div class="cell-overlay">' +
          '<div class="o-line"><span class="o-dot" style="background:' +
          color +
          '"></span><b class="o-brand">' +
          esc(s.vendor) +
          '</b><span class="o-role" style="background:' +
          color +
          '">' +
          esc(s.role_label || s.role || "") +
          "</span>" +
          (spec ? '<span class="o-spec">' + esc(spec) + "</span>" : "") +
          "</div></div>" +
          '<div class="sync-viewport" data-cell>' +
          (src
            ? '<img class="sync-img" src="' +
              src +
              '" alt="' +
              esc(s.vendor) +
              '" decoding="async" draggable="false">'
            : '<div class="no-img large">未上传原图</div>') +
          '<div class="cell-score"><div class="sc-dims">' +
          dimHtml +
          '</div><span class="sc-ov"><i>综合</i><b>' +
          fmt(s.scores.overall) +
          "</b></span></div>" +
          "</div></article>"
        );
      })
      .join("");

    renderBrands(sc);
    bindViewports();
    applyView();
    renderScoreTable(sc);
  }

  function renderSummary() {
    const card = document.getElementById("summaryCard");
    if (!card) return;
    const report = task.report || {};
    const stats = report.brand_stats || [];
    const dims = report.dim_rows || [];
    const leader = report.leader;

    const brandHtml = stats
      .map((s) => {
        const isLead =
          leader && s.vendor === leader.vendor && s.avg_overall != null;
        return (
          '<div class="summary-brand' +
          (isLead ? " is-lead" : "") +
          '"><div class="sb-top"><b>' +
          esc(s.vendor) +
          "</b><span class=\"muted\">" +
          esc(s.role_label || "") +
          '</span></div><div class="big">' +
          (s.avg_overall == null ? "—" : Number(s.avg_overall).toFixed(1)) +
          '</div><div class="muted">均分 · 胜 ' +
          s.wins +
          " / 负 " +
          s.losses +
          " / 平 " +
          s.ties +
          "（共 " +
          s.screens +
          " 屏）</div></div>"
        );
      })
      .join("");

    let dimTable =
      '<div class="table-scroll" style="margin-top:12px"><table class="score-table"><thead><tr><th>维度</th>';
    (task.brands || []).forEach((b) => {
      dimTable += "<th>" + esc(b.vendor) + "</th>";
    });
    dimTable += "</tr></thead><tbody>";
    dims.forEach((row) => {
      dimTable += "<tr><th>" + esc(row.label) + "</th>";
      (task.brands || []).forEach((b) => {
        const v = row.values ? row.values[b.vendor] : null;
        const best = row.best === b.vendor;
        dimTable +=
          '<td class="' +
          (best ? "best" : "") +
          '">' +
          (v == null ? "—" : Number(v).toFixed(1)) +
          "</td>";
      });
      dimTable += "</tr>";
    });
    dimTable += "</tbody></table></div>";

    card.innerHTML =
      "<h2>总结 · 统计结论</h2>" +
      '<p class="muted" style="margin:0 0 10px;font-size:12.5px">' +
      esc(task.mode_label || "") +
      " · " +
      (report.screen_count || screens.length) +
      " 屏均值</p>" +
      '<div class="summary-grid">' +
      brandHtml +
      "</div>" +
      "<h2 style=\"margin-top:16px\">维度均分</h2>" +
      dimTable +
      '<p class="summary-note">' +
      (leader
        ? "综合均分最高：" +
          esc(leader.vendor) +
          " " +
          Number(leader.avg_overall).toFixed(1) +
          "。"
        : "暂无综合分。") +
      "</p>";
  }

  function setIndex(n) {
    idx = clamp(n, 0, screens.length - 1);
    const sc = screens[idx];
    idxPill.textContent = idx + 1 + " / " + screens.length;
    screenSummary.textContent =
      "第 " +
      (idx + 1) +
      " / " +
      screens.length +
      " 屏" +
      (sc.screen_summary ? "　·　" + sc.screen_summary.replace(/^本屏综合：/, "") : "");
    renderStage(sc);
    renderFilmstrip();
    try {
      const url = new URL(location.href);
      url.searchParams.set("i", String(idx));
      history.replaceState(null, "", url);
    } catch (_) {}
  }

  document.getElementById("btnPrev")?.addEventListener("click", () => setIndex(idx - 1));
  document.getElementById("btnNext")?.addEventListener("click", () => setIndex(idx + 1));
  document.getElementById("btnZoomReset")?.addEventListener("click", resetView);
  document.getElementById("btnToggleTable")?.addEventListener("click", () => {
    scoreWrap.hidden = !scoreWrap.hidden;
  });

  document.addEventListener("keydown", (e) => {
    if (e.target && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      setIndex(idx - 1);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      setIndex(idx + 1);
    } else if (e.key === "0" || e.key === "Escape") resetView();
  });

  renderSummary();
  setIndex(idx);
})();
