"""
Модуль интеграции с OSRM (Open Source Routing Machine).

OSRM — бесплатный роутер по реальным дорогам OpenStreetMap.
Используем публичный демо-сервер: router.project-osrm.org
Никаких API-ключей не требуется.

Два основных метода:
  - route(coords)      : маршрут между точками с геометрией
  - table(coords)      : матрица расстояний/времён между всеми парами точек
"""
import json
import math
import urllib.request
import urllib.parse
import urllib.error
from typing import List, Tuple, Dict, Any, Optional


# Публичный OSRM-сервер (только для разработки/диплома)
OSRM_BASE = "https://router.project-osrm.org"

# Таймаут запроса в секундах
REQUEST_TIMEOUT = 10


def _get(url: str) -> dict:
    """Выполняет GET-запрос и возвращает JSON."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "DeliverySystem/1.0"})
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.URLError as e:
        raise ConnectionError(f"OSRM недоступен: {e}") from e


def _coords_str(points: List[Tuple[float, float]]) -> str:
    """Преобразует список (lat, lon) в строку 'lon,lat;lon,lat' для OSRM."""
    # OSRM принимает координаты в порядке longitude,latitude
    return ";".join(f"{lon},{lat}" for lat, lon in points)


def get_route(
    points: List[Tuple[float, float]],
    profile: str = "driving",
) -> Dict[str, Any]:
    """
    Строит маршрут через все точки по реальным дорогам.

    Аргументы:
        points  -- список точек [(lat, lon), ...]
        profile -- профиль: "driving" | "walking" | "cycling"

    Возвращает словарь:
        geometry_coords  -- список [lat, lon] точек полилинии (реальная дорога)
        distance_km      -- суммарное расстояние по дорогам
        duration_min     -- суммарное время езды (OSRM estimation)
        legs             -- список отрезков с distance/duration каждого
    """
    if len(points) < 2:
        raise ValueError("Нужно минимум 2 точки для маршрута")

    coords = _coords_str(points)
    url = (
        f"{OSRM_BASE}/route/v1/{profile}/{coords}"
        f"?overview=full&geometries=geojson&steps=false&annotations=false"
    )

    data = _get(url)

    if data.get("code") != "Ok" or not data.get("routes"):
        raise ValueError(f"OSRM вернул ошибку: {data.get('code', 'unknown')}")

    route = data["routes"][0]

    # Геометрия: GeoJSON coordinates — список [lon, lat]
    # Переворачиваем в [lat, lon] для Leaflet
    raw_coords = route["geometry"]["coordinates"]
    geometry_coords = [[c[1], c[0]] for c in raw_coords]

    # Отрезки
    legs = []
    for leg in route.get("legs", []):
        legs.append({
            "distance_km": round(leg["distance"] / 1000, 3),
            "duration_min": round(leg["duration"] / 60, 1),
        })

    return {
        "geometry_coords": geometry_coords,   # для отрисовки на карте
        "distance_km":     round(route["distance"] / 1000, 3),
        "duration_min":    round(route["duration"] / 60, 1),
        "legs":            legs,
    }


def get_distance_matrix(
    points: List[Tuple[float, float]],
    profile: str = "driving",
) -> Dict[str, Any]:
    """
    Получает матрицу дорожных расстояний между всеми парами точек.
    Используется генетическим алгоритмом вместо формулы Хаверсина.

    Возвращает:
        distances -- матрица расстояний [i][j] в км
        durations -- матрица времён [i][j] в минутах
    """
    if len(points) < 2:
        raise ValueError("Нужно минимум 2 точки")

    coords = _coords_str(points)
    url = (
        f"{OSRM_BASE}/table/v1/{profile}/{coords}"
        f"?annotations=distance,duration"
    )

    data = _get(url)

    if data.get("code") != "Ok":
        raise ValueError(f"OSRM table error: {data.get('code')}")

    n = len(points)

    # Расстояния: OSRM возвращает в метрах
    raw_dist = data.get("distances", [])
    distances = [
        [raw_dist[i][j] / 1000 if raw_dist[i][j] is not None else 999.0
         for j in range(n)]
        for i in range(n)
    ]

    # Времена: OSRM возвращает в секундах
    raw_dur = data.get("durations", [])
    durations = [
        [raw_dur[i][j] / 60 if raw_dur[i][j] is not None else 9999.0
         for j in range(n)]
        for i in range(n)
    ]

    return {"distances": distances, "durations": durations}


def get_route_between_two(
    origin: Tuple[float, float],
    destination: Tuple[float, float],
    profile: str = "driving",
) -> Dict[str, Any]:
    """
    Удобная обёртка для маршрута между двумя точками.
    Возвращает то же что get_route(), но принимает два аргумента.
    """
    return get_route([origin, destination], profile)


def haversine_fallback(lat1, lon1, lat2, lon2) -> float:
    """
    Запасной расчёт расстояния по Хаверсину,
    если OSRM недоступен.
    """
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a  = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))
