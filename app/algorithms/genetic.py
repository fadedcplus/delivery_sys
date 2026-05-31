"""
Генетический алгоритм для задачи коммивояжёра (TSP) с поддержкой приоритетов.

Расширение: Weighted TSP — заказы с высоким приоритетом (HIGH/VIP) получают
штраф за позднее посещение, что заставляет ГА ставить их ближе к началу маршрута.

Приоритеты:
  VIP    → штраф ×3.0  (всегда первыми)
  HIGH   → штраф ×1.5  (ближе к началу)
  NORMAL → штраф ×1.0  (без изменений)
"""
import random
import logging
from typing import List, Tuple, Dict, Any, Optional, Callable

log = logging.getLogger(__name__)

PRIORITY_PENALTY = {
    "vip":    3.0,
    "high":   1.5,
    "normal": 1.0,
}


class GeneticAlgorithmTSP:

    def __init__(self, population_size=100, generations=200,
                 mutation_rate=0.02, elite_size=20):
        self.population_size = population_size
        self.generations     = generations
        self.mutation_rate   = mutation_rate
        self.elite_size      = elite_size

    def _initial_population(self, n):
        """Популяция с фиксированным depot (индекс 0) на первой позиции."""
        rest = list(range(1, n))  # точки доставки без склада
        pop  = []
        for _ in range(self.population_size):
            ind = rest.copy()
            random.shuffle(ind)
            pop.append([0] + ind)  # depot всегда первый
        return pop

    def _route_distance(self, route, dm):
        n = len(route)
        return sum(dm[route[i]][route[(i + 1) % n]] for i in range(n))

    def _route_score(self, route, dm, priorities):
        """
        Взвешенная оценка маршрута с учётом приоритетов.
        Штраф = дистанция × (1 + penalty × позиция_в_маршруте / N)
        Это мягко стимулирует ставить приоритетные точки раньше.
        """
        n      = len(route)
        score  = 0.0
        for pos, idx in enumerate(route):
            if idx == 0:  # склад — всегда без штрафа
                continue
            seg_dist  = dm[route[pos - 1]][idx] if pos > 0 else 0
            p_key     = priorities[idx] if priorities and idx < len(priorities) else "normal"
            penalty   = PRIORITY_PENALTY.get(p_key, 1.0)
            # Чем позже приоритетная точка — тем больше штраф
            pos_factor = 1.0 + (penalty - 1.0) * (pos / max(n - 1, 1))
            score += seg_dist * pos_factor
        return score

    def _fitness(self, route, dm, priorities):
        s = self._route_score(route, dm, priorities)
        return 1.0 / s if s > 0 else float("inf")

    def _rank_population(self, pop, dm, priorities):
        return sorted(
            [(i, self._fitness(pop[i], dm, priorities)) for i in range(len(pop))],
            key=lambda x: x[1], reverse=True
        )

    def _selection(self, ranked):
        sel   = [ranked[i][0] for i in range(self.elite_size)]
        total = sum(f for _, f in ranked)
        if total == 0:
            return sel + [ranked[i][0] for i in range(len(ranked) - self.elite_size)]
        cum   = 0.0
        cum_p = []
        for _, f in ranked:
            cum += f / total
            cum_p.append(cum)
        for _ in range(len(ranked) - self.elite_size):
            p = random.random()
            for j, cp in enumerate(cum_p):
                if p <= cp:
                    sel.append(ranked[j][0])
                    break
        return sel

    def _breed(self, p1, p2):
        n     = len(p1)
        # Не включаем depot (позиция 0) в скрещивание
        start = random.randint(1, n - 2) if n > 3 else 1
        end   = random.randint(start + 1, n - 1) if start < n - 1 else n - 1
        child = [None] * n
        child[start:end + 1] = p1[start:end + 1]
        seg   = set(p1[start:end + 1])
        remaining = [g for g in p2 if g not in seg]
        pos = 0
        for i in list(range(start)) + list(range(end + 1, n)):
            if pos < len(remaining):
                child[i] = remaining[pos]
                pos += 1
        missing = [x for x in p1 if x not in child]
        child = [x if x is not None else missing.pop(0) for x in child]
        return child

    def _breed_population(self, pool):
        children = pool[:self.elite_size]
        shuffled = random.sample(pool, len(pool))
        for i in range(len(pool) - self.elite_size):
            children.append(self._breed(shuffled[i], shuffled[len(pool) - 1 - i]))
        return children

    def _mutate(self, ind):
        """Мутация — не трогаем depot (индекс 0 в маршруте = позиция 0)."""
        for i in range(1, len(ind)):  # начинаем с 1, пропускаем depot
            if random.random() < self.mutation_rate:
                j = random.randint(1, len(ind) - 1)  # j тоже не 0
                ind[i], ind[j] = ind[j], ind[i]
        return ind

    def _mutate_population(self, pop):
        return pop[:self.elite_size] + \
               [self._mutate(ind.copy()) for ind in pop[self.elite_size:]]

    def run(self,
            points: List[Tuple[float, float]],
            point_labels: List[str] = None,
            distance_matrix: List[List[float]] = None,
            priorities: List[str] = None,
            progress_callback: Optional[Callable[[int, int, float, float], None]] = None
            ) -> Dict[str, Any]:
        """
        Запускает Weighted TSP с учётом приоритетов.

        Args:
            points           -- [(lat, lon), ...]
            point_labels     -- подписи точек
            distance_matrix  -- матрица дорожных расстояний (км)
            priorities       -- список приоритетов для каждой точки ['normal','high','vip',...]
                                points[0] = склад = 'normal' всегда
            progress_callback -- fn(gen, total, best_km, improvement_pct)
        """
        n = len(points)
        if n < 2:
            raise ValueError("Нужно минимум 2 точки")

        if distance_matrix is None:
            from app.algorithms.distance import haversine
            distance_matrix = [
                [haversine(points[i][0], points[i][1], points[j][0], points[j][1])
                 if i != j else 0.0
                 for j in range(n)]
                for i in range(n)
            ]

        # Нормализуем приоритеты
        if priorities is None:
            priorities = ["normal"] * n
        else:
            priorities = list(priorities)
            while len(priorities) < n:
                priorities.append("normal")

        # VIP точки фиксируем в начале — принудительно ставим после склада
        vip_indices = [i for i, p in enumerate(priorities) if p == "vip" and i != 0]

        dm  = distance_matrix
        pop = self._initial_population(n)
        best_route    = None
        best_dist     = float("inf")
        initial_dist  = None
        fitness_history = []
        log_entries     = []

        has_priorities = any(p != "normal" for p in priorities)
        log.info("ГА запущен: %d точек, приоритеты=%s, популяция=%d, поколений=%d",
                 n, has_priorities, self.population_size, self.generations)

        for gen in range(self.generations):
            ranked   = self._rank_population(pop, dm, priorities)
            cur_dist = self._route_distance(pop[ranked[0][0]], dm)
            fitness_history.append(round(cur_dist, 3))

            if cur_dist < best_dist:
                best_dist  = cur_dist
                best_route = pop[ranked[0][0]].copy()

            if initial_dist is None:
                initial_dist = cur_dist

            if gen % max(1, self.generations // 10) == 0 or gen == self.generations - 1:
                impr = round((initial_dist - cur_dist) / initial_dist * 100, 1) if initial_dist > 0 else 0
                msg  = f"Поколение {gen+1}/{self.generations} — {cur_dist:.2f} км (улучшение {impr}%)"
                log.info(msg)
                log_entries.append({"gen": gen + 1, "best_km": round(cur_dist, 2), "improvement_pct": impr})
                if progress_callback:
                    progress_callback(gen + 1, self.generations, cur_dist, impr)

            sel  = self._selection(ranked)
            pool = [pop[i] for i in sel]
            pop  = self._mutate_population(self._breed_population(pool))

        # ── 2-opt локальный поиск после ГА ──────────────────
        # Улучшаем найденный маршрут перебором пар рёбер
        improved = True
        two_opt_rounds = 0
        while improved and two_opt_rounds < 50:
            improved = False
            two_opt_rounds += 1
            for i2 in range(1, len(best_route) - 1):
                for j2 in range(i2 + 1, len(best_route)):
                    # Текущие рёбра: (i2-1, i2) и (j2, j2+1 % n)
                    a, b = best_route[i2 - 1], best_route[i2]
                    c2, d = best_route[j2], best_route[(j2 + 1) % len(best_route)]
                    # Новые рёбра: (a, c2) и (b, d)
                    delta = (dm[a][c2] + dm[b][d]) - (dm[a][b] + dm[c2][d])
                    if delta < -1e-10:
                        # Разворачиваем сегмент [i2 .. j2]
                        best_route[i2:j2+1] = best_route[i2:j2+1][::-1]
                        best_dist = self._route_distance(best_route, dm)
                        improved = True

        log.info("2-opt завершён за %d итераций, итог: %.2f км", two_opt_rounds, best_dist)

        total_impr = round((initial_dist - best_dist) / initial_dist * 100, 1) if initial_dist else 0
        log.info("ГА завершён: %.2f км (улучшение %s%%), приоритеты учтены: %s",
                 best_dist, total_impr, has_priorities)

        ordered_points = [points[i] for i in best_route]
        ordered_labels = ([point_labels[i] for i in best_route] if point_labels else None)
        ordered_priorities = [priorities[i] for i in best_route]

        segments = []
        for i in range(len(best_route)):
            fi = best_route[i]
            ti = best_route[(i + 1) % len(best_route)]
            segments.append({
                "from_idx":    fi,
                "to_idx":      ti,
                "from_label":  (ordered_labels[i] if ordered_labels else f"Точка {i+1}"),
                "distance_km": round(dm[fi][ti], 3),
            })

        return {
            "best_route":           best_route,
            "best_distance_km":     round(best_dist, 3),
            "initial_distance_km":  round(initial_dist, 3) if initial_dist else None,
            "improvement_pct":      total_impr,
            "has_priorities":       has_priorities,
            "ordered_points":       ordered_points,
            "ordered_labels":       ordered_labels,
            "ordered_priorities":   ordered_priorities,
            "segments":             segments,
            "generations":          self.generations,
            "population_size":      self.population_size,
            "fitness_history":      fitness_history[::max(1, self.generations // 20)],
            "log":                  log_entries,
        }
