/* EventSync - Frosted UI Client Controller (Theme Toggle, Ring Progress, Count-Up, 2s Polling) */

(function () {
  "use strict";

  const csrfMeta = document.querySelector('meta[name="csrf-token"]');
  const csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";
  const prefersReducedMotion =
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatFriendlyTime(isoString) {
    if (!isoString) return "--:--:-- UTC";
    const d = new Date(isoString);
    if (Number.isNaN(d.getTime())) return isoString;
    return d.toISOString().slice(11, 19) + " UTC";
  }

  /* -------------------------------------------------------------
   * Theme Switch (Sun / Moon) with System Default + Persistence
   * ------------------------------------------------------------- */
  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    const sunIcon = document.getElementById("theme-icon-sun");
    const moonIcon = document.getElementById("theme-icon-moon");
    const btn = document.getElementById("theme-toggle-btn");
    if (sunIcon && moonIcon) {
      if (theme === "light") {
        sunIcon.setAttribute("hidden", "");
        moonIcon.removeAttribute("hidden");
      } else {
        sunIcon.removeAttribute("hidden");
        moonIcon.setAttribute("hidden", "");
      }
    }
    if (btn) {
      btn.setAttribute(
        "aria-label",
        theme === "dark" ? "Switch to light theme" : "Switch to dark theme"
      );
      btn.setAttribute("title", theme === "dark" ? "Switch to light theme" : "Switch to dark theme");
    }
  }

  function initThemeToggle() {
    const saved = localStorage.getItem("eventsync-theme");
    const sysDark =
      window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    const initial = saved || (sysDark ? "dark" : "light");
    applyTheme(initial);

    const btn = document.getElementById("theme-toggle-btn");
    if (btn) {
      btn.addEventListener("click", () => {
        const current = document.documentElement.getAttribute("data-theme") || "light";
        const next = current === "dark" ? "light" : "dark";
        localStorage.setItem("eventsync-theme", next);
        applyTheme(next);
      });
    }
  }

  /* -------------------------------------------------------------
   * Smooth Number Animation & Circular Ring Fill
   * ------------------------------------------------------------- */
  function animateCount(el, targetVal) {
    if (!el) return;
    const target = Math.max(0, Number(targetVal) || 0);
    const start = Number(el.dataset.value ?? el.textContent.replace(/[^0-9]/g, "")) || 0;
    const suffix = el.dataset.suffix || "";
    el.dataset.value = String(target);

    if (prefersReducedMotion || start === target) {
      el.textContent = `${target}${suffix}`;
      return;
    }

    const duration = 340;
    const t0 = performance.now();
    function step(now) {
      const p = Math.min(1, (now - t0) / duration);
      const eased = 1 - Math.pow(1 - p, 3);
      const val = Math.round(start + (target - start) * eased);
      el.textContent = `${val}${suffix}`;
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }

  function setRingProgress(circleEl, ratio) {
    if (!circleEl) return;
    const r = Number(circleEl.getAttribute("r") || 34);
    const c = 2 * Math.PI * r;
    const clamped = Math.max(0, Math.min(1, ratio));
    circleEl.style.strokeDasharray = `${c}`;
    circleEl.style.strokeDashoffset = `${c * (1 - clamped)}`;
  }

  /* -------------------------------------------------------------
   * Participant Boarding Pass: 60s Ring + 2s Status Polling
   * ------------------------------------------------------------- */
  function initParticipantPass() {
    const root = document.getElementById("participant-terminal");
    if (!root) return;

    const ttl = Number(root.dataset.ttl || 60);
    const pollMs = Number(root.dataset.pollMs || 2000);

    function updateCountdownRings() {
      const nowMs = Date.now();
      document.querySelectorAll("[data-countdown-expires]").forEach((card) => {
        const expIso = card.dataset.countdownExpires;
        if (!expIso) return;
        const expMs = Date.parse(expIso);
        const remSec = Math.max(0, Math.ceil((expMs - nowMs) / 1000));
        const label = card.querySelector("[data-countdown-label]");
        const circle = card.querySelector(".qr-ring-progress");

        if (label) {
          label.textContent =
            remSec > 0 ? `${remSec}s remaining` : "Expired — generate a fresh pass";
        }
        if (circle) {
          setRingProgress(circle, remSec / ttl);
          circle.style.stroke = remSec <= 10 ? "#dc2626" : "#2f5bea";
        }
        if (remSec === 0) {
          const codeEl = card.querySelector("[data-pass-code]");
          if (codeEl) codeEl.style.opacity = "0.45";
        }
      });
    }

    async function pollParticipantStatus() {
      const syncText = document.getElementById("participant-sync-status");
      try {
        const res = await fetch("/api/participant/status", { credentials: "same-origin" });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (syncText) {
          syncText.className = "status-pill pill-green num-tabular";
          syncText.textContent = `Live · ${formatFriendlyTime(data.server_utc)}`;
        }
        (data.sessions || []).forEach((s) => {
          const seatBadge = document.querySelector(`[data-session-count="${s.session_id}"]`);
          if (seatBadge) {
            seatBadge.textContent = `${s.checked_in_count} of ${s.max_seats} checked in`;
          }
          const card = document.querySelector(`[data-pass-card="${s.session_id}"]`);
          if (card && s.pass_state === "BOARDED" && card.dataset.currentState !== "BOARDED") {
            window.location.reload();
          }
        });
      } catch (_err) {
        if (syncText) {
          syncText.className = "status-pill pill-red";
          syncText.textContent = "Offline · retrying";
        }
      }
    }

    updateCountdownRings();
    setInterval(updateCountdownRings, 500);
    setInterval(pollParticipantStatus, pollMs);
  }

  /* -------------------------------------------------------------
   * Volunteer Kiosk: Animated Result + Optional QR Camera Scan
   * ------------------------------------------------------------- */
  function initKiosk() {
    const form = document.getElementById("kiosk-checkin-form");
    if (!form) return;

    const resultPanel = document.getElementById("kiosk-result-box");
    const sessionSelect = document.getElementById("session_id");
    const codeInput = document.getElementById("code");
    const submitBtn = document.getElementById("kiosk-submit-btn");

    function renderOutcome(data) {
      if (!resultPanel) return;
      let pillClass = "pill-red";
      let headline = "Check-in denied";
      let mascotSrc = "/static/img/mascot-error.png";
      let motionClass = "gentle-shake";

      if (data.status_code === "BOARDED") {
        pillClass = "pill-green";
        headline = "Checked in!";
        mascotSrc = "/static/img/mascot-success.png";
        motionClass = "mascot-bounce";
      } else if (data.status_code === "ALREADY_CHECKED_IN") {
        pillClass = "pill-amber";
        headline = "Already checked in";
        mascotSrc = "/static/img/mascot-already.png";
        motionClass = "mascot-bounce";
      } else if (data.status_code === "DENIED_EXPIRED") {
        mascotSrc = "/static/img/mascot-expired.png";
      }

      const details = [];
      if (data.participant_name) {
        details.push(
          `<div><strong>${escapeHtml(data.participant_name)}</strong> (${escapeHtml(data.participant_campus_code)})</div>`
        );
      }
      if (data.seat_number) {
        details.push(`<div>Seat #${escapeHtml(data.seat_number)} &bull; ${escapeHtml(data.session_code)}</div>`);
      }
      if (data.checked_in_count !== null && data.checked_in_count !== undefined) {
        details.push(`<div>Attendance: ${escapeHtml(data.checked_in_count)} of ${escapeHtml(data.max_seats)}</div>`);
      }

      resultPanel.innerHTML = `
        <div class="${motionClass}" style="display:flex;flex-direction:column;align-items:center;text-align:center;gap:0.65rem;">
          <img src="${mascotSrc}" alt="" class="mascot-img" style="width:128px;height:128px;">
          <span class="status-pill ${pillClass}">${escapeHtml(headline)}</span>
          <p style="margin:0;font-weight:600;">${escapeHtml(data.message)}</p>
          <div class="num-tabular" style="font-size:0.86rem;color:var(--text-card-muted);">
            ${details.join("")}
          </div>
        </div>
      `;
    }

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!sessionSelect || !codeInput) return;
      submitBtn.disabled = true;
      try {
        const res = await fetch("/api/checkins", {
          method: "POST",
          credentials: "same-origin",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken,
          },
          body: JSON.stringify({
            session_id: Number(sessionSelect.value),
            code: codeInput.value.trim(),
          }),
        });
        const data = await res.json();
        renderOutcome(data);
        if (data.status_code === "BOARDED") codeInput.value = "";
        codeInput.focus();
      } catch (_err) {
        renderOutcome({
          status_code: "DENIED_NETWORK",
          message: "Could not reach the server. Check your connection and try again.",
        });
      } finally {
        submitBtn.disabled = false;
      }
    });

    const camBtn = document.getElementById("kiosk-cam-btn");
    const camContainer = document.getElementById("kiosk-cam-container");
    const camStatus = document.getElementById("kiosk-cam-status");
    const videoEl = document.getElementById("kiosk-video");
    let mediaStream = null;
    let scanTimer = null;

    function stopCamera() {
      if (scanTimer) { clearInterval(scanTimer); scanTimer = null; }
      if (mediaStream) { mediaStream.getTracks().forEach((t) => t.stop()); mediaStream = null; }
      if (camContainer) camContainer.hidden = true;
      if (camBtn) camBtn.textContent = "Scan with camera";
    }

    if (camBtn && camContainer && videoEl) {
      camBtn.addEventListener("click", async () => {
        if (mediaStream) { stopCamera(); return; }
        if (!("BarcodeDetector" in window) || !navigator.mediaDevices?.getUserMedia) {
          camContainer.hidden = false;
          if (camStatus) {
            camStatus.textContent = "Camera QR scan is unavailable in this browser. Type the 6-character code above.";
          }
          return;
        }
        try {
          mediaStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
          videoEl.srcObject = mediaStream;
          await videoEl.play();
          camContainer.hidden = false;
          camBtn.textContent = "Stop camera";
          if (camStatus) camStatus.textContent = "Point camera at the participant's QR code...";
          const detector = new window.BarcodeDetector({ formats: ["qr_code"] });
          scanTimer = setInterval(async () => {
            if (!mediaStream) return;
            try {
              const codes = await detector.detect(videoEl);
              if (codes.length > 0 && codes[0].rawValue) {
                codeInput.value = codes[0].rawValue;
                stopCamera();
                form.requestSubmit();
              }
            } catch (_scanErr) {}
          }, 400);
        } catch (_camErr) {
          camContainer.hidden = false;
          if (camStatus) {
            camStatus.textContent = "Camera access was declined or unavailable. Type the 6-character code above.";
          }
        }
      });
    }
  }

  /* -------------------------------------------------------------
   * Organizer Dashboard: 2s Polling, Rings, Soft Dots & Disconnected Card
   * ------------------------------------------------------------- */
  function initOrganizerDashboard() {
    const dash = document.getElementById("organizer-dashboard");
    if (!dash) return;

    const pollMs = Number(dash.dataset.pollMs || 2000);
    const statusPill = document.getElementById("live-status-badge");
    const lastUpdateEl = document.getElementById("last-update-label");
    const disconnectedCard = document.getElementById("disconnected-banner");
    const staleAgeText = document.getElementById("stale-age-text");
    const retryBtn = document.getElementById("poll-retry-btn");

    let lastSuccessMs = Date.now();
    let previousOccupied = {};

    function showDisconnectedState() {
      const ageSec = Math.floor((Date.now() - lastSuccessMs) / 1000);
      if (statusPill) {
        statusPill.className = "status-pill pill-red";
        statusPill.textContent = "Disconnected · stale";
      }
      if (disconnectedCard) disconnectedCard.hidden = false;
      if (staleAgeText) {
        staleAgeText.textContent = `Last successful update was ${ageSec}s ago. Reconnecting automatically...`;
      }
    }

    function renderSummary(data) {
      lastSuccessMs = Date.now();
      if (statusPill) {
        statusPill.className = "status-pill pill-green";
        statusPill.textContent = "Live · 2s sync";
      }
      if (disconnectedCard) disconnectedCard.hidden = true;
      if (lastUpdateEl) {
        lastUpdateEl.textContent = `Last updated ${formatFriendlyTime(data.server_utc)}`;
      }

      if (data.totals) {
        const cap = data.totals.total_capacity || 0;
        const boarded = data.totals.total_boarded || 0;
        const pct = cap > 0 ? Math.round((boarded / cap) * 100) : 0;

        animateCount(document.getElementById("hero-pct-val"), pct);
        animateCount(document.getElementById("stack-pct-val"), pct);
        animateCount(document.getElementById("total-boarded-num"), boarded);
        animateCount(document.getElementById("total-cap-num"), cap);
        animateCount(document.getElementById("total-rem-num"), data.totals.total_remaining);

        setRingProgress(document.getElementById("hero-ring-fill"), cap > 0 ? boarded / cap : 0);
        setRingProgress(document.getElementById("stack-ring-fill"), cap > 0 ? boarded / cap : 0);
      }

      (data.sessions || []).forEach((s) => {
        animateCount(document.getElementById(`sess-boarded-${s.id}`), s.checked_in_count);
        const pct = s.max_seats > 0 ? Math.round((s.checked_in_count / s.max_seats) * 100) : 0;
        animateCount(document.getElementById(`sess-pct-${s.id}`), pct);
        setRingProgress(
          document.getElementById(`sess-ring-${s.id}`),
          s.max_seats > 0 ? s.checked_in_count / s.max_seats : 0
        );

        const remEl = document.getElementById(`rem-label-${s.id}`);
        if (remEl) {
          remEl.textContent = s.is_full ? "Session full" : `${s.remaining_seats} seats open`;
        }

        const seatGrid = document.getElementById(`seat-map-${s.id}`);
        if (seatGrid) {
          const prevSet = new Set(previousOccupied[s.id] || []);
          const curSet = new Set(s.occupied_seats || []);
          seatGrid.innerHTML = "";
          for (let seat = 1; seat <= s.max_seats; seat += 1) {
            const dot = document.createElement("span");
            const isOcc = curSet.has(seat);
            dot.className = "seat-dot" + (isOcc ? " occupied" : "");
            if (isOcc && !prevSet.has(seat)) dot.classList.add("newly-lit");
            dot.title = isOcc ? `Seat #${seat} · Checked in` : `Seat #${seat} · Open`;
            dot.setAttribute("aria-label", dot.title);
            seatGrid.appendChild(dot);
          }
          previousOccupied[s.id] = s.occupied_seats || [];
        }
      });

      const tbody = document.getElementById("recent-checkins-body");
      const emptyBox = document.getElementById("recent-empty-state");
      const tableWrap = document.getElementById("recent-table-wrap");
      if (tbody) {
        const rows = data.recent_checkins || [];
        if (rows.length === 0) {
          if (emptyBox) emptyBox.hidden = false;
          if (tableWrap) tableWrap.hidden = true;
          tbody.innerHTML = "";
        } else {
          if (emptyBox) emptyBox.hidden = true;
          if (tableWrap) tableWrap.hidden = false;
          tbody.innerHTML = rows
            .map(
              (r) => `
              <tr>
                <td class="num-tabular">${escapeHtml(formatFriendlyTime(r.checked_in_at))}</td>
                <td><strong>${escapeHtml(r.participant_name)}</strong> <span style="color:var(--text-card-muted);">(${escapeHtml(r.participant_campus_code)})</span></td>
                <td>Gate ${escapeHtml(r.gate_label)} &middot; ${escapeHtml(r.session_code)}</td>
                <td class="num-tabular">#${escapeHtml(r.seat_number)}</td>
                <td>${escapeHtml(r.checked_in_by)}</td>
              </tr>`
            )
            .join("");
        }
      }
    }

    async function fetchLiveSummary() {
      const params = new URLSearchParams(window.location.search);
      try {
        const res = await fetch(`/api/sessions/summary?${params.toString()}`, {
          credentials: "same-origin",
        });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        renderSummary(data);
      } catch (_err) {
        showDisconnectedState();
      }
    }

    if (retryBtn) retryBtn.addEventListener("click", fetchLiveSummary);

    // Initialize rings immediately from server-rendered attributes
    document.querySelectorAll("[data-ring-ratio]").forEach((circle) => {
      setRingProgress(circle, Number(circle.dataset.ringRatio || 0));
    });

    fetchLiveSummary();
    setInterval(fetchLiveSummary, pollMs);
    setInterval(() => {
      if ((Date.now() - lastSuccessMs) > 5000) showDisconnectedState();
    }, 1000);
  }

  document.addEventListener("DOMContentLoaded", () => {
    initThemeToggle();
    initParticipantPass();
    initKiosk();
    initOrganizerDashboard();
  });
})();
