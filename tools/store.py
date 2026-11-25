"""Сховище стану QA-агента: JSON-файли, черга завдань і замок прогонів. Лише стандартна бібліотека.

Розкладка:
  <root>/state.json                      — лише tg_offset (належить спостерігачу)
  <root>/jobs.json                       — черга завдань /test (переживає перезапуск)
  <root>/projects/<назва>/state.json     — last_sha, last_pipeline, last_run
  <root>/projects/<назва>/questions.json — питання агента, що чекають на reply
"""
import fcntl
import json
import os
import threading
import time

MAX_QUESTIONS = 50  # на проєкт; старіші відкидаються, щоб файл не ріс безкінечно

_SAVE_LOCK = threading.Lock()


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def load_state_file(path, default):
    """Для службових файлів стану: порожній чи пошкоджений файл (наприклад, після аварійного вимкнення) не повинен
    класти спостерігача при старті. Псування відкладаємо в `<файл>.corrupt` і беремо default."""
    try:
        return load_json(path, default)
    except ValueError:
        backup = "%s.corrupt-%d" % (path, int(time.time()))
        try:
            os.replace(path, backup)
        except OSError:
            pass
        print("Пошкоджений файл стану %s перенесено в %s, беру значення за замовчуванням" % (path, backup), flush=True)
        return default


def save_json(path, data):
    """Атомарний запис. Під замком: стан пишуть два потоки (перевірки і Telegram)."""
    with _SAVE_LOCK:
        for attempt in range(20):
            try:
                text = json.dumps(data, ensure_ascii=False, indent=2)
                break
            except RuntimeError:  # інший потік змінив словник під час серіалізації
                if attempt == 19:
                    raise
                time.sleep(0.01)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())  # інакше після аварійного вимкнення можна отримати порожній файл
        os.replace(tmp, path)


class Store:
    def __init__(self, root):
        self.root = root
        self.state_path = os.path.join(root, "state.json")
        self.projects_dir = os.path.join(root, "projects")

    def _dir(self, name):
        d = os.path.join(self.projects_dir, name)
        os.makedirs(d, exist_ok=True)
        return d

    def load(self):
        state = {"tg_offset": load_state_file(self.state_path, {}).get("tg_offset", 0), "projects": {}, "questions": {}}
        if os.path.isdir(self.projects_dir):
            for name in sorted(os.listdir(self.projects_dir)):
                d = os.path.join(self.projects_dir, name)
                if not os.path.isdir(d):
                    continue
                ps = load_state_file(os.path.join(d, "state.json"), None)
                if ps is not None:
                    state["projects"][name] = ps
                for mid, q in load_state_file(os.path.join(d, "questions.json"), {}).items():
                    state["questions"][mid] = dict(q, project=name)
        return state

    def save_project(self, state, name):
        """Пише лише файли цього проєкту — не зачіпає інші проєкти і tg_offset (їх може писати інший процес)."""
        for _ in range(5):  # інший потік міг змінити словник під час копіювання
            try:
                ps = dict(state.get("projects", {}).get(name, {}))
                qs = {m: {k: q[k] for k in ("question", "kind") if k in q} or {"question": ""}
                      for m, q in list(state.get("questions", {}).items()) if q.get("project") == name}
                break
            except RuntimeError:
                time.sleep(0.05)
        d = self._dir(name)
        save_json(os.path.join(d, "state.json"), ps)
        if len(qs) > MAX_QUESTIONS:
            qs = dict(list(qs.items())[-MAX_QUESTIONS:])
        if qs or os.path.exists(os.path.join(d, "questions.json")):
            save_json(os.path.join(d, "questions.json"), qs)

    def save_offset(self, state):
        """tg_offset пише лише спостерігач. CLI його не чіпає, інакше відкотив би позицію і бот повторив би команди."""
        save_json(self.state_path, {"tg_offset": state.get("tg_offset", 0)})

    def reload_project(self, state, name):
        """Підтягує зміни, які міг зробити інший процес (CLI чи спостерігач), у наявні словники на місці."""
        d = os.path.join(self.projects_dir, name)
        ps = load_state_file(os.path.join(d, "state.json"), None)
        if ps is not None:
            state.setdefault("projects", {}).setdefault(name, {}).update(ps)
        for mid, q in load_state_file(os.path.join(d, "questions.json"), {}).items():
            state.setdefault("questions", {}).setdefault(mid, dict(q, project=name))


class JobQueue:
    """Черга завдань /test у файлі: черга, що чекає, переживає перезапуск. Завдання, яке виконувалось на момент
    перезапуску, НЕ запускається знову мовчки (це витрачає ліміт і дивує) — воно потрапляє в `interrupted`,
    а спостерігач повідомляє про це в Telegram. Однакові проєкти зливаються в одне завдання."""

    def __init__(self, path):
        self.path = path
        self._cond = threading.Condition()
        data = load_state_file(path, {})
        self.interrupted = [tuple(j) for j in data.get("running", [])]
        self._pending = [tuple(j) for j in data.get("pending", [])]
        self._running = []
        self._persist()

    def _persist(self):
        save_json(self.path, {"pending": [list(j) for j in self._pending], "running": [list(j) for j in self._running]})

    def add(self, name, focus):
        """Повертає True, якщо злито із завданням, що вже чекає."""
        with self._cond:
            for i, (n, f) in enumerate(self._pending):
                if n == name:
                    self._pending[i] = (n, (f + "\n\n" + focus).strip())
                    self._persist()
                    return True
            self._pending.append((name, focus))
            self._persist()
            self._cond.notify()
            return False

    def take(self, timeout=None):
        """Бере завдання (лишається в файлі як running, поки не викличеш done). None — таймаут."""
        with self._cond:
            if not self._pending:
                self._cond.wait(timeout)
            if not self._pending:
                return None
            job = self._pending.pop(0)
            self._running.append(job)
            self._persist()
            return job

    def done(self, job):
        with self._cond:
            if job in self._running:
                self._running.remove(job)
                self._persist()

    def cancel_project(self, name):
        """Прибирає з черги завдання одного проєкту (видалення проєкту). Повертає кількість."""
        with self._cond:
            keep = [j for j in self._pending if j[0] != name]
            dropped = len(self._pending) - len(keep)
            self._pending = keep
            self._persist()
            return dropped

    def cancel_pending(self):
        """Скасовує все, що ще не почало виконуватись. Повертає скасовані завдання."""
        with self._cond:
            dropped, self._pending = self._pending, []
            self._persist()
            return dropped

    def __len__(self):
        with self._cond:
            return len(self._pending)

    def empty(self):
        return len(self) == 0


class RunLock:
    """Один прогін на всю машину: спостерігач, `qa test` і `/qa` ділять один замок, тож два Claude
    і два браузери одночасно не запускаються."""

    def __init__(self, path):
        self.path = path
        self._f = None

    def __enter__(self, on_wait=None):
        return self.acquire()

    def acquire(self, on_wait=None):
        self._f = open(self.path, "w")
        try:
            fcntl.flock(self._f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if on_wait:
                on_wait()
            fcntl.flock(self._f, fcntl.LOCK_EX)
        return self

    def release(self):
        if self._f:
            fcntl.flock(self._f, fcntl.LOCK_UN)
            self._f.close()
            self._f = None

    def __exit__(self, *exc):
        self.release()


class Backoff:
    """Затримка між повторами після збоїв: base, 2*base, 4*base... до cap. Успіх скидає лічильник.
    `should_log` пропускає шум: пише перший збій, потім кожен `log_every`-й."""

    def __init__(self, base=5, cap=300, log_every=20):
        self.base, self.cap, self.log_every = base, cap, log_every
        self.fails = 0

    def failure(self):
        """Реєструє збій і повертає, скільки секунд чекати."""
        self.fails += 1
        return min(self.cap, self.base * (2 ** min(self.fails - 1, 10)))

    def success(self):
        """Повертає кількість збоїв поспіль, що щойно закінчились (0, якщо збоїв не було)."""
        n, self.fails = self.fails, 0
        return n

    def should_log(self):
        return self.fails == 1 or (self.fails - 1) % self.log_every == 0
