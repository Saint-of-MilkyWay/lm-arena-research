"""Demo / seed data for quick experimentation."""

from __future__ import annotations

from . import db
from .compare import compare_all_for_prompt
from .refine import refine_hypothesis


def load_demo(db_path: str = db.DEFAULT_DB_PATH) -> str:
    """Populate the database with example data and run comparisons.

    Returns a summary string of what was created.
    """
    db.init_db(db_path)

    # --- Session ---
    session = db.create_session(
        name="Demo: Code Generation Quality",
        description="Investigating which models produce better Python code for algorithmic tasks.",
        db_path=db_path,
    )
    sid = session.id
    assert sid is not None

    # --- Hypothesis ---
    hyp = db.create_hypothesis(
        session_id=sid,
        text=(
            "Models with larger context windows produce more complete and correct "
            "code solutions for multi-step algorithmic problems."
        ),
        db_path=db_path,
    )

    # --- Prompts ---
    p1 = db.create_prompt(
        session_id=sid,
        text="Write a Python function to find the longest increasing subsequence in a list of integers. Include type hints and docstring.",
        category="algorithms",
        db_path=db_path,
    )
    assert p1.id is not None
    p2 = db.create_prompt(
        session_id=sid,
        text="Implement a basic LRU cache in Python without using functools. Include get and put methods with O(1) average time complexity.",
        category="data-structures",
        db_path=db_path,
    )
    assert p2.id is not None

    # --- Responses for prompt 1 ---
    r1a = db.create_response(
        prompt_id=p1.id,
        model_name="model-alpha",
        text=(
            "```python\n"
            "def longest_increasing_subsequence(nums: list[int]) -> list[int]:\n"
            '    """Find the longest increasing subsequence using dynamic programming.\n\n'
            "    Args:\n"
            "        nums: List of integers.\n\n"
            "    Returns:\n"
            "        The longest increasing subsequence.\n"
            '    """\n'
            "    if not nums:\n"
            "        return []\n"
            "    n = len(nums)\n"
            "    dp = [1] * n\n"
            "    parent = [-1] * n\n"
            "    for i in range(1, n):\n"
            "        for j in range(i):\n"
            "            if nums[j] < nums[i] and dp[j] + 1 > dp[i]:\n"
            "                dp[i] = dp[j] + 1\n"
            "                parent[i] = j\n"
            "    max_idx = max(range(n), key=lambda i: dp[i])\n"
            "    result = []\n"
            "    while max_idx != -1:\n"
            "        result.append(nums[max_idx])\n"
            "        max_idx = parent[max_idx]\n"
            "    return result[::-1]\n"
            "```\n\n"
            "This uses O(n^2) DP. Time complexity: O(n^2), Space: O(n)."
        ),
        source="manual",
        db_path=db_path,
    )
    r1b = db.create_response(
        prompt_id=p1.id,
        model_name="model-beta",
        text=(
            "Here is a solution:\n\n"
            "```python\n"
            "def lis(nums):\n"
            "    dp = [1] * len(nums)\n"
            "    for i in range(len(nums)):\n"
            "        for j in range(i):\n"
            "            if nums[j] < nums[i]:\n"
            "                dp[i] = max(dp[i], dp[j]+1)\n"
            "    return max(dp)\n"
            "```\n"
        ),
        source="manual",
        db_path=db_path,
    )

    # --- Responses for prompt 2 ---
    r2a = db.create_response(
        prompt_id=p2.id,
        model_name="model-alpha",
        text=(
            "# LRU Cache Implementation\n\n"
            "```python\n"
            "class Node:\n"
            "    def __init__(self, key: int = 0, val: int = 0):\n"
            "        self.key = key\n"
            "        self.val = val\n"
            "        self.prev = None\n"
            "        self.next = None\n\n"
            "class LRUCache:\n"
            '    """Least Recently Used cache with O(1) get/put."""\n\n'
            "    def __init__(self, capacity: int):\n"
            "        self.cap = capacity\n"
            "        self.cache = {}\n"
            "        self.head = Node()\n"
            "        self.tail = Node()\n"
            "        self.head.next = self.tail\n"
            "        self.tail.prev = self.head\n\n"
            "    def _remove(self, node: Node) -> None:\n"
            "        node.prev.next = node.next\n"
            "        node.next.prev = node.prev\n\n"
            "    def _add(self, node: Node) -> None:\n"
            "        node.prev = self.tail.prev\n"
            "        node.next = self.tail\n"
            "        self.tail.prev.next = node\n"
            "        self.tail.prev = node\n\n"
            "    def get(self, key: int) -> int:\n"
            "        if key in self.cache:\n"
            "            node = self.cache[key]\n"
            "            self._remove(node)\n"
            "            self._add(node)\n"
            "            return node.val\n"
            "        return -1\n\n"
            "    def put(self, key: int, value: int) -> None:\n"
            "        if key in self.cache:\n"
            "            self._remove(self.cache[key])\n"
            "        node = Node(key, value)\n"
            "        self.cache[key] = node\n"
            "        self._add(node)\n"
            "        if len(self.cache) > self.cap:\n"
            "            lru = self.head.next\n"
            "            self._remove(lru)\n"
            "            del self.cache[lru.key]\n"
            "```\n\n"
            "Uses a doubly-linked list + hashmap for O(1) operations."
        ),
        source="manual",
        db_path=db_path,
    )
    r2b = db.create_response(
        prompt_id=p2.id,
        model_name="model-beta",
        text=(
            "```python\n"
            "from collections import OrderedDict\n\n"
            "class LRUCache:\n"
            "    def __init__(self, capacity):\n"
            "        self.cache = OrderedDict()\n"
            "        self.capacity = capacity\n\n"
            "    def get(self, key):\n"
            "        if key not in self.cache:\n"
            "            return -1\n"
            "        self.cache.move_to_end(key)\n"
            "        return self.cache[key]\n\n"
            "    def put(self, key, value):\n"
            "        self.cache[key] = value\n"
            "        self.cache.move_to_end(key)\n"
            "        if len(self.cache) > self.capacity:\n"
            "            self.cache.popitem(last=False)\n"
            "```\n"
        ),
        source="manual",
        db_path=db_path,
    )

    # --- Run comparisons ---
    comps1 = compare_all_for_prompt(p1.id, db_path, force_heuristic=True)
    comps2 = compare_all_for_prompt(p2.id, db_path, force_heuristic=True)

    # --- Refine hypothesis ---
    assert hyp.id is not None
    ref = refine_hypothesis(hyp.id, db_path, force_local=True)

    summary_lines = [
        f"Demo data loaded into: {db_path}",
        f"  Session #{session.id}: {session.name}",
        f"  Hypothesis #{hyp.id}: {hyp.text[:80]}...",
        f"  Prompts: {p1.id}, {p2.id}",
        f"  Responses: {r1a.id}, {r1b.id}, {r2a.id}, {r2b.id}",
        f"  Comparisons: {len(comps1) + len(comps2)} generated",
        f"  Refinement #{ref.id} created",
    ]
    return "\n".join(summary_lines)
