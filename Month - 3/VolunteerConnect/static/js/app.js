(function () {
  let lastSuccessMs = Date.now();
  let isOffline = !navigator.onLine;

  function getCookie(name) {
    const m = document.cookie.match(new RegExp("(^| )" + name + "=([^;]+)"));
    return m ? decodeURIComponent(m[2]) : "";
  }

  function updateFreshnessUI() {
    const pill = document.getElementById("live-pill-btn");
    const text = document.getElementById("live-pill-text");
    const banner = document.getElementById("connection-banner");
    const bannerText = document.getElementById("connection-banner-text");
    const sec = Math.max(0, Math.floor((Date.now() - lastSuccessMs) / 1000));

    if (isOffline) {
      document.body.classList.add("is-stale");
      if (banner && bannerText) {
        bannerText.textContent = "You are offline · Showing last known data";
        banner.classList.remove("hidden");
      }
      if (pill && text) {
        pill.classList.add("is-stale");
        text.textContent = "Offline · Last updated " + sec + "s ago";
      }
      return;
    }

    if (sec > 15) {
      document.body.classList.add("is-stale");
      if (pill && text) {
        pill.classList.add("is-stale");
        text.textContent = "Last updated " + sec + "s ago · reconnecting…";
      }
      if (banner && bannerText) {
        const ts = new Date(lastSuccessMs).toLocaleTimeString();
        bannerText.textContent = "Showing last known data from " + ts + " · Retry";
        banner.classList.remove("hidden");
      }
    } else {
      document.body.classList.remove("is-stale");
      if (pill && text) {
        pill.classList.remove("is-stale");
        text.textContent = "● LIVE · Updated " + sec + "s ago";
      }
      if (banner) {
        banner.classList.add("hidden");
      }
    }
  }

  window.vcRefreshLive = function (btn) {
    if (btn) {
      const icon = btn.querySelector(".live-refresh");
      if (icon) {
        icon.classList.add("is-spinning");
        setTimeout(() => icon.classList.remove("is-spinning"), 300);
      }
    }
    const pillSlot = document.getElementById("live-pill-slot");
    if (pillSlot && window.htmx) {
      window.htmx.trigger(pillSlot, "load");
    }
    const board = document.getElementById("shift-board");
    if (board && window.htmx) {
      window.htmx.trigger(board, "htmx:trigger");
    }
  };

  function showToast(detail) {
    const region = document.getElementById("toast-region");
    if (!region || !detail || !detail.message) return;

    const toast = document.createElement("div");
    toast.className = "toast";

    const msg = document.createElement("span");
    msg.textContent = detail.message;
    toast.appendChild(msg);

    if (detail.undoUrl) {
      const undoBtn = document.createElement("button");
      undoBtn.type = "button";
      undoBtn.className = "btn btn-sm btn-primary";
      undoBtn.textContent = "Undo";
      undoBtn.addEventListener("click", function () {
        fetch(detail.undoUrl, {
          method: "POST",
          headers: {
            "X-CSRFToken": getCookie("csrftoken"),
            "HX-Request": "true"
          },
          credentials: "same-origin"
        }).then(() => {
          toast.remove();
          window.location.reload();
        });
      });
      toast.appendChild(undoBtn);
    }

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "btn btn-sm btn-ghost";
    closeBtn.textContent = "×";
    closeBtn.setAttribute("aria-label", "Dismiss notification");
    closeBtn.addEventListener("click", () => toast.remove());
    toast.appendChild(closeBtn);

    region.appendChild(toast);
    setTimeout(() => toast.remove(), 8000);
  }

  document.body.addEventListener("htmx:afterRequest", function (evt) {
    if (evt.detail && evt.detail.successful) {
      lastSuccessMs = Date.now();
      updateFreshnessUI();
    }
  });

  document.body.addEventListener("vcToast", function (evt) {
    showToast(evt.detail);
  });

  window.addEventListener("offline", function () {
    isOffline = true;
    updateFreshnessUI();
  });

  window.addEventListener("online", function () {
    isOffline = false;
    window.vcRefreshLive();
    updateFreshnessUI();
  });

  document.addEventListener("keydown", function (evt) {
    const tag = (evt.target && evt.target.tagName) || "";
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (evt.metaKey || evt.ctrlKey || evt.altKey) return;
    const key = evt.key.toLowerCase();
    if (key === "s" || key === "w") {
      const btn = document.querySelector('[data-shortcut="' + key + '"]');
      if (btn && !btn.disabled) {
        btn.click();
      }
    }
  });

  setInterval(updateFreshnessUI, 1000);
})();

function getThemeLabel(theme) {
  if (theme === "black") return "✨ Black";
  if (theme === "light") return "☀️ Light";
  return "🌙 Dark";
}

function setTheme(theme) {
  const valid = theme === "black" || theme === "light" ? theme : "dark";
  document.body.setAttribute("data-theme", valid);
  localStorage.setItem("theme", valid);
  const toggleBtn = document.getElementById("theme-toggle");
  if (toggleBtn) {
    toggleBtn.textContent = getThemeLabel(valid);
  }
}

function initThemeSwitcher() {
  const savedTheme = localStorage.getItem("theme") || "dark";
  setTheme(savedTheme);
  const toggleBtn = document.getElementById("theme-toggle");
  if (toggleBtn && !toggleBtn.dataset.themeBound) {
    toggleBtn.dataset.themeBound = "1";
    toggleBtn.addEventListener("click", () => {
      const current = document.body.getAttribute("data-theme") || "dark";
      const next = current === "dark" ? "black" : (current === "black" ? "light" : "dark");
      setTheme(next);
    });
  }
}

window.setTheme = setTheme;

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initThemeSwitcher);
} else {
  initThemeSwitcher();
}
