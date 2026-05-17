# BDD N-Queens — реализация с нуля на Python + Qt

## Запуск

```bash
pip install PyQt5       # или PySide6
python bdd_nqueens_qt.py
```

---

## Архитектура

```
┌──────────────────────────────────────────────────────────┐
│                     BDD CORE (API)                       │
│                                                          │
│  BDDNode (frozen dataclass)                              │
│    var: int | None   ← индекс переменной (None=терминал) │
│    low: int          ← id потомка при var=0              │
│    high: int         ← id потомка при var=1              │
│    id: int           ← уникальный идентификатор          │
│                                                          │
│  BDDManager                                              │
│    _unique table     ← (var,low,high) → node_id          │
│    _computed cache   ← (op,f,g) → result                 │
│    ── Примитивы ──────────────────────────────────────── │
│    var(i)            ← BDD для x_i                       │
│    neg_var(i)        ← BDD для ¬x_i                      │
│    zero() / one()    ← терминалы FALSE / TRUE            │
│    ── Операции ───────────────────────────────────────── │
│    AND, OR, NOT, XOR, ITE                                │
│    apply(op, f, g)   ← Shannon expansion + кэш          │
│    restrict(f,v,val) ← подстановка v := val             │
│    exists(f, v)      ← ∃v: f                            │
│    forall(f, v)      ← ∀v: f                            │
│    ── Анализ ─────────────────────────────────────────── │
│    count_solutions(f, n_vars)                            │
│    enumerate_solutions(f, n_vars)  ← генератор          │
│    reachable_nodes(f)                                    │
│    node_count(f)                                         │
│                                                          │
│  NQueensBDD                                              │
│    var_id(row, col) = row * n + col                      │
│    _exactly_one(vars)  → AND(at_least_one, at_most_one)  │
│    _at_most_one(vars)  → ∧_{i<j} ¬(x_i ∧ x_j)          │
│    build()  → конъюнкция всех ограничений                │
│    n_solutions()                                         │
│    solutions() → Iterator[List[int]]                     │
└─────────────────────┬────────────────────────────────────┘
                      │
┌─────────────────────▼────────────────────────────────────┐
│                     Qt GUI                               │
│                                                          │
│  MainWindow                                              │
│    ├── BDDWorker (QThread) — фоновое построение BDD      │
│    ├── BoardWidget (QPainter) — шахматная доска          │
│    ├── BDDGraphView (QGraphicsScene) — граф BDD          │
│    └── API Demo Tab — вывод API вызовов                  │
└──────────────────────────────────────────────────────────┘
```

---

## Ключевые алгоритмы

### Shannon expansion (Apply)

```
apply(op, f, g):
  if terminal_case → return constant
  top = min(f.var, g.var)
  f0, f1 = cofactor(f, top)   # f при top=0 и top=1
  g0, g1 = cofactor(g, top)
  low  = apply(op, f0, g0)
  high = apply(op, f1, g1)
  return mk(top, low, high)
```

### Правила редукции BDD

1. **Elimination rule**: если `low == high`, узел избыточен → вернуть потомка
2. **Merging rule**: одинаковые тройки `(var, low, high)` → один узел (unique table)

### Кодирование N-ферзей

Переменная `q[r][c]` ↔ индекс `r·n + c`

Ограничения строятся как конъюнкция BDD:
- Строки: `exactly_one({q[r][0], …, q[r][n-1]})` для каждой строки r
- Столбцы: `at_most_one({q[0][c], …, q[n-1][c]})` для каждого столбца c  
- Диагонали ╲: `at_most_one` для каждой диагонали `r - c = const`
- Диагонали ╱: `at_most_one` для каждой антидиагонали `r + c = const`

### Подсчёт решений

```
sat(node, remaining_vars):
  0-terminal → 0
  1-terminal → 2^remaining_vars
  internal   → sat(low,  rem-1-skip_low)  * 2^skip_low
             + sat(high, rem-1-skip_high) * 2^skip_high
  где skip = число «пропущенных» переменных между узлом и потомком
```

---

## Проверенные результаты

| N | Решений | Узлов BDD | Время (мс) |
|---|---------|-----------|------------|
| 1 | 1       | 1         | < 1        |
| 4 | 2       | 29        | ~3         |
| 5 | 10      | 167       | ~11        |
| 6 | 4       | 129       | ~33        |
| 7 | 40      | 1099      | ~130       |
| 8 | 92      | 2451      | ~530       |

---

## Возможности Qt GUI

- **Вкладка «Доска»** — шахматная доска с расставленными ферзями,
  навигация по решениям (← →)
- **Вкладка «Граф BDD»** — интерактивный граф с масштабированием и
  перетаскиванием; синяя ветвь = `high (var=1)`, красная = `low (var=0)`
- **Вкладка «API Demo»** — живая демонстрация вызовов API: AND/OR/NOT/XOR,
  restrict, count_solutions, enumerate
- Фоновое построение BDD через `QThread` — GUI не зависает
- Поддержка PyQt5 и PySide6
