/**
 * map.js — модуль управления картой Leaflet
 * Страница создания заказа.
 *
 * ОБНОВЛЕНО: отрисовка маршрута по реальным дорогам
 * (геометрия приходит от OSRM через backend).
 */

// ── Инициализация карты (центр — Астана) ─────────────────────
const map = L.map('main-map').setView([51.18, 71.45], 12);

L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  maxZoom: 19,
}).addTo(map);

// ── Слои карты ────────────────────────────────────────────────
let originMarker   = null;
let destMarker     = null;
let routeLayer     = null;   // основная линия дороги
let routeArrows    = null;   // стрелки направления
let waypointMarkers = [];

// ── Состояние: что выбираем при клике ─────────────────────────
let clickMode = 'origin'; // 'origin' | 'dest' | null

// ── Иконки маркеров ───────────────────────────────────────────
function createPinIcon(color) {
  return L.divIcon({
    className: '',
    html: `<div style="
      width:28px;height:28px;
      background:${color};
      border-radius:50% 50% 50% 0;
      transform:rotate(-45deg);
      border:3px solid white;
      box-shadow:0 3px 8px rgba(0,0,0,.3);
    "></div>`,
    iconSize:   [28, 28],
    iconAnchor: [14, 28],
    popupAnchor:[0, -30],
  });
}

function createNumberIcon(num, color) {
  return L.divIcon({
    className: '',
    html: `<div style="
      width:26px;height:26px;
      background:${color};
      border-radius:50%;
      border:3px solid white;
      box-shadow:0 2px 6px rgba(0,0,0,.35);
      display:flex;align-items:center;justify-content:center;
      color:#fff;font-size:11px;font-weight:700;
    ">${num}</div>`,
    iconSize:   [26, 26],
    iconAnchor: [13, 13],
    popupAnchor:[0, -16],
  });
}

// ── Клик на карту ─────────────────────────────────────────────
map.on('click', function(e) {
  const { lat, lng } = e.latlng;
  if (clickMode === 'origin') {
    setOriginPoint(lat, lng);
    clickMode = 'dest';
    document.getElementById('map-hint-text').textContent =
      'Теперь нажмите на карту — выберите точку доставки';
  } else if (clickMode === 'dest') {
    setDestPoint(lat, lng);
    clickMode = null;
    document.getElementById('map-hint').style.display = 'none';
  }
});

function setOriginPoint(lat, lng) {
  if (originMarker) map.removeLayer(originMarker);
  originMarker = L.marker([lat, lng], { icon: createPinIcon('#1a56db') })
    .addTo(map)
    .bindPopup(`<div class="map-popup-title">📦 Отправление</div>
                <div class="map-popup-detail">${lat.toFixed(5)}, ${lng.toFixed(5)}</div>`);
  document.getElementById('origin-lat').value = lat.toFixed(6);
  document.getElementById('origin-lon').value = lng.toFixed(6);
  if (!document.getElementById('origin-address').value)
    document.getElementById('origin-address').value =
      `${lat.toFixed(4)}, ${lng.toFixed(4)}`;
}

function setDestPoint(lat, lng) {
  if (destMarker) map.removeLayer(destMarker);
  destMarker = L.marker([lat, lng], { icon: createPinIcon('#dc2626') })
    .addTo(map)
    .bindPopup(`<div class="map-popup-title">🏁 Доставка</div>
                <div class="map-popup-detail">${lat.toFixed(5)}, ${lng.toFixed(5)}</div>`);
  document.getElementById('dest-lat').value  = lat.toFixed(6);
  document.getElementById('dest-lon').value  = lng.toFixed(6);
  if (!document.getElementById('dest-address').value)
    document.getElementById('dest-address').value =
      `${lat.toFixed(4)}, ${lng.toFixed(4)}`;

  if (originMarker) {
    const oLat = parseFloat(document.getElementById('origin-lat').value);
    const oLon = parseFloat(document.getElementById('origin-lon').value);
    map.fitBounds(L.latLngBounds([[oLat, oLon], [lat, lng]]), { padding: [50, 50] });
  }
}

// ── Очистка слоёв маршрута ────────────────────────────────────
function clearRouteFromMap() {
  if (routeLayer)  { map.removeLayer(routeLayer);  routeLayer  = null; }
  if (routeArrows) { map.removeLayer(routeArrows); routeArrows = null; }
  waypointMarkers.forEach(m => map.removeLayer(m));
  waypointMarkers = [];
}

/**
 * Отрисовывает маршрут на карте.
 *
 * @param {Array}  waypoints     — [{lat, lon, label}, ...]  ключевые точки
 * @param {Array}  segments      — [{distance_km, predicted_min, ...}]
 * @param {Array}  roadGeometry  — [[lat,lon], ...]  реальная геометрия дороги от OSRM
 */
function drawRoute(waypoints, segments, roadGeometry) {
  clearRouteFromMap();
  if (!waypoints || waypoints.length < 1) return;

  // ── Линия маршрута ──────────────────────────────────────────
  const routeCoords = (roadGeometry && roadGeometry.length > 1)
    ? roadGeometry                                // реальные дороги
    : waypoints.map(w => [w.lat, w.lon]);         // fallback: прямые

  const isRealRoad = roadGeometry && roadGeometry.length > 2;

  // Тень линии (чуть шире, полупрозрачная)
  L.polyline(routeCoords, {
    color: '#1a56db', weight: 7, opacity: 0.18
  }).addTo(map);

  // Основная линия
  routeLayer = L.polyline(routeCoords, {
    color:  '#1a56db',
    weight: 4,
    opacity: 0.92,
  }).addTo(map);

  // Стрелки направления (каждые ~30 точек)
  if (isRealRoad && routeCoords.length > 4) {
    const step     = Math.max(1, Math.floor(routeCoords.length / 12));
    const arrowPts = [];
    for (let i = step; i < routeCoords.length - 1; i += step) {
      arrowPts.push(routeCoords[i]);
    }
    // Маленькие chevron-маркеры вдоль дороги
    arrowPts.forEach(pt => {
      L.marker(pt, {
        icon: L.divIcon({
          className: '',
          html: `<div style="
            width:16px;height:16px;
            background:#1a56db;
            border-radius:50%;
            border:2px solid white;
            display:flex;align-items:center;justify-content:center;
          "><svg width="8" height="8" viewBox="0 0 8 8">
            <path d="M2 1 L6 4 L2 7" stroke="white" stroke-width="1.5"
                  fill="none" stroke-linecap="round"/>
          </svg></div>`,
          iconSize:   [16, 16],
          iconAnchor: [8, 8],
        }),
        interactive: false,
        zIndexOffset: -100,
      }).addTo(map);
    });
  }

  // ── Маркеры ключевых точек ──────────────────────────────────
  waypoints.forEach((w, i) => {
    const isFirst = i === 0;
    const isLast  = i === waypoints.length - 1;
    const color   = isFirst ? '#059669' : isLast ? '#dc2626' : '#7c3aed';
    const seg     = segments && segments[i] ? segments[i] : {};

    const popup = `
      <div class="map-popup-title">
        ${isFirst ? '🏭 Склад' : isLast ? '🏁 Финал' : `📍 Точка ${i + 1}`}
      </div>
      <div class="map-popup-detail">${w.label || ''}</div>
      <div class="map-popup-detail" style="color:#64748b">
        ${w.lat.toFixed(5)}, ${w.lon.toFixed(5)}
      </div>
      ${seg.predicted_min
        ? `<div class="map-popup-detail">
             ⏱ <strong>${seg.predicted_min} мин</strong> до след. точки
           </div>`
        : ''}
      ${seg.distance_km
        ? `<div class="map-popup-detail">📏 ${seg.distance_km} км по дороге</div>`
        : ''}
      ${isRealRoad
        ? `<div class="map-popup-detail" style="color:#059669;font-size:.75rem">
             ✅ Маршрут по реальным дорогам
           </div>`
        : ''}`;

    const marker = L.marker([w.lat, w.lon], {
      icon: createNumberIcon(isFirst ? '▲' : isLast ? '★' : i + 1, color),
      zIndexOffset: 500,
    }).addTo(map).bindPopup(popup);

    waypointMarkers.push(marker);
  });

  // ── Fit bounds ────────────────────────────────────────────
  const allPts = routeCoords.length > 1 ? routeCoords : waypoints.map(w => [w.lat, w.lon]);
  map.fitBounds(L.latLngBounds(allPts), { padding: [40, 40] });

  // Показываем тип маршрута в подсказке
  if (isRealRoad) {
    const hint = document.getElementById('map-hint');
    if (hint) {
      hint.style.display = '';
      document.getElementById('map-hint-text').textContent =
        '✅ Маршрут построен по реальным дорогам OpenStreetMap';
      hint.style.background = 'rgba(5,150,105,.8)';
      setTimeout(() => { hint.style.display = 'none'; }, 5000);
    }
  }
}

// ── Синхронизация полей ввода → маркеры ──────────────────────
['origin-lat', 'origin-lon'].forEach(id => {
  document.getElementById(id).addEventListener('change', () => {
    const lat = parseFloat(document.getElementById('origin-lat').value);
    const lon = parseFloat(document.getElementById('origin-lon').value);
    if (!isNaN(lat) && !isNaN(lon)) setOriginPoint(lat, lon);
  });
});
['dest-lat', 'dest-lon'].forEach(id => {
  document.getElementById(id).addEventListener('change', () => {
    const lat = parseFloat(document.getElementById('dest-lat').value);
    const lon = parseFloat(document.getElementById('dest-lon').value);
    if (!isNaN(lat) && !isNaN(lon)) setDestPoint(lat, lon);
  });
});

// ── Получение геометрии маршрута по реальным дорогам (OSRM) ──
async function fetchRoadGeometry(points) {
  if (!points || points.length < 2) return null;
  try {
    var coords = points.map(function(p) { return p.lon + ',' + p.lat; }).join(';');
    var url = 'https://router.project-osrm.org/route/v1/driving/' + coords
            + '?overview=full&geometries=geojson&steps=false';
    var resp = await fetch(url);
    if (!resp.ok) return null;
    var data = await resp.json();
    if (data.code !== 'Ok' || !data.routes || !data.routes[0]) return null;
    // GeoJSON coords: [lon, lat] → Leaflet: [lat, lon]
    return data.routes[0].geometry.coordinates.map(function(c) { return [c[1], c[0]]; });
  } catch (e) { return null; }
}

window.fetchRoadGeometry  = fetchRoadGeometry;
window.drawRoute         = drawRoute;
window.clearRouteFromMap = clearRouteFromMap;
