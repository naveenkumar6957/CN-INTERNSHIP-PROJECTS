/* EventSync - Live Workshop Check-In | Vanilla JS (Polling, Countdown Rings, Kiosk, Seat Maps) */

(function () {
  "use strict";

  const csrfMeta = document.querySelector('meta[name="csrf-token"]');
  const csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatUtcShort(isoString) {
    if (!isoString) return "--:--:-- UTC";
    const d = new Date(isoString);
    if (Number.isNaN(d.getTime())) return isoString;
    return d.toISOString().slice(11, 19) + " UTC";
  }

  function renderSplitFlap(container, value, digits = 2) {
    if (!container) return;
    const padded = String(Math.max(0, Number(value) || 0)).padStart(digits, "0");
    const prev = container.dataset.prevValue || "";
    container.innerHTML = "";
    for (let i = 0; i < padded.length; i += 1) {
      const span = document.createElement("span");
      span.className = "flap-digit mono";
      span.textContent = padded[i];
      if (prev && prev[i] !== padded[i]) {
        span.classList.add("flipping");
      }
      container.appendChild(span);
    }
    container.dataset.prevValue = padded;
  }

  /* -------------------------------------------------------------
   * 1. Participant Boarding Pass: 60s Countdown Ring + 2s Polling
   * ------------------------------------------------------------- */
  function initParticipantPass() {
    const root = document.getElementById("participant-terminal");
    if (!root) return;

    const ttl = Number(root.dataset.ttl || 60);
    const pollMs = Number(root.dataset.pollMs || 2000);
    const circumference = 2 * Math.PI * 72; // r=72 inside 156x156 SVG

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
          label.textContent = remSec > 0 ? `${remSec}s remaining (Server UTC)` : "EXPIRED — Rotate pass";
        }
        if (circle) {
          const ratio = Math.max(0, Math.min(1, remSec / ttl));
          circle.style.strokeDasharray = `${circumference}`;
          circle.style.strokeDashoffset = `${circumference * (1 - ratio)}`;
          circle.style.stroke = remSec <= 10 ? "#FF5A4E" : "#FFB000";
        }
        if (remSec === 0) {
          const codeEl = card.querySelector("[data-pass-code]");
          if (codeEl && !codeEl.dataset.expiredShown) {
            codeEl.dataset.expiredShown = "1";
            codeEl.style.opacity = "0.45";
          }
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
          syncText.className = "badge badge-green mono";
          syncText.textContent = `● LIVE SYNC (${formatUtcShort(data.server_utc)})`;
        }
        (data.sessions || []).forEach((s) => {
          const seatBadge = document.querySelector(`[data-session-count="${s.session_id}"]`);
          if (seatBadge) {
            seatBadge.textContent = `${s.checked_in_count} / ${s.max_seats} BOARDED`;
          }
          const card = document.querySelector(`[data-pass-card="${s.session_id}"]`);
          if (card && s.pass_state === "BOARDED" && card.dataset.currentState !== "BOARDED") {
            // Reload cleanly to show the official BOARDED Boarding Pass badge
            window.location.reload();
          }
        });
      } catch (_err) {
        if (syncText) {
          syncText.className = "badge badge-red mono";
          syncText.textContent = "▲ DISCONNECTED — RETRYING";
        }
      }
    }

    updateCountdownRings();
    setInterval(updateCountdownRings, 500);
    setInterval(pollParticipantStatus, pollMs);
  }

  /* -------------------------------------------------------------
   * 2. Volunteer Kiosk: AJAX Check-In + Optional QR Camera Scan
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
      let stampClass = "stamp-denied";
      let stampText = "✕ DENIED";
      if (data.status_code === "BOARDED") {
        stampClass = "stamp-boarded";
        stampText = "✓ BOARDED";
      } else if (data.status_code === "ALREADY_CHECKED_IN") {
        stampClass = "stamp-already";
        stampText = "! ALREADY CHECKED IN";
      }

      const details = [];
      if (data.participant_name) {
        details.push(
          `<div><strong>Passenger:</strong> ${escapeHtml(data.participant_name)} (${escapeHtml(data.participant_campus_code)})</div>`
        );
      }
      if (data.gate_label) {
        details.push(
          `<div><strong>Gate:</strong> ${escapeHtml(data.gate_label)} // ${escapeHtml(data.session_code)}</div>`
        );
      }
      if (data.seat_number) {
        details.push(`<div><strong>Seat:</strong> #${escapeHtml(data.seat_number)}</div>`);
      }
      if (data.checked_in_count !== null && data.checked_in_count !== undefined) {
        details.push(
          `<div><strong>Gate Count:</strong> ${escapeHtml(data.checked_in_count)} / ${escapeHtml(data.max_seats)}</div>`
        );
      }
      if (data.checked_in_at) {
        details.push(`<div><strong>Boarded At:</strong> ${escapeHtml(formatUtcShort(data.checked_in_at))}</div>`);
      }

      resultPanel.innerHTML = `
        <div class="${stampClass} gate-heading">${stampText}</div>
        <div style="font-size:0.98rem;">${escapeHtml(data.message)}</div>
        <div class="mono" style="font-size:0.82rem;color:var(--muted);display:grid;gap:0.2rem;">
          ${details.join("")}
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
        if (data.status_code === "BOARDED") {
          codeInput.value = "";
        }
        codeInput.focus();
      } catch (_err) {
        renderOutcome({
          status_code: "DENIED_NETWORK",
          message: "Network error contacting Gate Control. Check server connection and retry.",
        });
      } finally {
        submitBtn.disabled = false;
      }
    });

    // Optional Camera QR Scanner using native BarcodeDetector when available
    const camBtn = document.getElementById("kiosk-cam-btn");
    const camContainer = document.getElementById("kiosk-cam-container");
    const camStatus = document.getElementById("kiosk-cam-status");
    const videoEl = document.getElementById("kiosk-video");
    let mediaStream = null;
    let scanTimer = null;

    function stopCamera() {
      if (scanTimer) {
        clearInterval(scanTimer);
        scanTimer = null;
      }
      if (mediaStream) {
        mediaStream.getTracks().forEach((t) => t.stop());
        mediaStream = null;
      }
      if (camContainer) camContainer.hidden = true;
      if (camBtn) camBtn.textContent = "Use Camera Scanner (QR)";
    }

    if (camBtn && camContainer && videoEl) {
      camBtn.addEventListener("click", async () => {
        if (mediaStream) {
          stopCamera();
          return;
        }
        if (!("BarcodeDetector" in window) || !navigator.mediaDevices?.getUserMedia) {
          camContainer.hidden = false;
          if (camStatus) {
            camStatus.textContent =
              "Camera QR decoding is unavailable in this browser. Type the 6-character pass code above.";
          }
          return;
        }
        try {
          mediaStream = await navigator.mediaDevices.getUserMedia({
            video: { facingMode: "environment" },
          });
          videoEl.srcObject = mediaStream;
          await videoEl.play();
          camContainer.hidden = false;
          camBtn.textContent = "Stop Camera";
          if (camStatus) camStatus.textContent = "Point camera at participant QR pass...";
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
            } catch (_scanErr) {
              // Ignore single-frame decode misses
            }
          }, 400);
        } catch (_camErr) {
          camContainer.hidden = false;
          if (camStatus) {
            camStatus.textContent =
              "Camera permission declined or no camera found. Type the 6-character code manually.";
          }
        }
      });
    }
  }

  /* -------------------------------------------------------------
   * 3. Organizer Live Dashboard: 2s Polling, Stale Banner & Seat Map
   * ------------------------------------------------------------- */
  function initOrganizerDashboard() {
    const dash = document.getElementById("organizer-dashboard");
    if (!dash) return;

    const pollMs = Number(dash.dataset.pollMs || 2000);
    const liveBar = document.getElementById("live-status-bar");
    const liveBadge = document.getElementById("live-status-badge");
    const lastUpdateEl = document.getElementById("last-update-label");
    const staleWarningEl = document.getElementById("stale-warning-text");
    const retryBtn = document.getElementById("poll-retry-btn");

    let lastSuccessMs = Date.now();
    let previousOccupied = {};

    function updateFreshnessLabel() {
      const ageSec = Math.floor((Date.now() - lastSuccessMs) / 1000);
      if (ageSec > 5) {
        if (liveBar) liveBar.classList.add("stale");
        if (liveBadge) {
          liveBadge.className = "badge badge-red mono";
          liveBadge.textContent = "▲ DISCONNECTED / STALE";
        }
        if (staleWarningEl) {
          staleWarningEl.hidden = false;
          staleWarningEl.textContent = `Connection lost or delayed (${ageSec}s since last successful sync). Counts may be stale.`;
        }
      }
    }

    function renderSummary(data) {
      lastSuccessMs = Date.now();
      if (liveBar) liveBar.classList.remove("stale");
      if (liveBadge) {
        liveBadge.className = "badge badge-green mono";
        liveBadge.textContent = "● LIVE SYNC (2s)";
      }
      if (staleWarningEl) staleWarningEl.hidden = true;
      if (lastUpdateEl) {
        lastUpdateEl.textContent = `Last successful update: ${formatUtcShort(data.server_utc)}`;
      }

      if (data.totals) {
        renderSplitFlap(document.getElementById("total-boarded-flap"), data.totals.total_boarded, 2);
        renderSplitFlap(document.getElementById("total-cap-flap"), data.totals.total_capacity, 2);
        renderSplitFlap(document.getElementById("total-rem-flap"), data.totals.total_remaining, 2);
      }

      (data.sessions || []).forEach((s) => {
        renderSplitFlap(document.getElementById(`flap-boarded-${s.id}`), s.checked_in_count, 2);
        renderSplitFlap(document.getElementById(`flap-cap-${s.id}`), s.max_seats, 2);
        const remEl = document.getElementById(`rem-label-${s.id}`);
        if (remEl) {
          remEl.textContent = s.is_full ? "FULL (0 left)" : `${s.remaining_seats} seats remaining`;
        }
        const seatGrid = document.getElementById(`seat-map-${s.id}`);
        if (seatGrid) {
          const prevSet = new Set(previousOccupied[s.id] || []);
          const curSet = new Set(s.occupied_seats || []);
          seatGrid.innerHTML = "";
          for (let seat = 1; seat <= s.max_seats; seat += 1) {
            const cell = document.createElement("div");
            const isOcc = curSet.has(seat);
            cell.className = "seat-cell mono" + (isOcc ? " occupied" : "");
            if (isOcc && !prevSet.has(seat)) {
              cell.classList.add("newly-lit");
            }
            cell.textContent = String(seat).padStart(2, "0");
            cell.title = isOcc ? `Seat #${seat}: Boarded` : `Seat #${seat}: Open`;
            seatGrid.appendChild(cell);
          }
          previousOccupied[s.id] = s.occupied_seats || [];
        }
      });

      const tbody = document.getElementById("recent-checkins-body");
      if (tbody) {
        const rows = data.recent_checkins || [];
        if (rows.length === 0) {
          tbody.innerHTML =
            '<tr><td colspan="6" class="mono" style="color:var(--muted);text-align:center;">No check-in records match current filters.</td></tr>';
        } else {
          tbody.innerHTML = rows
            .map(
              (r) => `
              <tr>
                <td class="mono">${escapeHtml(formatUtcShort(r.checked_in_at))}</td>
                <td class="mono">${escapeHtml(r.public_id)}</td>
                <td><strong>${escapeHtml(r.participant_name)}</strong> <span class="mono" style="color:var(--muted);">(${escapeHtml(r.participant_campus_code)})</span></td>
                <td class="mono">Gate ${escapeHtml(r.gate_label)} // ${escapeHtml(r.session_code)}</td>
                <td class="mono">#${escapeHtml(r.seat_number)}</td>
                <td class="mono">${escapeHtml(r.checked_in_by)}</td>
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
        updateFreshnessLabel();
        if (liveBar) liveBar.classList.add("stale");
        if (liveBadge) {
          liveBadge.className = "badge badge-red mono";
          liveBadge.textContent = "▲ DISCONNECTED / STALE";
        }
        if (staleWarningEl) {
          const ageSec = Math.floor((Date.now() - lastSuccessMs) / 1000);
          staleWarningEl.hidden = false;
          staleWarningEl.textContent = `Live poll failed (${ageSec}s since last update). Retrying automatically...`;
        }
      }
    }

    if (retryBtn) {
      retryBtn.addEventListener("click", fetchLiveSummary);
    }

    fetchLiveSummary();
    setInterval(fetchLiveSummary, pollMs);
    setInterval(updateFreshnessLabel, 1000);
  }

  document.addEventListener("DOMContentLoaded", () => {
    initParticipantPass();
    initKiosk();
    initOrganizerDashboard();
  });
})();
