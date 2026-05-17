"""
BDD (Binary Decision Diagrams) — реализация с нуля
для задачи N ферзей на доске произвольного размера.

Архитектура:
  ┌─────────────────────────────────────┐
  │  BDD API (bdd_core.py-in-one-file)  │
  │  ├── BDDNode  – узел дерева         │
  │  ├── BDDManager – таблицы, кэши     │
  │  └── NQueensBDD – построение формул │
  └──────────────┬──────────────────────┘
                 │
  ┌──────────────▼──────────────────────┐
  │  Qt GUI (PyQt5 / PySide6)           │
  │  ├── MainWindow                     │
  │  ├── BDDGraphView (QGraphicsScene)  │
  │  └── BoardWidget (QPainter)         │
  └─────────────────────────────────────┘

Запуск:
    pip install PyQt5          # или PySide6
    python bdd_nqueens_qt.py
"""

from __future__ import annotations

# ─────────────────────────────────────────────────────────────────────────────
#  1.  ЯДРО BDD (без сторонних библиотек)
# ─────────────────────────────────────────────────────────────────────────────

from dataclasses import dataclass, field
from typing import Dict, Tuple, List, Optional, Iterator
import sys
import time

# ── Терминальные узлы ─────────────────────────────────────────────────────────
ZERO_ID = 0   # константа FALSE
ONE_ID  = 1   # константа TRUE


@dataclass(frozen=True)
class BDDNode:
    """
    Узел BDD.
      var   – индекс булевой переменной (None для терминалов)
      low   – потомок при var=0  (else-ветвь)
      high  – потомок при var=1  (then-ветвь)
      id    – уникальный идентификатор
    """
    var:  Optional[int]
    low:  int                # id потомка
    high: int                # id потомка
    id:   int


class BDDManager:
    """
    Центральный менеджер BDD.

    Реализует:
      • unique table          — разделение изоморфных подграфов
      • computed cache        — мемоизация Apply/Restrict/…
      • Shannon expansion     — apply(op, f, g)
      • стандартные операции  — AND, OR, NOT, XOR, ITE
      • подсчёт решений       — count_solutions(f)
      • перечисление решений  — enumerate_solutions(f)
      • переменные ферзей     — переменная q[r][c] = r*n + c
    """

    def __init__(self, n_vars: int) -> None:
        self.n_vars: int = n_vars

        # unique table: (var, low, high) -> node_id
        self._unique: Dict[Tuple[int, int, int], int] = {}

        # все узлы по id
        self._nodes: List[BDDNode] = []

        # терминальные узлы
        self._nodes.append(BDDNode(var=None, low=-1, high=-1, id=ZERO_ID))  # 0
        self._nodes.append(BDDNode(var=None, low=-1, high=-1, id=ONE_ID))   # 1

        # computed cache: (op_name, f_id, g_id) -> result_id
        self._cache: Dict[Tuple, int] = {}

        # статистика
        self.stats = {"apply_calls": 0, "cache_hits": 0, "nodes_created": 0}

    # ── Создание / поиск узлов ────────────────────────────────────────────────

    def _mk(self, var: int, low: int, high: int) -> int:
        """Make-узел с устранением дубликатов и редундантных узлов."""
        # Elimination rule: если low == high — узел избыточен
        if low == high:
            return low

        key = (var, low, high)
        if key in self._unique:
            return self._unique[key]

        node_id = len(self._nodes)
        node = BDDNode(var=var, low=low, high=high, id=node_id)
        self._nodes.append(node)
        self._unique[key] = node_id
        self.stats["nodes_created"] += 1
        return node_id

    # ── Доступ к узлам ────────────────────────────────────────────────────────

    def node(self, nid: int) -> BDDNode:
        return self._nodes[nid]

    def is_terminal(self, nid: int) -> bool:
        return nid <= ONE_ID

    def is_zero(self, nid: int) -> bool:
        return nid == ZERO_ID

    def is_one(self, nid: int) -> bool:
        return nid == ONE_ID

    # ── Примитивы ─────────────────────────────────────────────────────────────

    def zero(self) -> int:
        return ZERO_ID

    def one(self) -> int:
        return ONE_ID

    def var(self, index: int) -> int:
        """BDD для одной переменной x_index."""
        return self._mk(index, ZERO_ID, ONE_ID)

    def neg_var(self, index: int) -> int:
        """BDD для ¬x_index."""
        return self._mk(index, ONE_ID, ZERO_ID)

    # ── Apply (Shannon expansion) ─────────────────────────────────────────────

    def apply(self, op: str, f: int, g: int) -> int:
        """
        Рекурсивное применение булевой операции op к BDD f и g.
        op ∈ {"and", "or", "xor", "nand", "nor", "imp"}
        """
        self.stats["apply_calls"] += 1

        # Терминальные случаи
        terminal = self._terminal_case(op, f, g)
        if terminal is not None:
            return terminal

        # Кэш
        key = (op, f, g)
        if key in self._cache:
            self.stats["cache_hits"] += 1
            return self._cache[key]

        fn = self._nodes[f]
        gn = self._nodes[g]

        # Выбираем переменную с наименьшим индексом (порядок переменных)
        if self.is_terminal(f):
            top_var = gn.var
        elif self.is_terminal(g):
            top_var = fn.var
        else:
            top_var = min(fn.var, gn.var)

        # Ограничение по top_var
        f0, f1 = self._cofactor(f, top_var)
        g0, g1 = self._cofactor(g, top_var)

        low  = self.apply(op, f0, g0)
        high = self.apply(op, f1, g1)
        result = self._mk(top_var, low, high)

        self._cache[key] = result
        return result

    def _cofactor(self, nid: int, var: int) -> Tuple[int, int]:
        """Возвращает (f|var=0, f|var=1)."""
        if self.is_terminal(nid):
            return nid, nid
        n = self._nodes[nid]
        if n.var == var:
            return n.low, n.high
        elif n.var > var:
            # переменная уже ниже в порядке — не встречается
            return nid, nid
        else:
            low0, low1   = self._cofactor(n.low,  var)
            high0, high1 = self._cofactor(n.high, var)
            return self._mk(n.var, low0, high0), self._mk(n.var, low1, high1)

    def _terminal_case(self, op: str, f: int, g: int) -> Optional[int]:
        """Терминальные случаи для Apply."""
        if op == "and":
            if f == ZERO_ID or g == ZERO_ID:
                return ZERO_ID
            if f == ONE_ID:
                return g
            if g == ONE_ID:
                return f
        elif op == "or":
            if f == ONE_ID or g == ONE_ID:
                return ONE_ID
            if f == ZERO_ID:
                return g
            if g == ZERO_ID:
                return f
        elif op == "xor":
            if f == ZERO_ID:
                return g
            if g == ZERO_ID:
                return f
            if f == ONE_ID:
                return self.NOT(g)
            if g == ONE_ID:
                return self.NOT(f)
            if f == g:
                return ZERO_ID
        elif op == "imp":   # f → g  ≡  ¬f ∨ g
            if f == ZERO_ID:
                return ONE_ID
            if f == ONE_ID:
                return g
            if g == ONE_ID:
                return ONE_ID
        elif op == "nand":
            if f == ZERO_ID or g == ZERO_ID:
                return ONE_ID
        elif op == "nor":
            if f == ONE_ID or g == ONE_ID:
                return ZERO_ID
        if f == g:
            if op in ("and", "or"):
                return f
            if op == "xor":
                return ZERO_ID
        return None

    # ── Высокоуровневые операции ──────────────────────────────────────────────

    def AND(self, f: int, g: int) -> int:
        return self.apply("and", f, g)

    def OR(self, f: int, g: int) -> int:
        return self.apply("or", f, g)

    def XOR(self, f: int, g: int) -> int:
        return self.apply("xor", f, g)

    def NOT(self, f: int) -> int:
        """NOT через complement edges (рекурсивный обход)."""
        if f == ZERO_ID:
            return ONE_ID
        if f == ONE_ID:
            return ZERO_ID
        key = ("not", f, -1)
        if key in self._cache:
            return self._cache[key]
        n = self._nodes[f]
        result = self._mk(n.var, self.NOT(n.low), self.NOT(n.high))
        self._cache[key] = result
        return result

    def ITE(self, i: int, t: int, e: int) -> int:
        """if-then-else: i·t + ¬i·e."""
        return self.OR(self.AND(i, t), self.AND(self.NOT(i), e))

    def and_all(self, bdd_list: List[int]) -> int:
        """Конъюнкция списка BDD."""
        result = ONE_ID
        for b in bdd_list:
            result = self.AND(result, b)
            if result == ZERO_ID:
                break
        return result

    def or_all(self, bdd_list: List[int]) -> int:
        """Дизъюнкция списка BDD."""
        result = ZERO_ID
        for b in bdd_list:
            result = self.OR(result, b)
            if result == ONE_ID:
                break
        return result

    # ── Restrict (подстановка конкретного значения) ───────────────────────────

    def restrict(self, f: int, var: int, value: int) -> int:
        """f с var := value (0 или 1)."""
        key = ("restrict", f, var, value)
        if key in self._cache:
            return self._cache[key]
        if self.is_terminal(f):
            return f
        n = self._nodes[f]
        if n.var == var:
            result = n.high if value else n.low
        elif n.var > var:
            result = f
        else:
            low  = self.restrict(n.low,  var, value)
            high = self.restrict(n.high, var, value)
            result = self._mk(n.var, low, high)
        self._cache[key] = result
        return result

    # ── Exists / Forall ───────────────────────────────────────────────────────

    def exists(self, f: int, var: int) -> int:
        """∃ var: f  ≡  f[var=0] ∨ f[var=1]."""
        return self.OR(self.restrict(f, var, 0), self.restrict(f, var, 1))

    def forall(self, f: int, var: int) -> int:
        """∀ var: f  ≡  f[var=0] ∧ f[var=1]."""
        return self.AND(self.restrict(f, var, 0), self.restrict(f, var, 1))

    # ── Подсчёт и перечисление решений ───────────────────────────────────────

    def count_solutions(self, f: int, n_vars: Optional[int] = None) -> int:
        """
        Количество выполняющих наборов для функции над n_vars переменными.

        Для каждого узла считаем количество путей к терминалу 1,
        учитывая «пропущенные» (свободные) переменные выше и ниже.

        sat_count(node, n_vars):
          • 0-терминал → 0
          • 1-терминал → 2^n_vars   (все оставшиеся переменные свободны)
          • внутренний узел с var v:
              skip_low  = node_low.var  - v - 1  (если не терминал)
              skip_high = node_high.var - v - 1
              (для терминала 1: все оставшиеся = n_vars - v - 1)
              cnt = sat(low,  n_vars - v - 1) * 2^skip_low
                  + sat(high, n_vars - v - 1) * 2^skip_high
        """
        if n_vars is None:
            n_vars = self.n_vars

        memo: Dict[int, int] = {}

        def _sat(nid: int, remaining: int) -> int:
            """remaining = число переменных ниже текущего узла (включительно)."""
            if nid == ZERO_ID:
                return 0
            if nid == ONE_ID:
                return 1 << remaining
            key = (nid, remaining)
            if key in memo:
                return memo[key]
            n = self._nodes[nid]

            # Переменные, «пропущенные» между текущим узлом и каждым потомком
            def child_skip(child_id: int) -> int:
                if self.is_terminal(child_id):
                    # между текущей переменной и терминалом: remaining-1 свободных
                    return remaining - 1
                return self._nodes[child_id].var - n.var - 1

            sl = child_skip(n.low)
            sh = child_skip(n.high)

            c_low  = _sat(n.low,  remaining - 1 - sl) * (1 << sl)
            c_high = _sat(n.high, remaining - 1 - sh) * (1 << sh)
            result = c_low + c_high
            memo[key] = result
            return result

        if f == ZERO_ID:
            return 0
        if f == ONE_ID:
            return 1 << n_vars

        root = self._nodes[f]
        # переменные 0 .. root.var - 1 свободны
        free_above = root.var
        remaining  = n_vars - root.var   # root.var включён
        return _sat(f, remaining) * (1 << free_above)

    def enumerate_solutions(self, f: int, n_vars: Optional[int] = None
                            ) -> Iterator[Dict[int, int]]:
        """
        Генератор всех выполняющих наборов переменных.
        Каждый набор — словарь {var_index: 0/1}.
        """
        if n_vars is None:
            n_vars = self.n_vars

        def _enum(nid: int, assignment: Dict[int, int], all_vars: List[int],
                  idx: int) -> Iterator[Dict[int, int]]:
            if nid == ZERO_ID:
                return
            if nid == ONE_ID:
                # свободно назначить оставшиеся переменные — берём все =0
                for v in all_vars[idx:]:
                    assignment[v] = 0
                yield dict(assignment)
                for v in all_vars[idx:]:
                    del assignment[v]
                return
            n = self._nodes[nid]
            # пропущенные переменные — они свободны, фиксируем в 0
            while idx < len(all_vars) and all_vars[idx] < n.var:
                assignment[all_vars[idx]] = 0
                idx += 1
            # ветвь low (var = 0)
            assignment[n.var] = 0
            yield from _enum(n.low, assignment, all_vars, idx + 1)
            # ветвь high (var = 1)
            assignment[n.var] = 1
            yield from _enum(n.high, assignment, all_vars, idx + 1)
            del assignment[n.var]

        all_vars = list(range(n_vars))
        yield from _enum(f, {}, all_vars, 0)

    # ── Обход графа BDD ───────────────────────────────────────────────────────

    def reachable_nodes(self, f: int) -> List[int]:
        """Все достижимые узлы BDD (включая терминалы)."""
        visited, order = set(), []
        stack = [f]
        while stack:
            nid = stack.pop()
            if nid in visited:
                continue
            visited.add(nid)
            order.append(nid)
            if not self.is_terminal(nid):
                n = self._nodes[nid]
                stack.extend([n.low, n.high])
        return order

    def node_count(self, f: int) -> int:
        """Число узлов в BDD (без терминалов)."""
        return sum(1 for nid in self.reachable_nodes(f)
                   if not self.is_terminal(nid))


# ─────────────────────────────────────────────────────────────────────────────
#  2.  ПОСТРОЕНИЕ BDD ДЛЯ ЗАДАЧИ N ФЕРЗЕЙ
# ─────────────────────────────────────────────────────────────────────────────

class NQueensBDD:
    """
    Кодирует задачу N-ферзей в BDD.

    Переменная q[r][c] имеет индекс  r * n + c.
    Ограничения:
      1. В каждой строке ровно один ферзь:
             OR_c(q[r][c])  AND  NOT(q[r][c1] AND q[r][c2]) для c1≠c2
      2. В каждом столбце не более одного ферзя.
      3. По диагоналям не более одного ферзя.
    """

    def __init__(self, n: int) -> None:
        self.n = n
        self.mgr = BDDManager(n * n)
        self._bdd: Optional[int] = None
        self._build_time: float = 0.0
        self._n_solutions: Optional[int] = None

    def var_id(self, row: int, col: int) -> int:
        return row * self.n + col

    # ── Вспомогательные формулы ───────────────────────────────────────────────

    def _at_most_one(self, var_ids: List[int]) -> int:
        """
        Ограничение «не более одного из var_ids равно 1».
        Реализовано через попарное отрицание: ∧_{i<j} ¬(x_i ∧ x_j).
        """
        mgr = self.mgr
        clauses = []
        for i in range(len(var_ids)):
            for j in range(i + 1, len(var_ids)):
                # ¬(x_i ∧ x_j)
                not_both = mgr.NOT(mgr.AND(mgr.var(var_ids[i]),
                                            mgr.var(var_ids[j])))
                clauses.append(not_both)
        return mgr.and_all(clauses) if clauses else mgr.one()

    def _exactly_one(self, var_ids: List[int]) -> int:
        """Ровно один из var_ids равен 1."""
        mgr = self.mgr
        at_least = mgr.or_all([mgr.var(v) for v in var_ids])
        at_most  = self._at_most_one(var_ids)
        return mgr.AND(at_least, at_most)

    # ── Построение глобального BDD ────────────────────────────────────────────

    def build(self) -> int:
        """
        Строит BDD для полной задачи N-ферзей.
        Возвращает корневой id BDD.
        """
        mgr = self.mgr
        n   = self.n
        t0  = time.perf_counter()

        constraints = []

        # 1. Ровно один ферзь в каждой строке
        for r in range(n):
            row_vars = [self.var_id(r, c) for c in range(n)]
            constraints.append(self._exactly_one(row_vars))

        # 2. Не более одного ферзя в каждом столбце
        for c in range(n):
            col_vars = [self.var_id(r, c) for r in range(n)]
            constraints.append(self._at_most_one(col_vars))

        # 3. Не более одного ферзя по главным диагоналям (\)
        for d in range(-(n - 1), n):
            diag_vars = [self.var_id(r, r - d)
                         for r in range(n)
                         if 0 <= r - d < n]
            if len(diag_vars) >= 2:
                constraints.append(self._at_most_one(diag_vars))

        # 4. Не более одного ферзя по побочным диагоналям (/)
        for s in range(0, 2 * n - 1):
            anti_vars = [self.var_id(r, s - r)
                         for r in range(n)
                         if 0 <= s - r < n]
            if len(anti_vars) >= 2:
                constraints.append(self._at_most_one(anti_vars))

        # Соединяем все ограничения через AND
        self._bdd = mgr.and_all(constraints)
        self._build_time = time.perf_counter() - t0
        return self._bdd

    @property
    def bdd(self) -> int:
        if self._bdd is None:
            self.build()
        return self._bdd

    def n_solutions(self) -> int:
        if self._n_solutions is None:
            self._n_solutions = self.mgr.count_solutions(self.bdd, self.n * self.n)
        return self._n_solutions

    def solutions(self) -> Iterator[List[int]]:
        """
        Генератор решений.
        Каждое решение — список из N чисел:  col[row].
        """
        n = self.n
        for assignment in self.mgr.enumerate_solutions(self.bdd, n * n):
            board = []
            for r in range(n):
                for c in range(n):
                    if assignment.get(self.var_id(r, c), 0) == 1:
                        board.append(c)
                        break
                else:
                    board.append(-1)
            yield board

    def stats(self) -> Dict:
        return {
            "n": self.n,
            "variables": self.n * self.n,
            "bdd_nodes": self.mgr.node_count(self.bdd),
            "total_nodes_in_table": len(self.mgr._nodes),
            "solutions": self.n_solutions(),
            "build_time_ms": round(self._build_time * 1000, 2),
            **self.mgr.stats,
        }


# ─────────────────────────────────────────────────────────────────────────────
#  3.  Qt GUI
# ─────────────────────────────────────────────────────────────────────────────

try:
    from PyQt5.QtWidgets import (
        QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
        QLabel, QSpinBox, QPushButton, QGraphicsScene, QGraphicsView,
        QGraphicsEllipseItem, QGraphicsLineItem, QGraphicsTextItem,
        QGroupBox, QTextEdit, QSplitter, QScrollArea, QFrame,
        QGraphicsRectItem, QSizePolicy, QProgressBar, QTabWidget,
    )
    from PyQt5.QtCore import Qt, QThread, pyqtSignal, QRectF, QPointF
    from PyQt5.QtGui  import (QPainter, QColor, QPen, QBrush, QFont,
                               QLinearGradient, QPolygonF)
    QT_BACKEND = "PyQt5"
except ImportError:
    from PySide6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
        QLabel, QSpinBox, QPushButton, QGraphicsScene, QGraphicsView,
        QGraphicsEllipseItem, QGraphicsLineItem, QGraphicsTextItem,
        QGroupBox, QTextEdit, QSplitter, QScrollArea, QFrame,
        QGraphicsRectItem, QSizePolicy, QProgressBar, QTabWidget,
    )
    from PySide6.QtCore  import Qt, QThread, Signal as pyqtSignal, QRectF, QPointF
    from PySide6.QtGui   import (QPainter, QColor, QPen, QBrush, QFont,
                                  QLinearGradient, QPolygonF)
    QT_BACKEND = "PySide6"


# ── Фоновый поток для построения BDD ─────────────────────────────────────────

class BDDWorker(QThread):
    finished = pyqtSignal(object)   # NQueensBDD
    error    = pyqtSignal(str)

    def __init__(self, n: int) -> None:
        super().__init__()
        self.n = n

    def run(self) -> None:
        try:
            nq = NQueensBDD(self.n)
            nq.build()
            nq.n_solutions()          # считаем сразу
            self.finished.emit(nq)
        except Exception as exc:
            self.error.emit(str(exc))


# ── Виджет шахматной доски ────────────────────────────────────────────────────

class BoardWidget(QWidget):
    """Рисует шахматную доску и расставленных ферзей."""

    QUEEN_UNICODE = "♛"

    def __init__(self) -> None:
        super().__init__()
        self._n       = 0
        self._queens: List[int] = []   # col per row
        self.setMinimumSize(200, 200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_board(self, n: int, queens: List[int]) -> None:
        self._n      = n
        self._queens = queens
        self.update()

    def paintEvent(self, event) -> None:
        if self._n == 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        size = min(self.width(), self.height()) - 4
        cell = size // self._n
        ox   = (self.width()  - cell * self._n) // 2
        oy   = (self.height() - cell * self._n) // 2

        light = QColor("#F0D9B5")
        dark  = QColor("#B58863")
        queen_color = QColor("#1a1a2e")

        for r in range(self._n):
            for c in range(self._n):
                color = light if (r + c) % 2 == 0 else dark
                painter.fillRect(ox + c * cell, oy + r * cell,
                                  cell, cell, color)
                if r < len(self._queens) and self._queens[r] == c:
                    painter.setPen(QPen(queen_color))
                    font = QFont("Segoe UI Emoji", max(cell // 2, 8))
                    painter.setFont(font)
                    painter.drawText(
                        ox + c * cell, oy + r * cell, cell, cell,
                        Qt.AlignCenter, self.QUEEN_UNICODE
                    )

        # рамка
        painter.setPen(QPen(QColor("#333"), 2))
        painter.drawRect(ox, oy, cell * self._n, cell * self._n)


# ── Виджет графа BDD ──────────────────────────────────────────────────────────

class BDDGraphView(QGraphicsView):
    """
    Визуализирует BDD как направленный граф.
    Узлы расположены по уровням (var-order).
    """

    NODE_R   = 18
    H_GAP    = 60
    V_GAP    = 70
    MAX_SHOW = 300   # ограничение для производительности

    def __init__(self) -> None:
        super().__init__()
        self.scene = QGraphicsScene()
        self.setScene(self.scene)
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QBrush(QColor("#1e1e2e")))

    def wheelEvent(self, event) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        self.scale(factor, factor)

    def draw_bdd(self, nq: NQueensBDD) -> None:
        self.scene.clear()
        mgr  = nq.mgr
        root = nq.bdd
        n    = nq.n

        reachable = mgr.reachable_nodes(root)
        if len(reachable) > self.MAX_SHOW:
            label = self.scene.addText(
                f"Граф слишком большой для отображения\n"
                f"({len(reachable)} узлов > {self.MAX_SHOW})\n"
                f"Используйте n ≤ 5 для визуализации."
            )
            label.setDefaultTextColor(QColor("#cdd6f4"))
            return

        # Группируем узлы по уровню переменной
        levels: Dict[int, List[int]] = {}
        for nid in reachable:
            lv = mgr.node(nid).var if not mgr.is_terminal(nid) else n * n
            levels.setdefault(lv, []).append(nid)

        # Позиции узлов
        pos: Dict[int, QPointF] = {}
        sorted_levels = sorted(levels.keys())
        for ly, lv in enumerate(sorted_levels):
            nodes_at = levels[lv]
            total_w  = (len(nodes_at) - 1) * self.H_GAP
            for ix, nid in enumerate(nodes_at):
                x = ix * self.H_GAP - total_w / 2
                y = ly  * self.V_GAP
                pos[nid] = QPointF(x, y)

        # Рёбра
        for nid in reachable:
            if mgr.is_terminal(nid):
                continue
            nd = mgr.node(nid)
            p  = pos[nid]
            for child, is_high in [(nd.low, False), (nd.high, True)]:
                if child not in pos:
                    continue
                cp = pos[child]
                pen = QPen(QColor("#89b4fa") if is_high else QColor("#f38ba8"),
                           1.5,
                           Qt.DashLine if not is_high else Qt.SolidLine)
                line = self.scene.addLine(p.x(), p.y(), cp.x(), cp.y(), pen)

        # Узлы
        r = self.NODE_R
        for nid, p in pos.items():
            if mgr.is_terminal(nid):
                color = QColor("#a6e3a1") if nid == ONE_ID else QColor("#f38ba8")
                text  = "1" if nid == ONE_ID else "0"
            else:
                color = QColor("#cba6f7") if nid == root else QColor("#89dceb")
                nd    = mgr.node(nid)
                row, col = divmod(nd.var, n)
                text = f"q{row},{col}"

            brush = QBrush(color)
            pen   = QPen(QColor("#cdd6f4"), 1.5)
            ellipse = self.scene.addEllipse(
                p.x() - r, p.y() - r, 2 * r, 2 * r, pen, brush
            )
            label = self.scene.addText(text)
            label.setDefaultTextColor(QColor("#1e1e2e"))
            font = QFont("monospace", 7)
            label.setFont(font)
            label.setPos(p.x() - r + 2, p.y() - 8)

        self.fitInView(self.scene.itemsBoundingRect(), Qt.KeepAspectRatio)


# ── Главное окно ──────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("BDD N-Queens Solver")
        self.resize(1280, 820)
        self._nq: Optional[NQueensBDD]  = None
        self._solutions: List[List[int]] = []
        self._sol_idx: int = 0
        self._worker: Optional[BDDWorker] = None
        self._build_ui()

    # ── UI ────────────────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        main_lay = QHBoxLayout(central)
        main_lay.setContentsMargins(8, 8, 8, 8)
        main_lay.setSpacing(8)

        # ── Левая панель: управление ──────────────────────────────────────────
        left = QWidget()
        left.setFixedWidth(280)
        left_lay = QVBoxLayout(left)
        left_lay.setSpacing(10)

        # Заголовок
        title = QLabel("BDD\nN-Queens")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet(
            "font-size:26px; font-weight:700; color:#cba6f7;"
            "font-family:'Segoe UI',sans-serif; padding:10px;"
        )
        left_lay.addWidget(title)

        # Выбор n
        grp_n = QGroupBox("Размер доски")
        grp_n.setStyleSheet(self._grp_style())
        lay_n = QHBoxLayout(grp_n)
        self.spin_n = QSpinBox()
        self.spin_n.setRange(1, 12)
        self.spin_n.setValue(6)
        self.spin_n.setStyleSheet(self._input_style())
        lay_n.addWidget(QLabel("N =", styleSheet="color:#cdd6f4;"))
        lay_n.addWidget(self.spin_n)
        left_lay.addWidget(grp_n)

        # Кнопка Build
        self.btn_build = QPushButton("▶  Построить BDD")
        self.btn_build.setStyleSheet(self._btn_style("#cba6f7"))
        self.btn_build.clicked.connect(self._on_build)
        left_lay.addWidget(self.btn_build)

        # Прогресс
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        self.progress.setStyleSheet(
            "QProgressBar{border:1px solid #45475a; border-radius:4px; background:#1e1e2e;}"
            "QProgressBar::chunk{background:#cba6f7; border-radius:3px;}"
        )
        left_lay.addWidget(self.progress)

        # Статистика
        grp_stat = QGroupBox("Статистика BDD")
        grp_stat.setStyleSheet(self._grp_style())
        lay_stat = QVBoxLayout(grp_stat)
        self.stat_text = QTextEdit()
        self.stat_text.setReadOnly(True)
        self.stat_text.setFixedHeight(180)
        self.stat_text.setStyleSheet(
            "background:#1e1e2e; color:#cdd6f4; border:none;"
            "font-family:monospace; font-size:11px;"
        )
        lay_stat.addWidget(self.stat_text)
        left_lay.addWidget(grp_stat)

        # Навигация по решениям
        grp_sol = QGroupBox("Решения")
        grp_sol.setStyleSheet(self._grp_style())
        lay_sol = QVBoxLayout(grp_sol)
        self.sol_label = QLabel("–")
        self.sol_label.setAlignment(Qt.AlignCenter)
        self.sol_label.setStyleSheet("color:#a6e3a1; font-size:14px; font-weight:600;")
        lay_sol.addWidget(self.sol_label)

        nav = QHBoxLayout()
        self.btn_prev = QPushButton("◀ Пред")
        self.btn_next = QPushButton("След ▶")
        for btn in (self.btn_prev, self.btn_next):
            btn.setStyleSheet(self._btn_style("#89b4fa"))
            btn.setEnabled(False)
        self.btn_prev.clicked.connect(lambda: self._step(-1))
        self.btn_next.clicked.connect(lambda: self._step(+1))
        nav.addWidget(self.btn_prev)
        nav.addWidget(self.btn_next)
        lay_sol.addLayout(nav)
        left_lay.addWidget(grp_sol)

        left_lay.addStretch()

        # Подпись
        info = QLabel(f"Qt backend: {QT_BACKEND}\nBDD from scratch (no libs)")
        info.setStyleSheet("color:#585b70; font-size:10px;")
        info.setAlignment(Qt.AlignCenter)
        left_lay.addWidget(info)

        main_lay.addWidget(left)

        # ── Правая часть: вкладки ─────────────────────────────────────────────
        tabs = QTabWidget()
        tabs.setStyleSheet(
            "QTabWidget::pane{border:1px solid #45475a; background:#1e1e2e;}"
            "QTabBar::tab{background:#313244; color:#cdd6f4; padding:8px 18px;"
            "  border-radius:4px 4px 0 0; margin-right:2px;}"
            "QTabBar::tab:selected{background:#45475a; color:#cba6f7;}"
        )
        main_lay.addWidget(tabs, 1)

        # Вкладка 1: Доска
        board_widget = QWidget()
        board_lay    = QVBoxLayout(board_widget)
        self.board   = BoardWidget()
        board_lay.addWidget(self.board)
        tabs.addTab(board_widget, "♛  Доска")

        # Вкладка 2: Граф BDD
        self.bdd_view = BDDGraphView()
        tabs.addTab(self.bdd_view, "◈  Граф BDD")

        # Вкладка 3: API Demo
        api_tab = QWidget()
        api_lay = QVBoxLayout(api_tab)
        self.api_text = QTextEdit()
        self.api_text.setReadOnly(True)
        self.api_text.setStyleSheet(
            "background:#1e1e2e; color:#cdd6f4;"
            "font-family:monospace; font-size:12px;"
        )
        api_lay.addWidget(self.api_text)
        tabs.addTab(api_tab, "⚙  API Demo")

        # Тема
        self.setStyleSheet(
            "QMainWindow,QWidget{background:#1e1e2e; color:#cdd6f4;}"
            "QGroupBox{color:#cdd6f4; border:1px solid #45475a;"
            "  border-radius:6px; margin-top:6px; padding-top:6px;}"
            "QGroupBox::title{subcontrol-origin:margin; left:8px; color:#89b4fa;}"
        )

    # ── Стили ─────────────────────────────────────────────────────────────────

    def _grp_style(self) -> str:
        return (
            "QGroupBox{color:#cdd6f4; border:1px solid #45475a;"
            "  border-radius:6px; margin-top:14px; padding-top:4px;}"
            "QGroupBox::title{subcontrol-origin:margin; left:8px;"
            "  subcontrol-position:top left; color:#89b4fa; font-weight:600;}"
        )

    def _btn_style(self, clr: str) -> str:
        return (
            f"QPushButton{{background:{clr}; color:#1e1e2e; border:none;"
            f"  border-radius:6px; padding:8px 16px; font-weight:700;}}"
            f"QPushButton:hover{{background:#fff;}}"
            f"QPushButton:disabled{{background:#45475a; color:#585b70;}}"
        )

    def _input_style(self) -> str:
        return (
            "QSpinBox{background:#313244; color:#cdd6f4; border:1px solid #45475a;"
            "  border-radius:4px; padding:4px; font-size:16px;}"
        )

    # ── Логика ────────────────────────────────────────────────────────────────

    def _on_build(self) -> None:
        n = self.spin_n.value()
        self.btn_build.setEnabled(False)
        self.btn_prev.setEnabled(False)
        self.btn_next.setEnabled(False)
        self.progress.setVisible(True)
        self.stat_text.setText("Строим BDD…")
        self.sol_label.setText("–")
        self.board.set_board(0, [])

        self._worker = BDDWorker(n)
        self._worker.finished.connect(self._on_done)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _on_done(self, nq: NQueensBDD) -> None:
        self._nq = nq
        self.progress.setVisible(False)
        self.btn_build.setEnabled(True)

        # Статистика
        st = nq.stats()
        lines = [
            f"N               = {st['n']}",
            f"Переменных      = {st['variables']}",
            f"Узлов BDD       = {st['bdd_nodes']}",
            f"Всего в таблице = {st['total_nodes_in_table']}",
            f"Решений         = {st['solutions']}",
            f"Время построен. = {st['build_time_ms']} мс",
            f"Apply вызовов   = {st['apply_calls']}",
            f"Кэш попаданий   = {st['cache_hits']}",
        ]
        self.stat_text.setText("\n".join(lines))

        # Загрузка решений (ограничено для производительности)
        MAX_SOL = 200
        self._solutions = []
        for sol in nq.solutions():
            self._solutions.append(sol)
            if len(self._solutions) >= MAX_SOL:
                break

        if self._solutions:
            self._sol_idx = 0
            self.btn_prev.setEnabled(True)
            self.btn_next.setEnabled(True)
            self._show_current()
        else:
            self.sol_label.setText("Решений нет")

        # BDD граф
        self.bdd_view.draw_bdd(nq)

        # API Demo текст
        self._show_api_demo(nq)

    def _on_error(self, msg: str) -> None:
        self.progress.setVisible(False)
        self.btn_build.setEnabled(True)
        self.stat_text.setText(f"Ошибка:\n{msg}")

    def _step(self, delta: int) -> None:
        if not self._solutions:
            return
        self._sol_idx = (self._sol_idx + delta) % len(self._solutions)
        self._show_current()

    def _show_current(self) -> None:
        total = self._nq.n_solutions() if self._nq else 0
        shown = len(self._solutions)
        suffix = f" (показаны первые {shown})" if shown < total else ""
        self.sol_label.setText(
            f"Решение {self._sol_idx + 1} / {total}{suffix}"
        )
        self.board.set_board(self._nq.n, self._solutions[self._sol_idx])

    def _show_api_demo(self, nq: NQueensBDD) -> None:
        mgr  = nq.mgr
        root = nq.bdd
        n    = nq.n

        # Демонстрация API операций
        # Создаём BDD для q[0][0] и q[0][1] и показываем операции
        v00 = nq.var_id(0, 0)
        v01 = nq.var_id(0, 1)

        bdd_v00 = mgr.var(v00)
        bdd_v01 = mgr.var(v01)
        bdd_and = mgr.AND(bdd_v00, bdd_v01)
        bdd_or  = mgr.OR(bdd_v00, bdd_v01)
        bdd_not = mgr.NOT(bdd_v00)
        bdd_xor = mgr.XOR(bdd_v00, bdd_v01)

        # restrict: зафиксируем q[0][0] = 1
        restricted = mgr.restrict(root, v00, 1)
        cnt_restricted = mgr.count_solutions(restricted, n * n)

        lines = [
            "═══════════ BDD API ДЕМОНСТРАЦИЯ ═══════════",
            "",
            f"  Переменная q[0][0] → BDD id = {bdd_v00}",
            f"  Переменная q[0][1] → BDD id = {bdd_v01}",
            "",
            "  ─── Булевы операции ───",
            f"  AND(q00, q01) → BDD id = {bdd_and}",
            f"  OR (q00, q01) → BDD id = {bdd_or}",
            f"  NOT(q00)      → BDD id = {bdd_not}",
            f"  XOR(q00, q01) → BDD id = {bdd_xor}",
            "",
            "  ─── Операции на основном BDD ───",
            f"  Корень формулы N-Queens → id = {root}",
            f"  Узлов в BDD             = {mgr.node_count(root)}",
            f"  Число решений           = {nq.n_solutions()}",
            "",
            f"  restrict(root, q[0][0]=1):",
            f"    Решений при ферзе в q[0][0] = {cnt_restricted}",
            "",
            "  ─── count_solutions (полином Клода) ───",
            f"  Всего наборов из 2^{n*n} = {2**(n*n)}",
            f"  Выполняющих наборов     = {nq.n_solutions()}",
            f"  Доля                    = {nq.n_solutions()/(2**(n*n)):.2e}",
            "",
            "  ─── Структура первого решения ───",
        ]
        if self._solutions:
            sol = self._solutions[0]
            for r, c in enumerate(sol):
                lines.append(f"    Строка {r}: ферзь в столбце {c}  "
                              f"(var q[{r}][{c}] = {nq.var_id(r, c)})")
        lines += [
            "",
            "═════════════════════════════════════════════",
            "",
            "  Все операции реализованы без внешних библиотек.",
            "  Shannon expansion + unique table + computed cache.",
        ]
        self.api_text.setText("\n".join(lines))


# ─────────────────────────────────────────────────────────────────────────────
#  4.  ТОЧКА ВХОДА
# ─────────────────────────────────────────────────────────────────────────────

def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("BDD N-Queens")
    wnd = MainWindow()
    wnd.show()
    sys.exit(app.exec() if QT_BACKEND == "PySide6" else app.exec_())


if __name__ == "__main__":
    main()
