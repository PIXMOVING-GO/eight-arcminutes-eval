"""PIX-EVAL v1. Serial, prepaid admission. Accounting uses exact USD fractions."""
from copy import deepcopy
from fractions import Fraction
from math import isfinite
from time import monotonic_ns

ROLES = ("solver", "judge", "selector", "retrieval")
TOKENS = ("uncached_input", "cached_input", "thinking", "output")
COMPUTE = ("sandbox", "hardware")
BILLION = 10**9


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fields(record, names):
    require(type(record) is dict and record.keys() == set(names), f"expected fields {sorted(names)}")


def count(x, minimum=0):
    require(type(x) is int and minimum <= x <= 2**63 - 1, "invalid count")
    return x


def amount(x, *, positive=False):
    require(type(x) in (int, float) and 0 <= x <= 10**15 and isfinite(x), "invalid amount")
    value = Fraction(str(x))
    require(not positive or value > 0, "expected positive amount")
    return value


def validate_budget(config, arms):
    fields(config, ("per_task_usd_cap", "per_task_wall_s", "amortize_tasks",
                    "development_training_usd", "prices_nusd", "usd_per_success"))
    cap = amount(config["per_task_usd_cap"], positive=True)
    require(amount(config["per_task_wall_s"], positive=True) >= Fraction(1, 1000), "sub-ms deadline")
    require(amount(config["usd_per_success"]) * BILLION >= 1, "invalid utility scale")
    n = count(config["amortize_tasks"], 1)
    fields(config["development_training_usd"], arms)
    for cost in config["development_training_usd"].values():
        require(amount(cost) < cap * n, "amortization exhausts budget")
    prices = config["prices_nusd"]
    fields(prices, ROLES + COMPUTE)
    for role in ROLES:
        fields(prices[role], TOKENS + ("call",))
        count(prices[role]["call"])
        for key in TOKENS:
            count(prices[role][key], 1)
    for role in COMPUTE:
        count(prices[role], 1)


def event_cost(prices, event):
    """One provider request (including retries), or a measured compute interval."""
    require(type(event) is dict and "role" in event, "unmetered event")
    role = event["role"]
    if role in COMPUTE:
        fields(event, ("role", "ms"))
        return prices[role] * count(event["ms"], 1)
    require(role in ROLES, "unknown billing role")
    fields(event, TOKENS + ("role",))
    rates = prices[role]
    require(any(count(event[k]) for k in TOKENS) or rates["call"], "empty call")
    return rates["call"] + sum(count(event[k]) * rates[k] for k in TOKENS)


def account(config, arm, events, wall_ms, *, denied=False):
    """Return the actual debit even on failure. Never round before testing the caps."""
    require(type(events) is list and (events or denied), "missing ledger")
    wall = count(wall_ms, 1)
    prices = config["prices_nusd"]
    charges = dict.fromkeys(ROLES + COMPUTE, 0)
    for event in events:
        cost = event_cost(prices, event)
        charges[event["role"]] += cost
    inference = sum(charges[k] for k in ROLES) / BILLION
    marginal = Fraction(sum(charges.values()), BILLION)
    full = marginal + amount(config["development_training_usd"][arm]) / config["amortize_tasks"]
    return {
        "charges_nusd": charges, "inference_usd": inference,
        "marginal_usd": float(marginal), "amortized_usd": float(full),
        "wall_ms": wall, "over_budget": (full > amount(config["per_task_usd_cap"])
                                         or wall > 1000 * amount(config["per_task_wall_s"])),
    }


class BudgetExceeded(RuntimeError):
    """Stop dispatch. Retain the ledger, report BUDGET, never retry within this task."""


class BudgetProxy:
    """One instance per task × arm × replicate, owned by a single serial runner.

    Authorize before dispatch, forward limits to the adapter, then settle once.
    Reserve the maximum on missing usage. The runner enforces the dispatch timeout.
    """

    def __init__(self, config, arm, *, clock=monotonic_ns):
        from .protocol import ARMS
        validate_budget(config, ARMS)
        require(arm in ARMS, "invalid arm")
        self._config = deepcopy(config)
        self._clock, self._start = clock, clock()
        self._arm = arm
        self._events = []
        self._pending = None
        self._closed = False
        self._last = 0

    def _elapsed(self):
        ns = self._clock() - self._start
        if type(ns) is not int or ns < self._last:
            self._closed = True
            raise ValueError("invalid monotonic clock")
        self._last = ns
        return (ns + 999999) // 1000000

    def authorize(self, maximum, timeout_ms):
        require(not self._closed and self._pending is None, "closed or unsettled budget")
        now = self._elapsed()
        timeout = count(timeout_ms, 1)
        projected = account(self._config, self._arm, self._events + [maximum], now + timeout)
        if projected["over_budget"] or (maximum["role"] in COMPUTE and maximum["ms"] > timeout):
            self._closed = True
            raise BudgetExceeded("dispatch exceeds remaining budget")
        self._pending = (deepcopy(maximum), now + timeout)
        return timeout

    def settle(self, actual):
        require(not self._closed and self._pending is not None, "no outstanding reservation")
        bound, deadline = self._pending
        self._pending = None
        self._closed = True
        self._events.append(bound)
        if actual is None:
            raise BudgetExceeded("missing usage, charged reservation")
        event_cost(self._config["prices_nusd"], actual)
        require(actual["role"] == bound["role"], "billing role changed")
        self._events[-1] = deepcopy(actual)
        now = self._elapsed()
        if (now > deadline or any(actual[k] > bound[k] for k in bound if k != "role")
                or account(self._config, self._arm, self._events, max(1, now))["over_budget"]):
            raise BudgetExceeded("reservation exceeded")
        self._closed = False

    def finish(self, *, host_down_before_dispatch=False):
        """Seal the attempt, including a failed first authorization or outstanding call."""
        if self._pending is not None:
            self._events.append(self._pending[0])
            self._pending = None
            self._closed = True
        if not hasattr(self, "_receipt"):
            wall = max(1, self._elapsed())
            require(type(host_down_before_dispatch) is bool and
                    (not host_down_before_dispatch or not self._events), "inconsistent dispatch")
            exceeded = self._closed or account(self._config, self._arm, self._events, wall,
                                               denied=host_down_before_dispatch)["over_budget"]
            self._receipt = {"usage": self._events, "wall_ms": wall, "budget_stopped": exceeded}
            self._closed = True
        return deepcopy(self._receipt)
