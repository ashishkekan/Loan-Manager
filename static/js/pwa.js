(() => {
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  let deferredPrompt;
  window.addEventListener("beforeinstallprompt", event => {
    event.preventDefault();
    deferredPrompt = event;
  });
  const install = document.getElementById("installPwa");
  if (install) install.addEventListener("click", async () => {
    if (!deferredPrompt) return;
    deferredPrompt.prompt();
    deferredPrompt = null;
  });
  const form = document.getElementById("offlineCollectionForm");
  const status = document.getElementById("offlineStatus");
  if (!form) return;
  const queueKey = "nexusloan-offline-collections";
  const queue = () => JSON.parse(localStorage.getItem(queueKey) || "[]");
  const save = entries => localStorage.setItem(queueKey, JSON.stringify(entries));
  const sync = async () => {
    const entries = queue();
    if (!entries.length) return;
    try {
      const response = await fetch("/mobile/offline-sync/", {
        method: "POST",
        headers: {"Content-Type": "application/json", "X-CSRFToken": document.cookie.split("csrftoken=")[1]?.split(";")[0] || ""},
        body: JSON.stringify({entries})
      });
      if (!response.ok) return;
      const result = await response.json();
      const failed = result.results.filter(item => item.status === "failed").map(item => entries.find(entry => entry.request_key === item.request_key)).filter(Boolean);
      save(failed);
      if (status) status.textContent = failed.length ? "Some entries remain queued." : "Offline entries synced.";
    } catch (_) {}
  };
  form.addEventListener("submit", event => {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(form).entries());
    data.request_key = crypto.randomUUID ? crypto.randomUUID() : "offline-" + Date.now();
    const entries = queue();
    entries.push(data);
    save(entries);
    if (status) status.textContent = "Saved on this device. It will sync when online.";
    sync();
  });
  window.addEventListener("online", sync);
  sync();
})();
