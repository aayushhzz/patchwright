import test from "node:test";
import assert from "node:assert/strict";
import { filterByTag } from "../src/todos.js";

test("filters matching tag", () => {
  const todos = [
    { id: 1, title: "Ship patch", tags: ["work"] },
    { id: 2, title: "Buy milk", tags: ["home"] },
  ];
  assert.deepEqual(filterByTag(todos, "work").map((t) => t.id), [1]);
});
