
// ── Кэш геокодинга в localStorage ────────────────────────
var _geocodeCache = (function() {
  var KEY = 'ds_geocode_cache';
  var TTL = 7 * 24 * 3600 * 1000; // 7 дней
  var mem = {};
  try {
    var raw = localStorage.getItem(KEY);
    if (raw) {
      var data = JSON.parse(raw);
      var now  = Date.now();
      Object.keys(data).forEach(function(k) {
        if (now - data[k].ts < TTL) mem[k] = data[k];
      });
    }
  } catch(e) {}

  function save() {
    try { localStorage.setItem(KEY, JSON.stringify(mem)); } catch(e) {}
  }

  return {
    get: function(q) { return mem[q] ? mem[q].v : null; },
    set: function(q, v) {
      mem[q] = { v: v, ts: Date.now() };
      // Ограничиваем размер кэша
      var keys = Object.keys(mem);
      if (keys.length > 200) {
        keys.sort(function(a,b){ return mem[a].ts - mem[b].ts; });
        delete mem[keys[0]];
      }
      save();
    }
  };
})();

/**
 * geocode.js — универсальный геокодинг через Nominatim (OpenStreetMap)
 *
 * Использование:
 *   initGeocoder(inputId, latId, lonId, mapInstance, markerRef, options)
 *
 * После вызова поле ввода получает автодополнение:
 *   - при печати появляется выпадающий список адресов
 *   - при выборе координаты заполняются автоматически
 *   - на карте ставится маркер
 */

const NOMINATIM_URL = 'https://nominatim.openstreetmap.org/search';

// Общий стиль для всех дропдаунов
const DROPDOWN_STYLE = [
  'position:absolute',
  'z-index:9999',
  'background:#fff',
  'border:1px solid #d1d5db',
  'border-radius:8px',
  'box-shadow:0 4px 16px rgba(0,0,0,.12)',
  'width:100%',
  'max-height:220px',
  'overflow-y:auto',
  'margin-top:2px',
].join(';');

const ITEM_BASE = [
  'padding:9px 12px',
  'cursor:pointer',
  'font-size:13px',
  'line-height:1.4',
  'border-bottom:1px solid #f3f4f6',
].join(';');

/**
 * Инициализирует геокодер на поле ввода.
 *
 * @param {string}  inputId   — id текстового поля адреса
 * @param {string}  latId     — id скрытого/обычного поля широты
 * @param {string}  lonId     — id скрытого/обычного поля долготы
 * @param {Object}  mapRef    — { get: () => leafletMap }  (геттер, т.к. карта может инициализироваться позже)
 * @param {Object}  markerRef — { value: leafletMarker | null }  (объект-обёртка для маркера)
 * @param {Object}  options   — { city: 'Астана', country: 'Казахстан', onSelect: fn }
 */
function initGeocoder(inputId, latId, lonId, mapRef, markerRef, options) {
  var input = document.getElementById(inputId);
  if (!input) return;

  options = options || {};
  var city    = options.city    || 'Астана';
  var country = options.country || 'Казахстан';
  var onSelect = options.onSelect || null;

  // Контейнер для позиционирования
  var wrapper = input.parentElement;
  if (!wrapper.style.position || wrapper.style.position === 'static') {
    wrapper.style.position = 'relative';
  }

  // Создаём дропдаун
  var dropdown = document.createElement('div');
  dropdown.style.cssText = DROPDOWN_STYLE + ';display:none';
  wrapper.appendChild(dropdown);

  var debounceTimer = null;
  var currentQuery  = '';

  // ── Ввод текста → поиск ─────────────────────────────────────
  input.addEventListener('input', function() {
    var val = this.value.trim();
    if (val.length < 3) { hideDropdown(); return; }
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(function() { doSearch(val); }, 380);
  });

  // Скрыть при потере фокуса (с задержкой чтобы успел сработать клик)
  input.addEventListener('blur', function() {
    setTimeout(hideDropdown, 200);
  });

  // Клавиатурная навигация
  input.addEventListener('keydown', function(e) {
    var items = dropdown.querySelectorAll('.gc-item');
    var active = dropdown.querySelector('.gc-item.active');
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      var next = active ? active.nextElementSibling : items[0];
      if (next) { if (active) active.classList.remove('active'); next.classList.add('active'); }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      var prev = active ? active.previousElementSibling : items[items.length - 1];
      if (prev) { if (active) active.classList.remove('active'); prev.classList.add('active'); }
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (active) active.click();
    } else if (e.key === 'Escape') {
      hideDropdown();
    }
  });

  // ── Поиск в Nominatim ───────────────────────────────────────
  async function doSearch(query) {
    currentQuery = query;
    var q = query + ', ' + city + ', ' + country;
    try {
      var resp = await fetch(
        NOMINATIM_URL + '?format=json&limit=6&addressdetails=1'
        + '&q=' + encodeURIComponent(q)
        + '&accept-language=ru',
        { headers: { 'Accept-Language': 'ru' } }
      );
      if (!resp.ok || query !== currentQuery) return;
      var results = await resp.json();
      showResults(results, query);
    } catch(e) { hideDropdown(); }
  }

  // ── Отображение результатов ─────────────────────────────────
  function showResults(results, query) {
    dropdown.innerHTML = '';
    if (!results.length) {
      dropdown.innerHTML = '<div style="' + ITEM_BASE + ';color:#94a3b8;cursor:default">Ничего не найдено</div>';
      dropdown.style.display = '';
      return;
    }
    results.forEach(function(r) {
      var item = document.createElement('div');
      item.className = 'gc-item';
      item.style.cssText = ITEM_BASE;

      // Подсветка совпадающих слов
      var displayName = formatAddress(r);
      item.innerHTML = '<div style="font-weight:500;color:#1e293b">' + highlight(displayName, query) + '</div>'
        + (r.address && r.address.road
          ? '<div style="font-size:11px;color:#94a3b8;margin-top:2px">'
            + [r.address.suburb, r.address.city || r.address.town].filter(Boolean).join(', ')
            + '</div>'
          : '');

      item.addEventListener('mouseenter', function() {
        dropdown.querySelectorAll('.gc-item').forEach(function(i){ i.classList.remove('active'); i.style.background=''; });
        this.classList.add('active');
        this.style.background = '#f0f9ff';
      });
      item.addEventListener('mouseleave', function() {
        this.style.background = '';
      });

      item.addEventListener('click', function() {
        var lat = parseFloat(r.lat);
        var lon = parseFloat(r.lon);
        input.value = displayName;
        var latEl = document.getElementById(latId);
        var lonEl = document.getElementById(lonId);
        if (latEl) latEl.value = lat.toFixed(6);
        if (lonEl) lonEl.value = lon.toFixed(6);
        hideDropdown();
        placeMarker(lat, lon, displayName);
        if (onSelect) onSelect(lat, lon, displayName);
      });

      dropdown.appendChild(item);
    });
    dropdown.style.display = '';
  }

  function hideDropdown() {
    dropdown.style.display = 'none';
    dropdown.innerHTML = '';
  }

  // ── Маркер на карту ─────────────────────────────────────────
  function placeMarker(lat, lon, label) {
    var m = mapRef.get ? mapRef.get() : mapRef;
    if (!m) return;
    if (markerRef.value) m.removeLayer(markerRef.value);
    markerRef.value = L.marker([lat, lon], {
      icon: L.divIcon({
        className: '',
        iconSize:   [28, 28],
        iconAnchor: [14, 28],
        popupAnchor:[0, -30],
        html: '<div style="width:28px;height:28px;background:#6366f1;border-radius:50% 50% 50% 0;'
            + 'transform:rotate(-45deg);border:3px solid white;box-shadow:0 3px 8px rgba(0,0,0,.3)"></div>',
      })
    }).addTo(m).bindPopup(label);
    m.setView([lat, lon], Math.max(m.getZoom(), 15), {animate: true});
  }

  // ── Утилиты ─────────────────────────────────────────────────
  function formatAddress(r) {
    var a = r.address || {};
    var parts = [];
    if (a.road)           parts.push(a.road);
    if (a.house_number)   parts.push(a.house_number);
    if (a.suburb)         parts.push(a.suburb);
    if (a.city || a.town) parts.push(a.city || a.town);
    return parts.length ? parts.join(', ') : r.display_name.split(',').slice(0,3).join(',');
  }

  function highlight(text, query) {
    var words = query.trim().split(/\s+/).filter(function(w){ return w.length > 1; });
    var result = text;
    words.forEach(function(w) {
      result = result.replace(
        new RegExp('(' + w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ')', 'gi'),
        '<mark style="background:#fef9c3;padding:0;border-radius:2px">$1</mark>'
      );
    });
    return result;
  }
}

// Экспортируем глобально
window.initGeocoder = initGeocoder;
