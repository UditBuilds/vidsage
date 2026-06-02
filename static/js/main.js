// =============================================================================
// VidSage — client interactions
// Tab switching, drag & drop, loading overlay, copy, accordions,
// checklist toggles, toast auto-dismiss, and back-to-top.
// =============================================================================

document.addEventListener("DOMContentLoaded", () => {
    initTabs();
    initDropzone();
    initPasteButton();
    initFormLoading();
    initCopyNotes();
    initCopyUrl();
    initAccordions();
    initChecklist();
    initToasts();
    initBackToTop();
});

// -----------------------------------------------------------------------------
// Tab switching (URL / Upload)
// -----------------------------------------------------------------------------
function initTabs() {
    const tabs = document.querySelectorAll(".tab");
    const panels = document.querySelectorAll(".tab-panel");
    if (!tabs.length) return;

    tabs.forEach((tab) => {
        tab.addEventListener("click", () => {
            const target = tab.dataset.tab;

            tabs.forEach((t) => t.classList.toggle("active", t === tab));
            panels.forEach((p) =>
                p.classList.toggle("active", p.dataset.panel === target)
            );

            // Clear the inactive field so empty values don't reach the server.
            const urlInput = document.getElementById("video_url");
            const fileInput = document.getElementById("video_file");
            if (target === "url" && fileInput) {
                fileInput.value = "";
                resetDropzoneLabel();
            } else if (target === "upload" && urlInput) {
                urlInput.value = "";
            }
        });
    });
}

// -----------------------------------------------------------------------------
// Drag & drop file zone
// -----------------------------------------------------------------------------
function initDropzone() {
    const dropzone = document.getElementById("dropzone");
    const fileInput = document.getElementById("video_file");
    if (!dropzone || !fileInput) return;

    dropzone.addEventListener("click", () => fileInput.click());

    ["dragenter", "dragover"].forEach((evt) =>
        dropzone.addEventListener(evt, (e) => {
            e.preventDefault();
            dropzone.classList.add("dragover");
        })
    );

    ["dragleave", "drop"].forEach((evt) =>
        dropzone.addEventListener(evt, (e) => {
            e.preventDefault();
            dropzone.classList.remove("dragover");
        })
    );

    dropzone.addEventListener("drop", (e) => {
        if (e.dataTransfer.files.length) {
            fileInput.files = e.dataTransfer.files;
            showFilename(fileInput.files[0].name);
        }
    });

    fileInput.addEventListener("change", () => {
        if (fileInput.files.length) {
            showFilename(fileInput.files[0].name);
        } else {
            resetDropzoneLabel();
        }
    });
}

function showFilename(name) {
    const el = document.getElementById("dz-filename");
    if (!el) return;
    el.textContent = "📎 " + name;
    el.hidden = false;
}

function resetDropzoneLabel() {
    const el = document.getElementById("dz-filename");
    if (el) {
        el.textContent = "";
        el.hidden = true;
    }
}

// -----------------------------------------------------------------------------
// Paste button (reads clipboard into the URL input)
// -----------------------------------------------------------------------------
function initPasteButton() {
    const btn = document.getElementById("paste-btn");
    const input = document.getElementById("video_url");
    if (!btn || !input) return;

    btn.addEventListener("click", async () => {
        try {
            const text = await navigator.clipboard.readText();
            if (text) {
                input.value = text.trim();
                input.focus();
            }
        } catch (err) {
            // Clipboard API blocked — fall back to focusing the input.
            input.focus();
        }
    });
}

// -----------------------------------------------------------------------------
// Loading overlay on form submit
// -----------------------------------------------------------------------------
function initFormLoading() {
    const form = document.getElementById("extract-form");
    const overlay = document.getElementById("overlay");
    if (!form) return;

    form.addEventListener("submit", (e) => {
        const urlInput = document.getElementById("video_url");
        const fileInput = document.getElementById("video_file");
        const hasUrl = urlInput && urlInput.value.trim();
        const hasFile = fileInput && fileInput.files.length;

        if (!hasUrl && !hasFile) {
            e.preventDefault();
            flashToast("Please paste a URL or choose a file first.", "error");
            return;
        }

        if (overlay) overlay.classList.add("show");
    });
}

// -----------------------------------------------------------------------------
// Copy notes to clipboard
// -----------------------------------------------------------------------------
function initCopyNotes() {
    const btn = document.getElementById("copy-btn");
    if (!btn) return;

    btn.addEventListener("click", async () => {
        const parts = [];
        document
            .querySelectorAll("#content-summary, #content-notes, #content-actions")
            .forEach((el) => parts.push(el.innerText.trim()));
        const text = parts.join("\n\n");

        const label = btn.querySelector("span");
        const original = label ? label.textContent : "";

        try {
            await navigator.clipboard.writeText(text);
        } catch (err) {
            fallbackCopy(text);
        }

        if (label) {
            label.textContent = "Copied!";
            btn.classList.add("btn-primary");
            btn.classList.remove("btn-secondary");
            setTimeout(() => {
                label.textContent = original;
                btn.classList.add("btn-secondary");
                btn.classList.remove("btn-primary");
            }, 2000);
        }
    });
}

function fallbackCopy(text) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
        document.execCommand("copy");
    } catch (err) {
        /* no-op */
    }
    document.body.removeChild(ta);
}

// -----------------------------------------------------------------------------
// Copy the original video URL to clipboard
// -----------------------------------------------------------------------------
function initCopyUrl() {
    const btn = document.getElementById("copy-url-btn");
    if (!btn) return;

    const checkIcon =
        '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>';
    const original = btn.innerHTML;

    btn.addEventListener("click", async () => {
        const url = btn.dataset.url || "";
        try {
            await navigator.clipboard.writeText(url);
        } catch (err) {
            fallbackCopy(url);
        }
        btn.classList.add("copied");
        btn.innerHTML = checkIcon;
        setTimeout(() => {
            btn.classList.remove("copied");
            btn.innerHTML = original;
        }, 2000);
    });
}

// -----------------------------------------------------------------------------
// Accordion (key notes) — open by default, collapsible
// -----------------------------------------------------------------------------
function initAccordions() {
    document.querySelectorAll(".accordion-header").forEach((header) => {
        header.addEventListener("click", () => {
            header.closest(".accordion").classList.toggle("open");
        });
    });
}

// -----------------------------------------------------------------------------
// Checklist toggle (visual only)
// -----------------------------------------------------------------------------
function initChecklist() {
    document.querySelectorAll(".check-item").forEach((item) => {
        item.addEventListener("click", () => {
            item.classList.toggle("checked");
        });
    });
}

// -----------------------------------------------------------------------------
// Toasts — auto-dismiss after 4 seconds
// -----------------------------------------------------------------------------
function initToasts() {
    document.querySelectorAll(".toast").forEach((toast) => {
        scheduleToastDismiss(toast);
    });
}

function scheduleToastDismiss(toast, delay = 4000) {
    setTimeout(() => {
        toast.classList.add("hide");
        toast.addEventListener("animationend", () => toast.remove(), {
            once: true,
        });
    }, delay);
}

// Programmatically create a toast (used for client-side validation).
function flashToast(message, category = "error") {
    let wrap = document.getElementById("toast-wrap");
    if (!wrap) {
        wrap = document.createElement("div");
        wrap.className = "toast-wrap";
        wrap.id = "toast-wrap";
        document.body.appendChild(wrap);
    }

    const toast = document.createElement("div");
    toast.className = "toast " + category;
    toast.innerHTML =
        '<span class="toast-icon"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg></span>' +
        '<span class="toast-msg"></span>';
    toast.querySelector(".toast-msg").textContent = message;
    wrap.appendChild(toast);
    scheduleToastDismiss(toast);
}

// -----------------------------------------------------------------------------
// Back to top
// -----------------------------------------------------------------------------
function initBackToTop() {
    const btn = document.getElementById("back-to-top");
    if (!btn) return;

    window.addEventListener("scroll", () => {
        btn.classList.toggle("show", window.scrollY > 400);
    });

    btn.addEventListener("click", () => {
        window.scrollTo({ top: 0, behavior: "smooth" });
    });
}
