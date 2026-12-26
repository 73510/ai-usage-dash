(async () => {
  'use strict';
  // Runs once per page load, i.e. every time the dashboard window is opened.
  try {
    const response = await fetch('/api/update');
    if (!response.ok) return;
    const data = await response.json();
    if (!data.available) return;
    document.getElementById('update-text').textContent =
      `새 버전 ${data.latest}이 나왔습니다. 업데이트하세요. (현재 ${data.current})`;
    document.getElementById('update-link').href = data.url;
    document.getElementById('update-banner').hidden = false;
  } catch { /* offline: checked again on the next launch */ }
})();
