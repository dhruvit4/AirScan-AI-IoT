function qualityBadgeClass(q) {
  if (!q) return "badge";
  const s = q.toLowerCase();
  if (s.includes("good")) return "badge good";
  if (s.includes("moderate")) return "badge moderate";
  return "badge unhealthy";
}

async function fetchJSON(url) {
  const res = await fetch(url, { cache: 'no-store' });
  if (!res.ok) return null;
  return await res.json();
}

function toFixedOrDash(v, d=2) {
  if (v === null || v === undefined || isNaN(v)) return "--";
  return Number(v).toFixed(d);
}

function renderLatest(latest) {
  if (!latest) return;
  const aqiValue = latest.aqi;

  document.getElementById('temp').textContent = toFixedOrDash(latest.temperature);
  document.getElementById('hum').textContent = toFixedOrDash(latest.humidity);
  document.getElementById('aqi').textContent = toFixedOrDash(aqiValue, 1);

  const qualityEl = document.getElementById('quality');
  qualityEl.textContent = latest.quality || '--';
  qualityEl.className = qualityBadgeClass(latest.quality);

  const qualityCard = document.getElementById('qualityCard');
  if (qualityCard) qualityCard.textContent = latest.quality || '--';

  // 🔔 Check AQI level and show warning if needed
  showAQIWarning(aqiValue);
}

function renderTable(items) {
  const tbody = document.querySelector('#recent-table tbody');
  tbody.innerHTML = '';
  (items || []).forEach((it) => {
    const tr = document.createElement('tr');
    const t = it.timestamp || it["timestamp"]; // CSV or Firestore
    tr.innerHTML = `
      <td>${t || ''}</td>
      <td>${toFixedOrDash(it.temperature)}</td>
      <td>${toFixedOrDash(it.humidity)}</td>
      <td>${toFixedOrDash(it.mq2)}</td>
      <td>${toFixedOrDash(it.mq9)}</td>
      <td>${toFixedOrDash(it.mq135)}</td>
      <td>${toFixedOrDash(it.no2)}</td>
      <td>${toFixedOrDash(it.aqi,1)}</td>
      <td>${it.quality || ''}</td>
    `;
    tbody.appendChild(tr);
  });
}

let chart;
function ensureChart(ctx, labels, aqi, temp, hum) {
  if (chart) {
    chart.data.labels = labels;
    chart.data.datasets[0].data = aqi;
    chart.data.datasets[1].data = temp;
    chart.data.datasets[2].data = hum;
    chart.update();
    return chart;
  }
  chart = new Chart(ctx, {
    type: 'line',
    data: {
      labels,
      datasets: [
        { label: 'AQI', data: aqi, borderColor: '#22c55e', tension: 0.25 },
        { label: 'Temp (°C)', data: temp, borderColor: '#60a5fa', tension: 0.25 },
        { label: 'Humidity (%)', data: hum, borderColor: '#f59e0b', tension: 0.25 },
      ]
    },
    options: {
      responsive: true,
      plugins: { legend: { labels: { color: '#e5e7eb' } } },
      scales: {
        x: { ticks: { color: '#9ca3af' }, grid: { color: '#1f2937' } },
        y: { ticks: { color: '#9ca3af' }, grid: { color: '#1f2937' } },
      }
    }
  });
  return chart;
}

async function refresh() {
  const latest = await fetchJSON(window.AIRSCAN.endpoints.latest);
  renderLatest(latest);

  const recent = await fetchJSON(window.AIRSCAN.endpoints.recent);
  renderTable(recent);

  const labels = (recent || []).map(r => (r.timestamp || '').replace('T', ' ').replace('Z','')).reverse();
  const aqi = (recent || []).map(r => r.aqi).reverse();
  const temp = (recent || []).map(r => r.temperature).reverse();
  const hum = (recent || []).map(r => r.humidity).reverse();
  const ctx = document.getElementById('trendChart').getContext('2d');
  ensureChart(ctx, labels, aqi, temp, hum);
}

// --- AQI Warning Popup ---
function showAQIWarning(aqi) {
  const box = document.getElementById("aqiWarning");
  if (!box) return;

  if (aqi > 200) {
    box.textContent = "🚨 Very Unhealthy Air Quality (AQI > 200)! Avoid going outside!";
    box.style.background = "#991b1b"; // darker red
    box.style.display = "block";
  } else if (aqi > 150) {
    box.textContent = "⚠️ Unhealthy Air Quality (AQI > 150)! Limit outdoor activity!";
    box.style.background = "#b91c1c";
    box.style.display = "block";
  } else {
    box.style.display = "none";
  }

  // Auto-hide after 10 seconds
  if (box.style.display === "block") {
    clearTimeout(window.aqiHideTimer);
    window.aqiHideTimer = setTimeout(() => {
      box.style.display = "none";
    }, 10000);
  }
}


document.addEventListener('DOMContentLoaded', () => {
  refresh();
  setInterval(refresh, 5000); // Poll every 5 seconds
  const input = document.getElementById('filterInput');
  if (input) {
    input.addEventListener('input', () => {
      const q = input.value.trim().toLowerCase();
      const rows = document.querySelectorAll('#recent-table tbody tr');
      rows.forEach(row => {
        const text = row.textContent.toLowerCase();
        row.style.display = text.includes(q) ? '' : 'none';
      });
    });
  }

  // Chatbot UI wiring
  const chatWindow = document.getElementById('chatWindow');
  const chatInput = document.getElementById('chatInput');
  const chatSend = document.getElementById('chatSend');
  const chatFab = document.getElementById('chatFab');
  const chatPopup = document.getElementById('chatPopup');
  const chatClose = document.getElementById('chatClose');

  function appendMessage(role, text) {
    if (!chatWindow) return;
    const row = document.createElement('div');
    const isYou = role.toLowerCase() === 'you';
    row.className = `chat-row ${isYou ? 'you' : 'bot'}`;
    const bubble = document.createElement('div');
    bubble.className = 'chat-bubble';
    bubble.textContent = text;
    row.appendChild(bubble);
    chatWindow.appendChild(row);
    chatWindow.scrollTop = chatWindow.scrollHeight;
  }

  async function sendChat() {
    const q = (chatInput && chatInput.value || '').trim();
    if (!q) return;
    appendMessage('You', q);
    if (chatInput) chatInput.value = '';
    try {
      const res = await fetch(window.AIRSCAN.endpoints.chat, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: q })
      });
      const data = await res.json();
      const answers = (data && data.answers) || ['No response'];
      answers.forEach(line => appendMessage('Bot', line));
    } catch (e) {
      appendMessage('Bot', 'Error contacting server.');
    }
  }

  if (chatSend) chatSend.addEventListener('click', sendChat);
  if (chatInput) chatInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') sendChat();
  });

  // Popup toggling
  function openChat() {
    if (chatPopup) chatPopup.style.display = 'block';
    setTimeout(() => { if (chatInput) chatInput.focus(); }, 50);
  }
  function closeChat() {
    if (chatPopup) chatPopup.style.display = 'none';
  }
  if (chatFab) chatFab.addEventListener('click', openChat);
  if (chatClose) chatClose.addEventListener('click', closeChat);
});


