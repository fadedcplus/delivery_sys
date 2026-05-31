/**
 * simulation.js — менеджер нескольких одновременных симуляций курьеров.
 *
 * Архитектура:
 *   SimEngine — глобальный менеджер (singleton).
 *   SimEngine.launch(orderId, ...) — создаёт/восстанавливает экземпляр для заказа.
 *   Каждый экземпляр хранится в SimEngine.instances[orderId].
 *   Каждый экземпляр сохраняет своё состояние в localStorage под ключом
 *   'dsim_<orderId>'.
 *
 * Время — реальное (Date.now()), симуляция не зависит от активности вкладки.
 * setInterval работает в фоне; rAF используется только для плавной анимации.
 */

window.SimEngine = (function () {

  var TICK_MS       = 250;
  var KEY_PREFIX    = 'dsim_v1_';
  var KEY_ALL       = 'dsim_v1_active_ids';

  // Палитра цветов курьеров (до 8 одновременных)
  var COURIER_COLORS = [
    '#1a56db', // синий
    '#dc2626', // красный
    '#d97706', // оранжевый
    '#7c3aed', // фиолетовый
    '#059669', // зелёный
    '#0891b2', // голубой
    '#be185d', // розовый
    '#92400e', // коричневый
  ];

  // Глобальные колбэки
  var _cbUpdate  = null;   // onUpdate(orderId, state, calc)
  var _cbFinish  = null;   // onFinish(orderId, elapsed)
  var _cbRestore = null;   // onRestore(instances)

  // Реестр активных экземпляров { orderId: instance }
  var instances = {};

  // ════════════════════════════════════════════════════════
  // МАТЕМАТИКА
  // ════════════════════════════════════════════════════════

  function _hav(p1, p2) {
    var R  = 6371;
    var d1 = (p2[0] - p1[0]) * Math.PI / 180;
    var d2 = (p2[1] - p1[1]) * Math.PI / 180;
    var a  = Math.sin(d1/2)*Math.sin(d1/2) +
             Math.cos(p1[0]*Math.PI/180)*Math.cos(p2[0]*Math.PI/180)*
             Math.sin(d2/2)*Math.sin(d2/2);
    return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1-a));
  }

  function _polyLen(pts) {
    var len = 0;
    for (var i = 1; i < pts.length; i++) len += _hav(pts[i-1], pts[i]);
    return len;
  }

  function _posAt(pts, km) {
    if (!pts || !pts.length) return { lat: 0, lon: 0, idx: 0 };
    var cum = 0;
    for (var i = 1; i < pts.length; i++) {
      var d = _hav(pts[i-1], pts[i]);
      if (cum + d >= km) {
        var t = d > 0 ? (km - cum) / d : 0;
        return {
          lat: pts[i-1][0] + (pts[i][0] - pts[i-1][0]) * t,
          lon: pts[i-1][1] + (pts[i][1] - pts[i-1][1]) * t,
          idx: i,
        };
      }
      cum += d;
    }
    var last = pts[pts.length - 1];
    return { lat: last[0], lon: last[1], idx: pts.length - 1 };
  }

  function _buildPoly(waypoints, segGeoms) {
    var roadPts = [], segStarts = [];
    if (!segGeoms || !segGeoms.length) {
      for (var i = 0; i < waypoints.length; i++) {
        segStarts.push(roadPts.length);
        roadPts.push([waypoints[i].lat, waypoints[i].lon]);
      }
      if (waypoints.length > 1) roadPts.push([waypoints[0].lat, waypoints[0].lon]);
      return { roadPts: roadPts, segStarts: segStarts, totalLen: _polyLen(roadPts) };
    }
    for (var j = 0; j < segGeoms.length; j++) {
      segStarts.push(roadPts.length);
      var g = segGeoms[j];
      if (!g || g.length < 2) {
        if (waypoints[j])   roadPts.push([waypoints[j].lat,   waypoints[j].lon]);
        if (waypoints[j+1]) roadPts.push([waypoints[j+1].lat, waypoints[j+1].lon]);
        continue;
      }
      for (var k = (j === 0 ? 0 : 1); k < g.length; k++) roadPts.push(g[k]);
    }
    return { roadPts: roadPts, segStarts: segStarts, totalLen: _polyLen(roadPts) };
  }

  // ════════════════════════════════════════════════════════
  // ЭКЗЕМПЛЯР СИМУЛЯЦИИ
  // ════════════════════════════════════════════════════════

  /**
   * Создаёт экземпляр симуляции для одного заказа.
   * colorIdx — индекс в палитре COURIER_COLORS.
   */
  function _createInstance(orderId, colorIdx) {
    var storageKey = KEY_PREFIX + orderId;
    var intervalId = null;
    var rafId      = null;

    var state = {
      active:    false,
      paused:    false,
      finished:  false,
      orderId:   orderId,
      colorIdx:  colorIdx || 0,
      roadPts:   [],
      segStarts: [],
      totalLen:  0,
      segments:  [],
      waypoints: [],
      speed:     3,
      kmh:       50,
      startTs:   null,
      pausedAt:  null,
      pausedMs:  0,
    };

    // ── storage ───────────────────────────────────────────
    function _save() {
      try { localStorage.setItem(storageKey, JSON.stringify(state)); } catch(e) {}
    }
    function _loadState() {
      try {
        var raw = localStorage.getItem(storageKey);
        if (!raw) return false;
        var p = JSON.parse(raw);
        if (!p || !p.active || !Array.isArray(p.roadPts) || p.roadPts.length < 2) return false;
        if (typeof p.startTs !== 'number') return false;
        state = p;
        return true;
      } catch(e) { return false; }
    }
    function _clearStorage() {
      try { localStorage.removeItem(storageKey); } catch(e) {}
    }

    // ── расчёт позиции ────────────────────────────────────
    function calc() {
      if (!state.active || !state.startTs) return null;
      var now     = Date.now();
      var pMs     = state.paused
        ? (now - (state.pausedAt || now)) + (state.pausedMs || 0)
        : (state.pausedMs || 0);
      var actMs   = Math.max(0, now - state.startTs - pMs);
      var simSec  = actMs / 1000 * (state.speed || 3);
      var covered = Math.min(state.totalLen, ((state.kmh || 50) / 3600) * simSec);
      var left    = Math.max(0, state.totalLen - covered);
      var etaSec  = left > 0 ? left / ((state.kmh||50) * (state.speed||3) / 3600) : 0;
      var pos     = _posAt(state.roadPts, covered);
      return {
        covered:  covered,
        left:     left,
        etaSec:   etaSec,
        pos:      pos,
        elapsed:  actMs / 1000,
        progress: state.totalLen > 0 ? covered / state.totalLen : 0,
        done:     covered >= state.totalLen - 0.0001,
      };
    }

    // ── тики ──────────────────────────────────────────────
    function _tick() {
      if (!state.active || state.paused || state.finished) return;
      var c = calc();
      if (!c) return;
      if (c.done) { _doFinish(c.elapsed); return; }
      if (_cbUpdate) {
        try { _cbUpdate(orderId, state, c); } catch(e) { console.error('cbUpdate', orderId, e); }
      }
    }

    function _rafLoop() {
      _tick();
      if (state.active && !state.paused && !state.finished && !document.hidden) {
        rafId = requestAnimationFrame(_rafLoop);
      }
    }

    function _startLoops() {
      if (intervalId) clearInterval(intervalId);
      intervalId = setInterval(_tick, TICK_MS);
      if (!document.hidden) {
        if (rafId) cancelAnimationFrame(rafId);
        rafId = requestAnimationFrame(_rafLoop);
      }
    }

    function _stopLoops() {
      if (intervalId) { clearInterval(intervalId); intervalId = null; }
      if (rafId)      { cancelAnimationFrame(rafId); rafId = null; }
    }

    function _doFinish(elapsed) {
      state.finished = true;
      state.active   = false;
      _save();
      _stopLoops();
      _unregisterActive(orderId);
      if (_cbFinish) {
        try { _cbFinish(orderId, elapsed); } catch(e) { console.error('cbFinish', orderId, e); }
      }
    }

    // ── публичные методы экземпляра ────────────────────────
    function start(waypoints, segments, segGeoms, speed) {
      _stopLoops();
      var built       = _buildPoly(waypoints, segGeoms);
      state.active    = true;
      state.paused    = false;
      state.finished  = false;
      state.waypoints = waypoints;
      state.segments  = segments || [];
      state.roadPts   = built.roadPts;
      state.segStarts = built.segStarts;
      state.totalLen  = built.totalLen;
      state.speed     = speed || 3;
      state.startTs   = Date.now();
      state.pausedMs  = 0;
      state.pausedAt  = null;
      _save();
      _registerActive(orderId);
      _startLoops();
      return state;
    }

    function pause() {
      if (!state.active || state.finished) return state.paused;
      if (!state.paused) {
        state.paused   = true;
        state.pausedAt = Date.now();
        _stopLoops();
      } else {
        state.pausedMs += Date.now() - (state.pausedAt || Date.now());
        state.pausedAt  = null;
        state.paused    = false;
        _startLoops();
      }
      _save();
      return state.paused;
    }

    function stop() {
      _stopLoops();
      _clearStorage();
      _unregisterActive(orderId);
      state = {
        active: false, paused: false, finished: true,
        orderId: orderId, colorIdx: state.colorIdx,
        roadPts: [], segStarts: [], totalLen: 0,
        segments: [], waypoints: [], speed: 3, kmh: 50,
        startTs: null, pausedAt: null, pausedMs: 0,
      };
    }

    function setSpeed(v) {
      if (!state.active || state.finished || !v) return;
      var c = calc();
      if (!c) return;
      var pMs        = state.paused
        ? (Date.now() - (state.pausedAt||Date.now())) + (state.pausedMs||0)
        : (state.pausedMs||0);
      var newActMs   = c.covered / ((state.kmh||50) / 3600 * v) * 1000;
      state.startTs  = Date.now() - newActMs - pMs;
      state.speed    = v;
      _save();
    }

    function restore() {
      var ok = _loadState();
      if (!ok || state.finished || !state.active) { _clearStorage(); return false; }
      var c = calc();
      if (!c) { _clearStorage(); return false; }
      if (c.done) { _doFinish(c.elapsed); return true; }
      _startLoops();
      return true;
    }

    function getState()     { return state; }
    function getColor()     { return COURIER_COLORS[state.colorIdx % COURIER_COLORS.length]; }
    function isActive()     { return state.active && !state.finished; }

    return {
      start:      start,
      pause:      pause,
      stop:       stop,
      setSpeed:   setSpeed,
      restore:    restore,
      calc:       calc,
      getState:   getState,
      getColor:   getColor,
      isActive:   isActive,
    };
  }

  // ════════════════════════════════════════════════════════
  // РЕЕСТР АКТИВНЫХ СИМУЛЯЦИЙ В localStorage
  // ════════════════════════════════════════════════════════

  function _getActiveIds() {
    try {
      var raw = localStorage.getItem(KEY_ALL);
      if (!raw) return [];
      return JSON.parse(raw) || [];
    } catch(e) { return []; }
  }

  function _registerActive(orderId) {
    var ids = _getActiveIds();
    if (ids.indexOf(orderId) === -1) ids.push(orderId);
    try { localStorage.setItem(KEY_ALL, JSON.stringify(ids)); } catch(e) {}
  }

  function _unregisterActive(orderId) {
    var ids = _getActiveIds().filter(function(id) { return id !== orderId; });
    try { localStorage.setItem(KEY_ALL, JSON.stringify(ids)); } catch(e) {}
    delete instances[orderId];
  }

  // ════════════════════════════════════════════════════════
  // МЕНЕДЖЕР — ПУБЛИЧНЫЙ API
  // ════════════════════════════════════════════════════════

  /**
   * Запускает симуляцию для заказа.
   * Если уже есть — перезапускает.
   */
  function launch(orderId, waypoints, segments, segGeoms, speed) {
    if (instances[orderId]) {
      instances[orderId].stop();
    }
    var colorIdx        = Object.keys(instances).length % COURIER_COLORS.length;
    var inst            = _createInstance(orderId, colorIdx);
    instances[orderId]  = inst;
    inst.start(waypoints, segments, segGeoms, speed);
    return inst;
  }

  /**
   * Останавливает симуляцию для заказа.
   */
  function stopOne(orderId) {
    if (instances[orderId]) {
      instances[orderId].stop();
      delete instances[orderId];
    }
  }

  /**
   * Останавливает все симуляции.
   */
  function stopAll() {
    Object.keys(instances).forEach(function(id) {
      instances[id].stop();
    });
    instances = {};
    try { localStorage.removeItem(KEY_ALL); } catch(e) {}
  }

  /**
   * Пауза/возобновление для одного заказа.
   */
  function pauseOne(orderId) {
    if (instances[orderId]) return instances[orderId].pause();
    return false;
  }

  /**
   * Изменить скорость для одного заказа.
   */
  function setSpeedOne(orderId, v) {
    if (instances[orderId]) instances[orderId].setSpeed(v);
  }

  /**
   * Восстанавливает все симуляции из localStorage.
   * Вызывается при загрузке страницы.
   * Возвращает массив восстановленных orderId.
   */
  function restoreAll() {
    var ids       = _getActiveIds();
    var restored  = [];
    var colorIdx  = 0;

    ids.forEach(function(orderId) {
      try {
        var inst = _createInstance(orderId, colorIdx);
        var ok   = inst.restore();
        if (ok && inst.isActive()) {
          instances[orderId] = inst;
          restored.push(orderId);
          colorIdx++;
        }
      } catch(e) {
        console.error('restore failed for order', orderId, e);
      }
    });

    if (restored.length && _cbRestore) {
      setTimeout(function() {
        try { _cbRestore(instances, restored); } catch(e) { console.error('cbRestore:', e); }
      }, 350);
    }

    return restored;
  }

  /**
   * visibilitychange — при возврате на вкладку обновляем все активные симуляции
   */
  document.addEventListener('visibilitychange', function() {
    if (document.hidden) return;
    Object.keys(instances).forEach(function(orderId) {
      var inst = instances[orderId];
      if (!inst || !inst.isActive()) return;
      var c = inst.calc();
      if (!c) return;
      if (c.done) return; // onFinish сработает в следующем тике
      if (_cbUpdate) {
        try { _cbUpdate(orderId, inst.getState(), c); } catch(e) {}
      }
    });
  });

  // Регистраторы колбэков
  function onUpdate(fn)  { _cbUpdate  = fn; }
  function onFinish(fn)  { _cbFinish  = fn; }
  function onRestore(fn) { _cbRestore = fn; }

  function getInstance(orderId) { return instances[orderId] || null; }
  function getInstances()       { return instances; }
  function getColors()          { return COURIER_COLORS; }
  function getActiveCount()     { return Object.keys(instances).length; }

  return {
    launch:       launch,
    stopOne:      stopOne,
    stopAll:      stopAll,
    pauseOne:     pauseOne,
    setSpeedOne:  setSpeedOne,
    restoreAll:   restoreAll,
    onUpdate:     onUpdate,
    onFinish:     onFinish,
    onRestore:    onRestore,
    getInstance:  getInstance,
    getInstances: getInstances,
    getColors:    getColors,
    getActiveCount: getActiveCount,
  };

})();
